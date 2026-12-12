"""Device-space outlines for small round solid pens in metafile playback."""

from .errors import Unsupported

# Half-contours measured through WidenPath/GetPath on a Windows memory DC.
# Each successive contour starts at a steeper line's outward normal.
# Coordinates are in sixteenths of a device pixel.
_CAPS = {
    2: (
        ((8, -16), (-7, -15), (-15, 0), (-8, 16)),
        ((16, 0), (7, -15), (-7, -15), (-16, 0)),
    ),
    3: (
        ((8, -24), (-7, -23), (-23, -7), (-23, 7), (-8, 24)),
        ((24, -8), (7, -23), (-7, -23), (-23, -7), (-24, 8)),
        ((24, 8), (23, -7), (7, -23), (-7, -23), (-24, -8)),
    ),
    4: (
        ((8, -32), (-7, -31), (-23, -23), (-31, -7), (-31, 7), (-23, 23), (-8, 32)),
        ((24, -24), (7, -31), (-7, -31), (-23, -23), (-31, -7), (-31, 7), (-24, 24)),
        ((32, -8), (23, -23), (7, -31), (-7, -31), (-23, -23), (-31, -7), (-32, 8)),
        ((32, 8), (31, -7), (23, -23), (7, -31), (-7, -31), (-23, -23), (-32, -8)),
    ),
    5: (
        ((8, -40), (-7, -39), (-23, -31), (-31, -23), (-39, -7),
         (-39, 7), (-31, 23), (-23, 31), (-8, 40)),
        ((24, -32), (7, -39), (-7, -39), (-23, -31), (-31, -23),
         (-39, -7), (-39, 7), (-31, 23), (-24, 32)),
        ((32, -24), (23, -31), (7, -39), (-7, -39), (-23, -31),
         (-31, -23), (-39, -7), (-39, 7), (-32, 24)),
        ((40, -8), (31, -23), (23, -31), (7, -39), (-7, -39),
         (-23, -31), (-31, -23), (-39, -7), (-40, 8)),
        ((40, 8), (39, -7), (31, -23), (23, -31), (7, -39),
         (-7, -39), (-23, -31), (-31, -23), (-40, -8)),
    ),
    6: (
        ((8, -48), (-7, -47), (-23, -39), (-39, -23), (-47, -7),
         (-47, 7), (-39, 23), (-23, 39), (-8, 48)),
        ((24, -40), (7, -47), (-7, -47), (-23, -39), (-39, -23),
         (-47, -7), (-47, 7), (-39, 23), (-24, 40)),
        ((40, -24), (23, -39), (7, -47), (-7, -47), (-23, -39),
         (-39, -23), (-47, -7), (-47, 7), (-40, 24)),
        ((48, -8), (39, -23), (23, -39), (7, -47), (-7, -47),
         (-23, -39), (-39, -23), (-47, -7), (-48, 8)),
        ((48, 8), (47, -7), (39, -23), (23, -39), (7, -47),
         (-7, -47), (-23, -39), (-39, -23), (-48, -8)),
    ),
}
ROUND_PEN_WIDTHS = _CAPS.keys()
_SLOPE_LIMITS = {
    2: ((2, 1),),
    3: ((1, 1),),
    4: ((1, 2), (2, 1)),
    5: ((1, 2), (1, 1), (2, 1)),
    6: ((1, 2), (1, 1), (2, 1)),
}


def round_pen_vertices(width):
    """Return the unadjusted device nib for the round pen's winding outline."""
    half = tuple((8 * ((x + 4) // 8), 8 * ((y + 4) // 8)) for x, y in _CAPS[width][0][:-1])
    return half + tuple((-x, -y) for x, y in half)


def _line_caps(start, end, width, direction=None):
    caps = _CAPS.get(width)
    if caps is None:
        raise Unsupported('Unsupported WMF geometric stroke width')

    x0, y0 = start
    x1, y1 = end
    dx, dy = (x1 - x0, y1 - y0) if direction is None else direction
    if dx:
        # At a slope boundary the two-pixel pen switches with the horizontal
        # direction, while wider pens switch with the vertical direction.
        ties_to_steeper = dx > 0 if width == 2 else dy > 0
        number = 0
        for rise, run in _SLOPE_LIMITS[width]:
            difference = abs(dy) * run - abs(dx) * rise
            if difference > 0 or (difference == 0 and ties_to_steeper):
                number += 1
        cap = caps[number]
    else:
        cap = caps[-1] if dy else caps[0]

    sx = -1 if dx < 0 else 1
    sy = -1 if dy < 0 else 1
    return _place_cap(start, cap, sx, sy), _place_cap(end, cap, -sx, -sy)


def _place_cap(center, cap, sx, sy):
    x, y = center
    if x % 16 or y % 16:
        # A fractional center uses the unadjusted half-pixel nib offsets.
        cap = [(8 * ((u + 4) // 8), 8 * ((v + 4) // 8)) for u, v in cap]
    return [(x + sx * u, y + sy * v) for u, v in cap]


def round_pen_support_index(vertices, direction, width):
    """Resolve the circular pen's support with the same ties as a line."""
    cap, _ = _line_caps((0, 0), direction, width, direction)
    dx, dy = direction
    tip = max((cap[0], cap[-1]), key=lambda point: point[0] * dy - point[1] * dx)
    return vertices.index(tip)


def line_outline(start, end, width, *, subpixels=False):
    """Return a closed polygon in sixteenths of a device pixel."""
    if not subpixels:
        start, end = (tuple(value * 16 for value in point) for point in (start, end))
    first, last = _line_caps(start, end, width)
    return first + last


def _outer_anchor(cap, center, direction, side):
    x, y = center
    dx, dy = direction
    return min((cap[0], cap[-1]), key=lambda p: side * (dx * (p[1] - y) - dy * (p[0] - x)))


def _join(previous, point, following, previous_cap, next_cap, width):
    x, y = point
    incoming = x - previous[0], y - previous[1]
    outgoing = following[0] - x, following[1] - y
    turn = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
    if turn == 0:
        return ()
    side = 1 if turn > 0 else -1
    a = _outer_anchor(previous_cap, point, incoming, side)
    b = _outer_anchor(next_cap, point, outgoing, side)
    # An upward join crossing the extreme left axis of the pen has a cap
    # vertex one subpixel inside that axis. It leaves the extreme sample clear.
    if (x % 16 == y % 16 == 0 and a[0] == b[0] == x - width * 8 and min(a[1], b[1]) < y < max(a[1], b[1])
            and incoming[1] < 0 and outgoing[1] < 0):
        return [point, a, (a[0] + 1, y + 7), b]
    return [point, a, b]


def path_outlines(points, width, *, closed, subpixels=False, directions=None):
    """Yield subpixel outlines for the edges and round joins of a path."""
    if directions is None:
        points = [point for i, point in enumerate(points)
                  if (i == 0 and not closed) or point != points[i - 1]]
    if len(points) < 2:
        return
    if not subpixels:
        points = [(x * 16, y * 16) for x, y in points]

    following_points = points[1:] + points[:1] if closed else points[1:]
    previous_cap = _line_caps(points[-1], points[0], width)[1] if closed else None
    for index, (point, following) in enumerate(zip(points, following_points)):
        direction = None if directions is None else directions[index]
        start_cap, end_cap = _line_caps(point, following, width, direction)
        yield start_cap + end_cap
        if previous_cap is not None:
            join = _join(points[index - 1], point, following, previous_cap, start_cap, width)
            if join:
                yield join
        previous_cap = end_cap
