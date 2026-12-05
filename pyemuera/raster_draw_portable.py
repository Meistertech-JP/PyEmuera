"""Portable GDRAW scaling and SourceOver for Emuera bitmap surfaces."""

from array import array
from functools import cache, lru_cache
from sys import byteorder

from .errors import EraError
from .raster_geometry import fixed_position, sampling_geometry
from .raster_stdlib import MAX_PIXELS, MAX_SIDE

# Lanes are spaced so adding the same bias to every signed filtered
# component prevents carries and borrows between components. The four-tap
# kernel has positive weight sum <= 73728, so even 255*73728 fits the bias.
_LANE = 26
_BIAS = 1 << (_LANE - 1)
_PACKED_BIAS = sum(_BIAS << (i * _LANE) for i in range(4))
_MASK = (1 << _LANE) - 1
_AREA_MASK = (1 << 32) - 1


@cache
def alpha_tables(alpha):
    multiply = bytes((value * alpha + 127) // 255 for value in range(256))
    reciprocal = (255 << 16) // alpha if alpha else 0
    unmultiply = bytes(min(255, (value * reciprocal) >> 16) for value in range(256))
    return multiply, unmultiply


def _weights(phase):
    t = phase / 64
    sq = t * t
    cube = t * sq
    return tuple(round(weight * 65536) for weight in (
        -.5*t + sq - .5*cube,
        1 - 2.5*sq + 1.5*cube,
        .5*t + 2*sq - 1.5*cube,
        -.5*sq + .5*cube,
    ))


_WEIGHTS = tuple(_weights(phase) for phase in range(64))


def _taps(position, first, last):
    base, phase = divmod(position, 64)
    return tuple(i if first <= i < last else -1 for i in range(base - 1, base + 3)), _WEIGHTS[phase]


def _read_pixels(rgba):
    data = array("I")
    data.frombytes(rgba)
    if byteorder != "little":
        data.byteswap()
    return data


def _premultiplied(pixel, transform):
    alpha = pixel >> 24
    red, green, blue = pixel & 255, (pixel >> 8) & 255, (pixel >> 16) & 255
    if transform:
        red, green, blue, alpha = (
            max(0, min(255, (a*red + b*green + c*blue + d*alpha + bias + 128) // 256))
            for a, b, c, d, bias in transform
        )
    if not alpha:
        return 0
    if alpha == 255:
        return red | (green << _LANE) | (blue << (2 * _LANE)) | (alpha << (3 * _LANE))
    multiply = alpha_tables(alpha)[0]
    return (multiply[red] | (multiply[green] << _LANE) |
            (multiply[blue] << (2 * _LANE)) | (alpha << (3 * _LANE)))


def _filter(p0, p1, p2, p3, weights):
    w0, w1, w2, w3 = weights
    total = _PACKED_BIAS + p0*w0 + p1*w1 + p2*w2 + p3*w3
    alpha = max(0, min(255, (total >> (3 * _LANE + 16)) - (_BIAS >> 16)))
    red = max(0, min(alpha, ((total & _MASK) >> 16) - (_BIAS >> 16)))
    green = max(0, min(alpha, (((total >> _LANE) & _MASK) >> 16) - (_BIAS >> 16)))
    blue = max(0, min(alpha, (((total >> (2 * _LANE)) & _MASK) >> 16) - (_BIAS >> 16)))
    return red | (green << _LANE) | (blue << (2 * _LANE)) | (alpha << (3 * _LANE))


def _source_over(source, dest):
    sa, da = source >> (3 * _LANE), dest >> 24
    red = source & 255
    green = (source >> _LANE) & 255
    blue = (source >> (2 * _LANE)) & 255
    if sa == 255:
        return red | (green << 8) | (blue << 16) | 0xff000000
    if sa == 0 and da == 255:
        return dest
    inverse = alpha_tables(255 - sa)[0]
    alpha = sa + inverse[da]
    if not alpha:
        return 0
    multiply = alpha_tables(da)[0]
    unmultiply = alpha_tables(alpha)[1]
    red = unmultiply[red + inverse[multiply[dest & 255]]]
    green = unmultiply[green + inverse[multiply[(dest >> 8) & 255]]]
    blue = unmultiply[blue + inverse[multiply[(dest >> 16) & 255]]]
    return red | (green << 8) | (blue << 16) | (alpha << 24)


def _area_taps(start, step, size):
    end = start + step
    return tuple((i, min(end, (i + 1) << 16) - max(start, i << 16))
                 for i in range(start >> 16, min(size, ((end - 1) >> 16) + 1)))


def _average(pixels, reciprocal):
    blue = green = red = alpha = 0
    for value, weight in pixels:
        red += (value & 255) * weight
        green += ((value >> _LANE) & 255) * weight
        blue += ((value >> (2 * _LANE)) & 255) * weight
        alpha += (value >> (3 * _LANE)) * weight
    return sum(((channel * reciprocal + (1 << 31)) >> 32) << (i * _LANE)
               for i, channel in enumerate((red, green, blue, alpha)))


def _average_rows(rows, taps, width, reciprocal):
    # The prefilter reduction is at most 255:1. The sum for each channel
    # fits in a 32-bit lane, including the 16 fractional bits of the weight.
    totals = [0] * width
    for y, weight in taps:
        for i, pixel in enumerate(rows(y)):
            wide = ((pixel & 255) | (((pixel >> _LANE) & 255) << 32) |
                    (((pixel >> (2 * _LANE)) & 255) << 64) | ((pixel >> (3 * _LANE)) << 96))
            totals[i] += wide * weight
    return tuple(sum(((((total >> (i * 32)) & _AREA_MASK) * reciprocal + (1 << 31)) >> 32) << (i * _LANE)
                     for i in range(4)) for total in totals)


def _pixel_rows(source, width, height, geometry, transform):
    """Provide premultiplied rows, optionally downsampling the source first."""
    @lru_cache(maxsize=8)
    def row(y):
        start = y * width
        return tuple(_premultiplied(pixel, transform) for pixel in source[start:start + width])

    if (width, height) == (geometry.width, geometry.height):
        return row

    x_step, x_reciprocal = (width << 16) // geometry.width, (geometry.width << 16) // width
    x_taps = tuple(_area_taps(x * x_step, x_step, width) for x in range(geometry.width))

    @lru_cache(maxsize=8)
    def horizontal(y):
        values = row(y)
        if width == geometry.width:
            return values
        return tuple(_average(((values[x], w) for x, w in taps), x_reciprocal) for taps in x_taps)

    if height == geometry.height:
        return horizontal

    y_step, y_reciprocal = (height << 16) // geometry.height, (geometry.height << 16) // height
    # The fractional weight of the first locked row is computed from its
    # absolute position. Later rows advance by the truncated 16.16 step.
    source_y, remainder = divmod(geometry.first_row * height, geometry.height)
    start = (source_y << 16) + fixed_position(remainder / geometry.height)

    @lru_cache(maxsize=8)
    def filtered(y):
        taps = _area_taps(start + (y - geometry.first_row) * y_step, y_step, height)
        return _average_rows(horizontal, taps, geometry.width, y_reciprocal)

    return filtered


def _render_rows(pixel_row, geometry, window):
    left, top, right, bottom = window
    empty = (0,) * geometry.width

    @lru_cache(maxsize=8)
    def horizontal_taps(seed, step):
        taps = tuple(_taps((seed + col * step) >> 10, 0, geometry.width)
                     for col in range(right - left))
        used = {i for indices, weights in taps for i, w in zip(indices, weights) if i >= 0 and w}
        return taps, tuple(sorted(used))

    def vertical(position, used):
        rows, weights = _taps(position, geometry.first_row, geometry.last_row)
        if weights == _WEIGHTS[0]:
            return (empty if rows[1] < 0 else pixel_row(rows[1])) + (0,)
        a, b, c, d = (pixel_row(row) if row >= 0 else empty for row in rows)
        result = [0] * (geometry.width + 1)
        for i in used:
            result[i] = _filter(a[i], b[i], c[i], d[i], weights)
        return result

    def varying_row(taps, sy, dy):
        last_phase = None
        for col, (indices, weights) in enumerate(taps):
            phase = (sy + col * dy) >> 10
            if phase != last_phase:
                rows, wy = _taps(phase, geometry.first_row, geometry.last_row)
                lines = tuple(pixel_row(row) if row >= 0 else empty for row in rows)
                values = {-1: 0}
                last_phase = phase
            if weights == _WEIGHTS[0]:
                indices = (indices[1],)
            for i in indices:
                if i not in values:
                    values[i] = lines[1][i] if wy == _WEIGHTS[0] else _filter(
                        lines[0][i], lines[1][i], lines[2][i], lines[3][i], wy)
            yield values[indices[0]] if weights == _WEIGHTS[0] else _filter(
                *(values[i] for i in indices), weights)

    for y in range(top, bottom):
        x, sy, dx, dy = geometry.span(y, left, right)
        taps, used = horizontal_taps(x, dx)
        if dy:
            yield varying_row(taps, sy, dy)
        else:
            values = vertical(sy >> 10, used)
            yield (_filter(values[a], values[b], values[c], values[d], w)
                   if w != _WEIGHTS[0] else values[b] for (a, b, c, d), w in taps)


def _copy_opaque(dest, source, backdrop, rgba, window, source_start):
    """Copy the visible rectangle only when every source alpha is 255."""
    left, top, right, bottom = window
    x, y = source_start
    width, height = right - left, bottom - top
    if x < 0 or y < 0 or x + width > source.width or y + height > source.height:
        return False
    source_stride = source.width * 4
    row_bytes = width * 4
    source_row = y * source_stride + x * 4
    rows = range(source_row, source_row + height * source_stride, source_stride)
    if any(rgba[start + 3:start + row_bytes:4].count(255) != width for start in rows):
        return False
    out = bytearray(backdrop)
    target_stride = dest.width * 4
    target_row = top * target_stride + left * 4
    for start in rows:
        out[target_row:target_row + row_bytes] = rgba[start:start + row_bytes]
        target_row += target_stride
    dest.replace_rgba(out)
    return True


def draw(dest, source, target, crop, matrix=None):
    """Draw into a separate surface so overlapping self-blits read old pixels."""
    x, y, sw, sh = crop
    dx, dy, dw, dh = target
    if not dw or not dh:
        return
    if (max(abs(sw), abs(sh), abs(dw), abs(dh)) > MAX_SIDE or
            max(abs(sw*sh), abs(dw*dh), source.width*source.height, dest.width*dest.height) > MAX_PIXELS):
        raise EraError("Raster transformation exceeds the canvas limit", code="E_LIMIT")
    left, top = max(0, min(dx, dx+dw)), max(0, min(dy, dy+dh))
    right, bottom = min(dest.width, max(dx, dx+dw)), min(dest.height, max(dy, dy+dh))
    visible = sw and sh and left < right and top < bottom
    pixels = source.bytes_rgba() if visible else None
    backdrop = pixels if visible and source is dest else dest.bytes_rgba()
    # At a phase-zero tap the source is copied exactly when its alpha is
    # opaque. Use the original byte snapshot also for overlapping self-blits.
    if visible and matrix is None and sw == dw > 0 and sh == dh > 0:
        if _copy_opaque(dest, source, backdrop, pixels, (left, top, right, bottom),
                        (x + left - dx, y + top - dy)):
            return
    if not visible:
        dest.replace_rgba(backdrop)
        return
    geometry = sampling_geometry(target, crop, (dest.width, dest.height), (source.width, source.height))
    if geometry is None:
        dest.replace_rgba(backdrop)
        return
    output = _read_pixels(backdrop)
    transform = tuple(tuple(col[:4]) + (255*col[4],) for col in zip(*matrix))[:4] if matrix is not None else ()
    rows = _pixel_rows(_read_pixels(pixels), source.width, source.height, geometry, transform)
    window = left, top, right, bottom
    for y, row in enumerate(_render_rows(rows, geometry, window), top):
        start = y * dest.width + left
        for index, pixel in enumerate(row, start):
            output[index] = _source_over(pixel, output[index])
    if byteorder != "little":
        output.byteswap()
    dest.replace_rgba(output.tobytes())
