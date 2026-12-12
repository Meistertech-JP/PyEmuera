"""Decode the initial image of a GIF87a or GIF89a bitmap."""
import struct

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024


def _blocks(raw, position):
    data = bytearray()
    while position < len(raw):
        length = raw[position]
        position += 1
        if length == 0:
            return data, position
        if position + length > len(raw):
            break
        data.extend(raw[position:position + length])
        position += length
    raise ValueError("Incomplete GIF data blocks")


def _indices(data, initial_width, expected):
    if not 2 <= initial_width <= 8:
        raise ValueError("Invalid GIF LZW code size")
    reset = 1 << initial_width
    stop = reset + 1
    primary = [bytes((value,)) for value in range(reset)] + [b"", b""]
    lookup = primary.copy()
    size = initial_width + 1
    previous = b""
    offset = 0
    value = bits = 0
    decoded = bytearray()
    while True:
        while bits < size:
            if offset >= len(data):
                raise ValueError("Incomplete GIF image data")
            value |= data[offset] << bits
            offset += 1
            bits += 8
        code = value & ((1 << size) - 1)
        value >>= size
        bits -= size
        if code == reset:
            lookup = primary.copy()
            size = initial_width + 1
            previous = b""
            continue
        if code == stop:
            if len(decoded) != expected:
                raise ValueError("GIF pixel count differs from its image size")
            return decoded
        if code < len(lookup):
            entry = lookup[code]
        elif code == len(lookup) and previous:
            entry = previous + previous[:1]
        else:
            raise ValueError("Invalid GIF LZW reference")
        if len(decoded) + len(entry) > expected:
            raise ValueError("Too many GIF pixels")
        decoded.extend(entry)
        if previous and len(lookup) < 4096:
            lookup.append(previous + entry[:1])
            if size < 12 and len(lookup) == 1 << size:
                size += 1
        previous = entry


def _palette(raw, position, flags):
    if not flags & 128:
        return (), position
    size = 3 * (2 << (flags & 7))
    end = position + size
    if end > len(raw):
        raise ValueError("Incomplete GIF color table")
    return tuple(raw[i:i + 3] for i in range(position, end, 3)), end


def decode_gif(raw):
    if raw[:6] not in (b"GIF87a", b"GIF89a") or len(raw) < 13:
        raise ValueError("Invalid GIF header")
    width, height, flags, background, _ = struct.unpack_from("<HHBBB", raw, 6)
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError("Unsupported GIF dimensions")
    palette, position = _palette(raw, 13, flags)
    transparent = None
    while position < len(raw):
        kind = raw[position]
        position += 1
        if kind == 0x21 and position < len(raw):
            extension = raw[position]
            contents, position = _blocks(raw, position + 1)
            if extension == 0xf9:
                if len(contents) != 4:
                    raise ValueError("Invalid GIF graphics control")
                transparent = contents[3] if contents[0] & 1 else None
            continue
        if kind != 0x2c or position + 9 > len(raw):
            raise ValueError("GIF contains no decodable image")
        left, top, columns, rows, flags = struct.unpack_from("<HHHHB", raw, position)
        if not columns or not rows or left + columns > width or top + rows > height:
            raise ValueError("Invalid GIF image rectangle")
        local, position = _palette(raw, position + 9, flags)
        colors = local or palette
        if not colors or position >= len(raw):
            raise ValueError("GIF image has no color table or pixel data")
        initial = raw[position]
        compressed, _ = _blocks(raw, position + 1)
        if max(columns, rows) * min(columns, rows) > MAX_PIXELS:
            raise ValueError("GIF image exceeds the pixel budget")
        indices = _indices(compressed, initial, columns * rows)
        entries = tuple(color + bytes((0 if i == transparent else 255,))
                        for i, color in enumerate(colors))
        fill = palette[background] + b"\xff" if background < len(palette) and transparent is None else b"\0" * 4
        rgba = bytearray(fill * (width * height))
        order = (row for start, step in ((0, 8), (4, 8), (2, 4), (1, 2))
                 for row in range(start, rows, step)) if flags & 64 else range(rows)
        for index, y in enumerate(order):
            start = 4 * ((top + y) * width + left)
            try:
                layer = b"".join(entries[i] for i in indices[index * columns:(index + 1) * columns])
            except IndexError:
                raise ValueError("GIF palette index outside color table") from None
            rgba[start:start + 4 * columns] = layer
        return width, height, rgba
    raise ValueError("Missing GIF image")
