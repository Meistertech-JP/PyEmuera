"""Portable GDRAW scaling and SourceOver for Emuera bitmap surfaces."""

from array import array
from functools import cache
from math import floor
from struct import Struct
from sys import byteorder

from .errors import EraError
from .raster_stdlib import MAX_PIXELS, MAX_SIDE

_FLOAT = Struct("<f")
# Lanes are spaced so adding the same bias to every signed filtered
# component prevents carries and borrows between components. The four-tap
# kernel has positive weight sum <= 73728, so even 255*73728 fits the bias.
_LANE = 26
_BIAS = 1 << (_LANE - 1)
_PACKED_BIAS = sum(_BIAS << (i * _LANE) for i in range(4))
_MASK = (1 << _LANE) - 1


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


def _axis(source_start, source_size, draw_start, draw_size, visible_start, count, extent, horizontal):
    """Locate four premultiplied taps in the full image for each visible pixel."""
    reverse = (source_size < 0) != (draw_size < 0)
    origin = min(source_start, source_start + source_size)
    length, rendered = abs(source_size), abs(draw_size)
    first = visible_start - min(draw_start, draw_start + draw_size)
    if horizontal:
        # The measured horizontal path accumulates a 16.16 increment from
        # the left edge of its visible span. GDI+ seed precision at some
        # translations is still unresolved.
        step, remainder = divmod(length << 16, rendered)
        if remainder:
            scale = _FLOAT.unpack(_FLOAT.pack(rendered / length))[0]
            rate = _FLOAT.unpack(_FLOAT.pack(1 / scale))[0]
            seed = floor(((first + .5) * rate - .5) * 65536)
            step = round(rate * 65536)
        else:
            # Preserve an exact increment through the half-pixel transform.
            # The floating reciprocal can move phase-boundary pixels to the
            # preceding phase even when the ratio is exactly representable.
            seed = (2 * first + 1) * step // 2 - 32768
        if reverse:
            seed = ((length - 1) << 16) - seed
            step = -step
    output = []
    for index in range(count):
        if horizontal:
            position = (seed + index * step) >> 10
        else:
            numerator = (2 * (first + index) + 1) * length * 32
            if reverse:
                numerator = length * 64 * rendered - numerator
            position = numerator // rendered - 32
        base, phase = divmod(position, 64)
        indices = []
        for local in range(base - 1, base + 3):
            pixel = origin + local
            indices.append(pixel if 0 <= pixel < extent else -1)
        output.append((tuple(indices), _WEIGHTS[phase]))
    return output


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


def _rows(source, source_width, columns, x_taps, y_taps, transform):
    # Keep up to four source rows, and only those columns used by visible
    # output taps. This bounds the intermediate storage for clipped draws.
    rows = {}
    empty = (0,) * len(columns)
    for indices, weights in y_taps:
        previous, rows = rows, {-1: empty}
        for y in indices:
            if y not in rows:
                values = previous.get(y)
                if values is None:
                    offset = y * source_width
                    values = tuple(_premultiplied(source[offset + x], transform) for x in columns)
                rows[y] = values
        if weights == _WEIGHTS[0]:
            vertical = rows[indices[1]]
        else:
            vertical = tuple(_filter(a, b, c, d, weights)
                             for a, b, c, d in zip(*(rows[y] for y in indices)))
        # Index -1 denotes a tap beyond the original image.
        vertical += (0,)
        yield (_filter(vertical[a], vertical[b], vertical[c], vertical[d], wx)
               if wx != _WEIGHTS[0] else vertical[b]
               for (a, b, c, d), wx in x_taps)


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
    output = _read_pixels(backdrop)
    if visible:
        transform = tuple(tuple(col[:4]) + (255*col[4],) for col in zip(*matrix))[:4] if matrix is not None else ()
        original = _read_pixels(pixels)
        xs = _axis(x, sw, dx, dw, left, right-left, source.width, horizontal=True)
        ys = _axis(y, sh, dy, dh, top, bottom-top, source.height, horizontal=False)
        # The axis transform is exact at equal integer extents, which also
        # gives the direct pixel path through phase-zero taps.
        columns = sorted({sx for indices, w in xs for sx, weight in zip(indices, w) if sx >= 0 and weight})
        compact = {value: index for index, value in enumerate(columns)}
        xtaps = [(tuple(compact.get(i, -1) for i in indices), weights) for indices, weights in xs]
        for output_y, row in enumerate(_rows(original, source.width, columns, xtaps, ys, transform), top):
            start = output_y * dest.width + left
            for index, pixel in enumerate(row, start):
                output[index] = _source_over(pixel, output[index])
    if byteorder != "little":
        output.byteswap()
    dest.replace_rgba(output.tobytes())
