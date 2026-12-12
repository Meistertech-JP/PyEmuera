"""Decode CCITT Modified Huffman, Group 3 and Group 4 TIFF segments."""

from bisect import bisect_right

# ITU-T T.6 / T.4 terminating and makeup codes: (code, bit length, run length).
_WHITE = (
    (0x35, 8, 0), (0x7, 6, 1), (0x7, 4, 2), (0x8, 4, 3), (0xB, 4, 4), (0xC, 4, 5),
    (0xE, 4, 6), (0xF, 4, 7), (0x13, 5, 8), (0x14, 5, 9), (0x7, 5, 10), (0x8, 5, 11),
    (0x8, 6, 12), (0x3, 6, 13), (0x34, 6, 14), (0x35, 6, 15), (0x2A, 6, 16), (0x2B, 6, 17),
    (0x27, 7, 18), (0xC, 7, 19), (0x8, 7, 20), (0x17, 7, 21), (0x3, 7, 22), (0x4, 7, 23),
    (0x28, 7, 24), (0x2B, 7, 25), (0x13, 7, 26), (0x24, 7, 27), (0x18, 7, 28),
    (0x2, 8, 29), (0x3, 8, 30), (0x1A, 8, 31), (0x1B, 8, 32), (0x12, 8, 33), (0x13, 8, 34),
    (0x14, 8, 35), (0x15, 8, 36), (0x16, 8, 37), (0x17, 8, 38), (0x28, 8, 39), (0x29, 8, 40),
    (0x2A, 8, 41), (0x2B, 8, 42), (0x2C, 8, 43), (0x2D, 8, 44), (0x4, 8, 45), (0x5, 8, 46),
    (0xA, 8, 47), (0xB, 8, 48), (0x52, 8, 49), (0x53, 8, 50), (0x54, 8, 51), (0x55, 8, 52),
    (0x24, 8, 53), (0x25, 8, 54), (0x58, 8, 55), (0x59, 8, 56), (0x5A, 8, 57), (0x5B, 8, 58),
    (0x4A, 8, 59), (0x4B, 8, 60), (0x32, 8, 61), (0x33, 8, 62), (0x34, 8, 63),
    (0x1B, 5, 64), (0x12, 5, 128), (0x17, 6, 192), (0x37, 7, 256), (0x36, 8, 320),
    (0x37, 8, 384), (0x64, 8, 448), (0x65, 8, 512), (0x68, 8, 576), (0x67, 8, 640),
    (0xCC, 9, 704), (0xCD, 9, 768), (0xD2, 9, 832), (0xD3, 9, 896), (0xD4, 9, 960),
    (0xD5, 9, 1024), (0xD6, 9, 1088), (0xD7, 9, 1152), (0xD8, 9, 1216), (0xD9, 9, 1280),
    (0xDA, 9, 1344), (0xDB, 9, 1408), (0x98, 9, 1472), (0x99, 9, 1536), (0x9A, 9, 1600),
    (0x18, 6, 1664), (0x9B, 9, 1728),
)
_BLACK = (
    (0x37, 10, 0), (0x2, 3, 1), (0x3, 2, 2), (0x2, 2, 3), (0x3, 3, 4), (0x3, 4, 5),
    (0x2, 4, 6), (0x3, 5, 7), (0x5, 6, 8), (0x4, 6, 9), (0x4, 7, 10), (0x5, 7, 11),
    (0x7, 7, 12), (0x4, 8, 13), (0x7, 8, 14), (0x18, 9, 15), (0x17, 10, 16), (0x18, 10, 17),
    (0x8, 10, 18), (0x67, 11, 19), (0x68, 11, 20), (0x6C, 11, 21), (0x37, 11, 22), (0x28, 11, 23),
    (0x17, 11, 24), (0x18, 11, 25), (0xCA, 12, 26), (0xCB, 12, 27), (0xCC, 12, 28), (0xCD, 12, 29),
    (0x68, 12, 30), (0x69, 12, 31), (0x6A, 12, 32), (0x6B, 12, 33), (0xD2, 12, 34), (0xD3, 12, 35),
    (0xD4, 12, 36), (0xD5, 12, 37), (0xD6, 12, 38), (0xD7, 12, 39), (0x6C, 12, 40), (0x6D, 12, 41),
    (0xDA, 12, 42), (0xDB, 12, 43), (0x54, 12, 44), (0x55, 12, 45), (0x56, 12, 46), (0x57, 12, 47),
    (0x64, 12, 48), (0x65, 12, 49), (0x52, 12, 50), (0x53, 12, 51), (0x24, 12, 52), (0x37, 12, 53),
    (0x38, 12, 54), (0x27, 12, 55), (0x28, 12, 56), (0x58, 12, 57), (0x59, 12, 58), (0x2B, 12, 59),
    (0x2C, 12, 60), (0x5A, 12, 61), (0x66, 12, 62), (0x67, 12, 63),
    (0xF, 10, 64), (0xC8, 12, 128), (0xC9, 12, 192), (0x5B, 12, 256), (0x33, 12, 320),
    (0x34, 12, 384), (0x35, 12, 448), (0x6C, 13, 512), (0x6D, 13, 576), (0x4A, 13, 640),
    (0x4B, 13, 704), (0x4C, 13, 768), (0x4D, 13, 832), (0x72, 13, 896), (0x73, 13, 960),
    (0x74, 13, 1024), (0x75, 13, 1088), (0x76, 13, 1152), (0x77, 13, 1216), (0x52, 13, 1280),
    (0x53, 13, 1344), (0x54, 13, 1408), (0x55, 13, 1472), (0x5A, 13, 1536), (0x5B, 13, 1600),
    (0x64, 13, 1664), (0x65, 13, 1728),
)


