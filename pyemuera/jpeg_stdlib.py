"""Decode eight-bit Huffman JPEG images into straight RGBA."""

from array import array
from dataclasses import dataclass
from math import cos, floor, pi, sqrt

from .jpeg_idct import inverse_dct

ZIGZAG = (
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
)
MAX_SIDE = 8192
MAX_STORAGE = 128 * 1024 * 1024
KERNEL = tuple(tuple(cos((2 * x + 1) * k * pi / 16) / (2 * sqrt(2) if k == 0 else 2)
                     for k in range(8)) for x in range(8))


def _ceil(value, block):
    return (value + block - 1) // block


def _clip(sample):
    return min(255, max(0, sample))


def _u16(data, position):
    if position + 2 > len(data):
        raise ValueError("Truncated JPEG segment")
    return data[position] * 256 + data[position + 1]


class _Entropy:
    def __init__(self, data, position):
        self.data = data
        self.position = position
        self.bits = 0
        self.value = 0

    def read(self, bits):
        while self.bits < bits:
            if self.position >= len(self.data):
                raise ValueError("Truncated JPEG scan")
            value = self.data[self.position]
            self.position += 1
            if value == 255:
                if self.position >= len(self.data) or self.data[self.position] != 0:
                    raise ValueError("Premature JPEG marker inside scan")
                self.position += 1
            self.value = (self.value << 8) | value
            self.bits += 8
        self.bits -= bits
        value = self.value >> self.bits
        self.value &= (1 << self.bits) - 1
        return value

    def signed(self, bits):
        if not bits:
            return 0
        value = self.read(bits)
        return value if value >= 1 << (bits - 1) else value - (1 << bits) + 1

    def symbol(self, table):
        code = 1
        for _ in range(16):
            code = (code << 1) | self.read(1)
            if code in table:
                return table[code]
        raise ValueError("Invalid JPEG Huffman code")

    def restart(self, number):
        code, self.position = _marker(self.data, self.position)
        if code != 0xd0 + number:
            raise ValueError("Invalid JPEG restart sequence")
        self.bits = self.value = 0


def _marker(data, index):
    if index >= len(data) or data[index] != 255:
        raise ValueError("Expected a JPEG marker")
    while index < len(data) and data[index] == 255:
        index += 1
    if index >= len(data) or not data[index]:
        raise ValueError("Invalid JPEG marker")
    return data[index], index + 1


@dataclass
class _Component:
    across: int
    down: int
    quant: int
    width: int = 0
    height: int = 0
    stride: int = 0
    coefficients: array | None = None
    qtable: tuple | None = None
    predictor: int = 0
    samples: bytearray | None = None


