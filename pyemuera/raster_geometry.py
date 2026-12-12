"""Sampling coordinates for Emuera's Half/Bicubic bitmap drawing mode."""

from dataclasses import dataclass
from math import ceil, floor
from struct import Struct


_FLOAT = Struct("<f")
_WORD = Struct("<I")
_EPSILON = 2**-23
_AXIS_EPSILON = 5000 * _EPSILON
_ONE = 65536
_MIN_PREFILTER_EXTENT = 420
_MAX_PREFILTER_REDUCTION = 255


def _down(value):
    """Round to binary32 toward negative infinity, independent of the host."""
    raw = _FLOAT.pack(value)
    rounded = _FLOAT.unpack(raw)[0]
    if rounded <= value:
        return rounded
    bits = _WORD.unpack(raw)[0]
    return _FLOAT.unpack(_WORD.pack(bits + (1 if value < 0 else -1)))[0]


def _add(a, b):
    result = a + b
    # An exact binary32 operand can absorb a tiny negative binary64 addend.
    if (b < 0 and result == a or a < 0 and result == b) and _down(result) == result:
        if result == 0:
            return -2**-149
        bits = _WORD.unpack(_FLOAT.pack(result))[0]
        return _FLOAT.unpack(_WORD.pack(bits + (1 if result < 0 else -1)))[0]
    return _down(result)


def _sub(a, b):
    return _add(a, -b)


def _mul(a, b):
    return _down(a * b)


def _div(a, b):
    return _down(a / b)


def _corners(rect):
    x, y, width, height = rect
    return (x, y), (_add(x, width), y), (x, _add(y, height))


def _axis_mode(matrix):
    a, b, c, d, _, _ = matrix
    if max(abs(b), abs(c)) >= _mul(max(abs(a), abs(b), abs(c), abs(d)), _AXIS_EPSILON):
        return 2
    if abs(_sub(a, 1)) >= _AXIS_EPSILON or abs(_sub(d, 1)) >= _AXIS_EPSILON:
        return 1
    return 0


def _point(matrix, x, y, mode):
    a, b, c, d, tx, ty = matrix
    if mode == 0:
        return _add(x, tx), _add(y, ty)
    sx, sy = _mul(a, x), _mul(d, y)
    if mode == 2:
        sx, sy = _add(sx, _mul(c, y)), _add(sy, _mul(b, x))
    return _add(sx, tx), _add(sy, ty)


def _points(matrix, coordinates):
    mode = _axis_mode(matrix)
    return tuple(_point(matrix, x, y, mode) for x, y in coordinates)


def _affine(rect, points):
    """Map the three source rectangle corners onto the supplied points."""
    x, y, width, height = rect
    p0, p1, p2 = points
    outer = _sub(_mul(_add(x, width), _add(y, height)), _mul(x, y))
    xh, yw = _mul(x, height), _mul(y, width)
    area = _sub(outer, _add(yw, xh))
    if abs(area) < _EPSILON:
        raise ZeroDivisionError
    factor = _div(1, area)
    a, b = (_mul(_add(_mul(height, end), _mul(-height, start)), factor)
            for start, end in zip(p0, p1))
    c, d = (_mul(_add(_mul(width, end), _mul(-width, start)), factor)
            for start, end in zip(p0, p2))
    tx, ty = (_mul(_add(_add(_mul(-xh, right), _mul(outer, start)), _mul(-yw, bottom)), factor)
              for start, right, bottom in zip(p0, p1, p2))
    return a, b, c, d, tx, ty


def _inverse(matrix):
    a, b, c, d, x, y = matrix
    if matrix == (1, 0, 0, 1, 0, 0):
        return matrix
    determinant = _sub(_mul(a, d), _mul(b, c))
    if abs(determinant) < _EPSILON:
        raise ZeroDivisionError
    factor = _div(1, determinant)
    return (_mul(d, factor), -_mul(b, factor), -_mul(c, factor), _mul(a, factor),
            _mul(_sub(_mul(y, c), _mul(x, d)), factor),
            _mul(_sub(_mul(x, b), _mul(y, a)), factor))


def _translate_device(matrix, amount):
    a, b, c, d, x, y = matrix
    return a, b, c, d, _add(x, amount), _add(y, amount)


def _initial_geometry(target, crop):
    dx, dy, dw, dh = map(_down, target)
    x, y, sw, sh = map(_down, crop)
    right, bottom = _add(x, sw), _add(y, sh)
    to_x, to_y = _add(dx, dw), _add(dy, dh)
    sx = _div(_sub(to_x, dx), _sub(right, x))
    sy = _div(_sub(to_y, dy), _sub(bottom, y))
    tx = _sub(to_x, _mul(sx, right))
    ty = _sub(to_y, _mul(sy, bottom))
    source = _sub(min(x, right), .5), _sub(min(y, bottom), .5), abs(sw), abs(sh)
    mapping = sx, 0, 0, sy, _add(tx, _mul(sx, .5)), _add(ty, _mul(sy, .5))
    return source, _points(mapping, _corners(source))