_COMMON_MAKEUP = (
    (0x8, 11, 1792), (0xC, 11, 1856), (0xD, 11, 1920), (0x12, 12, 1984),
    (0x13, 12, 2048), (0x14, 12, 2112), (0x15, 12, 2176), (0x16, 12, 2240),
    (0x17, 12, 2304), (0x1C, 12, 2368), (0x1D, 12, 2432), (0x1E, 12, 2496),
    (0x1F, 12, 2560),
)
_WHITE += _COMMON_MAKEUP
_BLACK += _COMMON_MAKEUP


def _codes(entries):
    # Prefix the code with a 1 to retain its length, including leading zeros.
    return {(1 << length) | code: value for code, length, value in entries}


_RUN_CODES = (_codes(_WHITE), _codes(_BLACK))
_PASS = "pass"
_HORIZONTAL = "horizontal"
_EXTENSION = "extension"
_MODES = _codes((
    (0b1, 1, 0), (0b011, 3, 1), (0b010, 3, -1),
    (0b000011, 6, 2), (0b000010, 6, -2), (0b0000011, 7, 3), (0b0000010, 7, -3),
    (0b0001, 4, _PASS), (0b001, 3, _HORIZONTAL),
    (0b0000001, 7, _EXTENSION),
))
_REVERSE_BITS = bytes(int(f"{value:08b}"[::-1], 2) for value in range(256))


class _DamagedRow(ValueError):
    """The segment stopped before a complete CCITT row was decoded."""