class _Decoder:
    def __init__(self, data):
        self.data = data
        self.quant = {}
        self.huffman = {}
        self.components = {}
        self.progressive = False
        self.jfif = False
        self.adobe = None
        self.interval = 0

    def frame(self, marker, data):
        if self.components or len(data) < 6 or data[0] != 8:
            raise ValueError("Unsupported JPEG sample precision or frame count")
        self.height, self.width, count = _u16(data, 1), _u16(data, 3), data[5]
        self.progressive = marker == 0xc2
        if not (0 < self.width <= MAX_SIDE and 0 < self.height <= MAX_SIDE and
                self.width * self.height * 4 <= MAX_STORAGE and count in (1, 3, 4) and
                len(data) == 6 + 3 * count):
            raise ValueError("Unsupported JPEG dimensions or components")
        for i in range(6, len(data), 3):
            ident, factor, quant = data[i:i + 3]
            across, down = divmod(factor, 16)
            if ident in self.components or not (1 <= across <= 4 and 1 <= down <= 4 and quant < 4):
                raise ValueError("Invalid JPEG frame component")
            self.components[ident] = _Component(across, down, quant)
        self.max_x = max(comp.across for comp in self.components.values())
        self.max_y = max(comp.down for comp in self.components.values())
        self.mcu_x = _ceil(self.width, 8 * self.max_x)
        self.mcu_y = _ceil(self.height, 8 * self.max_y)
        if self.mcu_x * self.mcu_y * 128 * sum(c.across * c.down for c in self.components.values()) > MAX_STORAGE:
            raise ValueError("JPEG coefficient storage exceeds the image budget")
        for comp in self.components.values():
            comp.width = _ceil(self.width * comp.across, self.max_x)
            comp.height = _ceil(self.height * comp.down, self.max_y)
            comp.stride = self.mcu_x * comp.across
            comp.coefficients = array('h', (0,)) * (64 * comp.stride * self.mcu_y * comp.down)

    def quantization(self, data):
        pos = 0
        while pos < len(data):
            precision, ident = divmod(data[pos], 16)
            size = 64 * (precision + 1)
            if precision > 1 or ident > 3 or pos + 1 + size > len(data):
                raise ValueError("Invalid JPEG quantization table")
            payload = data[pos + 1:pos + 1 + size]
            zigzag = payload if precision == 0 else tuple(_u16(payload, j) for j in range(0, size, 2))
            if not all(zigzag):
                raise ValueError("Zero JPEG quantization coefficient")
            table = [0] * 64
            for index, value in zip(ZIGZAG, zigzag):
                table[index] = value
            self.quant[ident] = tuple(table)
            pos += 1 + size

    def tables(self, data):
        pos = 0
        while pos < len(data):
            table_id = data[pos]
            counts = data[pos + 1:pos + 17]
            pos += 17
            end = pos + sum(counts)
            if (table_id not in (0, 1, 2, 3, 16, 17, 18, 19) or len(counts) != 16 or
                    end > len(data) or not 0 < end - pos <= 256):
                raise ValueError("Invalid JPEG Huffman table")
            table = {}
            code = 1
            for width, count in enumerate(counts, start=1):
                code <<= 1
                if code + count > 1 << (width + 1):
                    raise ValueError("Oversubscribed JPEG Huffman table")
                for _ in range(count):
                    table[code] = data[pos]
                    code += 1
                    pos += 1
            self.huffman[table_id] = table

    def scan(self, data, pos):
        if not data or len(data) != 4 + 2 * data[0] or not 1 <= data[0] <= len(self.components):
            raise ValueError("Invalid JPEG scan header")
        first, last, approx = data[-3:]
        high, low = divmod(approx, 16)
        if (not 0 <= first <= last <= 63 or high > 13 or low > 13 or
                (self.progressive and (first == 0 and last != 0 or first > 0 and data[0] != 1 or
                                       high and high != low + 1)) or
                (not self.progressive and (first, last, approx) != (0, 63, 0))):
            raise ValueError("Invalid JPEG scan progression")
        selectors = []
        for i in range(1, len(data) - 3, 2):
            key, tables = data[i:i + 2]
            dc, ac = divmod(tables, 16)
            try:
                comp = self.components[key]
                if comp.qtable is None:
                    comp.qtable = self.quant[comp.quant]
                comp.predictor = 0
                dc_table = self.huffman[dc] if first == 0 and high == 0 else None
                ac_table = self.huffman[16 + ac] if last > 0 else None
            except KeyError:
                raise ValueError("JPEG scan uses an undefined table or component") from None
            selectors.append((comp, dc_table, ac_table))
        if len({id(comp) for comp, _, _ in selectors}) != len(selectors):
            raise ValueError("Duplicate JPEG scan component")
        single = len(selectors) == 1
        prim = selectors[0][0]
        cols = _ceil(prim.width, 8) if single else self.mcu_x
        rows = _ceil(prim.height, 8) if single else self.mcu_y
        stream = _Entropy(self.data, pos)
        eob = 0
        restarts = 0
        for my in range(rows):
            for mx in range(cols):
                if self.interval and (mcu := my * cols + mx) and mcu % self.interval == 0:
                    stream.restart(restarts % 8)
                    restarts += 1
                    eob = 0
                    for comp, _, _ in selectors:
                        comp.predictor = 0
                for comp, dc, ac in selectors:
                    blocks_x, blocks_y = (1, 1) if single else (comp.across, comp.down)
                    coeffs = comp.coefficients
                    for y in range(blocks_y):
                        for x in range(blocks_x):
                            block = 64 * ((my * blocks_y + y) * comp.stride + mx * blocks_x + x)
                            if first == 0:
                                if high:
                                    coeffs[block] |= stream.read(1) << low
                                else:
                                    diff = stream.symbol(dc)
                                    if diff > 11:
                                        raise ValueError("Invalid JPEG DC coefficient")
                                    comp.predictor += stream.signed(diff)
                                    coeffs[block] = comp.predictor << low
                            if last > 0:
                                eob = _ac_block(stream, ac, coeffs, block, max(1, first), last,
                                                high, low, eob, self.progressive)
        if eob:
            raise ValueError("JPEG end-of-band run exceeds scan")
        return stream.position

    def decode(self):
        pos = 2
        while True:
            marker, pos = _marker(self.data, pos)
            if marker == 0xd9:
                if not self.components or any(c.qtable is None for c in self.components.values()):
                    raise ValueError("JPEG contains no complete frame")
                return self
            size = _u16(self.data, pos)
            if size < 2 or pos + size > len(self.data):
                raise ValueError("Invalid JPEG segment length")
            payload = self.data[pos + 2:pos + size]
            pos += size
            if marker in (0xc0, 0xc1, 0xc2):
                self.frame(marker, payload)
            elif marker == 0xdb:
                self.quantization(payload)
            elif marker == 0xc4:
                self.tables(payload)
            elif marker == 0xdd:
                if len(payload) != 2:
                    raise ValueError("Invalid JPEG restart interval")
                self.interval = _u16(payload, 0)
            elif marker == 0xda:
                pos = self.scan(payload, pos)
            elif marker == 0xe0 and payload.startswith(b"JFIF\0"):
                self.jfif = True
            elif marker == 0xee and len(payload) >= 12 and payload.startswith(b"Adobe"):
                self.adobe = payload[11]
            elif marker not in (*range(0xe0, 0xf0), 0xfe):
                raise ValueError(f"Unsupported JPEG marker 0x{marker:02x}")


