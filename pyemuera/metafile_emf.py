"""EMF physical frames, affine transforms and fixed-point cosmetic lines."""

from bisect import bisect_left, bisect_right
from math import atan, copysign, degrees, floor, isfinite, isqrt, pi, sin, sqrt
from struct import pack, unpack
from typing import NamedTuple

from .errors import Unsupported
from .metafile_stroke import ROUND_PEN_WIDTHS, round_pen_support_index


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_MILLIMETERS_PER_INCH_F32, = unpack('<f', pack('<f', 25.4))
_BITMAP_IDENTITY_SCALE_LIMIT = 5_000 * 2 ** -23
_PLAYBACK_IDENTITY_SCALE_LIMIT = .001


def _bounded_transform(matrix):
    if not all(isfinite(value) for value in matrix):
        raise ValueError('Non-finite EMF transform')
    if max(map(abs, matrix)) > 1 << 20:
        raise Unsupported('EMF transform exceeds the coordinate range')
    return matrix


def compose(first, second):
    """Apply first, then second, using the EMF row-vector convention."""
    a, b, c, d, x, y = first
    e, f, g, h, u, v = second
    result = (a * e + b * g, a * f + b * h, c * e + d * g, c * f + d * h,
              x * e + y * g + u, x * f + y * h + v)
    return unpack('<6f', pack('<6f', *_bounded_transform(result)))


def world_transform(current, matrix, mode=4):
    if mode == 1:
        return IDENTITY
    if mode not in (2, 3, 4):
        raise ValueError('Invalid EMF world transform mode')
    matrix = _bounded_transform(matrix)
    a, b, c, d, _, _ = matrix
    if a * d == b * c:
        # Native playback leaves the existing transform in effect.
        return current
    if mode == 2:
        return compose(matrix, current)
    if mode == 3:
        return compose(current, matrix)
    return matrix


def _float32_down(value):
    """Round to the greatest binary32 value no greater than value."""
    encoded = pack('<f', value)
    nearest, = unpack('<f', encoded)
    if nearest <= value:
        return nearest
    bits, = unpack('<I', encoded)
    neighbor = bits + 1 if value < 0 else bits - 1
    return unpack('<f', pack('<I', neighbor))[0]


def _bitmap_axis(start, end, pixels, millimeters):
    # EMF frames are in hundredths of a millimeter. Bitmap loading converts
    # through DPI with downward single-precision rounding and includes the
    # far edge in the floating size.
    dpi = _float32_down(_float32_down(pixels / millimeters) * _MILLIMETERS_PER_INCH_F32)
    ratio = _float32_down(dpi / 2540)
    origin = _float32_down(_float32_down(start) * ratio)
    span = _float32_down(_float32_down(_float32_down(end - start) * ratio) + 1)
    offset = floor(_float32_down(origin + .5))
    dimension = floor(_float32_down(span + .5))
    scale = _float32_down(span / dimension)

    # Map the origin adjustment through the source and destination extents.
    # The extents are equal for a bitmap import, but rounding the product
    # before division can still alter the result at the 1/32-pixel boundary.
    delta = _float32_down(origin - offset)
    delta = _float32_down(_float32_down(delta * dimension) / dimension)
    delta = _float32_down(_float32_down(delta + offset) - offset)
    shift = _float32_down(delta + _float32_down(-offset * scale))
    return dimension, offset, scale, shift


def _playback_axis(start, end, pixels, millimeters, axis, apply_scale):
    if start == end:
        # A one-pixel standard-WMF recording has identical frame endpoints.
        # GDI uses one recording unit to map that axis into the destination.
        return _float32_down(100 * millimeters / pixels), _float32_down(-start)
    dimension, offset, scale, shift = axis
    if not apply_scale:
        scale = 1.0
    near = _float32_down(_float32_down(offset * scale) + shift)
    far = _float32_down(_float32_down((offset + dimension) * scale) + shift)
    # Round onto the 1/16-pixel grid before enclosing the destination.
    # Playback uses the last included pixel as the far corner.
    near = (floor(16 * near + .5) + 15) // 16
    far = (floor(16 * far + .5) + 15) // 16 - 1
    if near == far:
        return 0.0, 0.0
    # Playback maps the physical frame into the enclosed destination first.
    # The reference-device unit conversion is a separate binary32 operation.
    frame_scale = _float32_down((far - near) / (end - start))
    unit = _float32_down(100 * millimeters / pixels)
    playback_scale = _float32_down(frame_scale * unit)
    playback_origin = _float32_down(near - _float32_down(start * frame_scale))
    return playback_scale, playback_origin


def physical_frame(box, device, *, allow_single_pixel=False):
    left, top, right, bottom = box
    px, py, mm_x, mm_y = device
    if (min(device) <= 0 or right < left or bottom < top
            or (not allow_single_pixel and (left == right or top == bottom))):
        raise ValueError('Invalid EMF physical frame or reference device')
    if max(map(abs, (*box, *device))) >= 1 << 24:
        raise Unsupported('EMF reference device or frame exceeds the coordinate range')
    horizontal = _bitmap_axis(left, right, px, mm_x)
    vertical = _bitmap_axis(top, bottom, py, mm_y)
    # A near-identity transform translates the rectangle as a pair. A
    # nontrivial scale on either axis selects affine arithmetic for both.
    apply_scale = max(abs(horizontal[2] - 1), abs(vertical[2] - 1)) >= _BITMAP_IDENTITY_SCALE_LIMIT
    a, x = _playback_axis(left, right, px, mm_x, horizontal, apply_scale)
    d, y = _playback_axis(top, bottom, py, mm_y, vertical, apply_scale)
    # Native rectangular playback snaps both scales together and retains
    # the offsets computed before the snap.
    if max(abs(a - 1), abs(d - 1)) < _PLAYBACK_IDENTITY_SCALE_LIMIT:
        a = d = 1.0
    matrix = unpack('<6f', pack('<6f', *_bounded_transform((a, 0, 0, d, x, y))))
    return horizontal[0], vertical[0], matrix