class _Bits:
    def __init__(self, data):
        self.data = data
        self.index = 0
        self.limit = len(data) * 8

    def read_bit(self):
        position = self.index
        if position == self.limit:
            raise _DamagedRow("Truncated CCITT data")
        self.index = position + 1
        return (self.data[position // 8] >> (7 - position % 8)) & 1

    def read_code(self, table, max_length):
        code = 1
        for _ in range(max_length):
            code = (code << 1) | self.read_bit()
            value = table.get(code)
            if value is not None:
                return value
        raise _DamagedRow("Invalid CCITT code")

    def read_eol(self):
        start = self.index
        while not self.read_bit():
            pass
        if self.index - start < 12:
            raise _DamagedRow("Missing CCITT Group 3 end-of-line code")

    def align_byte(self):
        self.index = min((self.index + 7) & ~7, self.limit)


def _run(bits, black, remaining):
    total = 0
    while True:
        run = bits.read_code(_RUN_CODES[black], 13)
        total += run
        if total > remaining:
            raise _DamagedRow("CCITT run exceeds its row")
        if run < 64:
            return total


def _row_changes(bits, width, reference):
    changes = []
    # The imaginary starting pixel is white. Starting at -1 also makes a
    # reference change at column 0 visible to the first mode of the row.
    a0 = -1
    black = False
    while a0 < width:
        start = max(a0, 0)
        mode = bits.read_code(_MODES, 7)
        if mode == _EXTENSION:
            raise ValueError("Unsupported CCITT Group 4 extension mode")
        if mode == _HORIZONTAL:
            a1 = start + _run(bits, black, width - start)
            a2 = a1 + _run(bits, not black, width - a1)
            if (a1 == a0 or a1 == a2) and a1 != width:
                raise _DamagedRow("Invalid CCITT Group 4 zero-length run")
            if a2 < width:
                changes.extend((a1, a2))
            elif a1 < width:
                changes.append(a1)
            a0 = a2
            continue

        # b1 is strictly right of a0 and changes to the opposite colour.
        # Even entries enter black, odd entries enter white. A missing
        # reference change is an imaginary change at the right edge.
        index = bisect_right(reference, a0)
        index += (index + black) % 2
        b1 = reference[index] if index < len(reference) else width
        if mode == _PASS:
            b2 = reference[index + 1] if index + 1 < len(reference) else width
            if b2 == width:
                raise _DamagedRow("CCITT Group 4 pass reaches the row edge")
            a0 = b2
        else:
            a1 = min(b1 + mode, width)
            if a1 <= a0 or a1 < 0:
                raise _DamagedRow("CCITT Group 4 vertical change is outside its run")
            if a1 < width:
                changes.append(a1)
            black = not black
            a0 = a1
    return changes


def _huffman_row(bits, width):
    changes = []
    start, black = 0, False
    while start < width:
        count = _run(bits, black, width - start)
        if not count and (start or black):
            raise _DamagedRow("Invalid CCITT zero-length run")
        start += count
        if start < width:
            changes.append(start)
        black = not black
    return changes


def _pack_row(changes, width):
    row = bytearray((width + 7) // 8)
    edges = changes + [width]
    for start, end in zip(edges[::2], edges[1::2]):
        first, left = divmod(start, 8)
        last, right = divmod(end - 1, 8)
        first_mask = 0xff >> left
        last_mask = (0xff << (7 - right)) & 0xff
        if first == last:
            row[first] |= first_mask & last_mask
        else:
            row[first] |= first_mask
            row[first + 1:last] = b"\xff" * (last - first - 1)
            row[last] |= last_mask
    return row


def decode_ccitt(data, width, height, *, compression, fill_order=1, group3_options=0):
    """Return MSB-first TIFF samples, with coding white represented by zero."""
    if not (0 < width <= 8192 and 0 < height <= 8192):
        raise ValueError("CCITT dimensions exceed the supported range")
    if fill_order == 2:
        data = data.translate(_REVERSE_BITS)
    elif fill_order != 1:
        raise ValueError("Unsupported CCITT fill order")
    bits = _Bits(data)
    reference = []
    output = bytearray()
    for row in range(height):
        try:
            if compression == 2:
                reference = _huffman_row(bits, width)
                bits.align_byte()
            elif compression == 3:
                bits.read_eol()
                one_dimensional = not (group3_options & 1) or bits.read_bit()
                reference = _huffman_row(bits, width) if one_dimensional else _row_changes(bits, width, reference)
            else:
                reference = _row_changes(bits, width, reference)
        except _DamagedRow:
            # Emuera retains completed rows and leaves the rest of this segment
            # at TIFF sample 1. The next strip or tile starts independently.
            output.extend(b"\xff" * (((width + 7) // 8) * (height - row)))
            break
        output.extend(_pack_row(reference, width))
    # Emuera reads the declared rows even when the end marker is missing, truncated,
    # or followed by nonzero bits. The reader still bounds every row to this segment.
    return bytes(output)
