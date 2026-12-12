"""Bounded, standard-library playback into the straight ARGB import canvas.

The allowlists cover axis-aligned rectangles, lines and polylines with cosmetic or null pens,
single and compound polygons with either fill mode, rectangular intersection clips,
text and fonts, cosmetic dash patterns, and object table operations.
Placeable WMF rectangles, rectangular clips, and cosmetic lines and polygons
support MM_TEXT and positive anisotropic mapping. Rectangle borders also cover
fractional device pen widths within the measured range.
Solid lines and polygon outlines include round and elliptic device pens.
WMF text uses either the placeable frame or the bounds measured from the records.
EMF playback maps a physical frame to the device-pixel grid and applies
affine world transforms for vector shapes and rectangular regions.
EMF plays round and elliptic strokes within the measured range, including geometric dash patterns.
EMF draws elliptical arcs, chords and pie wedges in the selected arc direction.

Remaining families require separate playback rules: curves, paths,
other clipping, bitmaps
and raster ops, palettes and color profiles, saved DC state, other mapping
modes, patterned brushes and noncosmetic pens, EMF+
and other comments, driver escapes, OpenGL and unknown records. An allowlist
miss raises Unsupported. A broken header, record or object reference raises
ValueError. The caller receives a Bitmap only after the whole stream passes.
"""

from bisect import bisect_left
from functools import reduce
from operator import xor
from struct import calcsize, iter_unpack, unpack_from
from typing import NamedTuple

from .errors import Unsupported
from .graphics_memory import Bitmap
from .metafile_emf import (
    AffinePen, IDENTITY, affine_pen_axes, affine_pen_edge_pixels, affine_pen_outline_parts,
    affine_pen_point_outline, affine_wide_pen_tied_edges, axis_elliptic_pen, axis_pen_nib, compose,
    collapsed_rectangle_contours, cosmetic_line_extent, cosmetic_line_pixels,
    device_subpixels, ellipse_path, elliptic_pen_contours, emf_arc_path, geometric_style_paths,
    pen_has_outline, physical_frame, round_pen_width, snap_text_cursor, standard_wmf_device_pen, transformed_solid_pen,
    widened_outline, wmf_point_rectangle_outline, world_transform,
)
from .metafile_stroke import line_outline, path_outlines, round_pen_vertices
from .metafile_text import TextPlayback, stock_font
from .metafile_text_records import wmf_font, wmf_text


_PLACEABLE = b'\xd7\xcd\xc6\x9a'
_EMF_SIGNATURE = b' EMF'
# Standard WMF has no reference-device metadata. Use the fixed Windows v24
# comparison device for portable playback (pixels, then millimeters).
_STANDARD_WMF_REFERENCE_DEVICE = (2560, 1440, 609, 348)
# Logical units per millimeter for the five predefined physical modes.
_WMF_PHYSICAL_UNITS = {
    2: (10, 1),       # MM_LOMETRIC
    3: (100, 1),      # MM_HIMETRIC
    4: (1000, 254),   # MM_LOENGLISH
    5: (10000, 254),  # MM_HIENGLISH
    6: (14400, 254),  # MM_TWIPS
}
_MAX_BYTES = 4 * 1024 * 1024
_MAX_RECORDS = 16384
_MAX_OBJECTS = 1024
_MAX_DIMENSION = 8192
_MAX_PIXELS = 4 * 1024 * 1024
_MAX_PAINT = 16 * 1024 * 1024
_MAX_VECTOR_WORK = 4 * 1024 * 1024
_MAX_POLYGON_POINTS = 16384

# Device widths whose horizontal rectangle stroke changes two sixteenths
# earlier than usual when the vertical pen diameter exceeds half a pixel.
_WMF_RECTANGLE_EARLY_WIDTHS = frozenset((6, 7, 8, 12, 15, 18, 21, 24, 25, 27, 28, 31))
_WMF_RECTANGLE_TALL_EARLY_WIDTHS = (_WMF_RECTANGLE_EARLY_WIDTHS - {7}) | {3, 5, 9, 11}
_WMF_RECTANGLE_MEASURED_WIDTH = 32

_WHITE = b'\xff\xff\xff\xff'
_BLACK = b'\x00\x00\x00\xff'
# Standard GDI cosmetic styles, expressed in major-axis device pixels.
_COSMETIC_PEN_PATTERNS = {
    1: b'\1' * 18 + b'\0' * 6,
    2: b'\1' * 3 + b'\0' * 3,
    3: b'\1' * 9 + b'\0' * 6 + b'\1' * 3 + b'\0' * 6,
    4: b'\1' * 9 + b'\0' * 3 + (b'\1' * 3 + b'\0' * 3) * 2,
}
_GEOMETRIC_PEN_PATTERNS = {
    1: (3, 1),
    2: (1, 1),
    3: (3, 1, 1, 1),
    4: (3, 1, 1, 1, 1, 1),
}
_EMF_STOCK = {
    0x80000000: ('brush', _WHITE),
    0x80000004: ('brush', _BLACK),
    0x80000005: ('brush', None),
    0x80000006: ('pen', _WHITE),
    0x80000007: ('pen', _BLACK),
    0x80000008: ('pen', None),
}

_EMF_RECORDS = {
    3: ('polygon', None),
    4: ('polyline', None),
    6: ('polyline_to', None),
    7: ('polyline', None),
    8: ('polygon', None),
    14: ('eof', 'III'),
    18: ('background_mode', 'I'),
    19: ('polygon_fill_mode', 'I'),
    22: ('text_align', 'I'),
    24: ('text_color', 'I'),
    25: ('background_color', 'I'),
    27: ('move_to', '2i'),
    30: ('clip', '4i'),
    35: ('set_world_transform', '6f'),
    36: ('modify_world_transform', '6fI'),
    37: ('select', 'I'),
    38: ('create_pen', 'IIiiI'),
    39: ('create_brush', 'IIII'),
    40: ('delete', 'I'),
    42: ('ellipse', '4i'),
    43: ('rectangle', '4i'),
    45: ('arc', '8i'),
    46: ('chord', '8i'),
    47: ('pie', '8i'),
    54: ('line_to', '2i'),
    57: ('arc_direction', 'I'),
    82: ('create_font', None),
    83: ('text_basic', None),
    84: ('text_wide', None),
    86: ('polygon', None),
    87: ('polyline', None),
    89: ('polyline_to', None),
    90: ('polyline', None),
    91: ('polygon', None),
}
_WMF_RECORDS = {
    0: ('eof', ''),
    0x0101: ('legacy_background', 'H'),
    0x0102: ('background_mode', 'H'),
    0x0103: ('map_mode', 'h'),
    0x0106: ('polygon_fill_mode', 'H'),
    0x012D: ('select', 'H'),
    0x012E: ('text_align', 'H'),
    0x01F0: ('delete', 'H'),
    0x0201: ('background_color', 'I'),
    0x0209: ('text_color', 'I'),
    0x020B: ('window_org', 'hh'),
    0x020C: ('window_ext', 'hh'),
    0x0213: ('line_to', '2h'),
    0x0214: ('move_to', '2h'),
    0x02FA: ('create_pen', 'HhhI'),
    0x02FB: ('create_font', None),
    0x02FC: ('create_brush', 'HIH'),
    0x0324: ('polygon', None),
    0x0325: ('polyline', None),
    0x0416: ('clip', '4h'),
    0x0418: ('ellipse', '4h'),
    0x041B: ('rectangle', '4h'),
    0x0521: ('text_basic', None),
    0x0538: ('polygon', None),
    0x0626: ('escape', None),
    0x0A32: ('text_extended', None),
}
_WMF_MAPPING_ORDER = {'map_mode': 1, 'window_org': 2, 'window_ext': 3}
_POINT_LIST_OPS = ('polygon', 'polyline', 'polyline_to')
_VECTOR_OPS = ('move_to', 'line_to', *_POINT_LIST_OPS)
_TEXT_OPS = ('create_font', 'legacy_background', 'background_mode', 'background_color',
             'text_color', 'text_align', 'text_basic', 'text_extended', 'text_wide')


def metafile_format(raw):
    """Recognize EMF and both WMF headers by signature, independent of filename."""
    if raw.startswith(_PLACEABLE):
        return 'wmf'
    if raw[:4] == b'\x01\x00\x00\x00' and raw[40:44] == _EMF_SIGNATURE:
        return 'emf'
    if raw[:4] in (b'\x01\x00\x09\x00', b'\x02\x00\x09\x00'):
        return 'wmf'
    return None


def decode_metafile(raw):
    """Return the Bitmap equivalent of drawing the metafile onto a clean canvas."""
    fmt = metafile_format(raw)
    if fmt is None:
        raise Unsupported('Unrecognized WMF or EMF header')
    if len(raw) > _MAX_BYTES:
        raise ValueError('Metafile exceeds the input budget')
    if fmt == 'emf':
        canvas = _play_emf(raw, paint=True)
    elif raw.startswith(_PLACEABLE):
        canvas = _play_wmf(raw)
    else:
        canvas = _play_standard_wmf(raw)
    return Bitmap(canvas.width, canvas.height, rgba=canvas.pixels, source_format=fmt)


def _records(raw, offset, *, emf):
    """Validate record framing and yield (operation, payload, start, end)."""
    header_size, specs, fmt = (8, _EMF_RECORDS, 'EMF') if emf else (6, _WMF_RECORDS, 'WMF')
    for _ in range(_MAX_RECORDS):
        if offset + header_size > len(raw):
            raise ValueError(f'Missing {fmt} EOF or truncated record header')
        if emf:
            kind, size = unpack_from('<II', raw, offset)
        else:
            words, kind = unpack_from('<IH', raw, offset)
            size = words * 2
        end = offset + size
        if size < header_size or end > len(raw) or (emf and size % 4):
            raise ValueError(f'Invalid {fmt} record length at offset {offset}')
        if kind not in specs:
            if emf and kind == 1:
                raise ValueError('Duplicate EMF header')
            raise Unsupported(f'Unsupported {fmt} record 0x{kind:04X} at offset {offset}')
        operation, layout = specs[kind]
        if operation == 'eof' and end != len(raw):
            raise ValueError(f'Trailing data after {fmt} EOF')
        payload = memoryview(raw)[offset + header_size:end]
        values = payload
        if operation in _POINT_LIST_OPS:
            if (emf and kind in (7, 8, 90, 91)) or (not emf and kind == 0x0538):
                values = _vector_figures(payload, emf=emf, wide=emf and kind in (7, 8))
            else:
                minimum = 1 if operation == 'polyline_to' else 2
                points = _vector_points(payload, emf=emf, wide=emf and kind in (3, 4, 6),
                                        minimum=minimum)
                values = points if operation == 'polyline_to' else (points,)
        elif layout is not None:
            layout = '<' + layout
            if len(payload) != calcsize(layout):
                raise ValueError(f'Invalid {fmt} {operation} record length')
            values = unpack_from(layout, payload)
        yield operation, values, offset, end
        if operation == 'eof':
            return
        offset = end
    raise ValueError(f'{fmt} exceeds the record budget')


