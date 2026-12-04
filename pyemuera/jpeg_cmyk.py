"""Convert decoded CMYK ink bytes with the independently calibrated RGB grid."""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from struct import Struct


_GRID = 16
_UNIT = 4096
_STRIDES = (4096, 256, 16, 1)
_TRIPLE = Struct('>3H')
_GRID_BYTES = _GRID ** 4 * _TRIPLE.size
_RESOURCE = 'cmyk-optical-rgb16be.bin'
_GRID_SHA256 = 'accff6eeb6718a3f898fb86ca84617203df514a86a9fc739c3243b6a302b27bb'


def _axis_position(ink):
    if ink <= 224:
        word = max(0, 256 * ink - 1)
    else:
        word = 57343 + (ink - 224) * 8192 // 31
    coordinate = (word * 65536 // 65535) * 15 // 16
    cell = min(coordinate // _UNIT, _GRID - 2)
    return cell, coordinate - cell * _UNIT


_AXIS = tuple(_axis_position(ink) for ink in range(256))


@lru_cache(maxsize=1)
def _load_grid():
    raw = files('pyemuera').joinpath('resources', _RESOURCE).read_bytes()
    if len(raw) != _GRID_BYTES:
        raise ValueError('Invalid CMYK display calibration size')
    if sha256(raw).hexdigest() != _GRID_SHA256:
        raise ValueError('Invalid CMYK display calibration checksum')
    return raw


def _interpolate(raw, inks):
    positions = [_AXIS[ink] for ink in inks]
    vertex = sum(cell * stride for (cell, _), stride in zip(positions, _STRIDES))
    offsets = sorted(((fraction, stride) for (_, fraction), stride in zip(positions, _STRIDES)),
                     reverse=True)
    previous = _TRIPLE.unpack_from(raw, vertex * _TRIPLE.size)
    sums = [value * _UNIT for value in previous]
    # Descending fractions form a four-dimensional simplex. Accumulate
    # edge contributions at full precision and reduce only the final sum.
    for fraction, stride in offsets:
        if fraction == 0:
            break
        vertex += stride
        current = _TRIPLE.unpack_from(raw, vertex * _TRIPLE.size)
        for channel, value in enumerate(current):
            sums[channel] += fraction * (value - previous[channel])
        previous = current
    return tuple(total >> 20 for total in sums)


@lru_cache(maxsize=16384)
def cmyk_to_srgb(cyan, magenta, yellow, black):
    """Map straight 8-bit CMYK to its three 8-bit display channels."""
    return _interpolate(_load_grid(), (cyan, magenta, yellow, black))
