"""Portable Adam7 and high-bit-depth PNG pixel expansion.

The regular non-interlaced 8-bit path remains in raster_stdlib. This decoder
receives the already CRC-checked PNG chunks from that path.
"""
import struct
import zlib

ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _expand_row(row, previous, byte_width, method):
    if method == 0:
        return
    if method not in (1, 2, 3, 4):
        raise ValueError("Unknown PNG filter")
    for index, delta in enumerate(row):
        left = row[index - byte_width] if index >= byte_width else 0
        above = previous[index]
        diagonal = previous[index - byte_width] if index >= byte_width else 0
        if method == 1:
            predictor = left
        elif method == 2:
            predictor = above
        elif method == 3:
            predictor = (left + above) // 2
        else:
            estimate = left + above - diagonal
            predictor = min((left, above, diagonal), key=lambda sample: abs(estimate - sample))
        row[index] = (delta + predictor) & 255


def _samples(row, depth):
    if depth == 16:
        for (sample,) in struct.iter_unpack(">H", row):
            yield sample
    elif depth == 8:
        yield from row
    else:
        mask = (1 << depth) - 1
        for byte in row:
            for shift in range(8 - depth, -1, -depth):
                yield (byte >> shift) & mask


def decode_png_extra(width, height, depth, color, interlace, palette, transparency, compressed):
    if interlace not in (0, 1) or depth not in DEPTHS.get(color, ()):
        raise ValueError("Unsupported PNG colour type, bit depth or interlace")
    channels = CHANNELS[color]
    bpp = max((depth * channels + 7) // 8, 1)
    passes = []
    for x, y, dx, dy in ADAM7 if interlace else ((0, 0, 1, 1),):
        if x >= width or y >= height:
            continue
        columns = (width - x + dx - 1) // dx
        rows = (height - y + dy - 1) // dy
        stride = (columns * depth * channels + 7) // 8
        passes.append((x, y, dx, dy, columns, rows, stride))
    expected = sum(rows * (stride + 1) for _, _, _, _, _, rows, stride in passes)
    try:
        inflater = zlib.decompressobj()
        scanlines = inflater.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError("Invalid PNG compressed data") from exc
    if len(scanlines) != expected or not inflater.eof or inflater.unused_data:
        raise ValueError("Invalid PNG decompressed length")

    key, entries = (), ()
    if color == 3:
        if not palette or len(palette) % 3 or len(palette) > 3 * (1 << depth):
            raise ValueError("Invalid PNG palette")
        if transparency is None:
            transparency = b""
        if len(transparency) > len(palette) // 3:
            raise ValueError("Invalid PNG palette transparency")
        alphas = transparency.ljust(len(palette) // 3, b"\xff")
        entries = tuple(palette[i:i + 3] + bytes((alphas[i//3],)) for i in range(0, len(palette), 3))
    elif transparency is not None:
        if color not in (0, 2) or len(transparency) != 2 * channels:
            raise ValueError("Invalid PNG color transparency")
        key = struct.unpack(">" + "H" * channels, transparency)

    maximum = (1 << depth) - 1
    def byte(sample):
        return sample >> 8 if depth == 16 else sample * 255 // maximum

    rgba = bytearray(width * height * 4)
    offset = 0
    for x, y, dx, dy, columns, rows, stride in passes:
        previous = b"\0" * stride
        for row_index in range(rows):
            row = bytearray(scanlines[offset + 1:offset + stride + 1])
            _expand_row(row, previous, bpp, scanlines[offset])
            previous = row
            offset += stride + 1
            samples = _samples(row, depth)
            dest = ((y + row_index * dy) * width + x) * 4
            for _ in range(columns):
                if color == 3:
                    entry = next(samples)
                    if entry >= len(entries):
                        raise ValueError("PNG palette index out of bounds")
                    rgba[dest:dest + 4] = entries[entry]
                else:
                    values = tuple(next(samples) for _ in range(channels))
                    alpha = byte(values[-1]) if color in (4, 6) else 0 if key == values else 255
                    red, green, blue = (values[0],) * 3 if color in (0, 4) else values[:3]
                    rgba[dest:dest + 4] = bytes((byte(red), byte(green), byte(blue), alpha))
                dest += dx * 4
    return rgba