def _vector_points(payload, *, emf, wide, minimum):
    # MS-EMF precedes the count with a bounds rectangle. MS-WMF starts with a
    # signed count. Both formats store polygon vertices in x, y order.
    offset, count_layout = (16, '<I') if emf else (0, '<h')
    points_offset = offset + calcsize(count_layout)
    if len(payload) < points_offset:
        raise ValueError('Truncated metafile vector point count')
    count, = unpack_from(count_layout, payload, offset)
    point_layout = '<2i' if wide else '<2h'
    if count < minimum or len(payload) != points_offset + count * calcsize(point_layout):
        raise ValueError('Invalid metafile vector point count or record length')
    if count > _MAX_POLYGON_POINTS:
        raise Unsupported('Metafile vector is outside the supported point count')
    return list(iter_unpack(point_layout, payload[points_offset:]))


def _vector_figures(payload, *, emf, wide):
    offset, count_layout = (16, '<I') if emf else (0, '<H')
    header_size = 24 if emf else 2
    if len(payload) < header_size:
        raise ValueError('Truncated metafile vector figure header')
    count, = unpack_from(count_layout, payload, offset)
    if not 0 < count <= _MAX_POLYGON_POINTS // 2:
        raise ValueError('Invalid metafile vector figure count')
    point_offset = header_size + count * calcsize(count_layout)
    if point_offset > len(payload):
        raise ValueError('Truncated metafile vector figure counts')
    sizes = [size for size, in iter_unpack(count_layout, payload[header_size:point_offset])]
    total = sum(sizes)
    if min(sizes) < 2 or (emf and unpack_from('<I', payload, 20)[0] != total):
        raise ValueError('Invalid metafile vector figure counts')
    if total > _MAX_POLYGON_POINTS:
        raise Unsupported('Metafile vector is outside the supported point count')
    point_layout = '<2i' if wide else '<2h'
    point_size = calcsize(point_layout)
    if len(payload) != point_offset + total * point_size:
        raise ValueError('Invalid metafile vector figure record length')
    contours = []
    for size in sizes:
        end = point_offset + size * point_size
        contours.append(list(iter_unpack(point_layout, payload[point_offset:end])))
        point_offset = end
    return contours


def _round_coordinate(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator)


def _wmf_dimension(length, units_per_inch):
    pixels, remainder = divmod(length * 96, units_per_inch)
    twice = 2 * remainder
    # At a half-pixel tie, the observed import rounds up when the corresponding
    # length in inches is exactly representable in binary, and down otherwise.
    return pixels + (twice > units_per_inch
                     or (twice == units_per_inch and length * 64 % units_per_inch == 0))


def _wmf_subpixel(value, pixels, window_extent):
    magnitude = _round_coordinate(abs(value) * pixels * 16, window_extent)
    return -magnitude if value < 0 else magnitude


def _wmf_device_coordinate(offset, pixels, window_extent):
    return _round_coordinate(_wmf_subpixel(offset, pixels, window_extent), 16)


def _color(color):
    if color >> 24:
        raise Unsupported('Metafile palette-indexed or tagged COLORREF')
    return color.to_bytes(3, 'little') + b'\xff'


def _brush(style, color, hatch):
    if style == 1:
        return 'brush', None
    if style != 0 or hatch:
        raise Unsupported('Metafile brush must be solid or null')
    return 'brush', _color(color)


def _pen(style, width, height, color, matrix):
    if style == 5:
        return 'pen', (None, False, 1, None)
    pattern = _COSMETIC_PEN_PATTERNS.get(style)
    if pattern and width > 1 and not height:
        return 'pen', (_color(color), False, width, _GEOMETRIC_PEN_PATTERNS[style])
    if pattern and width in (0, 1) and not height:
        return 'pen', (_color(color), width == 1 and pen_has_outline(matrix), 1, pattern)
    if style or height:
        raise Unsupported('EMF pen must be solid or null')
    if width in (0, 1):
        return 'pen', (_color(color), width == 1 and pen_has_outline(matrix), 1, None)
    if width < 0:
        raise Unsupported('EMF pen width must be nonnegative')
    return 'pen', (_color(color), False, width, None)


def _wmf_pen(style, width, height, color):
    if style == 5:
        return 'pen', (None, 0, None)
    pattern = _COSMETIC_PEN_PATTERNS.get(style)
    if (style != 0 and pattern is None) or width < 0 or height:
        raise Unsupported('WMF pen must be solid or null')
    return 'pen', (_color(color), width, pattern)


def _wmf_pen_pixels(logical_width, dimensions, extent):
    # A zero-width pen is cosmetic at any scale. If the transformed
    # horizontal width is one pixel or less, the stroke is also cosmetic.
    width, height = dimensions
    ex, ey = extent
    px = _wmf_device_coordinate(logical_width, width, ex)
    if px <= 1:
        return 1, 1
    if width * ey != height * ex and (logical_width * width % ex or logical_width * height % ey):
        raise Unsupported('WMF pen width needs fractional anisotropic rasterization')
    return px, max(1, _wmf_device_coordinate(logical_width, height, ey))


def _wmf_vector_pen(logical_width, dimensions, extent):
    width, height = dimensions
    ex, ey = extent
    pixels = _wmf_device_coordinate(logical_width, width, ex)
    if pixels <= 1:
        return 1
    ellipse = axis_elliptic_pen(logical_width * width / ex, logical_width * height / ey)
    return ellipse if ellipse is not None else pixels


