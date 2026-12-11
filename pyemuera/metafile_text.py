"""Text state and painting shared by the portable WMF and EMF players."""

from dataclasses import replace
from math import ceil, cos, floor, hypot, isfinite, radians, sin

from .errors import Unsupported
from .metafile_emf import device_subpixels, transform_axes
from .metafile_text_records import LogFont, _ETO_GLYPH_INDEX, decode_ansi, emf_font, emf_text, wmf_font, wmf_text


_DEFAULT_FONT = LogFont('', -12, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0)
_STOCK_FONTS = {10: 0x31, 11: 0x31, 12: 0x22, 13: 0x22, 14: 0x31,
                16: 0x31, 17: 0x22}
_MAX_TEXT_LENGTH = 4096
_MAX_FONT_SIZE = 256
_ETO_OPAQUE = 0x0002
_ETO_CLIPPED = 0x0004
_ETO_NO_RECT = 0x0100
_ETO_PDY = 0x2000
_ALIASED_COVERAGE = bytes(128) + bytes([255]) * 128


def _recording_box(x, y, width, height, axes):
    a, b, c, d = axes
    xs = (x, x + a * width, x + b * height, x + a * width + b * height)
    ys = (y, y + c * width, y + d * height, y + c * width + d * height)
    return tuple(floor(edge + 0.5) for edge in (min(xs), min(ys), max(xs), max(ys)))


def _oblique_cell(origin, advances, ascent, descent, axes, horizontal, vertical):
    # Project the baseline advance and the two font extents separately onto
    # the 28.4 grid. Center alignment halves each snapped advance toward zero.
    a, b, c, d = axes
    along = hypot(a, c)
    width, low, high = _device_advance_bounds(advances, along)
    matrix = a / along, c / along, b, d, 0, 0
    advance = device_subpixels(matrix, (width / 16, 0))
    upper = device_subpixels(matrix, (0, -ascent))
    lower = device_subpixels(matrix, (0, descent))
    horizontal_shift = tuple(-step if horizontal == 2 else -int(step / 2) if horizontal == 6 else 0
                             for step in advance)
    vertical_edge = upper if vertical == 0 else lower if vertical == 8 else (0, 0)
    baseline = tuple(position + shift - edge
                     for position, shift, edge in zip(origin, horizontal_shift, vertical_edge))
    # The cell covers the positions visited by the glyphs. A trailing
    # backward advance moves the cursor but cannot extend the left edge.
    left = device_subpixels(matrix, (low / 16, 0))
    right = device_subpixels(matrix, (max(high + 16, width) / 16, 0))
    corners = tuple(tuple(position + along + across for position, along, across in zip(baseline, side, edge))
                    for side, edge in ((left, upper), (right, upper), (right, lower), (left, lower)))
    return baseline, corners


def stock_font(handle):
    pitch = _STOCK_FONTS.get(handle & 0x7fffffff)
    if pitch is None:
        raise Unsupported(f'Unsupported EMF stock object 0x{handle:08X}')
    return 'font', LogFont('', -12, 0, 0, 0, 400, 0, 0, 0, 1, 0, pitch)


def _rotate(angle):
    angle = radians((angle % 3600) / 10)
    return round(cos(angle), 14), round(sin(angle), 14)


def _round_signed(value):
    magnitude = floor(abs(value) + 0.5)
    return -magnitude if value < 0 else magnitude


def _device_advance_bounds(advances, scale):
    position = low = high = 0
    for advance, _ in advances:
        glyph_start = _round_signed(position * scale * 16)
        low, high = min(low, glyph_start), max(high, glyph_start)
        position += advance
    end = _round_signed(position * scale * 16)
    return end, low, high


def _axial_advance_bounds(advances, scale):
    end, low, high = _device_advance_bounds(advances, scale)
    # The far edge includes the last covered glyph origin and any forward
    # trailing advance. A backward trailing advance cannot enlarge the cell.
    return end, low // 16, (max(high + 16, end) + 15) // 16


