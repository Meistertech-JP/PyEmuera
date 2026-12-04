"""Measure the Windows CMYK8-to-sRGB8 response using the public ICM API."""

import argparse
from bisect import bisect_left, bisect_right
from contextlib import ExitStack, contextmanager
import ctypes as ct
from ctypes import wintypes
from fractions import Fraction
from hashlib import sha256
from itertools import accumulate, islice, permutations, product
import json
from pathlib import Path
from random import Random
import struct
import sys


GRID = 16
NODE_COUNT = GRID ** 4
STRIDES = (4096, 256, 16, 1)
UNIT = 4096
BYTE_SHIFT = 20
WORD_MAX = 65535
EXPECTED_SHA256 = "accff6eeb6718a3f898fb86ca84617203df514a86a9fc739c3243b6a302b27bb"
EDGE_DISTANCES = ((1, 3, 17), (31, 63, 129, 257), (509, 827, 1031, 1613, 2049))
D50 = (63190, 65536, 54061)

PROFILE_FILENAME, PROFILE_MEMBUFFER = 1, 2
PROFILE_READ, FILE_SHARE_READ, OPEN_EXISTING = 1, 1, 3
INTENT_PERCEPTUAL, BEST_MODE, CMM_FROM_PROFILE = 0, 3, 0
COLOR_RGB, COLOR_CMYK = 2, 7
BM_CMYKQUADS, BM_xBGRQUADS = 0x20, 0x10
ET_DATACOLORSPACE, ENUM_TYPE_VERSION = 0x40, 0x0300
LCS_SRGB = int.from_bytes(b"sRGB", "big")