def _ac_block(stream, table, coeffs, block, start, end, high, low, eob, progressive):
    bit = 1 << low

    def refine(index):
        value = coeffs[index]
        if stream.read(1) and not value & bit:
            coeffs[index] += bit if value > 0 else -bit

    k = start
    if not eob:
        while k <= end:
            zeros, size = divmod(stream.symbol(table), 16)
            if size:
                if size > 10 or (high and size != 1):
                    raise ValueError("Invalid JPEG AC coefficient")
                value = stream.signed(size) << low
            elif zeros == 15:
                zeros = 16
                value = 0
            else:
                eob = (1 << zeros) + stream.read(zeros) if progressive else 1
                break
            while k <= end:
                index = block + ZIGZAG[k]
                if high and coeffs[index]:
                    refine(index)
                elif not zeros:
                    break
                else:
                    zeros -= 1
                    if not zeros and not value:
                        k += 1
                        break
                k += 1
            if zeros or (value and k > end):
                raise ValueError("JPEG coefficient exceeds its block")
            if value:
                coeffs[block + ZIGZAG[k]] = value
                k += 1
    if eob:
        if high:
            for band in range(k, end + 1):
                index = block + ZIGZAG[band]
                if coeffs[index]:
                    refine(index)
        eob -= 1
    return eob


