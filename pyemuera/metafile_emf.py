"""EMF physical frames, affine transforms and fixed-point cosmetic lines."""

from math import floor, isfinite
from struct import pack, unpack

from .errors import Unsupported


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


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


def _frame_axis(start, end, pixels, millimeters):
    denominator = 100 * millimeters
    origin = start * pixels
    finish = end * pixels
    extent = finish - origin

    # The canvas includes the far edge. At an exact half-pixel extent
    # GDI+ uses the smaller size. The signed origin rounds towards zero
    # at halves before being subtracted from the destination rectangle.
    dimension = (2 * extent + denominator - 1) // (2 * denominator) + 1
    offset = (2 * abs(origin) + denominator - 1) // (2 * denominator)
    if origin < 0:
        offset = -offset

    # First quantize both corners on the 1/16-pixel grid, then enclose
    # them on the integer grid used by metafile playback.
    # In a one-pixel bitmap, the fixed-point half step at either edge
    # moves towards the origin. With a wider bitmap, ties round to even.
    near = _frame_edge(origin, denominator, single_pixel=dimension == 1)
    far = _frame_edge(finish, denominator, single_pixel=dimension == 1)
    if near == far:
        return dimension, 0.0, 0.0
    scale, = unpack('<f', pack('<f', (far - near) * denominator / extent))
    shift = near - offset - scale * (origin / denominator)
    return dimension, scale, shift


def _frame_edge(numerator, denominator, *, single_pixel=False):
    fixed, remainder = divmod(16 * numerator, denominator)
    round_tie_up = numerator < 0 if single_pixel else fixed % 2 != 0
    if 2 * remainder > denominator or (2 * remainder == denominator and round_tie_up):
        fixed += 1
    return (fixed + 15) // 16


def physical_frame(box, device):
    left, top, right, bottom = box
    px, py, mm_x, mm_y = device
    if not (min(device) > 0 and right > left and bottom > top):
        raise ValueError('Invalid EMF physical frame or reference device')
    if max(map(abs, (*box, *device))) >= 1 << 24:
        raise Unsupported('EMF reference device or frame exceeds the coordinate range')
    width, a, x = _frame_axis(left, right, px, mm_x)
    height, d, y = _frame_axis(top, bottom, py, mm_y)
    matrix = unpack('<6f', pack('<6f', *_bounded_transform((a, 0, 0, d, x, y))))
    return width, height, matrix


def _subpixel(value):
    magnitude = floor(abs(value) * 16 + 0.5)
    return -magnitude if value < 0 else magnitude


def device_subpixels(matrix, point):
    a, b, c, d, dx, dy = matrix
    x, y = point
    # Native fixes translation separately from the transformed point.
    return (_subpixel(a * x + c * y) + _subpixel(dx),
            _subpixel(b * x + d * y) + _subpixel(dy))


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
                and (leaves > 8 or leaves == 8 and end_offset not in corners)):
            yield (y, x) if steep else (x, y)