class Profile(ct.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", ct.c_void_p), ("size", wintypes.DWORD)]


class ProfileCriteria(ct.Structure):
    # ENUMTYPEW, including the zeroed fields not selected by ET_DATACOLORSPACE.
    _fields_ = [(name, wintypes.DWORD) for name in ("size", "version", "fields")]
    _fields_ += [("device", ct.c_wchar_p), ("media", wintypes.DWORD), ("dither", wintypes.DWORD),
                 ("resolution", wintypes.DWORD * 2)]
    _fields_ += [(name, wintypes.DWORD) for name in ("cmm", "profile_class", "color_space",
                 "connection_space", "signature", "platform", "flags", "manufacturer", "model")]
    _fields_ += [("attributes", wintypes.DWORD * 2), ("intent", wintypes.DWORD),
                 ("creator", wintypes.DWORD), ("device_class", wintypes.DWORD)]


class ColorAlignment(ct.Structure):
    _fields_ = [("reserved1", wintypes.DWORD), ("reserved2", ct.c_void_p)]


class Color(ct.Union):
    _fields_ = [("words", ct.c_uint16 * 4), ("alignment", ColorAlignment)]


def checked(value, operation):
    if not value:
        raise OSError(f"{operation} failed (Windows error {ct.get_last_error()})")
    return value


def windows_icm():
    api = ct.WinDLL("mscms", use_last_error=True, winmode=0x800)  # System32
    unsigned, pointer, boolean = wintypes.DWORD, ct.c_void_p, wintypes.BOOL
    size_pointer = ct.POINTER(unsigned)
    api.GetColorDirectoryW.argtypes = [ct.c_wchar_p, ct.c_wchar_p, size_pointer]
    api.GetStandardColorSpaceProfileW.argtypes = [ct.c_wchar_p, unsigned, ct.c_wchar_p, size_pointer]
    api.EnumColorProfilesW.argtypes = [ct.c_wchar_p, ct.POINTER(ProfileCriteria), pointer, size_pointer, size_pointer]
    api.OpenColorProfileW.argtypes = [ct.POINTER(Profile), unsigned, unsigned, unsigned]
    api.OpenColorProfileW.restype = pointer
    api.CreateMultiProfileTransform.argtypes = [ct.POINTER(pointer), unsigned, size_pointer, unsigned, unsigned, unsigned]
    api.CreateMultiProfileTransform.restype = pointer
    api.CloseColorProfile.argtypes = api.DeleteColorTransform.argtypes = [pointer]
    api.TranslateColors.argtypes = [pointer, ct.POINTER(Color), unsigned, unsigned, ct.POINTER(Color), unsigned]
    api.TranslateBitmapBits.argtypes = [pointer, pointer, unsigned, unsigned, unsigned, unsigned,
                                        pointer, unsigned, unsigned, pointer, ct.c_ssize_t]
    for function in (api.GetColorDirectoryW, api.GetStandardColorSpaceProfileW, api.EnumColorProfilesW,
                     api.CloseColorProfile, api.DeleteColorTransform, api.TranslateColors, api.TranslateBitmapBits):
        function.restype = boolean
    return api


def windows_string(function, *args):
    size = wintypes.DWORD()
    function(*args, None, ct.byref(size))
    checked(size.value, function.__name__)
    # Some Win32 APIs count characters rather than bytes.
    buffer = ct.create_unicode_buffer(size.value)
    checked(function(*args, buffer, ct.byref(size)), function.__name__)
    return buffer.value


def installed_profiles(api, cmyk_name):
    directory = Path(windows_string(api.GetColorDirectoryW, None))
    criteria = ProfileCriteria()
    criteria.size = ct.sizeof(criteria)
    criteria.version = ENUM_TYPE_VERSION
    criteria.fields = ET_DATACOLORSPACE
    criteria.color_space = int.from_bytes(b"CMYK", "big")
    size, count = wintypes.DWORD(), wintypes.DWORD()
    args = (None, ct.byref(criteria))
    api.EnumColorProfilesW(*args, None, ct.byref(size), ct.byref(count))
    if not size.value:
        raise ValueError("Windows did not enumerate any installed CMYK profiles")
    buffer = ct.create_string_buffer(size.value)
    checked(api.EnumColorProfilesW(*args, buffer, ct.byref(size), ct.byref(count)), "EnumColorProfilesW")
    names = buffer.raw[:size.value].decode("utf-16-le").rstrip("\0").split("\0")
    if len(names) != count.value:
        raise ValueError("Unexpected installed-profile list from Windows")
    # Enumeration can also return installed WCS XML profiles for this query.
    profiles = {directory / name for name in names if Path(name).suffix.lower() in (".icc", ".icm")}
    if cmyk_name is not None:
        profiles = {path for path in profiles if path.name.casefold() == cmyk_name.casefold()}
    if len(profiles) != 1:
        raise ValueError("Select one installed CMYK profile with --cmyk-profile BASENAME")
    srgb = windows_string(api.GetStandardColorSpaceProfileW, None, LCS_SRGB)
    return profiles.pop(), directory / srgb


@contextmanager
def transform(api, profiles):
    with ExitStack() as stack:
        handles = []
        buffers = []
        for source in profiles:
            if isinstance(source, bytes):
                kind, buffer = PROFILE_MEMBUFFER, ct.create_string_buffer(source, len(source))
            else:
                kind, buffer = PROFILE_FILENAME, ct.create_unicode_buffer(str(source))
            buffers.append(buffer)
            spec = Profile(kind, ct.cast(buffer, ct.c_void_p), ct.sizeof(buffer))
            handle = checked(api.OpenColorProfileW(ct.byref(spec), PROFILE_READ, FILE_SHARE_READ, OPEN_EXISTING),
                             "OpenColorProfileW")
            stack.callback(api.CloseColorProfile, handle)
            handles.append(handle)
        profiles_array = (ct.c_void_p * len(handles))(*handles)
        intents = (wintypes.DWORD * 1)(INTENT_PERCEPTUAL)
        handle = checked(api.CreateMultiProfileTransform(profiles_array, len(handles), intents, len(intents),
                                                         BEST_MODE, CMM_FROM_PROFILE),
                         "CreateMultiProfileTransform")
        stack.callback(api.DeleteColorTransform, handle)
        yield handle


def read_words(api, handle, points):
    points = iter(points)
    while batch := list(islice(points, 8192)):
        inputs, outputs = (Color * len(batch))(), (Color * len(batch))()
        for color, coords in zip(inputs, batch):
            color.words[:] = coords
        checked(api.TranslateColors(handle, inputs, len(batch), COLOR_CMYK, outputs, COLOR_RGB),
                "TranslateColors")
        yield from (tuple(color.words[:3]) for color in outputs)


def read_rgb8(api, handle, samples):
    for start in range(0, len(samples), 4096):
        batch = samples[start:start + 4096]
        # The DWORD format uses the least-significant byte for K on this route.
        source = b"".join(bytes(point[::-1]) for point in batch)
        target = ct.create_string_buffer(len(source))
        checked(api.TranslateBitmapBits(handle, source, BM_CMYKQUADS, len(batch), 1, len(source), target,
                                        BM_xBGRQUADS, len(source), None, 0), "TranslateBitmapBits")
        yield from struct.iter_unpack("3Bx", target.raw)


def ramp(code):
    if code <= 224:
        return max(0, code * 256 - 1)
    return 57343 + (code - 224) * 8192 // 31


def q12(code):
    return ((ramp(code) * 65536 // WORD_MAX) * 15) // 16


def knot_nominals():
    levels = [15 * ramp(code) for code in range(256)]
    yield 0
    for i in range(1, 15):
        wanted = i * WORD_MAX
        right = bisect_left(levels, wanted)
        span = levels[right] - levels[right - 1]
        yield round(Fraction((right - 1) * 257) + Fraction((wanted - levels[right - 1]) * 257, span))
    yield WORD_MAX


def word_bytes(values):
    return b"".join(struct.pack(">3H", *row) for row in values)


def description(text):
    text = text.encode("ascii") + b"\0"
    return b"desc" + bytes(4) + struct.pack(">I", len(text)) + text + bytes(78)


def synthetic_link(rows):
    """Construct an in-memory device link from our own ramps and sample controls."""
    input_ramp = struct.pack(">256H", *(ramp(v) for v in range(256)))
    output_ramp = struct.pack(">1024H", *((1048559 * j + 8176) // 16368 for j in range(1024)))
    lut = b"mft2" + bytes(4) + bytes((4, 3, GRID, 0))
    lut += struct.pack(">9i2H", 65536, 0, 0, 0, 65536, 0, 0, 0, 65536, 256, 1024)
    lut += input_ramp * 4 + word_bytes(rows) + output_ramp * 3
    sequence = b"pseq" + bytes(4) + struct.pack(">I", 1) + bytes(20) + description("R") * 2
    tags = {
        b"desc": description("Analytical light calibration"),
        b"cprt": b"text" + bytes(4) + b"Original diagnostic calibration.\0",
        b"wtpt": b"XYZ " + bytes(4) + struct.pack(">3i", *D50),
        b"A2B0": lut,
        b"pseq": sequence,
    }
    offset = 132 + 12 * len(tags)
    directory, payload = bytearray(struct.pack(">I", len(tags))), bytearray()
    for tag, data in tags.items():
        directory.extend(tag + struct.pack(">2I", offset + len(payload), len(data)))
        payload.extend(data + bytes(-len(data) % 4))
    header = bytearray(128)
    struct.pack_into(">I", header, 0, offset + len(payload))
    header[8:24] = b"\x02\x10\x00\x00linkCMYKRGB "
    struct.pack_into(">6H", header, 24, 2000, 1, 1, 0, 0, 0)
    header[36:40] = b"acsp"
    struct.pack_into(">3i", header, 68, *D50)
    return bytes(header + directory + payload)


def measure_knots(api):
    rows = ((WORD_MAX * (c % 2), WORD_MAX * (1 - c % 2), 1024 + c * 4096)
            for c in range(GRID) for _ in range(GRID ** 3))
    with transform(api, (synthetic_link(rows),)) as control:
        response = list(read_words(api, control, ((v, 0, 0, 0) for v in range(NODE_COUNT))))
    knots = []
    for i, nominal in enumerate(knot_nominals()):
        vicinity = range(max(0, nominal - 64), min(NODE_COUNT, nominal + 65))
        sign = -1 if i % 2 else 1
        knots.append(min(vicinity, key=lambda v: sign * response[v][0]))
    if knots != sorted(set(knots)) or knots[0] != 0 or knots[-1] != WORD_MAX:
        raise ValueError("Synthetic ramp did not yield the expected knot geometry")
    return knots


def optical_intervals(api, target, knots):
    points = list(product(knots, repeat=4))
    rows = [(i, (i * 30949 + 713) & WORD_MAX, WORD_MAX - i) for i in range(NODE_COUNT)]
    with transform(api, (synthetic_link(rows),)) as control:
        response = list(read_words(api, control, points))
    scalar = [rgb[0] for rgb in response]
    if any(a > b for a, b in zip(scalar, scalar[1:])):
        raise ValueError("Synthetic WORD response is not monotone")
    if any(any(word != scalar[index] for word, index in zip(rgb, known))
           for rgb, known in zip(response, rows)):
        raise ValueError("The three synthetic WORD permutations disagree")
    inverse = {word: (bisect_left(scalar, word), bisect_right(scalar, word) - 1) for word in set(scalar)}
    low, high = [], []
    for rgb in read_words(api, target, points):
        if any(word not in inverse for word in rgb):
            raise ValueError("Installed transform returned a WORD outside the optical calibration")
        intervals = [inverse[word] for word in rgb]
        low.append([lower for lower, _ in intervals])
        high.append([upper for _, upper in intervals])
    return low, high, max(upper - lower for lower, upper in inverse.values())


def ambiguous(low, high):
    return [(node, channel) for node, (left, right) in enumerate(zip(low, high))
            for channel, (lower, upper) in enumerate(zip(left, right)) if lower != upper]


def edge_cases(knots, low, high, distances):
    by_point = {}
    for node, channel in ambiguous(low, high):
        coord = tuple((node // stride) % GRID for stride in STRIDES)
        origin = tuple(knots[i] for i in coord)
        for axis, stride in enumerate(STRIDES):
            for sign in (-1, 1):
                neighbor = coord[axis] + sign
                if not 0 <= neighbor < GRID:
                    continue
                peer = node + sign * stride
                if low[peer][channel] != high[peer][channel]:
                    continue
                for distance in distances:
                    if distance < abs(knots[neighbor] - origin[axis]):
                        word = origin[axis] + sign * distance
                        point = origin[:axis] + (word,) + origin[axis + 1:]
                        by_point.setdefault(point, []).append((node, channel))
    return by_point


def refine_edges(api, target, knots, low, high):
    rounds = []
    for distances in EDGE_DISTANCES:
        by_point = edge_cases(knots, low, high, distances)
        points = sorted(by_point)
        captures = [list(read_words(api, target, points))]
        for limits in (low, high):
            with transform(api, (synthetic_link(limits),)) as control:
                captures.append(list(read_words(api, control, points)))
        decisions = {}
        for point, actual, left, right in zip(points, *captures):
            for node, channel in by_point[point]:
                got, lower, upper = actual[channel], left[channel], right[channel]
                if got not in (lower, upper):
                    raise ValueError("An edge observation fell outside both synthetic controls")
                if lower != upper:
                    high_choice = got == upper
                    if decisions.setdefault((node, channel), high_choice) != high_choice:
                        raise ValueError("Conflicting synthetic edge observations")
        for (node, channel), high_choice in decisions.items():
            if high_choice:
                low[node][channel] = high[node][channel]
            else:
                high[node][channel] = low[node][channel]
        rounds.append({"colors": len(points), "channels": sum(map(len, by_point.values())),
                       "resolved_low": len(decisions) - sum(decisions.values()),
                       "resolved_high": sum(decisions.values()), "remaining": len(ambiguous(low, high))})
    return rounds


def simplex_vertices(base, order):
    return tuple(accumulate((STRIDES[axis] for axis in order), initial=base))


def ordered_fractions(order, fractions, prefix=()):
    i = len(prefix)
    if i == len(order):
        yield prefix
        return
    axis = order[i]
    available = fractions[axis]
    end = len(available)
    if i:
        # The lower-numbered axis comes first when fractions tie.
        bisect = bisect_right if order[i - 1] < axis else bisect_left
        end = bisect(available, prefix[-1])
    for value in available[:end]:
        yield from ordered_fractions(order, fractions, prefix + (value,))


def prove_rgb8_equivalence(low, high):
    """Bound every residual choice with the two endpoint interpolations."""
    unknown = ambiguous(low, high)
    if any(channel != 0 or (low[node][0], high[node][0]) != (0, 1) for node, channel in unknown):
        raise ValueError("Unexpected residual WORD interval")
    minima, maxima = [rgb[0] for rgb in low], [rgb[0] for rgb in high]
    unknown_nodes = {node for node, _ in unknown}
    cell_fractions = [[] for _ in range(GRID - 1)]
    for code in range(256):
        cell = min(q12(code) // UNIT, GRID - 2)
        cell_fractions[cell].append(q12(code) - cell * UNIT)
    neighbors = tuple(sum(offset) for offset in product(*((0, stride) for stride in STRIDES)))
    orders = tuple(permutations(range(4)))
    affected_cells = shaded_cells = tested_simplexes = tested_points = 0
    for cell in product(range(GRID - 1), repeat=4):
        base = sum(value * stride for value, stride in zip(cell, STRIDES))
        corners = tuple(base + step for step in neighbors)
        if unknown_nodes.isdisjoint(corners):
            continue
        affected_cells += 1
        if min(minima[node] for node in corners) >> 8 == max(maxima[node] for node in corners) >> 8:
            shaded_cells += 1
            continue
        fractions = tuple(cell_fractions[value] for value in cell)
        for order in orders:
            vertices = simplex_vertices(base, order)
            if unknown_nodes.isdisjoint(vertices):
                continue
            lower, upper = zip(*((minima[node], maxima[node]) for node in vertices))
            if min(lower) >> 8 == max(upper) >> 8:
                continue
            tested_simplexes += 1
            for f0, f1, f2, f3 in ordered_fractions(order, fractions):
                # Nonnegative weights make the two sums bounds for every
                # possible choice of WORDs within the vertex intervals.
                weights = (UNIT - f0, f0 - f1, f1 - f2, f2 - f3, f3)
                lower_sum = sum(w * v for w, v in zip(weights, lower))
                upper_sum = sum(w * v for w, v in zip(weights, upper))
                if lower_sum >> BYTE_SHIFT != upper_sum >> BYTE_SHIFT:
                    raise ValueError(f"Residual WORD choice changes RGB8 in cell {cell}, order {order}")
                tested_points += 1
    return {"residual_red_intervals": len(unknown), "affected_cells": affected_cells,
            "cells_bounded_by_vertex_range": shaded_cells, "simplexes_checked": tested_simplexes,
            "discrete_points_checked": tested_points}


def predict_rgb8(nodes, point):
    axes = tuple(q12(code) for code in point)
    cells = tuple(min(value // UNIT, GRID - 2) for value in axes)
    fractions = tuple(value - cell * UNIT for value, cell in zip(axes, cells))
    order = sorted(range(4), key=lambda axis: -fractions[axis])
    base = sum(cell * stride for cell, stride in zip(cells, STRIDES))
    corners = simplex_vertices(base, order)
    f0, f1, f2, f3 = (fractions[axis] for axis in order)
    weights = (UNIT - f0, f0 - f1, f1 - f2, f2 - f3, f3)
    return tuple(sum(weight * nodes[node][channel] for weight, node in zip(weights, corners)) >> BYTE_SHIFT
                 for channel in range(3))


def validate_rgb8(api, target, nodes):
    # Reserve colors independently of the knot and edge measurements.
    data = Random(20261204119).randbytes(65536 * 4)
    samples = list(struct.iter_unpack("4B", data))
    samples.extend(product(range(0, 256, 17), repeat=4))
    differences = sum(predict_rgb8(nodes, point) != observed
                      for point, observed in zip(samples, read_rgb8(api, target, samples), strict=True))
    if differences:
        raise ValueError(f"RGB8 holdout differed in {differences} of {len(samples)} colors")
    return len(samples)


def calibrate(cmyk_name):
    api = windows_icm()
    profiles = installed_profiles(api, cmyk_name)
    knots = measure_knots(api)
    with transform(api, profiles) as target:
        low, high, width = optical_intervals(api, target, knots)
        report = {"knot_colors": NODE_COUNT, "optical_ambiguities": len(ambiguous(low, high)),
                  "max_word_interval_width": width}
        report["edge_rounds"] = refine_edges(api, target, knots, low, high)
        report["rgb8_equivalence"] = prove_rgb8_equivalence(low, high)
        report["rgb8_holdout_colors"] = validate_rgb8(api, target, low)
    return word_bytes(low), report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new file for measured big-endian RGB WORDs")
    parser.add_argument("--cmyk-profile", metavar="BASENAME", help="select one profile from the installed CMYK profiles")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("this maintenance tool requires Windows")
    if args.out.exists():
        parser.error("--out must be a new file")
    try:
        data, report = calibrate(args.cmyk_profile)
        report.update(bytes=len(data), sha256=sha256(data).hexdigest())
        print(json.dumps(report, indent=2), flush=True)
        if report["sha256"] != EXPECTED_SHA256 or len(data) != NODE_COUNT * 6:
            raise ValueError("This Windows transform did not reproduce the reference calibration")
        with args.out.open("xb") as output:
            output.write(data)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Calibration failed: {error}\n")


if __name__ == "__main__":
    main()