def _clip_source_rows(source, points, forward, frame):
    """Tighten the vertical source bounds with a guard for interpolation."""
    inverse = _inverse(_translate_device(_translate_device(forward, -.5), .5))
    upper_left, upper_right, lower_left = _corners((.5, .5, *frame))
    lower_right = upper_right[0], lower_left[1]
    rows = [v for _, v in _points(inverse, (upper_left, upper_right, lower_left, lower_right))]
    x, y, width, height = source
    top, length = _add(y, 1), _sub(height, 2)
    clipped = False
    for value in rows:
        if top < value < _add(top, length):
            if all(_sub(row, value) > -_EPSILON for row in rows):
                length = _sub(length, _sub(value, top))
                top = value
            elif all(_sub(value, row) > -_EPSILON for row in rows):
                length = _sub(value, top)
            else:
                continue
            clipped = True
    if not clipped:
        return source, points
    upper = _sub(_sub(top, 1), 2)
    length = _add(_add(length, 2), 4)
    bottom = min(_add(upper, length), _add(y, height))
    upper = max(y, upper)
    clipped_rect = x, upper, width, _sub(bottom, upper)
    return clipped_rect, _points(_inverse(inverse), _corners(clipped_rect))


def _prefilter(rect, forward, extent):
    """Reduce large, strongly minified bitmaps before four-tap sampling."""
    x, y, width, height = rect
    if max(width, height) < _MIN_PREFILTER_EXTENT or _axis_mode(forward) == 2:
        return rect, extent
    # The source prefilter starts from the map after conversion from device
    # back to world coordinates. Keep both translations for their rounding.
    a, b, c, d, tx, ty = _translate_device(_translate_device(forward, -.5), .5)
    mapping = (a, b, c, d,
               _add(tx, _add(_mul(a, -.5), _mul(c, -.5))),
               _add(ty, _add(_mul(b, -.5), _mul(d, -.5))))
    upper_left, upper_right, lower_left = _corners(rect)
    lower_right = upper_right[0], lower_left[1]
    xs, ys = zip(*_points(mapping, (upper_left, upper_right, lower_left, lower_right)))
    projected_w = _bounds_extent(xs)
    projected_h = _bounds_extent(ys)
    rw = min(width, _add(projected_w, projected_w))
    rh = min(height, _add(projected_h, projected_h))
    if width <= _add(rw, _EPSILON) and height <= _add(rh, _EPSILON):
        return rect, extent
    scale_x, dst_width = _reduction(_div(rw, width), extent[0])
    scale_y, dst_height = _reduction(_div(rh, height), extent[1])
    return (_mul(x, scale_x), _mul(y, scale_y), _mul(width, scale_x), _mul(height, scale_y)), (
        dst_width, dst_height)


def _reduction(scale, size):
    reduced = floor(_add(_mul(scale, size), .5))
    if not reduced or _div(size, reduced) > _MAX_PREFILTER_REDUCTION:
        # The boundary uses a binary32 nearest constant for 1/255.
        scale = _FLOAT.unpack(_FLOAT.pack(1 / _MAX_PREFILTER_REDUCTION))[0]
        reduced = ceil(_mul(scale, size))
    return scale, min(size, reduced)


def _bounds_extent(coordinates):
    first = min(coordinates)
    width = _sub(max(coordinates), first)
    if width <= _AXIS_EPSILON:
        return 0
    # Reconstruct the far endpoint from the stored rectangle.
    return _sub(_add(first, width), first)


def fixed_position(value):
    """Round a binary32 coordinate to 16.16, with ties toward positive infinity."""
    return floor(_add(_mul(value, _ONE), .5))


@dataclass(frozen=True)
class SamplingGeometry:
    inverse: tuple
    mode: int
    width: int
    height: int
    first_row: int
    last_row: int
    translation: tuple[int, int] | None
    coverage: tuple[int, int, int, int] | None

    def span(self, y, left, right):
        if self.translation is not None:
            x_offset, y_offset = self.translation
            return ((left + x_offset) * _ONE, (y + y_offset) * _ONE, _ONE, 0)
        u0, v0 = _point(self.inverse, left, y, self.mode)
        u1, v1 = _point(self.inverse, right, y, self.mode)
        count = right - left
        dx = floor(_add(_div(_mul(_sub(u1, u0), _ONE), count), .5))
        dy = floor(_add(_div(_mul(_sub(v1, v0), _ONE), count), .5))
        return fixed_position(u0), fixed_position(v0) + self.first_row * _ONE, dx, dy


def sampling_geometry(target, crop, frame, extent):
    """Derive the inverse map after viewport clipping and bitmap prefiltering."""
    try:
        source, points = _initial_geometry(target, crop)
        raw = _affine(source, points)
        source, points = _clip_source_rows(source, points, raw, frame)
        x, y, width, height = source
        (x, y, width, height), (bitmap_width, bitmap_height) = _prefilter(
            (_add(x, .5), _add(y, .5), width, height), raw, extent)
        first = max(0, floor(y) - 2)
        last = min(bitmap_height, ceil(_add(y, height)) + 2)
        local = _sub(x, .5), _sub(_sub(y, first), .5), width, height
        forward = _translate_device(_affine(local, points), -.5)
        inverse = _inverse(forward)
    except (OverflowError, ZeroDivisionError):
        # Coordinates can collapse when an ERB integer is converted to binary32.
        return None
    translation = coverage = None
    if _axis_mode(forward) == 0:
        tx, ty = forward[-2:]
        rounded_x, rounded_y = floor(_add(tx, .5)), floor(_add(ty, .5))
        if abs(_sub(tx, rounded_x)) <= 1 / 64 and abs(_sub(ty, rounded_y)) <= 1 / 64:
            translation = -rounded_x, first - rounded_y
        start, end_x, end_y = _points(forward, _corners(local))
        # The rasterized extent can differ from the requested rectangle when
        # a nearly unit scale was classified as translation.
        coverage = ceil(start[0]), ceil(start[1]), ceil(end_x[0]), ceil(end_y[1])
    return SamplingGeometry(inverse, _axis_mode(inverse), bitmap_width, bitmap_height, first, last,
                            translation, coverage)