def _wmf_rectangle_pen_pixels(logical_width, dimensions, extent):
    """Round a solid WMF rectangle pen diameter on the device grid."""
    width, height = dimensions
    ex, ey = extent
    horizontal = _round_coordinate(logical_width * width * 16, ex)
    vertical = _round_coordinate(logical_width * height * 16, ey)
    if horizontal <= 23:
        return 1, 1
    if horizontal > _WMF_RECTANGLE_MEASURED_WIDTH * 16:
        return _wmf_pen_pixels(logical_width, dimensions, extent)
    # The small round nibs use the same width on both axes.
    if horizontal == vertical and horizontal <= 7 * 16:
        pixels = (horizontal + 8) // 16
        return pixels, pixels
    pen_height = max(1, (vertical + 9) // 16)
    if horizontal == 24:
        # The first geometric nib keeps its one-pixel side until the
        # vertical diameter reaches this boundary.
        return (1 if vertical < 45 else 2), pen_height
    early_width = (horizontal + 9) // 16
    early_widths = (_WMF_RECTANGLE_TALL_EARLY_WIDTHS if pen_height >= 20
                    else _WMF_RECTANGLE_EARLY_WIDTHS)
    if vertical > 8 and early_width in early_widths:
        return early_width, pen_height
    return (horizontal + 7) // 16, pen_height


class _Canvas:
    def __init__(self, width, height, handles, *, emf, paint=True, frame_transform=IDENTITY, fixed_pixel_pen=False):
        if not (0 < width <= _MAX_DIMENSION and 0 < height <= _MAX_DIMENSION
                and width * height <= _MAX_PIXELS):
            raise ValueError('Metafile dimensions exceed the canvas budget')
        if handles > _MAX_OBJECTS:
            raise ValueError('Metafile exceeds the object budget')
        self.width, self.height = width, height
        self.clip = (0, 0, width, height)
        self.clip_rows = None
        self.pixels = bytearray(width * height * 4) if paint else None
        self.remaining_paint = _MAX_PAINT
        self.remaining_vector_work = _MAX_VECTOR_WORK
        self.position = (0, 0)
        self.text_position = None
        self.winding_fill = False
        self.emf = emf
        self.emf_frame_transform = frame_transform
        self.emf_world_transform = IDENTITY
        self.emf_transform = frame_transform
        self.emf_clockwise = False
        self.objects = [None] * handles
        self.selection = {'pen': None, 'brush': None, 'font': None}
        self.colors = {'pen': _BLACK, 'brush': _WHITE, 'font': None}
        self.pen_pattern = None
        self.pen_style_position = 0
        self.pen_gap_color = None if emf else _WHITE
        self.fixed_pixel_pen = fixed_pixel_pen
        self.wmf_pen_width = 0
        self.emf_outline_pen = False
        self.emf_pen_width = 1

    def create(self, obj, handle=None):
        if handle is None:
            try:
                handle = self.objects.index(None)
            except ValueError as exc:
                raise ValueError('WMF object table is full') from exc
        if (self.emf and handle == 0) or handle >= len(self.objects) or self.objects[handle] is not None:
            raise ValueError('Invalid or duplicate metafile object handle')
        self.objects[handle] = obj

    def object_at(self, handle):
        if handle >= len(self.objects) or self.objects[handle] is None:
            raise ValueError('Undefined metafile object handle')
        return self.objects[handle]

    def select(self, handle):
        stock = self.emf and bool(handle & 0x80000000)
        if stock:
            kind, color = _EMF_STOCK[handle] if handle in _EMF_STOCK else stock_font(handle)
        else:
            kind, color = self.object_at(handle)
        if kind == 'pen':
            if handle != self.selection['pen']:
                self.pen_style_position = 0
            if self.emf:
                self.emf_outline_pen = False
                self.emf_pen_width = 1
                self.pen_pattern = None
                if not stock:
                    color, self.emf_outline_pen, self.emf_pen_width, self.pen_pattern = color
            else:
                color, self.wmf_pen_width, self.pen_pattern = color
        self.colors[kind] = color
        self.selection[kind] = handle

    def delete(self, handle):
        kind, _ = self.object_at(handle)
        if self.selection[kind] == handle:
            raise ValueError('Cannot delete the selected metafile object')
        self.objects[handle] = None

    def intersect(self, box):
        left, top, right, bottom = self.clip
        x0, y0, x1, y1 = box
        self.clip = max(left, x0), max(top, y0), min(right, x1), min(bottom, y1)

    def row_clip(self, y):
        left, _, right, _ = self.clip
        if self.clip_rows is not None:
            x0, x1 = self.clip_rows.get(y, (0, 0))
            left, right = max(left, x0), min(right, x1)
        return left, right

    def fill(self, color, left, top, right, bottom):
        if color is None:
            return
        x0, y0, x1, y1 = self.clip
        left, top = max(left, x0), max(top, y0)
        right, bottom = min(right, x1), min(bottom, y1)
        if left >= right or top >= bottom:
            return
        self.remaining_paint -= (right - left) * (bottom - top)
        if self.remaining_paint < 0:
            raise ValueError('Metafile exceeds the paint budget')
        if self.pixels is not None:
            if self.clip_rows is None:
                row = color * (right - left)
                for y in range(top, bottom):
                    start = (y * self.width + left) * 4
                    self.pixels[start:start + len(row)] = row
            else:
                for y in range(top, bottom):
                    x0, x1 = self.row_clip(y)
                    begin, end = max(left, x0), min(right, x1)
                    if begin < end:
                        row_start = y * self.width
                        self.pixels[(row_start + begin) * 4:(row_start + end) * 4] = color * (end - begin)

    def rectangle(self, box):
        left, top, right, bottom = box
        brush, pen = self.colors['brush'], self.colors['pen']
        if left >= right or top >= bottom:
            return
        if pen is None:
            # Drop the far pixel on each axis for a null pen.
            self.fill(brush, left, top, right - 1, bottom - 1)
            return
        if right - left == 1 or bottom - top == 1:
            self.fill(pen, left, top, right, bottom)
            return
        self.fill(brush, left + 1, top + 1, right - 1, bottom - 1)
        self.fill(pen, left, top, right, top + 1)
        self.fill(pen, left, bottom - 1, right, bottom)
        self.fill(pen, left, top + 1, left + 1, bottom - 1)
        self.fill(pen, right - 1, top + 1, right, bottom - 1)

    def wmf_wide_rectangle(self, box, pen_width, pen_height):
        left, top, right, bottom = box
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return
        # The far endpoint of a collapsed rectangle is excluded. Its flat
        # ends do not extend by the pen radius along the remaining axis.
        if width == 1:
            start = left - pen_width // 2
            self.fill(self.colors['pen'], start, top, start + pen_width, bottom - 1)
            return
        if height == 1:
            start = top - pen_height // 2
            self.fill(self.colors['pen'], left, start, right - 1, start + pen_height)
            return
        # The last row and column belong to the preceding device coordinates.
        # Offset even-width strokes one pixel toward the top or left.
        left -= pen_width // 2
        top -= pen_height // 2
        right += (pen_width - 1) // 2
        bottom += (pen_height - 1) // 2
        inner_left, inner_top = left + pen_width, top + pen_height
        inner_right, inner_bottom = right - pen_width, bottom - pen_height
        pen = self.colors['pen']
        if inner_right <= inner_left or inner_bottom <= inner_top:
            self.fill(pen, left, top, right, bottom)
            return
        self.fill(pen, left, top, right, inner_top)
        self.fill(pen, left, inner_bottom, right, bottom)
        self.fill(pen, left, inner_top, inner_left, inner_bottom)
        self.fill(pen, inner_right, inner_top, right, inner_bottom)
        self.fill(self.colors['brush'], inner_left, inner_top, inner_right, inner_bottom)

    def charge_vector_work(self, units):
        self.remaining_vector_work -= units
        if self.remaining_vector_work < 0:
            raise ValueError('Metafile exceeds the vector work budget')

    def device(self, point, origin, extent):
        if extent is None:
            if self.emf_transform != IDENTITY:
                return tuple(_round_coordinate(value, 16)
                             for value in device_subpixels(self.emf_transform, point))
            return point[0] - origin[0], point[1] - origin[1]
        return tuple(_round_coordinate(value, 16)
                     for value in self.wmf_subpixels(point, origin, extent))

    def wmf_subpixels(self, point, origin, extent):
        # Absolute coordinates and the origin snap separately before subtraction.
        return tuple(_wmf_subpixel(value, pixels, units) - _wmf_subpixel(offset, pixels, units)
                     for value, offset, pixels, units in
                     zip(point, origin, (self.width, self.height), extent))

    def emf_device_pen(self):
        if self.fixed_pixel_pen:
            return standard_wmf_device_pen(self.emf_transform, self.emf_pen_width)
        width = round_pen_width(self.emf_transform, self.emf_pen_width)
        if width is not None:
            return width
        return transformed_solid_pen(self.emf_transform, self.emf_pen_width)

    def vector(self, op, points, *, origin=(0, 0), extent=None, pen=1):
        wide_emf_pen = self.emf_pen_width > 1
        if op == 'polyline_to':
            self.charge_vector_work(len(points))
            if wide_emf_pen and self.pen_pattern:
                if any(max(map(abs, point)) > 32768 for point in points):
                    raise Unsupported('Metafile vector exceeds the coordinate range')
                pen = self.emf_device_pen()
                start = self.emf_line_start(self.position, self.text_position)
                mapped = [device_subpixels(self.emf_transform, point) for point in points]
                self.emf_geometric_style([start, *mapped], pen, closed=False)
                self.position = points[-1]
                self.text_position = None
                return
            for point in points:
                self.vector('line_to', point, origin=origin, extent=extent, pen=pen)
            return
        if wide_emf_pen and op != 'move_to':
            pen = self.emf_device_pen()
        if op in ('polygon', 'polyline'):
            if any(max(map(abs, point)) > 32768 for contour in points for point in contour):
                raise Unsupported('Metafile vector exceeds the coordinate range')
            if self.pen_pattern:
                contours = [[self.styled_point(point, origin, extent) for point in contour]
                            for contour in points]
                self.charge_vector_work(sum(map(len, contours)))
                closed = op == 'polygon'
                if closed:
                    self.fill_contours(self.colors['brush'], contours, scale=16,
                                       winding=self.winding_fill)
                for contour in contours:
                    if wide_emf_pen:
                        self.emf_geometric_style(contour, pen, closed=closed)
                    else:
                        self.styled_path(contour, closed=closed)
                return
            if op == 'polyline':
                self.polyline(points, origin, extent, pen)
                return
            if wide_emf_pen:
                self.polygon([[device_subpixels(self.emf_transform, point) for point in contour]
                              for contour in points], pen, subpixels=True)
            elif self.emf_transform == IDENTITY:
                self.polygon([[self.device(point, origin, extent) for point in contour]
                              for contour in points], pen)
            else:
                pen = affine_pen_axes(self.emf_transform) if self.emf_outline_pen else None
                self.emf_polygon(points, pen)
            return
        x, y = points
        if max(abs(x), abs(y)) > 32768:
            raise Unsupported('Metafile vector exceeds the coordinate range')
        old = self.position
        text_position = self.text_position
        self.position = (x, y)
        self.text_position = None
        if op == 'move_to':
            self.pen_style_position = 0
        elif self.pen_pattern and not wide_emf_pen:
            start = self.styled_point(old, origin, extent) if text_position is None else text_position
            self.styled_stroke(start, self.styled_point(points, origin, extent))
            return
        if op == 'line_to':
            if wide_emf_pen:
                start = self.emf_line_start(old, text_position)
                end = device_subpixels(self.emf_transform, points)
                if self.pen_pattern:
                    self.emf_geometric_style([start, end], pen, closed=False)
                elif isinstance(pen, int):
                    self.stroke(start, end, pen, subpixels=True)
                else:
                    self.stroke_path([start, end], pen, closed=False, subpixels=True)
            elif self.emf and (self.emf_transform != IDENTITY or text_position is not None):
                start = (device_subpixels(self.emf_transform, old) if text_position is None
                         else text_position)
                end = device_subpixels(self.emf_transform, points)
                if self.emf_outline_pen and start != end:
                    nib = axis_pen_nib(self.emf_transform)
                    if nib is not None and nib[1:] == (8, 8):
                        self.fill_polygon(self.colors['pen'], widened_outline((start, end), nib[0]), scale=16)
                        return
                if self.emf_transform[:4] == IDENTITY[:4]:
                    # The translated LineTo fast path uses whole device pixels.
                    start = tuple(value // 16 * 16 for value in start)
                    end = tuple(value // 16 * 16 for value in end)
                self.emf_line(start, end)
            else:
                start = (self.device(old, origin, extent) if text_position is None
                         else tuple(value // 16 for value in text_position))
                self.stroke(start, self.device(points, origin, extent), pen)

    def emf_line_start(self, old, text_position):
        if text_position is None:
            return device_subpixels(self.emf_transform, old)
        if any(value % 16 for value in text_position):
            raise Unsupported('EMF wide pen requires a whole-pixel text cursor')
        return text_position

    def emf_geometric_style(self, points, pen, *, closed, pattern=None, directions=None):
        if pattern is None:
            pattern = self.pen_pattern
        for fragment, edge_directions in geometric_style_paths(
                points, self.emf_transform, self.emf_pen_width, pattern, closed=closed, directions=directions):
            self.charge_vector_work(len(edge_directions))
            if (isinstance(pen, int) and len(fragment) > 2
                    and any(a == b for a, b in zip(fragment, fragment[1:]))):
                # The cap and join share one winding outline when a dash
                # endpoint snaps onto the intervening vertex.
                outline = elliptic_pen_contours(fragment, round_pen_vertices(pen),
                                                closed=False, directions=edge_directions, dashed=True)
                self.fill_contours(self.colors['pen'], outline, scale=16, winding=True)
            else:
                self.stroke_path(fragment, pen, closed=False, subpixels=True, directions=edge_directions)

    def styled_point(self, point, origin, extent):
        if self.emf:
            return device_subpixels(self.emf_transform, point)
        return tuple(16 * value for value in self.device(point, origin, extent))

    def styled_stroke(self, start, end):
        extent = cosmetic_line_extent(start, end)
        if extent is None:
            return
        axis, first, last = extent
        pattern = self.pen_pattern
        phase = self.pen_style_position
        length = abs(last - first) + 1
        self.pen_style_position = (phase + length) % len(pattern)
        left, top, right, bottom = self.clip
        self.charge_vector_work(max(0, min(right - left if axis == 0 else bottom - top, length)))
        if left < right and top < bottom:
            for x, y in cosmetic_line_pixels(start, end, self.clip):
                offset = abs((y if axis else x) - first)
                color = self.colors['pen'] if pattern[(phase + offset) % len(pattern)] else self.pen_gap_color
                self.fill(color, x, y, x + 1, y + 1)

    def styled_path(self, points, *, closed):
        self.pen_style_position = 0
        following = points[1:] + points[:1] if closed else points[1:]
        for start, end in zip(points, following):
            self.styled_stroke(start, end)

    def wmf_styled_rectangle(self, box):
        left, top, right, bottom = box
        if left >= right or top >= bottom or (right - left, bottom - top) == (1, 1):
            return
        self.fill(self.colors['brush'], left + 1, top + 1, right - 1, bottom - 1)
        corners = ((right - 1, top), (left, top), (left, bottom - 1), (right - 1, bottom - 1))
        self.styled_path([(16 * x, 16 * y) for x, y in corners], closed=True)

    def polyline(self, figures, origin, extent, pen):
        self.charge_vector_work(sum(map(len, figures)))
        if self.colors['pen'] is None:
            return
        for points in figures:
            if self.emf_pen_width > 1:
                mapped = [device_subpixels(self.emf_transform, point) for point in points]
                self.stroke_path(mapped, pen, closed=False, subpixels=True)
            elif self.emf_transform != IDENTITY:
                mapped = [device_subpixels(self.emf_transform, point) for point in points]
                for start, end in zip(mapped, mapped[1:]):
                    self.emf_line(start, end)
            else:
                mapped = [self.device(point, origin, extent) for point in points]
                self.stroke_path(mapped, pen, closed=False)

    def stroke(self, start, end, pen=1, *, subpixels=False):
        color = self.colors['pen']
        if color is None:
            return
        if isinstance(pen, AffinePen):
            self.wmf_elliptic_stroke((start, end), pen, closed=False)
            return
        if pen > 1:
            outline = line_outline(start, end, pen, subpixels=subpixels)
            self.charge_vector_work(len(outline))
            self.fill_polygon(color, outline, scale=16)
            return
        if start == end:
            return
        x0, y0 = start
        x1, y1 = end
        dx, dy = x1 - x0, y1 - y0
        steep = abs(dy) > abs(dx)
        left, top, right, bottom = self.clip
        if right <= left or bottom <= top:
            return
        major, minor = (dy, dx) if steep else (dx, dy)
        first, base = (y0, x0) if steep else (x0, y0)
        low, high = (top, bottom) if steep else (left, right)
        length = abs(major)
        step = 1 if major > 0 else -1
        if step > 0:
            begin, stop = max(0, low - first), min(length, high - first)
        else:
            begin, stop = max(0, first - high + 1), min(length, first - low + 1)
        if begin >= stop:
            return
        self.charge_vector_work(stop - begin)
        # The native playback excludes the final point and rounds the minor
        # axis to the nearest pixel, towards the smaller coordinate at ties.
        # Clip the iteration range without restarting the slope at the clip.
        for offset in range(begin, stop):
            major_pixel = first + step * offset
            minor_pixel = base + (2 * offset * minor + length - 1) // (2 * length)
            x, y = (minor_pixel, major_pixel) if steep else (major_pixel, minor_pixel)
            self.fill(color, x, y, x + 1, y + 1)

    def fill_polygon(self, color, points, *, scale=1):
        self.fill_contours(color, (points,), scale=scale)

    def fill_contours(self, color, contours, *, scale=1, winding=False):
        if color is None:
            return
        for y, left, right in self.polygon_spans(contours, scale=scale, winding=winding):
            self.fill(color, left, y, right, y + 1)

    def polygon_spans(self, contours, *, scale, winding=False, sample_rows=None):
        top = max(self.clip[1], -(-min(y for points in contours for _, y in points) // scale))
        bottom = min(self.clip[3], -(-max(y for points in contours for _, y in points) // scale))
        points = sum(map(len, contours))
        self.charge_vector_work(max(0, bottom - top) * points if sample_rows is None else points)
        slopes = []
        for points in contours:
            for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
                direction = 1
                if y0 > y1:
                    x0, y0, x1, y1 = x1, y1, x0, y0
                    direction = -1
                if y0 < y1:
                    slopes.append((x0, y0, y1, x1 - x0, direction))
        if sample_rows is None:
            scan = ((y, slopes) for y in range(top, bottom))
        else:
            rows = sorted(y for y in sample_rows if top <= y < bottom)
            scan = self._sampled_polygon_rows(slopes, rows, scale)
        for y, active in scan:
            # Both fill modes sample integer device rows and exclude the
            # right edge. Distinct crossings in one column cannot enclose
            # an integer pixel, so their winding changes can be combined.
            row = y * scale
            cuts = sorted((-(-(x * (y1 - y0) + (row - y0) * dx) // (scale * (y1 - y0))), direction)
                          for x, y0, y1, dx, direction in active if y0 <= row < y1)
            if winding:
                count = 0
                for (left, direction), (right, _) in zip(cuts, cuts[1:]):
                    count += direction
                    if count and left < right:
                        yield y, left, right
            else:
                for (left, _), (right, _) in zip(cuts[::2], cuts[1::2]):
                    yield y, left, right

    def _sampled_polygon_rows(self, slopes, rows, scale):
        # Advance over each edge once. Long gaps between sampled joins do
        # not require walking the intervening rows or retaining their cuts.
        slopes.sort(key=lambda slope: slope[1])
        active = []
        next_edge = 0
        for y in rows:
            row = y * scale
            self.charge_vector_work(len(active))
            active = [edge for edge in active if row < edge[2]]
            while next_edge < len(slopes) and slopes[next_edge][1] <= row:
                edge = slopes[next_edge]
                if row < edge[2]:
                    active.append(edge)
                    self.charge_vector_work(1)
                next_edge += 1
            yield y, active

    def polygon(self, contours, pen=1, *, subpixels=False):
        self.charge_vector_work(sum(map(len, contours)))
        self.fill_contours(self.colors['brush'], contours, scale=16 if subpixels else 1, winding=self.winding_fill)
        for points in contours:
            self.stroke_path(points, pen, closed=True, subpixels=subpixels)

    def stroke_path(self, points, pen, *, closed, subpixels=False, directions=None):
        if self.colors['pen'] is None:
            return
        if isinstance(pen, AffinePen):
            if subpixels:
                self.charge_vector_work(len(points) * len(pen.vertices))
                self.fill_elliptic_stroke(points, pen, closed=closed, directions=directions)
            else:
                points = [point for i, point in enumerate(points)
                          if (i == 0 and not closed) or point != points[i - 1]]
                self.wmf_elliptic_stroke(points, pen, closed=closed)
        elif pen is None:
            following = points[1:] + points[:1] if closed else points[1:]
            for start, end in zip(points, following):
                self.emf_line(start, end)
        elif pen > 1:
            for outline in path_outlines(points, pen, closed=closed, subpixels=subpixels, directions=directions):
                self.charge_vector_work(len(outline))
                self.fill_polygon(self.colors['pen'], outline, scale=16)
        else:
            following = points[1:] + points[:1] if closed else points[1:]
            for start, end in zip(points, following):
                self.stroke(start, end)

    def wmf_elliptic_stroke(self, points, pen, *, closed):
        self.charge_vector_work(len(points) * len(pen.vertices))
        subpixels = [(16 * x, 16 * y) for x, y in points]
        self.fill_elliptic_stroke(subpixels, pen, closed=closed)

    def fill_elliptic_stroke(self, points, pen, *, closed, directions=None):
        if isinstance(pen, int):
            vertices = round_pen_vertices(pen)
            self.charge_vector_work(len(points) * len(vertices))
            contours = elliptic_pen_contours(points, vertices, closed=closed, directions=directions,
                                            round_width=pen)
        else:
            contours = elliptic_pen_contours(points, pen.vertices, thickened=pen.repaired_axis,
                                            closed=closed, directions=directions)
        if not contours:
            return
        _, top, _, bottom = self.clip
        for y, start, end in self.polygon_spans(contours, scale=16, winding=True,
                                               sample_rows=range(top, bottom)):
            self.fill(self.colors['pen'], start, y, end, y + 1)

    def emf_line(self, start, end):
        if self.colors['pen'] is None:
            return
        if all(value % 16 == 0 for value in (*start, *end)):
            self.stroke(tuple(value // 16 for value in start), tuple(value // 16 for value in end))
            return
        dx, dy = abs(end[0] - start[0]), abs(end[1] - start[1])
        self.charge_vector_work(min(self.width if dx >= dy else self.height, max(dx, dy) // 16 + 2))
        for x, y in cosmetic_line_pixels(start, end, self.clip):
            self.fill(self.colors['pen'], x, y, x + 1, y + 1)

    def emf_polygon(self, contours, pen=None):
        contours = [[device_subpixels(self.emf_transform, point) for point in points]
                    for points in contours]
        self.charge_vector_work(sum(map(len, contours)))
        self.fill_contours(self.colors['brush'], contours, scale=16, winding=self.winding_fill)
        if self.colors['pen'] is None:
            return
        for points in contours:
            if pen is not None:
                self.emf_affine_pen_outline(points, pen)
                continue
            for start, end in zip(points, points[1:] + points[:1]):
                self.emf_line(start, end)

    def emf_affine_pen_outline(self, points, pen):
        points = [point for i, point in enumerate(points) if point != points[i - 1]]
        if len(points) < 2:
            return
        color = self.colors['pen']
        left, top, right, bottom = self.clip
        axes = pen.axes
        if pen.snapped:
            self.emf_snapped_pen_outline(points, pen)
            return
        x_bound = max(8, abs(axes[0][0]), abs(axes[1][0]))
        y_bound = max(8, abs(axes[0][1]), abs(axes[1][1]))

        for start, end in zip(points, points[1:] + points[:1]):
            length = max(abs(end[0] - start[0]), abs(end[1] - start[1]))
            self.charge_vector_work(min(max(self.width, self.height), length // 16 + 2))
            for x, y in affine_pen_edge_pixels(start, end, axes, self.clip):
                if any(abs(16 * x - u) <= x_bound and abs(16 * y - v) <= y_bound
                       for u, v in (start, end)):
                    continue
                self.fill(color, x, y, x + 1, y + 1)

        # The outline is needed only at samples within a nib of a vertex.
        columns_by_row = {}
        for x, y in points:
            first = max(left, -(-(x - x_bound) // 16))
            stop = min(right, (x + x_bound) // 16 + 1)
            if first >= stop:
                continue
            for row in range(max(top, -(-(y - y_bound) // 16)), min(bottom, (y + y_bound) // 16 + 1)):
                columns_by_row.setdefault(row, set()).update(range(first, stop))
        if not columns_by_row:
            return
        columns_by_row = {row: sorted(columns) for row, columns in columns_by_row.items()}
        parts = list(affine_pen_outline_parts(points, axes))
        for y, first, stop in self.polygon_spans(parts, scale=16, winding=True, sample_rows=columns_by_row):
            columns = columns_by_row[y]
            for x in columns[bisect_left(columns, first):bisect_left(columns, stop)]:
                self.fill(color, x, y, x + 1, y + 1)

    def emf_snapped_pen_outline(self, points, pen):
        color = self.colors['pen']
        _, top, _, bottom = self.clip
        if pen.vertices:
            self.fill_elliptic_stroke(points, pen, closed=True)
            return
        edges = list(zip(points, points[1:] + points[:1]))
        ties = affine_wide_pen_tied_edges(edges, pen.axes)
        parts = list(affine_pen_outline_parts(points, pen.axes, snapped=True,
                                             repaired_axis=pen.repaired_axis, tied_edges=ties))
        if parts:
            for y, start, end in self.polygon_spans(parts, scale=16, winding=True, sample_rows=range(top, bottom)):
                self.fill(color, start, y, end, y + 1)

        # Preserve the half-open cosmetic edge where its support is tied.
        # The adjacent edge supplies the coverage at the omitted join.
        for index in sorted(ties):
            start, end = edges[index]
            self.emf_line(start, end)
            before, after = (index - 1) % len(edges), (index + 1) % len(edges)
            if before not in ties:
                self.emf_cosmetic_join(*edges[before], start)
            if after not in ties:
                self.emf_cosmetic_join(*edges[after], end)

    def emf_cosmetic_join(self, start, end, corner):
        x, y = corner
        left, top, right, bottom = self.clip
        bounds = (max(left, -(-(x - 8) // 16)), max(top, -(-(y - 8) // 16)),
                  min(right, (x + 8) // 16 + 1), min(bottom, (y + 8) // 16 + 1))
        if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
            return
        for u, v in cosmetic_line_pixels(start, end, bounds):
            self.fill(self.colors['pen'], u, v, u + 1, v + 1)

    def emf_ellipse(self, box):
        left, top, right, bottom = box
        if max(map(abs, box)) > 32768:
            raise Unsupported('Metafile ellipse exceeds the coordinate range')
        left, right = sorted((left, right))
        top, bottom = sorted((top, bottom))
        if self.emf_clockwise:
            top, bottom = bottom, top
        corners = tuple(device_subpixels(self.emf_transform, corner)
                        for corner in ((right, top), (left, top), (left, bottom)))
        if any(abs(value) >= 1 << 31 for corner in corners for value in corner):
            raise Unsupported('Metafile ellipse exceeds the device coordinate range')
        pen = None
        if self.emf_pen_width > 1:
            pen = self.emf_device_pen()
        elif self.emf_outline_pen and not self.pen_pattern:
            # A nominal one-unit CreatePen can realize to a device outline.
            pen = round_pen_width(self.emf_transform, 1) or affine_pen_axes(self.emf_transform)
            if pen is None:
                try:
                    pen = transformed_solid_pen(self.emf_transform, 1)
                except Unsupported:
                    pass
        self.draw_ellipse(corners, pen)

    def emf_arc(self, op, args):
        closed = op != 'arc'
        points, directions = emf_arc_path(self.emf_transform, args, kind=op,
                                         null_pen=closed and self.colors['pen'] is None,
                                         clockwise=self.emf_clockwise)
        self.charge_vector_work(len(points))
        if closed:
            brush = self.colors['brush']
            self.fill_contours(brush, (points,), scale=16, winding=self.winding_fill)
            if brush is not None:
                # GDI fills first, flattening the path in place. The stroke
                # then uses the line segments rather than the cubic tangents.
                directions = None
        geometric = self.emf_pen_width > 1 or self.emf_outline_pen
        pen = self.emf_device_pen() if geometric else None
        if self.pen_pattern:
            if self.emf_pen_width > 1:
                self.emf_geometric_style(points, pen, closed=closed, directions=directions)
            elif geometric:
                style = next(style for style, pattern in _COSMETIC_PEN_PATTERNS.items()
                             if self.pen_pattern == pattern)
                self.emf_geometric_style(points, pen, closed=closed,
                                         pattern=_GEOMETRIC_PEN_PATTERNS[style], directions=directions)
            else:
                self.styled_path(points, closed=closed)
            return
        if geometric and directions is not None:
            following = points[1:] + points[:1] if closed else points[1:]
            nonempty = [(end, direction) for start, end, direction in zip(points, following, directions)
                        if start != end]
            if nonempty:
                ends, widening_directions = zip(*nonempty)
                start = ends[-1] if closed else points[0]
                outline = [start, *ends[:-1]] if closed else [start, *ends]
                self.stroke_path(outline, pen, closed=closed, subpixels=True, directions=widening_directions)
                return
        self.stroke_path(points, None if pen == 1 else pen, closed=closed, subpixels=True)

    def draw_ellipse(self, corners, pen):
        brush = self.colors['brush']
        # Filling flattens the path before the outline is widened. With a
        # null brush, a wide pen still uses the original curve tangents.
        round_outline = isinstance(pen, int) and pen > 1
        curved_outline = round_outline or (isinstance(pen, AffinePen) and bool(pen.vertices))
        retain_tangents = brush is None and (curved_outline or bool(self.pen_pattern and self.emf_pen_width > 1))
        points, tangents = ellipse_path(*corners, null_pen=self.colors['pen'] is None, inclusive_box=self.emf,
                                       retain_tangents=retain_tangents)
        if not points:
            return
        self.charge_vector_work(len(points))
        point = points[0]
        if all(vertex == point for vertex in points):
            if isinstance(pen, AffinePen):
                if pen.vertices:
                    self.stroke_path([point, point], pen, closed=False, subpixels=True)
                else:
                    outline = affine_pen_point_outline(point, pen.axes)
                    self.fill_polygon(self.colors['pen'], outline, scale=16)
            elif pen is not None and pen > 1:
                self.stroke(point, point, pen, subpixels=True)
            return
        self.fill_polygon(brush, points, scale=16)
        if self.pen_pattern:
            if self.emf_pen_width > 1:
                self.emf_geometric_style(points, pen, closed=True, directions=tangents or None)
            else:
                self.styled_path(points, closed=True)
        elif isinstance(pen, AffinePen) and not pen.vertices:
            self.emf_affine_pen_outline(points, pen)
        else:
            if tangents:
                # Multiple flattened endpoints can land on the same
                # subpixel. Discard zero-length edges along with their tangent.
                edges = [(point, direction) for i, (point, direction) in enumerate(zip(points, tangents, strict=True))
                         if point != points[(i + 1) % len(points)]]
                points, tangents = zip(*edges)
            if brush is None and round_outline:
                # Paint the inner and outer winding boundaries together. A
                # round cap on every flattened edge can overpaint these joins.
                self.fill_elliptic_stroke(points, pen, closed=True, directions=tangents or None)
            else:
                self.stroke_path(points, None if pen == 1 else pen, closed=True, subpixels=True,
                                 directions=tangents or None)

    def emf_rectangle(self, box):
        x0, y0, x1, y1 = box
        if self.pen_pattern:
            corners = [device_subpixels(self.emf_transform, point) for point in _box_corners(box)]
            self.fill_polygon(self.colors['brush'], corners, scale=16)
            if self.emf_pen_width > 1:
                self.emf_geometric_style(corners, self.emf_device_pen(), closed=True)
            else:
                self.styled_path(corners, closed=True)
            return
        if self.emf_pen_width > 1:
            pen = self.emf_device_pen()
            corners = [device_subpixels(self.emf_transform, point) for point in _box_corners(box)]
            if x0 != x1 and y0 != y1:
                self.polygon((corners,), pen, subpixels=True)
            elif isinstance(pen, AffinePen):
                contours = collapsed_rectangle_contours([corners[1], corners[3]], pen)
                self.fill_contours(self.colors['pen'], contours, scale=16, winding=True)
            elif pen is None:
                if corners[1] != corners[3]:
                    self.emf_line(corners[1], corners[3])
                    self.emf_line(corners[3], corners[1])
            else:
                # A collapsed rectangle traces the same edge in both directions.
                start, end = corners[0], corners[2]
                self.stroke(start, end, pen, subpixels=True)
                if start != end:
                    self.stroke(end, start, pen, subpixels=True)
            return
        if self.emf_transform == IDENTITY:
            self.rectangle((x0, y0, x1 + 1, y1 + 1))
            return
        points = _box_corners(box)
        if self.emf_outline_pen and x0 < x1 and y0 < y1:
            nib = axis_pen_nib(self.emf_transform)
            if nib is not None:
                self.emf_wide_rectangle(points, *nib)
                return
            if self.emf_transform[1] or self.emf_transform[2]:
                pen = affine_pen_axes(self.emf_transform, rectangle=True)
                self.emf_polygon((points,), pen)
                return
        self.emf_polygon((points,))

    def emf_wide_rectangle(self, corners, nib, x_radius, y_radius):
        points = [device_subpixels(self.emf_transform, p) for p in corners]
        left, right = sorted((points[0][0], points[2][0]))
        top, bottom = sorted((points[0][1], points[2][1]))
        outline = widened_outline(points, nib)
        inner_left = -(-(left + x_radius) // 16)
        inner_top = -(-(top + y_radius) // 16)
        inner_right = -(-(right - x_radius) // 16)
        inner_bottom = -(-(bottom - y_radius) // 16)
        pen, brush = self.colors['pen'], self.colors['brush']
        # Paint the ring and interior separately so a null brush does not
        # erase the underlying image.
        for y, x0, x1 in self.polygon_spans((outline,), scale=16):
            if inner_top <= y < inner_bottom and inner_left < inner_right:
                self.fill(pen, x0, y, min(x1, inner_left), y + 1)
                self.fill(brush, max(x0, inner_left), y, min(x1, inner_right), y + 1)
                self.fill(pen, max(x0, inner_right), y, x1, y + 1)
            else:
                self.fill(pen, x0, y, x1, y + 1)

    def standard_wmf_unit_rectangle(self, box):
        a, _, _, d, _, _ = self.emf_transform
        dx, dy = device_subpixels((a, 0, 0, d, 0, 0), (1, 1))
        nib = axis_pen_nib((dx / 16, 0, 0, dy / 16, 0, 0))
        if nib is None:
            self.emf_rectangle(box)
        else:
            self.emf_wide_rectangle(_box_corners(box), *nib)
            if nib[1:] != (8, 8):
                return
        if abs(dx) == abs(dy):
            return
        start = device_subpixels(self.emf_transform, box[:2])
        end = device_subpixels(self.emf_transform, box[2:])
        # Unequal subpixel axes can still realize a one-pixel nib. Its
        # rectangle includes the two diagonal tips on the pixel diamond.
        for x, y in zip(sorted((start[0], end[0])), sorted((start[1], end[1]))):
            px, py = (x + 8) // 16, (y + 8) // 16
            if abs(16 * px - x) + abs(16 * py - y) == 8:
                self.fill(self.colors['pen'], px, py, px + 1, py + 1)

    def emf_region(self, box, *, color=None, clip=False):
        points = [device_subpixels(self.emf_transform, point) for point in _box_corners(box)]
        if self.emf_transform[1] == self.emf_transform[2] == 0:
            x0, y0 = points[0]
            x1, y1 = points[2]
            box = tuple(_round_coordinate(value, 16) for value in
                        (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
            self.fill(color, *box)
            if clip:
                self.intersect(box)
            return
        if color is not None:
            # ExtTextOut builds its opaque fill from three device corners.
            # The fourth is reconstructed after those corners are snapped.
            p0, p1, _, p3 = points
            p2 = p1[0] + p3[0] - p0[0], p1[1] + p3[1] - p0[1]
            self.fill_polygon(color, [p0, p1, p2, p3], scale=16)
        if clip:
            clipped_rows = {}
            for y, left, right in self.polygon_spans((points,), scale=16):
                x0, x1 = self.row_clip(y)
                left, right = max(left, x0), min(right, x1)
                if left < right:
                    clipped_rows[y] = left, right
            self.clip_rows = clipped_rows

    def set_emf_transform(self, matrix, mode=4):
        world = world_transform(self.emf_world_transform, matrix, mode)
        transform = compose(world, self.emf_frame_transform)
        if self.text_position is not None and transform != self.emf_transform:
            self.text_position = snap_text_cursor(self.text_position, self.emf_frame_transform,
                                                  world_reset=world == IDENTITY)
        self.emf_world_transform = world
        self.emf_transform = transform


def _box_corners(box):
    left, top, right, bottom = box
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


def _check_box(box):
    left, top, right, bottom = box
    if left > right or top > bottom:
        raise Unsupported('Inverted metafile rectangle or clip')
    if max(map(abs, box)) > 32768:
        raise Unsupported('Metafile rectangle or clip exceeds the coordinate range')


def _play_emf(raw, *, paint):
    if len(raw) < 88 or raw[40:44] != _EMF_SIGNATURE:
        raise ValueError('Missing or truncated EMF header')
    kind, header_size = unpack_from('<II', raw)
    version, size, count, handles, reserved, desc, desc_offset, palette = unpack_from('<IIIHHIII', raw, 44)
    if (kind != 1 or header_size < 88 or header_size > len(raw) or header_size % 4
            or size != len(raw) or not 2 <= count <= _MAX_RECORDS + 1 or not handles or reserved):
        raise ValueError('Invalid EMF header length, count or handle table')
    if version != 0x10000 or header_size not in (88, 100, 108) or desc or desc_offset or palette:
        raise Unsupported('Unsupported EMF header version, description or palette')
    if header_size >= 100 and any(unpack_from('<III', raw, 88)):
        raise Unsupported('EMF pixel formats and OpenGL data are unsupported')
    if header_size == 108 and min(unpack_from('<2i', raw, 100)) < 0:
        raise ValueError('Invalid EMF reference device size in micrometers')

    width, height, frame_transform = physical_frame(unpack_from('<4i', raw, 24),
                                                    unpack_from('<4i', raw, 72))
    canvas = _Canvas(width, height, handles, emf=True, paint=paint, frame_transform=frame_transform)
    collapsed_frame = frame_transform[0] == 0 or frame_transform[3] == 0
    text = TextPlayback(_color, _check_box)

    for index, (op, p, _, _) in enumerate(_records(raw, header_size, emf=True), 2):
        if index > count:
            raise ValueError('EMF record count disagrees with header')
        if op == 'eof':
            entries, palette_offset, last_size = p
            if entries:
                raise Unsupported('EMF EOF palettes are unsupported')
            if palette_offset not in (0, 16) or last_size != 20 or index != count:
                raise ValueError('Invalid EMF EOF or record count')
            return canvas
        if collapsed_frame:
            # The bitmap import can return an empty image from a header
            # and EOF alone. Replaying any intermediate record requires a
            # destination rectangle with nonzero size on both axes.
            raise ValueError('EMF has no device area for record playback')
        if op == 'rectangle':
            _check_box(p)
            canvas.emf_rectangle(p)
        elif op == 'ellipse':
            canvas.emf_ellipse(p)
        elif op in ('arc', 'chord', 'pie'):
            canvas.emf_arc(op, p)
        elif op == 'clip':
            _check_box(p)
            canvas.emf_region(p, clip=True)
        elif op == 'set_world_transform':
            canvas.set_emf_transform(p)
        elif op == 'modify_world_transform':
            canvas.set_emf_transform(p[:-1], p[-1])
        elif op == 'polygon_fill_mode':
            # Native metafile playback treats unrecognized values as alternate.
            canvas.winding_fill = p[0] == 2
        elif op == 'arc_direction':
            if p[0] in (1, 2):
                canvas.emf_clockwise = p[0] == 2
        elif op in _VECTOR_OPS:
            canvas.vector(op, p)
        elif op == 'create_pen':
            canvas.create(_pen(*p[1:], canvas.emf_transform), p[0])
        elif op == 'create_brush':
            canvas.create(_brush(*p[1:]), p[0])
        elif op == 'select':
            canvas.select(p[0])
        elif op == 'delete':
            canvas.delete(p[0])
        elif op in _TEXT_OPS:
            text.play(canvas, op, p)


def _wmf_embedded_emf(raw, data):
    if len(data) < 4:
        raise ValueError('Truncated WMF escape')
    escape, byte_count = unpack_from('<HH', data)
    if len(data) != 4 + byte_count + (byte_count % 2):
        raise ValueError('Invalid WMF escape byte count')
    if escape != 15:
        raise Unsupported(f'Unsupported WMF escape {escape}')
    if byte_count < 34:
        raise ValueError('Truncated WMF embedded EMF comment')
    signature, kind, version, checksum, flags, chunks, size, remaining, total = unpack_from('<IIIHIIIII', data, 4)
    if signature != 0x43464D57 or kind != 1 or flags or not chunks:
        raise ValueError('Invalid WMF embedded EMF comment header')
    if version != 0x10000 or chunks != 1:
        raise Unsupported('Unsupported WMF embedded EMF version or continuation')
    if remaining or byte_count != size + 34 or size != total or size % 4 or not 88 <= size <= 8192:
        raise ValueError('Invalid WMF embedded EMF length')
    embedded = data[38:]
    specified = reduce(xor, (word for (word,) in iter_unpack('<H', embedded)), 0xFFFF)
    # GetWinMetaFileBits writes a zero-sum checksum over the WMF words.
    if checksum != specified and sum(word for (word,) in iter_unpack('<H', memoryview(raw)[22:])) & 0xFFFF:
        raise ValueError('Invalid WMF embedded EMF checksum')
    # GDI+ plays the WMF records for the placeable image. Validate the alternate
    # stream as well, without allocating a second canvas or replaying it over WMF.
    _play_emf(embedded, paint=False)


def _wmf_header(raw, offset):
    if len(raw) < offset + 18 or len(raw) % 2:
        raise ValueError('Truncated WMF header or word')
    kind, header_words, version, words, handles, largest, members = unpack_from('<HHHIHIH', raw, offset)
    if kind not in (1, 2) or header_words != 9 or words * 2 != len(raw) - offset or members or largest < 3:
        raise ValueError('Invalid WMF standard header')
    if version not in (0x100, 0x300):
        raise Unsupported('Unsupported WMF version')
    return handles, largest


def _wmf_records(raw, offset, largest):
    max_words = 0
    for op, payload, start, end in _records(raw, offset, emf=False):
        max_words = max(max_words, (end - start) // 2)
        if max_words > largest or (op == 'eof' and max_words != largest):
            raise ValueError('WMF maximum record length disagrees with header')
        yield op, payload, start


class _StandardWmfMapping(NamedTuple):
    mode: int
    origin: tuple[int, int]
    extent: tuple[int, int]
    recording_viewport: tuple[int, int]
    playback_viewport: tuple[int, int]

    def transform(self, viewport):
        sx, sy = (pixels / extent for pixels, extent in zip(viewport, self.extent))
        x, y = self.origin
        return sx, 0, 0, sy, -x * sx, -y * sy

    def point(self, point):
        projected = []
        for value, origin, viewport, extent in zip(point, self.origin, self.recording_viewport, self.extent):
            direction = -1 if viewport * extent < 0 else 1
            # GDI snaps the linear and translation contributions separately.
            linear = _wmf_subpixel(direction * value, abs(viewport), abs(extent))
            offset = _wmf_subpixel(-direction * origin, abs(viewport), abs(extent))
            projected.append(_round_coordinate(linear + offset, 16))
        return tuple(projected)

    def recorded_box(self, box):
        coordinates = []
        axes = zip(box[:2], box[2:], self.origin, self.recording_viewport, self.extent)
        for lo, hi, origin, pixels, extent in axes:
            direction = -1 if pixels * extent < 0 else 1
            near, far = (hi, lo) if direction < 0 else (lo, hi)
            if self.mode in _WMF_PHYSICAL_UNITS:
                # The recorder maps the physical modes onto the 28.4 grid,
                # shortens the far edge by one pixel, and converts back.
                scale, length = abs(pixels), abs(extent)
                translation = _wmf_subpixel(-direction * origin, scale, length)
                near_device = _wmf_subpixel(direction * near, scale, length) + translation
                far_device = _wmf_subpixel(direction * far, scale, length) + translation - 16
                near, far = (origin + _round_coordinate(direction * point * length, scale * 16)
                             for point in (near_device, far_device))
            else:
                far += _round_coordinate(-direction * abs(extent), abs(pixels))
            if (far - near) * direction < 0:
                return None
            coordinates.append(sorted((near, far)))
        return tuple(value for axis in zip(*coordinates) for value in axis)

    def geometric_pen(self, width):
        return _wmf_device_coordinate(width, abs(self.recording_viewport[0]), abs(self.extent[0])) > 1

    def pen_padding(self, width, *, rectangle):
        if not self.geometric_pen(width):
            return 0, 0
        axes = zip(map(abs, self.recording_viewport), map(abs, self.extent))
        if rectangle and self.mode in _WMF_PHYSICAL_UNITS:
            # Take the half-width on the 28.4 grid before expanding by the
            # miter limit. The recording leaves ten more pixels around it.
            half_widths = (_wmf_subpixel(width, pixels, extent) // 2 for pixels, extent in axes)
            return tuple(10 + (10 * half + 15) // 16 for half in half_widths)
        if rectangle:
            return tuple(10 - (-(5 * width * pixels) // extent) for pixels, extent in axes)
        if self.mode in _WMF_PHYSICAL_UNITS:
            return tuple(1 - (-width * pixels // (2 * extent)) for pixels, extent in axes)
        return tuple(1 + (_wmf_device_coordinate(width, pixels, extent) + 1) // 2
                     for pixels, extent in axes)


def _wmf_physical_extent(mode, millimeters):
    numerator, denominator = _WMF_PHYSICAL_UNITS[mode]
    return tuple(_round_coordinate(size * numerator, denominator) for size in millimeters)


def _standard_wmf_mapping(records):
    modes = {data[0] for op, data in records if op == 'map_mode'}
    if len(modes) != 1:
        return None
    mode, = modes
    if mode not in _WMF_PHYSICAL_UNITS and mode not in (7, 8):
        return None
    px, py, mm_x, mm_y = _STANDARD_WMF_REFERENCE_DEVICE
    origin = (0, 0)
    extent = recorded = playback = (px, py)
    if mode in _WMF_PHYSICAL_UNITS:
        extent = _wmf_physical_extent(mode, (mm_x, mm_y))
        recorded = playback = px, -py
    isotropic = False
    for op, data in records:
        if op == 'map_mode' and mode == 7 and not isotropic:
            extent = mm_x * 10, mm_y * 10
            recorded = playback = px, -py
            isotropic = True
        elif op == 'window_org':
            origin = data[::-1]
        elif op == 'window_ext' and mode in (7, 8) and all(data):
            extent = data[::-1]
            if isotropic:
                # The recorder equalizes device-pixel units. During GDI+
                # playback the reference device's unequal pixel densities
                # instead determine the common physical scale.
                recorded = _isotropic_wmf_viewport(recorded, extent, 1, 1)
                playback = _isotropic_wmf_viewport(playback, extent, px * mm_y, py * mm_x)
    return _StandardWmfMapping(mode, origin, extent, recorded, playback)


def _standard_wmf_mapping_changes(records):
    px, py, mm_x, mm_y = _STANDARD_WMF_REFERENCE_DEVICE
    mode, origin = 1, (0, 0)
    extent = recorded = playback = (px, py)
    first = _StandardWmfMapping(mode, origin, extent, recorded, playback)
    changes = {-1: first}
    modes = set()
    drawn = changing = False
    for index, (op, data) in enumerate(records):
        if op not in _WMF_MAPPING_ORDER:
            drawn |= op in ('line_to', 'polygon', 'polyline', 'rectangle', 'ellipse', 'clip',
                             'text_basic', 'text_extended')
            continue
        if op == 'map_mode':
            mode = data[0]
            modes.add(mode)
            if mode == 1:
                extent = recorded = playback = (1, 1)
            elif mode in _WMF_PHYSICAL_UNITS:
                extent = _wmf_physical_extent(mode, (mm_x, mm_y))
                recorded = playback = px, -py
            elif mode == 7:
                extent, recorded = (mm_x * 10, mm_y * 10), (px, -py)
                playback = recorded
            elif mode != 8:
                return None
        elif op == 'window_org':
            origin = data[::-1]
        elif mode in (7, 8) and all(data):
            extent = data[::-1]
            if mode == 7:
                recorded = _isotropic_wmf_viewport(recorded, extent, 1, 1)
                playback = _isotropic_wmf_viewport(playback, extent, px * mm_y, py * mm_x)
        else:
            continue
        changes[index] = _StandardWmfMapping(mode, origin, extent, recorded, playback)
        changing |= drawn
    return changes if changing or len(modes) > 1 else None


def _isotropic_wmf_viewport(viewport, extent, density_x, density_y):
    x, y = viewport[0], -viewport[1]
    width, height = map(abs, extent)
    target_y = x * height * density_y
    target_x = y * width * density_x
    if target_y < target_x:
        return x, -max(1, _round_coordinate(target_y, width * density_x))
    return max(1, _round_coordinate(target_x, height * density_y)), -y


def _play_standard_wmf(raw):
    # A standard WMF does not store a placeable frame. GDI obtains a
    # recording rectangle from the drawing and clip records before playback.
    handles, largest = _wmf_header(raw, 0)
    records = tuple((op, data) for op, data, _ in _wmf_records(raw, 18, largest))
    mapping = _standard_wmf_mapping(records)
    changes = _standard_wmf_mapping_changes(records)
    recording = mapping.transform(mapping.recording_viewport) if mapping and not changes else IDENTITY
    layout = _Canvas(1, 1, handles, emf=True, frame_transform=recording, paint=False)
    bounds, origin = _standard_wmf_replay(records, layout, measure=True, mapping=mapping, changes=changes)
    width, height, matrix = _standard_wmf_frame(bounds, (0, 0) if mapping or changes else origin)
    if mapping and not changes:
        matrix = compose(mapping.transform(mapping.playback_viewport), matrix)
    canvas = _Canvas(width, height, handles, emf=True, frame_transform=matrix, fixed_pixel_pen=mapping is None)
    if mapping and not changes:
        canvas.emf_clockwise = (mapping.recording_viewport[0] * mapping.recording_viewport[1]
                                * mapping.extent[0] * mapping.extent[1] < 0)
    _standard_wmf_replay(records, canvas, measure=False, mapping=mapping, changes=changes)
    return canvas


def _standard_wmf_frame(bounds, origin):
    if bounds is None:
        return 2, 2, IDENTITY
    left, top, right, bottom = bounds
    x, y = origin
    px, py, mm_x, mm_y = _STANDARD_WMF_REFERENCE_DEVICE
    # Recording writes inclusive bounds in hundredths of a millimeter.
    # Frame endpoints use signed nearest rounding, with half units away from
    # zero. GDI+ maps that physical frame to the destination on playback.
    def physical_edge(value, millimeters, pixels):
        magnitude = _round_coordinate(abs(value) * 100 * millimeters, pixels)
        return -magnitude if value < 0 else magnitude

    frame = (
        physical_edge(left - x, mm_x, px),
        physical_edge(top - y, mm_y, py),
        physical_edge(right - x - 1, mm_x, px),
        physical_edge(bottom - y - 1, mm_y, py),
    )
    width, height, matrix = physical_frame(frame, _STANDARD_WMF_REFERENCE_DEVICE, allow_single_pixel=True)
    return width, height, compose((1, 0, 0, 1, -x, -y), matrix)


def _standard_wmf_replay(records, canvas, *, measure, mapping=None, changes=None):
    # Standard WMF object indices are zero-based. EMF drawing routines use
    # index zero as the reserved handle, so offset this table by one.
    canvas.objects.insert(0, None)
    pen_widths = {}
    one_pixel_pen = False
    box = None
    clip = (-1 << 30, -1 << 30, 1 << 30, 1 << 30)
    origin = (0, 0)
    drawn = False
    text = TextPlayback(_color, _check_box, standard_wmf=True)
    if changes:
        mapping = changes[-1]
    for index, (op, data) in enumerate(records):
        if op == 'eof':
            break
        if op in _WMF_MAPPING_ORDER:
            if changes:
                if index in changes:
                    mapping = changes[index]
                    viewport = mapping.recording_viewport if measure else mapping.playback_viewport
                    canvas.set_emf_transform(mapping.transform(viewport))
                    canvas.fixed_pixel_pen = mapping.mode == 1
                    canvas.emf_clockwise = viewport[0] * viewport[1] * mapping.extent[0] * mapping.extent[1] < 0
                continue
            # Fixed modes ignore SetWindowExtEx even after drawing begins.
            if op == 'window_ext' and (mapping is None or mapping.mode in _WMF_PHYSICAL_UNITS):
                continue
            if drawn or op == 'map_mode' and data[0] != (mapping.mode if mapping else 1):
                raise Unsupported('Standard WMF mapping must remain fixed during playback')
            if op == 'window_org':
                origin = data[::-1]
            continue
        if op in ('create_pen', 'create_brush', 'create_font'):
            try:
                handle = canvas.objects.index(None, 1)
            except ValueError as exc:
                raise ValueError('WMF object table is full') from exc
            if op == 'create_pen':
                style, width, height, color = data
                if width > 1 and style in _COSMETIC_PEN_PATTERNS:
                    style = 0
                pen_transform = canvas.emf_transform if mapping else IDENTITY
                canvas.create(_pen(style, width, height, color, pen_transform), handle)
                pen_widths[handle] = width
            elif op == 'create_brush':
                canvas.create(_brush(*data), handle)
            else:
                canvas.create(('font', wmf_font(data)), handle)
        elif op == 'select':
            handle = data[0] + 1
            canvas.select(handle)
            if handle in pen_widths:
                one_pixel_pen = pen_widths[handle] == 1
        elif op == 'delete':
            handle = data[0] + 1
            canvas.delete(handle)
            pen_widths.pop(handle, None)
        elif op == 'polygon_fill_mode':
            canvas.winding_fill = data[0] == 2
        elif op in ('background_mode', 'legacy_background', 'background_color', 'text_color', 'text_align'):
            # Direct standard-WMF playback leaves cosmetic dash gaps
            # transparent on the import canvas, even with an opaque background.
            text.play(canvas, op, data)
        elif op in ('text_basic', 'text_extended'):
            drawn = True
            record = wmf_text(data, op == 'text_extended')
            shapes = text.draw(canvas, record, (0, 0), None, record_bounds=measure)
            if measure:
                for shape in shapes:
                    box = _accumulate_wmf_bounds(box, shape, clip)
        elif op == 'move_to' or op == 'line_to':
            point = data[::-1]
            if op == 'line_to':
                drawn = True
                if measure:
                    start, end = canvas.position, point
                    if mapping:
                        start, end = mapping.point(start), mapping.point(end)
                    if canvas.text_position is not None:
                        start = tuple(_round_coordinate(value, 16) for value in canvas.text_position)
                    shape = _standard_wmf_extent(op, (start, end), canvas, mapping)
                    box = _accumulate_wmf_bounds(box, shape, clip)
                elif canvas.position == point and canvas.text_position is None and one_pixel_pen:
                    x, y = canvas.device(point, (0, 0), None)
                    canvas.fill(canvas.colors['pen'], x, y, x + 1, y + 1)
            if measure:
                canvas.position = point
                canvas.text_position = None
            else:
                canvas.vector(op, point)
        elif op in ('polygon', 'polyline', 'rectangle', 'ellipse', 'clip'):
            drawn = True
            if op in ('polygon', 'polyline'):
                points = (point for figure in data for point in figure)
                if mapping:
                    points = map(mapping.point, points)
                shape = _standard_wmf_extent(op, points, canvas, mapping)
                if not measure:
                    canvas.vector(op, data)
            else:
                y1, x1, y0, x0 = data
                left, right = sorted((x0, x1))
                top, bottom = sorted((y0, y1))
                logical = left, top, right, bottom
                if mapping and measure:
                    start, stop = mapping.point(logical[:2]), mapping.point(logical[2:])
                    left, right = sorted((start[0], stop[0]))
                    top, bottom = sorted((start[1], stop[1]))
                if op == 'clip':
                    if measure:
                        clip = _intersect_boxes(clip, (left, top, right, bottom))
                    else:
                        canvas.emf_region((left, top, right, bottom), clip=True)
                    continue
                if left == right or top == bottom:
                    continue
                inclusive = left, top, right - 1, bottom - 1
                shape = _standard_wmf_extent(op, (inclusive[:2], inclusive[2:]), canvas, mapping)
                if not measure and shape is not None:
                    if mapping and mapping.mode != 1:
                        recorded = mapping.recorded_box(logical)
                        if recorded is not None:
                            if op == 'ellipse':
                                canvas.emf_ellipse(recorded)
                            elif one_pixel_pen and not canvas.pen_pattern and canvas.emf_outline_pen:
                                canvas.standard_wmf_unit_rectangle(recorded)
                            else:
                                if mapping.geometric_pen(canvas.emf_pen_width):
                                    # The recorder orders endpoints by device position. Keep
                                    # that traversal for the wide stroke's corner joins.
                                    left, top, right, bottom = recorded
                                    a, _, _, d, _, _ = canvas.emf_transform
                                    if a < 0:
                                        left, right = right, left
                                    if d < 0:
                                        top, bottom = bottom, top
                                    recorded = left, top, right, bottom
                                canvas.emf_rectangle(recorded)
                    elif right - left == bottom - top == 1 and canvas.emf_pen_width == 1:
                        # A one-pixel box or ellipse paints only for an
                        # explicit unit-width pen. A cosmetic pen has no edge.
                        if one_pixel_pen:
                            x, y = canvas.device((left, top), (0, 0), None)
                            canvas.fill(canvas.colors['pen'], x, y, x + 1, y + 1)
                    elif op == 'ellipse':
                        canvas.emf_ellipse(inclusive)
                    elif canvas.emf_pen_width == 1 and not canvas.pen_pattern:
                        left, top = canvas.device((left, top), (0, 0), None)
                        right, bottom = canvas.device((right, bottom), (0, 0), None)
                        canvas.rectangle((left, top, right, bottom))
                    else:
                        canvas.emf_rectangle(inclusive)
            if measure and shape is not None:
                box = _accumulate_wmf_bounds(box, shape, clip)
        else:
            raise Unsupported(f'Standard WMF playback does not support {op}')
    return box, origin


def _standard_wmf_extent(op, points, canvas, mapping=None):
    xs, ys = zip(*points)
    left, top, right, bottom = min(xs), min(ys), max(xs) + 1, max(ys) + 1
    width = canvas.emf_pen_width
    if op == 'rectangle' and canvas.colors['pen'] is None:
        if canvas.colors['brush'] is None:
            return None
        return left, top, right - 1, bottom - 1
    if op == 'ellipse' and canvas.colors['pen'] is None:
        if min(right - left, bottom - top) <= 1:
            return None
        return left - 1, top - 1, right, bottom
    if mapping:
        x_pad, y_pad = mapping.pen_padding(width, rectangle=op == 'rectangle') if canvas.selection['pen'] else (0, 0)
        return left - x_pad, top - y_pad, right + x_pad, bottom + y_pad
    if width <= 1:
        return left, top, right, bottom
    # GDI inflates the recorded bounds more than the actual stroke. For
    # rectangles the recording also reserves room for the miter joins.
    pad = 5 * width + 10 if op == 'rectangle' else (width + 1) // 2 + 1
    return left - pad, top - pad, right + pad, bottom + pad


def _intersect_boxes(a, b):
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _accumulate_wmf_bounds(box, shape, clip):
    left, top, right, bottom = _intersect_boxes(shape, clip)
    if left >= right or top >= bottom:
        return box
    if box is None:
        return left, top, right, bottom
    return min(left, box[0]), min(top, box[1]), max(right, box[2]), max(bottom, box[3])


def _play_wmf(raw):
    if len(raw) < 40 or len(raw) % 2:
        raise ValueError('Truncated placeable WMF header or word')
    _, handle, left, top, right, bottom, inch, reserved, checksum = unpack_from('<IH4hHIH', raw)
    if reduce(xor, unpack_from('<10H', raw)) != checksum or handle or reserved:
        raise ValueError('Invalid placeable WMF header or checksum')
    if not (inch and right > left and bottom > top):
        raise ValueError('Invalid placeable WMF bounding box or units')
    handles, largest = _wmf_header(raw, 22)
    frame_extent = right - left, bottom - top
    dimensions = tuple(_wmf_dimension(length, inch) for length in frame_extent)
    canvas = _Canvas(*dimensions, handles, emf=False)
    text = TextPlayback(_color, _check_box)
    mode, origin, extent = 1, (left, top), None
    mapping_step = 0
    playback = False
    for op, p, offset in _wmf_records(raw, 40, largest):
        if op == 'eof':
            if mode == 8 and extent is None:
                raise Unsupported('WMF anisotropic playback requires an explicit window extent')
            return canvas
        if op in _WMF_MAPPING_ORDER:
            if playback or _WMF_MAPPING_ORDER[op] <= mapping_step:
                raise Unsupported('WMF mapping must be defined once before playback')
            mapping_step = _WMF_MAPPING_ORDER[op]
        elif op != 'escape':
            playback = True
        if op == 'escape':
            if offset != 40:
                raise Unsupported('WMF embedded EMF must precede playback records')
            _wmf_embedded_emf(raw, p)
        elif op == 'map_mode':
            mode = p[0]
            if mode not in (1, 8):
                raise Unsupported(f'Unsupported WMF mapping mode {mode}')
            if mode == 8:
                origin = (0, 0)
        elif op == 'window_org':
            origin = p[::-1]
        elif op == 'window_ext':
            if mode != 8 or min(p) <= 0:
                raise Unsupported('WMF window extent requires positive anisotropic mapping')
            extent = p[::-1]
        elif op == 'polygon_fill_mode':
            canvas.winding_fill = p[0] == 2
        elif op == 'ellipse':
            bottom, right, top, left = p
            left, right = sorted((left, right))
            top, bottom = sorted((top, bottom))
            device_extent = _wmf_extent(mode, extent, frame_extent)
            corners = tuple(canvas.styled_point(point, origin, device_extent)
                            for point in ((right, top), (left, top), (left, bottom)))
            pen = _wmf_vector_pen(canvas.wmf_pen_width, dimensions, device_extent)
            canvas.draw_ellipse(corners, pen)
        elif op in ('rectangle', 'clip'):
            y1, x1, y0, x0 = p
            _check_box((x0, y0, x1, y1))
            device_extent = _wmf_extent(mode, extent, frame_extent)
            x0, y0 = canvas.device((x0, y0), origin, device_extent)
            x1, y1 = canvas.device((x1, y1), origin, device_extent)
            box = (x0, y0, x1, y1)
            if op == 'clip':
                canvas.intersect(box)
            elif canvas.pen_pattern:
                canvas.wmf_styled_rectangle(box)
            else:
                pen_pixels = _wmf_rectangle_pen_pixels(canvas.wmf_pen_width, dimensions, device_extent)
                if (x1 - x0, y1 - y0) == (1, 1) and pen_pixels != (1, 1):
                    pen = _wmf_vector_pen(canvas.wmf_pen_width, dimensions, device_extent)
                    if isinstance(pen, AffinePen):
                        center = (x0 * 16, y0 * 16)
                        contour = wmf_point_rectangle_outline(center, pen.vertices)
                        canvas.fill_polygon(canvas.colors['pen'], contour, scale=16)
                    else:
                        canvas.stroke((x0, y0), (x0, y0), pen)
                elif pen_pixels != (1, 1):
                    canvas.wmf_wide_rectangle(box, *pen_pixels)
                elif (x1 - x0, y1 - y0) != (1, 1):
                    # A cosmetic rectangle collapsed to one device pixel leaves it untouched.
                    canvas.rectangle(box)
        elif op in _VECTOR_OPS:
            device_extent = _wmf_extent(mode, extent, frame_extent)
            pen = 1
            if op != 'move_to':
                pen = _wmf_vector_pen(canvas.wmf_pen_width, dimensions, device_extent)
            canvas.vector(op, p if op in _POINT_LIST_OPS else p[::-1], origin=origin,
                          extent=device_extent, pen=pen)
        elif op == 'create_pen':
            canvas.create(_wmf_pen(*p))
        elif op == 'create_brush':
            canvas.create(_brush(*p))
        elif op == 'select':
            canvas.select(p[0])
            if canvas.pen_pattern:
                ex, _ = _wmf_extent(mode, extent, frame_extent)
                if _wmf_device_coordinate(canvas.wmf_pen_width, dimensions[0], ex) > 1:
                    # Classic WMF realizes a noncosmetic styled pen as solid.
                    canvas.pen_pattern = None
        elif op == 'delete':
            canvas.delete(p[0])
        elif op in _TEXT_OPS:
            device_extent = _wmf_extent(mode, extent, frame_extent)
            text.play(canvas, op, p, origin=origin, extent=device_extent)
            if op in ('background_mode', 'background_color'):
                canvas.pen_gap_color = text.background if text.background_mode == 2 else None


def _wmf_extent(mode, extent, frame_extent):
    if mode == 8 and extent is None:
        raise Unsupported('WMF anisotropic playback requires an explicit window extent')
    return extent or frame_extent