def _subpixel(value):
    magnitude = floor(abs(value) * 16 + 0.5)
    return -magnitude if value < 0 else magnitude


def _float32(value):
    return unpack('<f', pack('<f', value))[0]


def device_subpixels(matrix, point):
    a, b, c, d, dx, dy = matrix
    x, y = point
    # Native maps the linear terms in single precision before snapping to
    # subpixels. Translation is snapped separately.
    horizontal = _float32(_float32(a * x) + _float32(c * y))
    vertical = _float32(_float32(b * x) + _float32(d * y))
    return (_subpixel(horizontal) + _subpixel(dx),
            _subpixel(vertical) + _subpixel(dy))


def snap_text_cursor(position, frame, *, world_reset):
    """Synchronize the text cursor after an EMF world transform change."""
    a, _, _, d, dx, dy = frame
    if world_reset and frame != IDENTITY and dx == dy == 0:
        # Resetting the world transform leaves an origin-aligned frame's
        # device scaling in place. Snap on the reference device grid before
        # projecting the cursor back into the bitmap.
        x, y = position
        logical = (floor(x / (16 * a) + .5), floor(y / (16 * d) + .5))
        return device_subpixels(frame, logical)
    return tuple((value + 8) // 16 * 16 for value in position)


def transform_axes(matrix, axes):
    a, b, c, d, _, _ = matrix
    u, v, x, y = axes
    return a * u + c * x, a * v + c * y, b * u + d * x, b * v + d * y


def pen_has_outline(matrix):
    """Classify a nonzero-width solid pen in its creation transform."""
    a, b, c, d, _, _ = matrix
    return 256 * abs(d) < 255 * abs(a * d - b * c)


def round_pen_width(matrix, logical_width):
    """Select the round nib after quantizing the transformed diameter."""
    a, b, c, d = (_subpixel(_float32(logical_width * component)) for component in matrix[:4])
    if not (a == d and b == -c or a == -d and b == c):
        return None
    diameter = (isqrt(a * a + b * b) + 8) // 16
    return diameter if diameter in ROUND_PEN_WIDTHS else None


def axis_pen_nib(matrix):
    """Return the small device-space nib for axis-aligned solid strokes."""
    a, b, c, d, _, _ = matrix
    if b or c or min(abs(a), abs(d)) < 1:
        return None
    # The pen's axes are quantized to device-pixel diameters before widening.
    width, height = (floor(abs(value) + 9 / 16) for value in (a, d))
    if max(width, height) > 3:
        return None
    x, y = 8 * width, 8 * height
    nib = [(-x, 0), (0, -y), (x, 0), (0, y)]
    if width > 1 and _subpixel(abs(a)) == _subpixel(abs(d)):
        # A small circular pen's horizontal and vertical support faces have
        # an eight-subpixel shoulder.
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            nib.extend(((sx * 8, sy * y), (sx * x, sy * 8)))
    return nib, x, y


def _quantized_pen_tip(value):
    steps = floor(8 * abs(value) + .75)
    return -steps if value < 0 else steps


def _stable_wide_pen_component(value):
    # Native device scaling and the composed world transform can shift a
    # component by two binary32 steps at a pen-tip quantization boundary.
    bits, = unpack('<I', pack('<f', abs(value)))
    low, high = unpack('<2f', pack('<2I', max(0, bits - 2), bits + 2))
    return _quantized_pen_tip(low) == _quantized_pen_tip(high)


class AffinePen(NamedTuple):
    axes: tuple[tuple[int, int], tuple[int, int]]
    snapped: bool
    repaired_axis: bool = False
    vertices: tuple[tuple[int, int], ...] = ()


_PEN_CONTROL_COMPLEMENT = 0x729D7775
_PEN_CURVE_UNIT = 1 << 13
_PEN_CURVE_ERROR = 87_296


def _opposite(point):
    x, y = point
    return -x, -y


def _offset(left, right):
    return tuple(a + b for a, b in zip(left, right))


def _bisect_point(left, right):
    return tuple((a + b) // 2 for a, b in zip(left, right))


def _bezier_endpoints(start, first, second, end):
    error = max(abs(a - 2 * b + c)
                for points in ((start, first, second), (first, second, end))
                for a, b, c in zip(*points))
    if error <= _PEN_CURVE_ERROR:
        yield tuple((value + _PEN_CURVE_UNIT // 2) // _PEN_CURVE_UNIT for value in end)
        return
    a, b, c = (_bisect_point(left, right)
               for left, right in ((start, first), (first, second), (second, end)))
    before, after = _bisect_point(a, b), _bisect_point(b, c)
    midpoint = _bisect_point(before, after)
    yield from _bezier_endpoints(start, a, before, midpoint)
    yield from _bezier_endpoints(midpoint, after, c, end)


def _null_pen_box_expansion(top_right, bottom_left):
    if any(value % 16 for value in (*top_right, *bottom_left)):
        return None
    dx = 4 if top_right[0] > bottom_left[0] else -4
    dy = 4 if bottom_left[1] > top_right[1] else -4
    return dx, dy


def _flatten_conic(start, curves, *, retain_tangents):
    outline = [start]
    directions = []
    for first, second, end in curves:
        scaled = (tuple(value * _PEN_CURVE_UNIT for value in point)
                  for point in (start, first, second, end))
        flattened = [start, *_bezier_endpoints(*scaled)]
        if retain_tangents:
            edges = [_offset(b, _opposite(a)) for a, b in zip(flattened, flattened[1:])]
            # The first and last edges of a flattened cubic use its original
            # tangents for widening. Dash positions use the flattened chords.
            if len(edges) > 1:
                incoming = _offset(first, _opposite(start))
                outgoing = _offset(end, _opposite(second))
                if incoming != (0, 0):
                    edges[0] = incoming
                if outgoing != (0, 0):
                    edges[-1] = outgoing
            directions.extend(edges)
        outline.extend(flattened[1:])
        start = end
    return outline, directions


def ellipse_path(top_right, top_left, bottom_left, *, null_pen, inclusive_box, retain_tangents):
    """Flatten an ellipse given three device-space box corners in sixteenths."""
    far_edge = 16
    expansion = _null_pen_box_expansion(top_right, bottom_left) if null_pen else None
    if expansion is not None:
        # A null pen on an integer-aligned box uses a quarter-pixel expansion.
        dx, dy = expansion
        top_right = _offset(top_right, (dx, -dy))
        top_left = _offset(top_left, (-dx, -dy))
        bottom_left = _offset(bottom_left, (-dx, dy))
        far_edge = 32
    if not inclusive_box:
        if top_right[0] - top_left[0] < far_edge or bottom_left[1] - top_left[1] < far_edge:
            return (), []
        top_right = _offset(top_right, (-far_edge, 0))
        bottom_left = _offset(bottom_left, (0, -far_edge))
    horizontal = tuple(b - a for a, b in zip(top_left, top_right))
    vertical = tuple(a - b for a, b in zip(top_left, bottom_left))
    bottom_right = _offset(bottom_left, horizontal)
    x_axis, y_axis = (tuple((value + 1) // 2 for value in vector)
                      for vector in (horizontal, vertical))
    x_control, y_control = (tuple(value * _PEN_CONTROL_COMPLEMENT >> 32 for value in axis)
                            for axis in (x_axis, y_axis))
    start = _offset(bottom_right, y_axis)
    curves = (
        (_offset(top_right, _opposite(y_control)), _offset(top_right, _opposite(x_control)),
         _offset(top_right, _opposite(x_axis))),
        (_offset(top_left, x_control), _offset(top_left, _opposite(y_control)),
         _offset(top_left, _opposite(y_axis))),
        (_offset(bottom_left, y_control), _offset(bottom_left, x_control),
         _offset(bottom_left, x_axis)),
        (_offset(bottom_right, _opposite(x_control)), _offset(bottom_right, y_control), start),
    )
    outline, directions = _flatten_conic(start, curves, retain_tangents=retain_tangents)
    return outline[:-1], directions


_ARC_SINE = tuple(_float32(sin(index * pi / 64)) for index in range(33))
_ARC_ARCTAN = tuple(_float32(degrees(atan(index / 32))) for index in range(33))
_ARC_AXES = ((1, 0), (0, -1), (-1, 0), (0, 1))
_ARC_RADIANS = _float32_down(pi)


def _arc_angle(x, y):
    """Return a direction in degrees and its quadrant in screen coordinates."""
    y = -y
    outer, inner = max(abs(x), abs(y)), min(abs(x), abs(y))
    if not outer:
        return 0.0, 0
    phase = _float32(32 * inner / outer)
    index = int(phase)
    low = _ARC_ARCTAN[index]
    if index < 32:
        step = _float32(_ARC_ARCTAN[index + 1] - low)
        low = _float32(low + _float32(step * _float32(phase - index)))
    if abs(y) > abs(x):
        low = _float32(90 - low)
    if y < 0:
        return (_float32(360 - low), 3) if x >= 0 else (_float32(180 + low), 2)
    return (low, 0) if x >= 0 else (_float32(180 - low), 1)


def _arc_table_point(angle):
    phase = _float32(abs(angle) * _float32(32 / 90))
    step = int(phase)
    index, quadrant = step % 32, step // 32 % 4
    fraction = _float32(phase - step)

    def component(q):
        if q % 2:
            start, stop = _ARC_SINE[32 - index], _ARC_SINE[31 - index]
        else:
            start, stop = _ARC_SINE[index], _ARC_SINE[index + 1]
        value = _float32(start + _float32(_float32(stop - start) * fraction))
        return -value if q >= 2 else value

    return component((quadrant + 1) % 4), -component(quadrant)


def _arc_precise_point(angle):
    # Interpolated sine loses precision when the radial directions are close.
    turns = _float32(angle / 360)
    phase = _float32(_float32(turns - int(turns)) * 360)
    below = phase > 180
    if below:
        phase = _float32(360 - phase)
    left = phase > 90
    if left:
        phase = _float32(180 - phase)
    radians = _float32(_float32(_ARC_RADIANS * phase) / 180)
    cosine, sine, power = 1.0, radians, radians
    denominator = 2
    for term in range(2, 13):
        power = _float32(power * radians)
        addend = _float32(power / denominator)
        if term & 2:
            addend = -addend
        if term % 2:
            sine = _float32(sine + addend)
        else:
            cosine = _float32(cosine + addend)
        denominator *= term + 1
    return (-cosine if left else cosine), (sine if below else -sine)


def _arc_partial(start_angle, end_angle, start, end):
    # The partial-quadrant cubic uses the intersection of the endpoint tangents.
    x0, y0 = start
    x1, y1 = end
    cross = abs(_float32(_float32(x0 * y1) - _float32(y0 * x1)))
    if cross <= 2 ** -16:
        return start, end, end
    half = _float32(_float32(end_angle - start_angle) / 2)
    cosine = abs(_arc_table_point(half)[0])
    weight = _float32(_float32(_float32(4 / 3) * cosine) / _float32(1 + cosine))
    tangent = tuple(_float32(_float32(difference / cross) * weight)
                    for difference in (_float32(y0 - y1), _float32(x1 - x0)))
    endpoint_weight = _float32(1 - weight)
    handles = tuple(tuple(_float32(_float32(value * endpoint_weight) + delta)
                          for value, delta in zip(point, tangent)) for point in (start, end))
    return (*handles, end)


def emf_arc_path(matrix, args, *, kind='arc', null_pen=False, clockwise=False):
    """Flatten the conic and retain the direction used to widen each edge."""
    x0, y0, x1, y1, start_x, start_y, end_x, end_y = args
    if max(map(abs, args)) > 32768:
        raise Unsupported('EMF arc exceeds the coordinate range')
    left, right = sorted((x0, x1))
    top, bottom = sorted((y0, y1))
    width, height = right - left, bottom - top
    if width and height:
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        vertical_direction = -1 if clockwise else 1
        start_angle, first = _arc_angle(_float32(2 * (start_x - center_x) / width),
                                        _float32(2 * vertical_direction * (start_y - center_y) / height))
        end_angle, last = _arc_angle(_float32(2 * (end_x - center_x) / width),
                                     _float32(2 * vertical_direction * (end_y - center_y) / height))
    else:
        start_angle = end_angle = 0.0
        first = last = 0
    # Clockwise arcs trace the same parameterization with the local vertical
    # axis reversed, so curve flattening starts at the original radial point.
    if clockwise:
        top, bottom = bottom, top
    corners = tuple(device_subpixels(matrix, point)
                    for point in ((right, top), (left, top), (left, bottom), (right, bottom)))
    if any(abs(value) >= 1 << 31 for point in corners for value in point):
        raise Unsupported('EMF arc exceeds the device coordinate range')
    top_right, top_left, bottom_left, bottom_right = corners
    expansion = _null_pen_box_expansion(top_right, bottom_left) if null_pen else None
    if expansion is not None:
        dx, dy = expansion
        top_right = _offset(top_right, (dx, -dy))
        top_left = _offset(top_left, (-dx, -dy))
        bottom_left = _offset(bottom_left, (-dx, dy))
        bottom_right = _offset(bottom_right, (dx, dy))
        corners = top_right, top_left, bottom_left, bottom_right
    horizontal, vertical = (tuple((v - u + 1) // 2 for u, v in zip(top_left, corner))
                            for corner in (top_right, bottom_left))
    center = _offset(_offset(top_left, horizontal), vertical)

    def device(point):
        x, y = point
        delta = (_float32(_float32(u * x) + _float32(v * y)) for u, v in zip(horizontal, vertical))
        return tuple(c + int(copysign(floor(abs(value) + .5), value)) for c, value in zip(center, delta))

    angular_span = _float32(end_angle - start_angle)
    angular_point = _arc_precise_point if 0 < abs(angular_span) < 3 else _arc_table_point
    start, end = angular_point(start_angle), angular_point(end_angle)
    current = device(start)
    if first == last and angular_span > 0:
        cubics = [tuple(map(device, _arc_partial(start_angle, end_angle, start, end)))]
    else:
        quadrant = (first + 1) % 4
        segment = _arc_partial(start_angle, 90 * (first + 1), start, _ARC_AXES[quadrant])
        cubics = [tuple(map(device, segment))]
        inset_x = tuple(value * _PEN_CONTROL_COMPLEMENT >> 32 for value in horizontal)
        # The device vertical axis for the full-quadrant cubic points up.
        inset_y = tuple(-(-value * _PEN_CONTROL_COMPLEMENT >> 32) for value in vertical)
        for _ in range((last - quadrant) % 4):
            corner = corners[quadrant]
            sx = -1 if quadrant in (0, 3) else 1
            sy = 1 if quadrant < 2 else -1
            x_handle = _offset(corner, tuple(sx * value for value in inset_x))
            y_handle = _offset(corner, tuple(sy * value for value in inset_y))
            following = (quadrant + 1) % 4
            handles = (x_handle, y_handle) if quadrant % 2 else (y_handle, x_handle)
            cubics.append((*handles, device(_ARC_AXES[following])))
            quadrant = following
        cubics.append(tuple(map(device, _arc_partial(90 * last, end_angle, _ARC_AXES[last], end))))
    outline, directions = _flatten_conic(current, cubics, retain_tangents=True)
    if kind == 'pie':
        directions.append(_offset(center, _opposite(outline[-1])))
        outline.append(center)
    if kind != 'arc':
        directions.append(_offset(outline[0], _opposite(outline[-1])))
    return outline, directions


def _elliptic_pen_vertices(x_tip, y_tip, matrix):
    # The pen is flattened in device coordinates. Its two quarter curves
    # share quantized axes, and the second half reflects the first.
    a, b, c, d = map(_subpixel, matrix[:4])
    if max(abs(a), abs(b)) < 104 and (a == d and b == -c or a == -d and b == c):
        return ()
    if a * d >= b * c:
        y_tip = _opposite(y_tip)
    x_handle, y_handle = (tuple(v - (v * _PEN_CONTROL_COMPLEMENT >> 32) for v in tip)
                          for tip in (x_tip, y_tip))
    far = _opposite(x_tip)
    first = (x_tip, _offset(x_tip, y_handle), _offset(y_tip, x_handle), y_tip)
    second = (y_tip, _offset(y_tip, _opposite(x_handle)), _offset(far, y_handle), far)
    half = [x_tip]
    for curve in (first, second):
        points = (tuple(v * _PEN_CURVE_UNIT for v in point) for point in curve)
        half.extend(_bezier_endpoints(*points))
    return (*half[:-1], *map(_opposite, half[:-1]))


def _perpendicular_pixel_axis(axis, *, positive):
    x, y = axis
    if abs(x) == abs(y):
        return None
    step = 8 if positive else -8
    if abs(x) > abs(y):
        return 0, step if x > 0 else -step
    return -step if y > 0 else step, 0


def _thickened_pen_vertices(major_axis, length_squared):
    """Keep the longer half-axis and give a thin pen one pixel of cross width."""
    x, y = major_axis if length_squared >= 64 else (8, 0)
    # Visit the four wedges in order. The first matching wedge owns a tie.
    if abs(y) <= x:
        cross_axis = (0, -8)
    elif abs(x) <= -y:
        cross_axis = (-8, 0)
    elif abs(y) <= -x:
        cross_axis = (0, 8)
    else:
        cross_axis = (8, 0)
    return (x, y), cross_axis, (-x, -y), _opposite(cross_axis)


def axis_elliptic_pen(width, height):
    """Resolve a solid round pen under positive WMF window scaling."""
    x, y = map(_quantized_pen_tip, (width, height))
    if max(x, y) >= 4096:
        raise Unsupported('WMF pen exceeds the device outline range')
    x_tip, y_tip = (x, 0), (0, y)
    thin = min(x, y) <= 4
    if thin:
        major = x_tip if x > y else _opposite(y_tip)
        vertices = _thickened_pen_vertices(major, max(x, y) ** 2)
    else:
        vertices = _elliptic_pen_vertices(x_tip, y_tip, (width, 0, 0, height, 0, 0))
    return AffinePen((x_tip, y_tip), True, repaired_axis=thin, vertices=vertices) if vertices else None


def transformed_solid_pen(matrix, width):
    """Resolve the signed, device-space nib of a wide solid EMF pen."""
    scaled = tuple(_float32(width * value) for value in matrix[:4]) + matrix[4:]
    if not pen_has_outline(scaled):
        return None
    a, b, c, d, _, _ = scaled
    if b or c:
        pen = affine_pen_axes(scaled)
    else:
        x, y = _quantized_pen_tip(a), _quantized_pen_tip(d)
        if max(abs(x), abs(y)) >= 4096:
            raise Unsupported('EMF pen exceeds the device outline range')
        if min(abs(x), abs(y)) <= 4:
            pen = axis_elliptic_pen(abs(a), abs(d))
        else:
            axes = (x, 0), (0, y)
            pen = AffinePen(axes, True, vertices=_elliptic_pen_vertices(*axes, scaled))
    if pen is None or not pen.vertices:
        raise Unsupported('EMF solid pen does not have a supported device outline')
    return pen


def standard_wmf_device_pen(matrix, width):
    """Resolve a pixel-mapped WMF pen after the physical frame projection."""
    a, _, _, d, _, _ = matrix
    x, y = (_subpixel(_float32(width * component)) for component in (a, d))
    # A difference of one sixteenth selects the elliptic nib even if both
    # radii subsequently round to the same half-device-pixel grid.
    return width if x == y else transformed_solid_pen(matrix, width)


def affine_pen_axes(matrix, *, rectangle=False):
    """Resolve the quantized pen axes and the stroke path used to draw them."""
    a, b, c, d, _, _ = matrix
    widths = tuple(floor(abs(value) + 9 / 16) for value in (a, d))
    wide = widths in ((2, 1), (1, 2))
    x_tip = _quantized_pen_tip(a), _quantized_pen_tip(b)
    y_tip = _quantized_pen_tip(c), _quantized_pen_tip(d)
    area = _cross(x_tip, y_tip)
    x_length, y_length = (sum(v * v for v in tip) for tip in (x_tip, y_tip))
    longest_squared = max(x_length, y_length)
    if (b or c) and max(map(abs, (*x_tip, *y_tip))) < 4096:
        if area ** 2 <= 16 * longest_squared:
            # GDI measures the positive X and negative Y directions and
            # uses the Y direction when their lengths tie.
            major = x_tip if x_length > y_length else _opposite(y_tip)
            vertices = _thickened_pen_vertices(major, longest_squared)
            return AffinePen((x_tip, y_tip), True, repaired_axis=True, vertices=vertices)
        # A transformed rectangle uses the same geometric pen as a polygon.
        vertices = _elliptic_pen_vertices(x_tip, y_tip, matrix)
        if vertices:
            return AffinePen((x_tip, y_tip), True, vertices=vertices)
    if not wide and (rectangle or widths != (1, 1)):
        return None
    if longest_squared >= (20 if wide else 12) ** 2:
        # A long, sheared pen can still use its two axis pairs. Limit that
        # path to polygons with a substantial minor extent and a bounded
        # device projection. More elongated strokes can have diagonal tips.
        if (not wide or rectangle or area ** 2 < 8 ** 2 * longest_squared
                or max(a * a + c * c, b * b + d * d) >= 2.75 ** 2):
            return None
    if wide:
        if not all(map(_stable_wide_pen_component, (a, b, c, d))):
            return None
        if area ** 2 > 4 ** 2 * longest_squared:
            return AffinePen((x_tip, y_tip), True)
        if rectangle and area ** 2 < 4 ** 2 * longest_squared:
            # Preserve the longer nib axis. A rectangle with a short
            # projected half-axis widens along the perpendicular pixel axis.
            if x_length >= y_length:
                repaired = _perpendicular_pixel_axis(x_tip, positive=a * d >= b * c)
                axes = (x_tip, repaired)
            else:
                repaired = _perpendicular_pixel_axis(y_tip, positive=a * d < b * c)
                axes = (repaired, y_tip)
            if repaired is not None:
                return AffinePen(axes, True, repaired_axis=True)
        return None
    if area ** 2 < 4 ** 2 * longest_squared:
        return None
    fixed_a, fixed_b, fixed_c, fixed_d = map(_subpixel, (a, b, c, d))
    if (fixed_a == fixed_d and fixed_b == -fixed_c
            or fixed_a == -fixed_d and fixed_b == fixed_c):
        return AffinePen(((8, 0), (0, 8)), False)
    diagonal = max(abs(x_tip[1]), abs(y_tip[0])) >= 4
    if diagonal:
        # Do not select diagonal support on the boundary of the circular
        # or thin-pen cases. The native path can snap to axial support there.
        if (area ** 2 == 4 ** 2 * longest_squared
                or (fixed_a == fixed_d and abs(fixed_b + fixed_c) <= 1)
                or (fixed_a == -fixed_d and abs(fixed_b - fixed_c) <= 1)):
            return None
    return AffinePen((x_tip, y_tip), diagonal)


def affine_pen_edge_pixels(start, end, axes, clip):
    """Scan the half-open, one-device-pixel band along an outlined edge."""
    x0, y0 = start
    x1, y1 = end
    dx, dy = x1 - x0, y1 - y0
    if start == end:
        return
    left, top, right, bottom = clip
    rows = _horizontal_pen_support(axes, (dx, dy))
    if rows:
        x0, y0, x1, y1 = y0, x0, y1, x1
        left, top, right, bottom = top, left, bottom, right
    if x1 < x0:
        x0, y0, x1, y1 = x1, y1, x0, y0
    span = x1 - x0
    slope = y1 - y0
    step = 16 * span
    # GDI fills a winding outline left-inclusive, right-exclusive on each row.
    # Walking columns of a descending screen edge reverses which vertical
    # boundary owns an exact tie. One numerator unit affects only those ties.
    boundary_bias = int(not rows and slope > 0)
    for major in range(max(left, -(-x0 // 16)), min(right, -(-x1 // 16))):
        center = y0 * span + (16 * major - x0) * slope + boundary_bias
        low = -(-(center - 8 * span) // step)
        high = -(-(center + 8 * span) // step)
        for minor in range(max(top, low), min(bottom, high)):
            yield (minor, major) if rows else (major, minor)


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _horizontal_pen_support(axes, direction):
    return abs(_cross(axes[0], direction)) > abs(_cross(axes[1], direction))


def affine_wide_pen_tied_edges(edges, axes):
    """Identify wide-nib edges whose equal projections can snap differently."""
    if max(abs(axes[0][0]), abs(axes[1][1])) < 12:
        return set()
    ties = set()
    for index, ((x, y), (u, v)) in enumerate(edges):
        direction = u - x, v - y
        first = abs(_cross(axes[0], direction))
        if first and first == abs(_cross(axes[1], direction)):
            ties.add(index)
    return ties


def _supported_tip(axes, direction, across_x):
    tip = axes[0] if across_x else axes[1]
    return tip if _cross(tip, direction) > 0 else (-tip[0], -tip[1])


def _snap_pen_tip(tip):
    return tuple((-1 if value < 0 else 1) * (8 * ((abs(value) + 4) // 8)) for value in tip)


def _pen_support_index(vertices, direction, tie_direction=(0, 0)):
    # Search one half of the outline. A zero change belongs to the
    # non-increasing side, which selects the native end of a support tie.
    half = len(vertices) // 2
    values = [_cross(vertex, direction) for vertex in (vertices[-1], *vertices[:half + 1])]
    increases = values[1] > values[0]
    first, last = 1, half
    while first < last:
        middle = (first + last) // 2
        if (values[middle + 1] > values[middle]) == increases:
            first = middle + 1
        else:
            last = middle
    selected = first - 1 + (0 if increases else half)
    if tie_direction != (0, 0):
        support = _cross(vertices[selected], direction)
        for neighbor in ((selected - 1) % len(vertices), (selected + 1) % len(vertices)):
            if (_cross(vertices[neighbor], direction) == support
                    and _cross(vertices[neighbor], tie_direction) > _cross(vertices[selected], tie_direction)):
                selected = neighbor
    return selected


def _round_pen_vertex(center, tip):
    if all(value % 16 == 0 for value in center):
        tip = tuple(value - (value > 0) + (value < 0) for value in tip)
    return _offset(center, tip)


def affine_pen_point_outline(center, axes):
    """Stamp a collapsed ellipse with the outline pen's two half-caps."""
    along, across = axes
    across = _snap_pen_tip(across)
    return [_round_pen_vertex(center, along), _offset(center, across),
            _round_pen_vertex(center, _opposite(along)), _offset(center, _opposite(across))]


def _elliptic_cap(center, vertices, start):
    count = len(vertices)
    half = count // 2
    first = _offset(center, _snap_pen_tip(vertices[start % count]))
    last = _offset(center, _snap_pen_tip(vertices[(start + half) % count]))
    middle = [_round_pen_vertex(center, vertices[(start + i) % count]) for i in range(1, half)]
    return [first, *middle, last]


def wmf_point_rectangle_outline(center, vertices):
    """Stamp the two joined half-contours of a collapsed WMF rectangle."""
    count = len(vertices)
    start = _pen_support_index(vertices, (1, 0))
    outline = []
    for index in (start, (start + count // 2) % count):
        cap = _elliptic_cap(center, vertices, index)
        # Each half starts at the grid-snapped support, then visits its
        # actual tip. A round line cap goes directly to the next vertex.
        cap.insert(1, _round_pen_vertex(center, vertices[index]))
        outline.extend(cap)
    return outline


def elliptic_pen_contours(points, vertices, *, thickened=False, closed=True, directions=None, dashed=False,
                          round_width=None):
    if len(points) < 2:
        return ()
    following = points[1:] + points[:1] if closed else points[1:]
    edges = directions if directions is not None else [
        (u - x, v - y) for (x, y), (u, v) in zip(points, following)
    ]
    # A standalone line that collapses to one device point keeps both caps.
    if dashed:
        # A dash uses its flattened edge to break ties on the tangent.
        # If the next edge snaps onto this join, use the tangent's own
        # support so the incoming side connects to the collapsed edge.
        chords = [_offset(end, _opposite(start)) for start, end in zip(points, following)]
        supports = []
        for index, (edge, chord) in enumerate(zip(edges, chords)):
            snapped_join = index + 1 < len(chords) and chords[index + 1] == (0, 0)
            if edge == (0, 0):
                edge, chord = (1, 0), (0, 0)
            supports.append(_pen_support_index(vertices, edge, (0, 0) if snapped_join else chord))
    elif round_width is not None:
        supports = [round_pen_support_index(vertices, edge if edge != (0, 0) else (1, 0), round_width)
                    for edge in edges]
    else:
        supports = [_pen_support_index(vertices, edge if edge != (0, 0) else (1, 0)) for edge in edges]
    normals = [_snap_pen_tip(vertices[index]) for index in supports]
    count = len(vertices)
    half = count // 2
    left, right = [], []
    interior = enumerate(points) if closed else enumerate(points[1:-1], 1)
    for i, point in interior:
        incoming, outgoing = normals[i - 1], normals[i]
        left.append(_offset(point, incoming))
        right.append(_offset(point, _opposite(incoming)))
        if incoming == outgoing:
            continue
        turn = _cross(edges[i - 1], edges[i])
        if dashed and not turn and points[i - 1] == point:
            # A dash can start exactly at a hairpin. Its zero-length first
            # edge still rounds the reversal before the outgoing stroke.
            if sum(a * b for a, b in zip(edges[i - 1], edges[i])) < 0:
                turn = -1
        if turn or incoming == _opposite(outgoing):
            outside, inside = (left, right) if turn >= 0 else (right, left)
            step, shift = (-1, 0) if turn >= 0 else (1, half)
            first, last = ((supports[j] + shift) % count for j in (i - 1, i))
            distance = ((last - first) * step) % count
            repeats_seam = not thickened and step < 0 and first % half == 0
            if repeats_seam and not turn and first == 0:
                # At a reversal perpendicular to the first pen axis, the
                # positive body's snapped support already owns the seam.
                u, v = vertices[0]
                dx, dy = edges[i - 1]
                repeats_seam = u * dx + v * dy != 0
            start = 0 if repeats_seam else 1
            for offset in range(start, distance):
                tip = vertices[(first + offset * step) % count]
                outside.append(_round_pen_vertex(point, tip))
            inside.append(point)
        left.append(_offset(point, outgoing))
        right.append(_offset(point, _opposite(outgoing)))
    if closed:
        return left, right[::-1]
    first = _elliptic_cap(points[0], vertices, supports[0])
    last = _elliptic_cap(points[-1], vertices, supports[-1] + half)
    return (first + right + last + left[::-1],)


def collapsed_rectangle_contours(points, pen):
    """Widen a rectangular path whose device-space centerline retraces an edge."""
    first, second = points
    if first == second:
        return elliptic_pen_contours(points, pen.vertices, thickened=pen.repaired_axis, closed=False)
    direction = second[0] - first[0], second[1] - first[1]
    vertices = pen.vertices
    count = len(vertices)
    half = count // 2
    index = _pen_support_index(vertices, direction)
    contours = []
    for end, (center, opposite) in enumerate((points, points[::-1])):
        start = (index + half * end) % count
        cap = _elliptic_cap(center, vertices, start)
        stop = vertices[(start + half) % count]
        # At the end of the first pen half, keep the unrounded tip adjacent
        # to the pixel-snapped support. The axis direction selects the end.
        if start % half == 0 and (all(stop) or end == bool(stop[1])):
            unsnapped = _round_pen_vertex(center, stop)
            if cap[-1] != unsnapped:
                cap.insert(-1, unsnapped)
        cap.extend((_offset(opposite, _snap_pen_tip(stop)), opposite,
                    _offset(opposite, _snap_pen_tip(vertices[start]))))
        contours.append(cap)
    return contours


def affine_pen_outline_parts(points, axes, *, snapped=False, repaired_axis=False, tied_edges=()):
    """Yield winding contours for an affine stroke and its joins."""
    next_points = points[1:] + points[:1]
    directions = [(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(points, next_points)]
    horizontal = [_horizontal_pen_support(axes, direction) for direction in directions]
    supports = [_supported_tip(axes, direction, across_x) for direction, across_x in zip(directions, horizontal)]
    if snapped:
        normals = [_snap_pen_tip(tip) for tip in supports]
    else:
        normals = [(8 if dy > 0 else -8, 0) if across_x else (0, -8 if dx > 0 else 8)
                   for across_x, (dx, dy) in zip(horizontal, directions)]
    x_tip, y_tip = axes
    tips = (x_tip, y_tip, (-x_tip[0], -x_tip[1]), (-y_tip[0], -y_tip[1]))

    for index, ((x, y), (u, v), (nx, ny)) in enumerate(zip(points, next_points, normals)):
        if index not in tied_edges:
            yield [(x + nx, y + ny), (u + nx, v + ny), (u - nx, v - ny), (x - nx, y - ny)]
        incoming, outgoing = directions[index - 1], directions[index]
        turn = _cross(incoming, outgoing)
        if (not turn or normals[index - 1] == normals[index]
                or index in tied_edges or (index - 1) % len(points) in tied_edges):
            continue
        side = 1 if turn > 0 else -1
        first_tip = tuple(side * v for v in supports[index - 1])
        last_tip = tuple(side * v for v in supports[index])

        # Follow the unsnapped nib supports around the turn. The snapped
        # normals still anchor the two ends of the outline at the edges.
        first = tuple(side * value for value in normals[index - 1])
        last = side * nx, side * ny
        arc = [first]
        if side > 0 and horizontal[index - 1] and first_tip != first and not repaired_axis:
            arc.append(first_tip)
        arc.extend(tip for tip in tips
                   if side * _cross(first_tip, tip) > 0 and side * _cross(tip, last_tip) > 0)
        arc.append(last)
        if side < 0:
            arc.reverse()
        yield [(x, y), *((x + a, y + b) for a, b in arc)]


def widened_outline(points, nib):
    """Return the convex outline swept by a nib along a convex path."""
    vertices = sorted({(x + u, y + v) for x, y in points for u, v in nib})

    def half(order):
        boundary = []
        for point in order:
            while len(boundary) >= 2:
                a, b = boundary[-2:]
                turn = (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])
                if turn > 0:
                    break
                boundary.pop()
            boundary.append(point)
        return boundary[:-1]

    return half(vertices) + half(reversed(vertices))


def _diamond_exit(major, minor, step, advance, retreat):
    # Rotate the pixel diamond into a square. Only the faces the line can
    # leave contribute a boundary, since both gradients have the major sign.
    return max((major + minor) * step if advance else -16,
               (major - minor) * step if retreat else -16)


def cosmetic_line_pixels(start, end, clip):
    x0, y0 = start
    x1, y1 = end
    dx, dy = x1 - x0, y1 - y0
    if dx == dy == 0:
        return
    steep = abs(dy) > abs(dx)
    left, top, right, bottom = clip
    if steep:
        x0, y0, x1, y1 = y0, x0, y1, x1
        dx, dy = dy, dx
        left, top, right, bottom = top, left, bottom, right
    step = 1 if dx > 0 else -1
    two_widths = 32 * abs(dx)
    start_column = max(left, (min(x0, x1) + 7) // 16)
    stop_column = min(right, (max(x0, x1) + 8) // 16 + 1)
    corners = ((8, 0), (0, 8))
    # A 45-degree edge decreasing in both coordinates also excludes the
    # left tip at its outgoing endpoint.
    end_corners = (*corners, (-8, 0)) if dx == dy < 0 else corners
    for x in range(start_column, stop_column):
        column = x * 16
        numerator = y0 * abs(dx) + (column - x0) * dy * step
        y = (2 * numerator + 16 * abs(dx) - 1) // two_widths
        if not top <= y < bottom:
            continue
        start_offset = x0 - column, y0 - y * 16
        end_offset = x1 - column, y1 - y * 16
        enters = _diamond_exit(*start_offset, step, dx + dy, dx - dy)
        leaves = _diamond_exit(*end_offset, step, dx + dy, dx - dy)
        # A pixel at an outgoing corner belongs to the line starting there;
        # the same corner at the end belongs to the following line.
        if ((enters < 8 or enters == 8 and start_offset in corners)
                and (leaves > 8 or leaves == 8 and end_offset not in end_corners)):
            yield (y, x) if steep else (x, y)


def cosmetic_line_extent(start, end):
    """Return the major axis and unclipped first and last painted columns."""
    if start == end:
        return None
    axis = int(abs(end[1] - start[1]) > abs(end[0] - start[0]))
    a, b = start[axis], end[axis]
    low, high = (min(a, b) + 7) // 16, (max(a, b) + 8) // 16
    perpendicular = start[1 - axis], end[1 - axis]
    top, bottom = min(perpendicular) // 16 - 1, max(perpendicular) // 16 + 2
    columns = []
    # A diamond at either endpoint can be excluded. Inspect its neighbors
    # without walking the off-screen part of a potentially very long line.
    for lo, hi in ((low, min(high + 1, low + 3)), (max(low, high - 2), high + 1)):
        clip = (top, lo, bottom, hi) if axis else (lo, top, hi, bottom)
        columns.extend(point[axis] for point in cosmetic_line_pixels(start, end, clip))
    if not columns:
        return None
    first, last = min(columns), max(columns)
    return (axis, first, last) if a < b else (axis, last, first)


def _nearest_integer(value):
    return int(copysign(floor(abs(value) + .5), value))


def _geometric_world_length(direction, transform):
    a, b, c, d, _, _ = transform
    x, y = direction
    if a == d == 1 and b == c == 0:
        # A translation-only DC converts signed device subpixels to integer
        # world vectors by shifting. Other transforms round after inversion.
        u, v = x // 16, y // 16
    else:
        determinant = 16 * (a * d - b * c)
        if not determinant:
            raise Unsupported('EMF geometric pen requires an invertible device transform')
        # Quantize the inverse coefficients and each product before adding
        # the signed terms. A combined calculation can cross a half-integer.
        ux, uy, vx, vy = (_float32(axis / determinant) for axis in (d, -c, -b, a))
        u = _nearest_integer(_float32(_float32(ux * x) + _float32(uy * y)))
        v = _nearest_integer(_float32(_float32(vx * x) + _float32(vy * y)))
    return _float32_down(sqrt(_float32(_float32(u * u) + _float32(v * v))))


def _geometric_path_point(points, directions, lengths, distances, distance, *, outgoing):
    # Even an edge with zero world length can move in device subpixels.
    # Keep the actual endpoints when the first and last dashes meet.
    if distance == 0:
        return points[0], 0
    if distance == distances[-1]:
        return points[-1], len(directions) - 1
    find = bisect_right if outgoing else bisect_left
    edge = max(0, min(len(directions) - 1, find(distances, distance) - 1))
    start = points[edge]
    length = lengths[edge]
    travel = _float32(distance - distances[edge])
    if not length or not travel:
        return start, edge
    if travel >= length:
        return points[edge + 1], edge
    # Interpolate in device subpixels along the original edge. Each
    # reciprocal and product is rounded to single precision.
    reciprocal = _float32(1 / length)
    point = tuple(origin + _nearest_integer(_float32(_float32(step * reciprocal) * travel))
                  for origin, step in zip(start, directions[edge]))
    return point, edge


def _geometric_style_spans(points, transform, width, pattern, draw_directions=None):
    directions = [(u - x, v - y) for (x, y), (u, v) in zip(points, points[1:])]
    if draw_directions is None:
        draw_directions = directions
    lengths = [_geometric_world_length(direction, transform) for direction in directions]
    distances = [0.0]
    for length in lengths:
        distances.append(distances[-1] + length)
    total = distances[-1]
    distance = 0
    while distance < total:
        for index, units in enumerate(pattern):
            if distance >= total:
                return
            if index % 2 == 0:
                # Each ink interval reserves a pen diameter for its caps.
                stop = min(distance + (units - 1) * width, total)
                first, left = _geometric_path_point(
                    points, directions, lengths, distances, distance, outgoing=True)
                if stop == distance:
                    # A dot stays at a single point, even when its boundary
                    # also crosses segments with zero rounded world length.
                    last, right = first, left
                else:
                    last, right = _geometric_path_point(
                        points, directions, lengths, distances, stop, outgoing=False)
                path = [first, *points[left + 1:right + 1], last]
                edges = draw_directions[left:max(left, right) + 1]
                yield path, edges, stop == total
            distance += units * width


def geometric_style_paths(points, transform, width, pattern, *, closed, directions=None):
    # The directions are kept even when an ink interval has zero length,
    # since the original edge still determines both pen caps.
    if closed:
        points = [*points, points[0]]
    if directions is None:
        points = [p for i, p in enumerate(points) if not i or p != points[i - 1]]
    else:
        nonempty = [(end, direction) for start, end, direction in zip(points, points[1:], directions)
                    if start != end]
        points = [points[0], *(end for end, _ in nonempty)]
        directions = [direction for _, direction in nonempty]
    if len(points) < 2:
        return
    spans = _geometric_style_spans(points, transform, width, pattern, directions)
    if not closed:
        for path, edges, _ in spans:
            yield path, edges
        return
    first = next(spans, None)
    if first is None:
        return
    last = None
    for span in spans:
        if last is not None:
            yield last[0], last[1]
        last = span
    if last is None:
        yield first[0], first[1]
    elif last[2]:
        # The closing ink interval joins the initial interval through the
        # seam, rather than ending with two caps at the starting vertex.
        yield last[0] + first[0][1:], last[1] + first[1]
    else:
        yield first[0], first[1]
        yield last[0], last[1]