def _wide_idct(block, cols, rows):
    """Decode blocks outside the calibrated fixed-point input range."""
    if not any(block[1:]):
        return bytes((_clip((block[0] + 4) // 8 + 128),)) * (cols * rows)
    partial = []
    for row in range(8):
        coefficients = block[row * 8:row * 8 + 8]
        partial.append(tuple(sum(c * k for c, k in zip(coefficients, KERNEL[x]))
                             for x in range(cols)) if any(coefficients) else (0,) * cols)
    return bytes(_clip(floor(sum(partial[i][x] * KERNEL[y][i] for i in range(8)) + 128.5))
                 for y in range(rows) for x in range(cols))


def _spatial(comp):
    width, height = comp.width, comp.height
    result = bytearray(width * height)
    data, quantum = comp.coefficients, comp.qtable
    fixed_point = max(quantum) <= 255
    for by in range(_ceil(height, 8)):
        rows = min(height - 8 * by, 8)
        for bx in range(_ceil(width, 8)):
            base = 64 * (by * comp.stride + bx)
            block = [co * q for co, q in zip(data[base:base + 64], quantum)]
            cols = min(width - 8 * bx, 8)
            if fixed_point and min(block) >= -32768 and max(block) <= 32767:
                pixels = inverse_dct(block)
                stride = 8
            else:
                pixels = _wide_idct(block, cols, rows)
                stride = cols
            for y in range(rows):
                dest = (by * 8 + y) * width + bx * 8
                start = y * stride
                result[dest:dest + cols] = pixels[start:start + cols]
    comp.coefficients = None
    return result


def _channel_plane(decoder, comp):
    samples = _spatial(comp)
    width, height = decoder.width, decoder.height
    if width == comp.width and height == comp.height:
        return samples
    h2 = decoder.max_x == 2 * comp.across
    v2 = decoder.max_y == 2 * comp.down
    if ((h2 or comp.across == decoder.max_x) and
            (v2 or comp.down == decoder.max_y) and (h2 or v2)):
        return _upsample(samples, comp.width, comp.height, width, height, h2, v2)
    # Unusual integer factors use the nearest whole decoded component sample.
    xf = [x * comp.across // decoder.max_x for x in range(width)]
    return bytearray(samples[(y * comp.down // decoder.max_y) * comp.width + x]
                     for y in range(height) for x in xf)


def _upsample(samples, source_width, source_height, width, height, horizontal, vertical):
    """Interpolate between the centers of double-spaced component samples."""
    output = bytearray(width * height)
    for y in range(height):
        row = y // 2 if vertical else y
        next_row = min(source_height - 1, row + 1) if y % 2 else max(0, row - 1)
        near = row * source_width
        far = next_row * source_width
        dest = y * width
        for x in range(width):
            col = x // 2 if horizontal else x
            other = min(source_width - 1, col + 1) if x % 2 else max(0, col - 1)
            if horizontal and vertical:
                weight = (9 * samples[near + col] + 3 * samples[near + other] +
                          3 * samples[far + col] + samples[far + other])
                output[dest + x] = (weight + (7 if x % 2 else 8)) >> 4
            elif horizontal:
                output[dest + x] = (3 * samples[near + col] + samples[near + other] +
                                    (2 if x % 2 else 1)) >> 2
            else:
                # Break half-sample ties by column, as in the horizontal-only path.
                output[dest + x] = (3 * samples[near + col] + samples[far + col] +
                                    (2 if x % 2 else 1)) >> 2
    return output


def _ycbcr_to_rgb(y, cb, cr):
    # Fixed-point color conversion calibrated with constant JFIF samples over
    # the entire eight-bit chroma domain.
    cb -= 128
    cr -= 128
    return (_clip(y + ((22970 * cr + 8192) >> 14)),
            _clip(y + ((-5638 * cb - 11700 * cr + 8192) >> 14)),
            _clip(y + ((29032 * cb + 8192) >> 14)))


def _cmyk_components(adobe, x, y, z, k):
    if adobe not in (None, 0):
        # WIC handles a nonzero Adobe transform in a four-component image
        # as YCCK. Its first three inks come from YCbCr and K is complemented.
        return (*_ycbcr_to_rgb(x, y, z), 255 - k)
    # WIC uses complemented samples even if APP14 is absent.
    return (255 - x, 255 - y, 255 - z, 255 - k)


def _rgba(decoder):
    width, height = decoder.width, decoder.height
    planes = [_channel_plane(decoder, comp) for comp in decoder.components.values()]
    rgba = bytearray(width * height * 4)
    if len(planes) == 1:
        rgba[0::4] = rgba[1::4] = rgba[2::4] = planes[0]
        rgba[3::4] = b'\xff' * (width * height)
        return width, height, rgba
    if len(planes) == 4:
        from .jpeg_cmyk import cmyk_to_srgb

        for i, color in enumerate(zip(*planes)):
            rgb = cmyk_to_srgb(*_cmyk_components(decoder.adobe, *color))
            rgba[4 * i:4 * i + 4] = bytes((*rgb, 255))
        return width, height, rgba
    identifiers = tuple(decoder.components)
    direct = decoder.adobe == 0 or (not decoder.jfif and identifiers == (82, 71, 66))
    for i, color in enumerate(zip(*planes)):
        rgb = color if direct else _ycbcr_to_rgb(*color)
        rgba[4 * i:4 * i + 4] = bytes((*rgb, 255))
    return width, height, rgba


def _decode_frame(data):
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("Invalid JPEG header")
    return _Decoder(data).decode()


def decode_jpeg(data):
    try:
        return _rgba(_decode_frame(data))
    except OverflowError:
        raise ValueError("JPEG coefficient exceeds the supported precision") from None


def decode_jpeg_samples(data):
    """Decode interleaved samples when a container defines the color model."""
    try:
        frame = _decode_frame(data)
        channels = len(frame.components)
        samples = bytearray(frame.width * frame.height * channels)
        for index, component in enumerate(frame.components.values()):
            samples[index::channels] = _channel_plane(frame, component)
    except OverflowError:
        raise ValueError("JPEG coefficient exceeds the supported precision") from None
    return frame.width, frame.height, channels, samples