def _glyph_ink_columns(glyph, aliased):
    coverage = glyph.coverage.translate(_ALIASED_COVERAGE) if aliased else glyph.coverage
    left, right = glyph.width, 0
    for start in range(0, len(coverage), glyph.width):
        row = coverage[start:start + glyph.width]
        last = len(row.rstrip(b'\0'))
        if last:
            left = min(left, len(row) - len(row.lstrip(b'\0')))
            right = max(right, last)
    return glyph.left + left, glyph.left + right


def _paint(canvas, color, origin, size, axes, coverage=None, *, aliased=False):
    width, height = size
    if width <= 0 or height <= 0:
        return
    x, y = origin
    a, b, c, d = axes
    if axes == (1, 0, 0, 1) and coverage is None:
        left, top = floor(x + 0.5), floor(y + 0.5)
        canvas.fill(color, left, top, left + width, top + height)
        return
    xs = (x, x + a * width, x + b * height, x + a * width + b * height)
    ys = (y, y + c * width, y + d * height, y + c * width + d * height)
    x0, y0, x1, y1 = canvas.clip
    left, right = max(x0, floor(min(xs))), min(x1, ceil(max(xs)))
    top, bottom = max(y0, floor(min(ys))), min(y1, ceil(max(ys)))
    if right <= left or bottom <= top:
        return
    canvas.charge_vector_work((right - left) * (bottom - top))
    if canvas.pixels is None:
        return
    inverse = 1 / (a * d - b * c)
    rgb = color[:3]
    opaque = coverage is None or aliased
    for row in range(top, bottom):
        dy = row + 0.5 - y
        clip_left, clip_right = canvas.row_clip(row)
        for column in range(max(left, clip_left), min(right, clip_right)):
            dx = column + 0.5 - x
            u = floor((d * dx - b * dy) * inverse)
            v = floor((a * dy - c * dx) * inverse)
            if not (0 <= u < width and 0 <= v < height):
                continue
            alpha = 255 if coverage is None else coverage[u + v * width]
            if opaque:
                alpha = 255 if alpha >= 128 else 0
            if not alpha:
                continue
            offset = (row * canvas.width + column) * 4
            if alpha == 255:
                canvas.pixels[offset:offset + 4] = color
                continue
            dest = canvas.pixels[offset:offset + 4]
            dest_alpha = dest[3] * (255 - alpha)
            source_alpha = alpha * 255
            total_alpha = source_alpha + dest_alpha
            canvas.pixels[offset:offset + 4] = bytes(
                (source * source_alpha + previous * dest_alpha + total_alpha // 2) // total_alpha
                for source, previous in zip(rgb, dest)
            ) + bytes(((total_alpha + 127) // 255,))


def _character_spacing(record, text, charset):
    if record.spacing is None:
        return None
    if len(record.spacing) == len(text):
        return record.spacing
    if isinstance(record.text, bytes):
        widths = []
        offset = 0
        for character in text:
            width = 1
            while (width < 4 and offset + width < len(record.text)
                   and decode_ansi(record.text[offset:offset + width], charset) != character):
                width += 1
            widths.append(width)
            offset += width
    else:
        widths = [1 + (ord(character) > 0xffff) for character in text]
    if sum(widths) != len(record.spacing):
        raise ValueError('Metafile spacing does not match the text units')
    offset = 0
    distances = []
    for width in widths:
        values = record.spacing[offset:offset + width]
        distances.append((sum(x for x, _ in values), sum(y for _, y in values)))
        offset += width
    return distances


def _load_font(style, characters, *, indexed=False):
    from .metafile_fonts import _normalize, select_font

    height, width = style.height or -12, abs(style.width)
    try:
        font = select_font(style.face, height, width=width, weight=style.weight,
                           italic=bool(style.italic), pitch=style.pitch, charset=style.charset)
    except Unsupported:
        font = None
    covers = getattr(font, 'covers', None)
    requested_face = _normalize(style.face) if indexed else ''
    named_face = font is not None and (not requested_face or _normalize(font.family) == requested_face)
    if named_face and (covers is None or all(covers(character) for character in characters)):
        return font

    from .metafile_font_freetype import select_system_font

    system = select_system_font(style.face, height, width, style.weight,
                                bool(style.italic), style.pitch, style.charset, characters)
    if system is not None and (not indexed or font is None or _normalize(system.family) == requested_face):
        return system
    if font is not None:
        if indexed:
            return font
        try:
            return select_font(style.face, height, width=width, weight=style.weight,
                               italic=bool(style.italic), pitch=style.pitch, charset=style.charset,
                               characters=characters)
        except Unsupported:
            return font
    raise Unsupported('No suitable installed font for portable metafile text')


class TextPlayback:
    def __init__(self, color, check_box, *, standard_wmf=False):
        self.color = color
        self.check_box = check_box
        self.standard_wmf = standard_wmf
        self.foreground = color(0)
        self.background = color(0xffffff)
        self.background_mode = 2
        self.alignment = 0

    def play(self, canvas, operation, payload, *, origin=(0, 0), extent=None):
        if operation == 'create_font':
            handle, font = emf_font(payload) if canvas.emf else (None, wmf_font(payload))
            canvas.create(('font', font), handle)
        elif operation == 'text_color':
            self.foreground = self.color(payload[0])
        elif operation == 'background_color':
            self.background = self.color(payload[0])
        elif operation == 'background_mode':
            if payload[0] not in (1, 2):
                raise Unsupported('Unsupported metafile background mode')
            self.background_mode = payload[0]
        elif operation == 'legacy_background':
            if payload[0] not in (1, 2):
                raise Unsupported('Unsupported reserved WMF background record')
            # This historical record is ignored by GDI+. The actual setter is 0x0102.
        elif operation == 'text_align':
            value = payload[0]
            if value & ~31 or value & 6 == 4 or value & 24 == 16:
                raise Unsupported('Unsupported metafile text alignment')
            self.alignment = value
        else:
            record = (emf_text(payload, operation == 'text_wide') if canvas.emf
                      else wmf_text(payload, operation == 'text_extended'))
            self.draw(canvas, record, origin, extent)

    def draw(self, canvas, record, origin, extent, *, record_bounds=False):
        allowed = _ETO_OPAQUE | _ETO_CLIPPED | _ETO_NO_RECT | _ETO_PDY
        if record.glyph_indices is not None:
            allowed |= _ETO_GLYPH_INDEX
        if record.options & ~allowed:
            raise Unsupported(f'Unsupported metafile text options 0x{record.options:04X}')
        if record.scale is not None and not all(isfinite(value) and 0 < value <= 256
                                                for value in record.scale):
            raise Unsupported('EMF compatible graphics text scale is outside the supported range')
        if record_bounds:
            return self._record_bounds(canvas, record, origin, extent)
        clip, clip_rows = canvas.clip, canvas.clip_rows
        try:
            if record.options & (_ETO_OPAQUE | _ETO_CLIPPED):
                if record.rectangle is None:
                    raise ValueError('Metafile text operation is missing its rectangle')
                self.check_box(record.rectangle)
                color = self.background if record.options & _ETO_OPAQUE else None
                clipped = bool(record.options & _ETO_CLIPPED)
                if canvas.emf:
                    canvas.emf_region(record.rectangle, color=color, clip=clipped)
                else:
                    left, top, right, bottom = record.rectangle
                    box = (*canvas.device((left, top), origin, extent),
                           *canvas.device((right, bottom), origin, extent))
                    canvas.fill(color, *box)
                    if clipped:
                        canvas.intersect(box)
            if record.glyph_indices or record.text:
                self._draw_run(canvas, record, origin, extent)
        finally:
            canvas.clip, canvas.clip_rows = clip, clip_rows

    def _record_bounds(self, canvas, record, origin, extent):
        rectangle = None
        if record.options & (_ETO_OPAQUE | _ETO_CLIPPED):
            if record.rectangle is None:
                raise ValueError('Metafile text operation is missing its rectangle')
            self.check_box(record.rectangle)
            left, top, right, bottom = record.rectangle
            a, b, c, d, _, _ = canvas.emf_transform
            x, y = device_subpixels(canvas.emf_transform, (left, top))
            rectangle = _recording_box(x / 16, y / 16, right - left, bottom - top, (a, c, b, d))
        glyph_bounds = None
        if record.glyph_indices or record.text:
            glyph_bounds = self._draw_run(canvas, record, origin, extent, record_bounds=True)
            if record.options & _ETO_CLIPPED:
                x0, y0, x1, y1 = glyph_bounds
                left, top, right, bottom = rectangle
                glyph_bounds = max(x0, left), max(y0, top), min(x1, right), min(y1, bottom)
        if record.options & _ETO_OPAQUE:
            return (rectangle,) if glyph_bounds is None else (rectangle, glyph_bounds)
        return () if glyph_bounds is None else (glyph_bounds,)

    def _draw_run(self, canvas, record, origin, extent, *, record_bounds=False):
        style = canvas.colors['font'] or _DEFAULT_FONT
        indices = record.glyph_indices
        units = indices if indices is not None else record.text
        if (len(units) > _MAX_TEXT_LENGTH or abs(style.height) > _MAX_FONT_SIZE
                or abs(style.width) > _MAX_FONT_SIZE):
            raise Unsupported('Metafile text exceeds the supported font or run size')
        if indices is None:
            units = decode_ansi(units, style.charset) if isinstance(units, bytes) else units
            explicit_spacing = _character_spacing(record, units, style.charset)
            characters = ''.join(sorted(set(units)))
        else:
            explicit_spacing = record.spacing
            characters = ''
        width_ratio = record.scale[1] / record.scale[0] if record.scale is not None else 1
        if not 1 / 256 <= width_ratio <= 256:
            raise Unsupported('EMF text aspect ratio is outside the supported range')
        sx, sy = (canvas.width / extent[0], canvas.height / extent[1]) if extent else (1, 1)
        cosine, sine = _rotate(style.escapement)
        height = style.height or -12
        realized_style = style
        metric_scale = 1
        scaled_font = False
        if self.standard_wmf:
            sx, _, _, sy, _, _ = canvas.emf_transform
            if sx * sy < 0:
                sine = -sine
            # The reference point is mapped by the signed axes. Reflection
            # switches the escapement without mirroring the glyphs.
            along = 1 / hypot(cosine / sx, sine / sy)
            across = abs(sy)
            outline_scale = across
            if not sine or not cosine:
                size = max(1, _round_signed(abs(height) * across))
                scaled_font = size != abs(height)
                if scaled_font:
                    # Realize the font at the target pixel size before
                    # rounding its line metrics and glyph advances.
                    raster_size = min(size, _MAX_FONT_SIZE)
                    width = min(_MAX_FONT_SIZE, _round_signed(abs(style.width) * across))
                    realized_style = replace(style, height=-raster_size if height < 0 else raster_size,
                                             width=width)
                    outline_scale = size / raster_size
                    metric_scale = outline_scale / across
                width_ratio = outline_scale / along
            run_axes = (along * cosine, across * sine, -along * sine, across * cosine)
            glyph_axes = (outline_scale * cosine, outline_scale * sine,
                          -outline_scale * sine, outline_scale * cosine)
        elif canvas.emf:
            orientation = style.orientation if record.scale is None else style.escapement
            glyph_cos, glyph_sin = _rotate(orientation)
            run_axes = transform_axes(canvas.emf_transform, (cosine, sine, -sine, cosine))
            glyph_axes = transform_axes(canvas.emf_transform, (glyph_cos * width_ratio, glyph_sin,
                                                               -glyph_sin * width_ratio, glyph_cos))
        else:
            # Placeable WMF uses a device angle and scales the lengths of
            # its baselines independently in the placeable frame.
            along = 1 / hypot(cosine / sx, sine / sy)
            across = 1 / hypot(sine / sx, cosine / sy)
            run_axes = glyph_axes = (along * cosine, across * sine, -along * sine, across * cosine)

        font = _load_font(realized_style, characters, indexed=indices is not None)
        render = font.glyph if indices is None else font.glyph_at
        glyphs = []
        rendered = {}
        for unit in units:
            glyph = rendered.get(unit)
            if glyph is None:
                glyph = render(unit)
                if glyph is None:
                    raise Unsupported('The selected metafile font could not rasterize the text')
                rendered[unit] = glyph
            canvas.charge_vector_work(1 + len(glyph.coverage))
            glyphs.append(glyph)
        advances = (explicit_spacing if explicit_spacing is not None
                    else [(glyph.advance * width_ratio, 0) for glyph in glyphs])
        dx = sum(step[0] for step in advances)
        dy = sum(step[1] for step in advances)
        if sum(abs(x) + abs(y) for x, y in advances) > 32768:
            raise Unsupported('Metafile text advances exceed the coordinate range')

        update_position = bool(self.alignment & 1)
        point = canvas.position if update_position else record.point
        if max(map(abs, point)) > 32768:
            raise Unsupported('Metafile text origin exceeds the coordinate range')
        if canvas.emf:
            device_position = (canvas.text_position if update_position and canvas.text_position is not None
                               else device_subpixels(canvas.emf_transform, point))
            x, y = (value / 16 for value in device_position)
        elif update_position:
            device_position = canvas.text_position
            if device_position is None:
                device_position = canvas.wmf_subpixels(point, origin, extent)
            x, y = (value / 16 for value in device_position)
        else:
            x, y = canvas.device(point, origin, extent)
        def run_point(u, v):
            return x + run_axes[0] * u + run_axes[1] * v, y + run_axes[2] * u + run_axes[3] * v

        horizontal = self.alignment & 6
        vertical = self.alignment & 24
        u = -dx if horizontal == 2 else -(dx // 2) if horizontal == 6 else 0
        ascent, descent = font.ascent * metric_scale, font.descent * metric_scale
        axial_metrics = getattr(font, 'wmf_axial_metrics', None)
        device_cell = self.standard_wmf and not sine and height < 0 and axial_metrics is not None
        if device_cell:
            # A negative LOGFONT height specifies the em. Keep its fractional
            # device size for unhinted metrics, even when the outline is rounded.
            rise, fall = axial_metrics(-height * across, style.charset, upright=cosine > 0)
            ascent, descent = rise / across, fall / across
        quarter_turn_metrics = getattr(font, 'wmf_quarter_turn_metrics', None)
        if self.standard_wmf and cosine == 0 and height < 0 and quarter_turn_metrics is not None:
            rise, fall = quarter_turn_metrics(-height * across)
            ascent, descent = rise / across, fall / across
        oblique = self.standard_wmf and sine != 0 and cosine != 0
        if oblique and hasattr(font, 'oblique_cell'):
            # Oblique cells use the outline's vertical bounds, with a
            # one-sixty-fourth-em margin added before device rounding.
            ascent, descent = (((_round_signed(value * across * 16) + 15) // 16) / across
                               for value in font.oblique_cell)
        v = -descent if vertical == 8 else 0 if vertical == 24 else ascent
        if oblique:
            baseline, corners = _oblique_cell(device_position, advances, ascent, descent, run_axes, horizontal, vertical)
            x, y = (value / 16 for value in baseline)
            u = v = 0
            if record_bounds:
                xs, ys = zip(*corners)
                # The recorded frame encloses the quadrilateral with a
                # two-pixel margin on each side.
                bounds = (min(xs) // 16 - 2, min(ys) // 16 - 2,
                          (max(xs) + 15) // 16 + 2, (max(ys) + 15) // 16 + 2)
            elif self.background_mode == 2:
                canvas.fill_polygon(self.background, corners, scale=16)
        else:
            axial_advance = self.standard_wmf and not sine
            if axial_advance:
                advance_subpixels, cell_left, cell_right = _axial_advance_bounds(advances, along)
                # Upright alignment snaps the right shift or half advance
                # to a whole pixel. Inverted alignment retains subpixels.
                if horizontal == 2:
                    shift = ((advance_subpixels + 8) // 16) * 16 if cosine > 0 else advance_subpixels
                elif horizontal == 6:
                    shift = ((advance_subpixels + 16) // 32) * 16 if cosine > 0 else int(advance_subpixels / 2)
                else:
                    shift = 0
                u = -shift / (along * 16)
            elif self.standard_wmf and horizontal == 6:
                u = -_round_signed(dx * along / 2) / along
            cell_position = run_point(u + min(0, dx), v - ascent)
            cell_size = abs(dx), ascent + descent
            # Standard WMF's compatible text cell includes its far edge in
            # the ascent axis. Measure it even for a transparent background.
            if self.standard_wmf:
                x0, y0, x1, y1 = _recording_box(*cell_position, *cell_size, run_axes)
                if axial_advance:
                    # Anchor the relative cell edges at the rounded origin.
                    anchor = floor(run_point(u, v)[0] + .5)
                    if cosine > 0:
                        x0, x1 = anchor + cell_left, anchor + cell_right
                    else:
                        x0, x1 = anchor - cell_right, anchor - cell_left
                if not sine and (device_cell or scaled_font):
                    # Preserve the realized pixel height when the frame
                    # origin falls exactly between two device pixels.
                    pixel_height = _round_signed((ascent + descent) * across)
                    if cosine > 0:
                        y1 = y0 + pixel_height
                    else:
                        y0 = y1 - pixel_height
                reflected = sx < 0 or sy < 0
                if cosine > 0:
                    y1 += not (device_cell or scaled_font)
                    x1 += reflected
                elif cosine < 0:
                    x1 += 1
                else:
                    # A glyph can extend past an explicitly shortened advance.
                    # Project the ink, excluding empty outline margins.
                    start = u
                    glyph_scale = glyph_axes[2]
                    ink_columns = {}
                    for glyph, (advance, _) in zip(glyphs, advances):
                        if glyph.width and glyph.height:
                            key = id(glyph)
                            if key not in ink_columns:
                                ink_columns[key] = _glyph_ink_columns(glyph, style.quality == 3)
                            left, right = ink_columns[key]
                            if right > left:
                                baseline_y = run_point(start, 0)[1]
                                near = baseline_y + glyph_scale * left
                                far = baseline_y + glyph_scale * right
                                y0 = min(y0, floor(min(near, far) + .5))
                                y1 = max(y1, floor(max(near, far) + .5))
                        start += advance
                    y1 += 1
                bounds = x0, y0, x1, y1
                if not record_bounds and self.background_mode == 2:
                    canvas.fill(self.background, *bounds)
            elif self.background_mode == 2:
                _paint(canvas, self.background, cell_position, cell_size, run_axes)
        if not record_bounds:
            start_u, start_v = u, v
            for glyph, (next_x, next_y) in zip(glyphs, advances):
                px, py = run_point(u, v)
                glyph_origin = (px + glyph_axes[0] * glyph.left - glyph_axes[1] * glyph.top,
                                py + glyph_axes[2] * glyph.left - glyph_axes[3] * glyph.top)
                _paint(canvas, self.foreground, glyph_origin, (glyph.width, glyph.height),
                       glyph_axes, glyph.coverage, aliased=style.quality == 3)
                u += next_x
                v += next_y
            thickness = max(1, (ascent + descent) // 16)
            for enabled, offset in ((style.underline, max(1, descent // 2)),
                                    (style.strikeout, -(ascent // 3))):
                if enabled:
                    _paint(canvas, self.foreground, run_point(start_u + min(0, dx), start_v + offset),
                           (abs(dx), thickness), run_axes)
        if update_position:
            # RIGHT retreats by the run width. CENTER keeps its reference.
            direction = {0: 1, 2: -1, 6: 0}[horizontal]
            if canvas.emf:
                a, b, c, d = run_axes
                advance_x = _round_signed((dx * a + dy * b) * 16)
                advance_y = _round_signed((dx * c + dy * d) * 16)
            else:
                forward = _round_signed(dx * along * 16)
                downward = _round_signed(dy * across * 16)
                advance_x = _round_signed(forward * cosine + downward * sine)
                advance_y = _round_signed(-forward * sine + downward * cosine)
            canvas.text_position = (device_position[0] + direction * advance_x,
                                    device_position[1] + direction * advance_y)
        if record_bounds:
            return bounds
