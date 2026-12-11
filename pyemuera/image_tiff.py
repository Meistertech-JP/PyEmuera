"""Decode a practical subset of baseline and common TIFF layouts.

Supported layouts are classic TIFF (not BigTIFF), little- or big-endian, with
uncompressed, PackBits, LZW, CCITT, JPEG, or zlib/deflate strips or tiles.
CCITT supports Modified Huffman and basic T.4 and T.6 bilevel coding. Other sample layouts
include grayscale, palette, RGB, RGBA and CMYK, with horizontal differencing
and separate planes where applicable. Unsigned Gray16 and RGB16 without
a predictor use the observed Emuera quantization. The first image is returned.
"""
from bisect import bisect_right
import struct
import zlib

from .image_tiff_ccitt import decode_ccitt

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}
_REQUIRED = object()

# Quantization boundaries read from Emuera v24's Windows image path.
# The ramps cover every input sample; Native GGETCOLOR confirmed both
# sides of each transition. WhiteIsZero is inverted by _rgb below.
_UINT16_OUTPUT_TRANSITIONS = (
    (  # WhiteIsZero
        125, 384, 645, 898, 1161, 1417, 1674, 1932, 2183, 2444,
        2698, 2953, 3209, 3467, 3726, 3987, 4239, 4494, 4759, 5016,
        5274, 5524, 5785, 6039, 6293, 6559, 6807, 7065, 7326, 7578,
        7841, 8096, 8353, 8610, 8870, 9120, 9383, 9637, 9892, 10148,
        10407, 10666, 10928, 11180, 11434, 11689, 11946, 12204, 12464, 12726,
        12978, 13232, 13499, 13755, 14002, 14263, 14525, 14776, 15030, 15297,
        15554, 15812, 16060, 16322, 16574, 16839, 17094, 17351, 17609, 17856,
        18118, 18382, 18634, 18888, 19144, 19402, 19662, 19924, 20173, 20439,
        20692, 20948, 21205, 21464, 21711, 21974, 22224, 22491, 22745, 23002,
        23260, 23520, 23767, 24031, 24282, 24551, 24806, 25063, 25322, 25567,
        25831, 26080, 26347, 26601, 26856, 27114, 27373, 27635, 27882, 28149,
        28400, 28653, 28909, 29166, 29426, 29689, 29935, 30202, 30453, 30706,
        30961, 31219, 31479, 31741, 32007, 32254, 32504, 32777, 33031, 33288,
        33548, 33789, 34054, 34299, 34570, 34820, 35074, 35329, 35588, 35849,
        36114, 36357, 36627, 36875, 37126, 37405, 37662, 37896, 38159, 38425,
        38667, 38939, 39187, 39438, 39720, 39977, 40208, 40472, 40739, 40979,
        41253, 41499, 41749, 42033, 42290, 42550, 42781, 43047, 43318, 43559,
        43802, 44084, 44335, 44590, 44848, 45110, 45376, 45607, 45881, 46120,
        46403, 46649, 46899, 47153, 47412, 47674, 47942, 48168, 48445, 48726,
        48965, 49208, 49455, 49707, 49963, 50224, 50490, 50762, 51039, 51266,
        51554, 51790, 52030, 52275, 52589, 52846, 53043, 53310, 53584, 53865,
        54080, 54375, 54601, 54832, 55149, 55393, 55643, 55901, 56165, 56437,
        56623, 56910, 57206, 57409, 57724, 57940, 58163, 58510, 58750, 58998,
        59255, 59521, 59799, 59941, 60238, 60548, 60709, 61046, 61221, 61590,
        61784, 61985, 62414, 62644, 62887, 63137, 63390, 63642, 63895, 64147,
        64399, 64652, 64904, 65157, 65409,
    ),
    (  # BlackIsZero
        127, 379, 632, 884, 1137, 1389, 1641, 1894, 2146, 2399,
        2649, 2892, 3122, 3551, 3752, 3946, 4315, 4490, 4827, 4988,
        5298, 5595, 5737, 6015, 6281, 6538, 6786, 7026, 7373, 7596,
        7812, 8127, 8330, 8626, 8913, 9099, 9371, 9635, 9893, 10143,
        10387, 10704, 10935, 11161, 11456, 11671, 11952, 12226, 12493, 12690,
        12947, 13261, 13506, 13746, 13982, 14270, 14497, 14774, 15046, 15312,
        15573, 15829, 16081, 16328, 16571, 16810, 17091, 17368, 17594, 17862,
        18124, 18383, 18637, 18887, 19133, 19416, 19655, 19929, 20160, 20426,
        20688, 20946, 21201, 21452, 21734, 21977, 22218, 22489, 22755, 22986,
        23246, 23503, 23787, 24037, 24283, 24557, 24797, 25064, 25328, 25559,
        25816, 26098, 26349, 26597, 26869, 27111, 27377, 27640, 27874, 28131,
        28410, 28661, 28909, 29179, 29422, 29687, 29948, 30207, 30462, 30716,
        30966, 31237, 31482, 31747, 31988, 32248, 32505, 32759, 33032, 33282,
        33529, 33795, 34057, 34317, 34575, 34830, 35083, 35334, 35601, 35847,
        36110, 36370, 36627, 36883, 37136, 37387, 37654, 37901, 38163, 38422,
        38680, 38935, 39189, 39456, 39705, 39969, 40214, 40473, 40730, 40985,
        41254, 41505, 41769, 42016, 42276, 42534, 42791, 43045, 43312, 43562,
        43825, 44072, 44331, 44588, 44844, 45097, 45363, 45612, 45874, 46134,
        46392, 46648, 46902, 47154, 47418, 47680, 47927, 48185, 48442, 48697,
        48962, 49214, 49476, 49724, 49982, 50239, 50506, 50760, 51011, 51273,
        51534, 51781, 52037, 52304, 52558, 52810, 53072, 53332, 53590, 53847,
        54102, 54356, 54608, 54870, 55129, 55388, 55644, 55899, 56153, 56416,
        56666, 56926, 57183, 57440, 57695, 57958, 58210, 58471, 58729, 58977,
        59243, 59497, 59751, 60012, 60262, 60520, 60777, 61042, 61297, 61549,
        61810, 62069, 62327, 62583, 62838, 63092, 63353, 63604, 63862, 64119,
        64375, 64638, 64891, 65152, 65411,
    ),
    (  # RGB
        156, 362, 672, 879, 1189, 1396, 1706, 1913, 2223, 2429,
        2735, 2931, 3209, 3472, 3723, 3962, 4264, 4481, 4758, 5023,
        5277, 5521, 5757, 6040, 6311, 6573, 6826, 7070, 7307, 7582,
        7848, 8105, 8355, 8597, 8872, 9139, 9398, 9650, 9895, 10135,
        10401, 10661, 10914, 11192, 11433, 11697, 11956, 12208, 12455, 12723,
        12986, 13242, 13494, 13740, 14005, 14265, 14519, 14769, 15036, 15298,
        15555, 15807, 16055, 16318, 16577, 16831, 17100, 17345, 17604, 17860,
        18111, 18376, 18636, 18892, 19144, 19409, 19653, 19925, 20178, 20427,
        20687, 20944, 21197, 21461, 21721, 21977, 22230, 22494, 22740, 22996,
        23262, 23511, 23770, 24026, 24291, 24540, 24798, 25053, 25317, 25577,
        25823, 26089, 26340, 26599, 26856, 27109, 27370, 27628, 27884, 28147,
        28396, 28653, 28918, 29169, 29427, 29683, 29936, 30196, 30454, 30708,
        30969, 31228, 31483, 31737, 31996, 32253, 32508, 32768, 33026, 33282,
        33535, 33794, 34050, 34312, 34564, 34821, 35084, 35337, 35595, 35850,
        36112, 36363, 36619, 36881, 37140, 37397, 37651, 37911, 38161, 38424,
        38677, 38935, 39190, 39451, 39709, 39965, 40219, 40478, 40734, 40989,
        41248, 41505, 41766, 42018, 42275, 42537, 42790, 43047, 43302, 43561,
        43819, 44074, 44333, 44591, 44846, 45106, 45363, 45619, 45872, 46130,
        46391, 46645, 46902, 47158, 47417, 47675, 47930, 48189, 48447, 48702,
        48961, 49218, 49474, 49727, 49985, 50245, 50499, 50755, 51016, 51274,
        51531, 51786, 52044, 52300, 52555, 52813, 53070, 53329, 53586, 53843,
        54097, 54354, 54615, 54869, 55126, 55386, 55640, 55897, 56156, 56410,
        56671, 56926, 57183, 57439, 57698, 57955, 58211, 58470, 58726, 58982,
        59240, 59496, 59751, 60009, 60265, 60524, 60781, 61037, 61295, 61552,
        61811, 62065, 62325, 62580, 62837, 63093, 63351, 63608, 63863, 64121,
        64377, 64636, 64893, 65149, 65407,
    ),
)


def _u16(raw, order, offset):
    return struct.unpack_from(order + "H", raw, offset)[0]


def _u32(raw, order, offset):
    return struct.unpack_from(order + "I", raw, offset)[0]


def _values(raw, order, kind, count, value, limit):
    size = _TYPE_SIZE.get(kind)
    if size is None or count <= 0 or count > limit:
        raise ValueError("Unsupported TIFF tag value")
    total = size * count
    if total <= 4:
        payload = struct.pack(order + "I", value)[:total]
    else:
        if value < 0 or value > len(raw) - total:
            raise ValueError("TIFF tag value exceeds the file")
        payload = raw[value:value + total]
    if kind == 3:
        return struct.unpack(order + "H" * count, payload)
    if kind == 4:
        return struct.unpack(order + "I" * count, payload)
    if kind == 5:
        pairs = struct.unpack(order + "I" * (count * 2), payload)
        return tuple(pairs[i] / pairs[i + 1] if pairs[i + 1] else 0 for i in range(0, len(pairs), 2))
    return tuple(payload)


def _tags(raw):
    if len(raw) < 8 or raw[:2] not in (b"II", b"MM"):
        raise ValueError("Invalid TIFF header")
    order = "<" if raw[:2] == b"II" else ">"
    if _u16(raw, order, 2) != 42:
        raise ValueError("Unsupported TIFF version")
    offset = _u32(raw, order, 4)
    if offset < 8 or offset > len(raw) - 2:
        raise ValueError("TIFF directory is outside the file")
    count = _u16(raw, order, offset)
    end = offset + 2 + count * 12
    if count > 4096 or end + 4 > len(raw):
        raise ValueError("TIFF directory exceeds the file")
    tags = {}
    for index in range(count):
        start = offset + 2 + index * 12
        tag, kind, number, value = struct.unpack_from(order + "HHII", raw, start)
        tags[tag] = (kind, number, value)
    return order, tags


def _tag(raw, order, tags, tag, default=_REQUIRED, limit=65536):
    if tag not in tags:
        if default is _REQUIRED:
            raise ValueError("Required TIFF tag is missing")
        return default
    kind, count, value = tags[tag]
    return _values(raw, order, kind, count, value, limit)


def _scalar(values, name):
    if len(values) != 1:
        raise ValueError("Unexpected TIFF " + name + " count")
    return values[0]


def _ranges(offsets, counts, limit):
    if len(offsets) != len(counts) or not offsets or len(offsets) > 65536:
        raise ValueError("TIFF strip layout is inconsistent")
    total = 0
    spans = []
    for offset, count in zip(offsets, counts):
        if count < 0 or offset < 0 or offset > limit - count:
            raise ValueError("TIFF image data exceeds the file")
        total += count
        if total > MAX_EXPANDED:
            raise ValueError("TIFF compressed data exceeds the memory budget")
        spans.append((offset, count))
    return spans


def _packbits(data, expected):
    output = bytearray()
    index = 0
    while index < len(data) and len(output) < expected:
        control = data[index]
        index += 1
        if control <= 127:
            count = control + 1
            if index + count > len(data):
                break
            output.extend(data[index:index + count])
            index += count
        elif control >= 129:
            if index >= len(data):
                break
            output.extend(data[index:index + 1] * (257 - control))
            index += 1
    if len(output) < expected:
        raise ValueError("Incomplete TIFF PackBits data")
    return output[:expected]


def _lzw(data, expected):
    if len(data) > MAX_EXPANDED:
        raise ValueError("TIFF LZW data exceeds the memory budget")
    # Code width grows when the next available code needs another bit. That is
    # one code earlier than GIF, which is what TIFF writers emit.
    codes = [bytes((value,)) for value in range(256)] + [b"", b""]
    clear, stop, width, previous = 256, 257, 9, b""
    output = bytearray()
    accumulator = bits = 0

    index = 0
    while len(output) < expected:
        while bits < width:
            if index >= len(data):
                raise ValueError("Incomplete TIFF LZW data")
            accumulator = (accumulator << 8) | data[index]
            index += 1
            bits += 8
        bits -= width
        code = (accumulator >> bits) & ((1 << width) - 1)
        accumulator &= (1 << bits) - 1
        if code == clear:
            codes = [bytes((value,)) for value in range(256)] + [b"", b""]
            width, previous = 9, b""
            continue
        if code == stop:
            break
        if code < len(codes):
            entry = codes[code]
        elif code == len(codes) and previous:
            entry = previous + previous[:1]
        else:
            raise ValueError("Invalid TIFF LZW code")
        if len(output) + len(entry) > expected:
            raise ValueError("TIFF LZW data exceeds its image size")
        output.extend(entry)
        if previous and len(codes) < 4096:
            codes.append(previous + entry[:1])
            if width < 12 and len(codes) == (1 << width) - 1:
                width += 1
        previous = entry
    if len(output) < expected:
        raise ValueError("Incomplete TIFF LZW data")
    return output


def _inflate(data, expected):
    try:
        decoder = zlib.decompressobj()
        output = decoder.decompress(data, expected + 1)
    except zlib.error as exc:
        raise ValueError("Invalid TIFF deflate data") from exc
    if not decoder.eof or len(output) != expected:
        raise ValueError("TIFF deflate data does not match its strip size")
    return output


def _decode_bytes(chunks, compression, expected):
    if compression == 1:
        output = b"".join(chunks)
        if len(output) < expected:
            raise ValueError("Incomplete TIFF image data")
        return output[:expected]
    compressed = b"".join(chunks)
    if compression == 5:
        return _lzw(compressed, expected)
    if compression in (8, 32946):
        return _inflate(compressed, expected)
    if compression == 32773:
        return _packbits(compressed, expected)
    raise ValueError("Unsupported TIFF compression")


def _jpeg_samples(source, tables, width, rows, samples):
    from .jpeg_stdlib import decode_jpeg_samples

    if not source.startswith(b'\xff\xd8'):
        raise ValueError('Invalid TIFF JPEG strip or tile header')
    if tables:
        source = tables[:-2] + source[2:]
    decoded_width, decoded_rows, channels, decoded = decode_jpeg_samples(source)
    if (decoded_width, decoded_rows, channels) != (width, rows, samples):
        raise ValueError('TIFF JPEG frame does not match the image layout')
    return decoded


def _row_bytes(width, samples, bits):
    return (width * samples * bits + 7) // 8


def _rows(data, width, rows, samples, bits, planar, palette):
    planes = 1 if planar == 1 else samples
    channels = samples // planes
    stride = _row_bytes(width, channels, bits)
    plane_size = stride * rows
    if len(data) != plane_size * planes:
        raise ValueError("TIFF decoded data does not match its row layout")
    if bits == 8 and planar == 1:
        return data
    output = bytearray(width * rows * samples)
    mask = (1 << bits) - 1
    for plane in range(planes):
        for y in range(rows):
            source_row = plane * plane_size + y * stride
            for x in range(width):
                for channel in range(channels):
                    sample = plane * channels + channel
                    position = (x * channels + channel) * bits
                    raw = data[source_row + position // 8]
                    value = (raw >> (8 - bits - position % 8)) & mask
                    output[(y * width + x) * samples + sample] = (
                        value if palette and sample == 0 else value * 255 // mask
                    )
    return output


def _horizontal(row, width, samples, bits):
    if bits < 8:
        raise ValueError("TIFF horizontal differencing requires byte samples")
    step = samples * (bits // 8)
    for index in range(step, width * step):
        row[index] = (row[index] + row[index - step]) & 255


def _palette(raw, order, tags):
    values = _tag(raw, order, tags, 320, limit=196608)
    if len(values) % 3:
        raise ValueError("Invalid TIFF color map")
    count = len(values) // 3
    colors = []
    for index in range(count):
        colors.append(bytes(channel * 255 // 65535 for channel in (
            values[index], values[count + index], values[2 * count + index])))
    return tuple(colors)


def _rgb(samples, palette, photometric, extras):
    if photometric == 3:
        try:
            color = palette[samples[0]]
        except IndexError:
            raise ValueError("TIFF palette index is outside the color map") from None
        alpha = samples[1] if extras[:1] == (2,) else 255
        return color + bytes((alpha,))
    if photometric in (0, 1):
        value = 255 - samples[0] if photometric == 0 else samples[0]
        channels = (value, value, value)
    elif photometric == 5:
        from .jpeg_cmyk import cmyk_to_srgb

        channels = cmyk_to_srgb(*samples[:4])
    elif photometric == 6:
        from .jpeg_stdlib import _ycbcr_to_rgb

        channels = _ycbcr_to_rgb(*samples[:3])
    else:
        channels = samples[:3]
    alpha = 255
    color_count = 4 if photometric == 5 else 3 if photometric in (2, 6) else 1
    # GDI+ treats a fourth RGB sample marked as unspecified as straight alpha.
    if len(samples) > color_count and (not extras or extras[0] == 2
                                       or (photometric == 2 and extras[0] == 0)):
        alpha = samples[color_count]
    return bytes((channels[0], channels[1], channels[2], alpha))


def decode_tiff(raw, *, canvas=False):
    """Return straight RGBA, optionally as copied into an Emuera graphics bitmap."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError("TIFF input must be bytes")
    raw = memoryview(raw).tobytes()
    order, tags = _tags(raw)
    width = _scalar(_tag(raw, order, tags, 256), "width")
    height = _scalar(_tag(raw, order, tags, 257), "height")
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError("TIFF dimensions exceed the supported range")
    bits = _tag(raw, order, tags, 258, default=None)
    compression = _scalar(_tag(raw, order, tags, 259, (1,)), "compression")
    photometric = _scalar(_tag(raw, order, tags, 262), "photometric")
    samples = _scalar(_tag(raw, order, tags, 277, (1,)), "samples")
    planar = _scalar(_tag(raw, order, tags, 284, (1,)), "planar configuration")
    predictor = _scalar(_tag(raw, order, tags, 317, (1,)), "predictor")
    extras = _tag(raw, order, tags, 338, ())
    if bits is None:
        bits = (1,) * samples if photometric in (0, 1) and samples == 1 else (8,) * samples
    if samples != len(bits) or samples > 5 or any(value not in (1, 2, 4, 8, 16) for value in bits):
        raise ValueError("Unsupported TIFF sample format")
    if len(set(bits)) != 1 or planar not in (1, 2) or predictor not in (1, 2):
        raise ValueError("Unsupported TIFF sample layout")
    if (photometric not in (0, 1, 2, 3, 5, 6) or (photometric == 5 and samples < 4)
            or (photometric in (2, 6) and samples < 3)):
        raise ValueError("Unsupported TIFF photometric interpretation")
    if photometric == 6 and compression != 7:
        raise ValueError('Unsupported uncompressed or lossless TIFF YCbCr layout')
    if photometric == 3 and (samples not in (1, 2) or bits[0] > 8):
        raise ValueError("Unsupported TIFF palette layout")
    if any(value not in (0, 1, 2) for value in extras):
        raise ValueError("Unsupported TIFF extra sample")
    depth = bits[0]
    if compression == 7:
        if (depth, planar, predictor) != (8, 1, 1) or photometric == 3:
            raise ValueError('Unsupported TIFF JPEG sample layout')
        jpeg_tables = bytes(_tag(raw, order, tags, 347, ()))
        if jpeg_tables and not (jpeg_tables.startswith(b'\xff\xd8') and jpeg_tables.endswith(b'\xff\xd9')):
            raise ValueError('Invalid TIFF JPEG tables')
    if compression in (2, 3, 4):
        if (depth != 1 or samples != 1 or photometric not in (0, 1)
                or predictor != 1 or extras or _tag(raw, order, tags, 339, (1,)) != (1,)):
            raise ValueError("Unsupported CCITT TIFF sample layout")
        fill_order = _scalar(_tag(raw, order, tags, 266, (1,)), "fill order")
        group3_options = _scalar(_tag(raw, order, tags, 292, (0,)), "T4Options") if compression == 3 else 0
        if group3_options & ~5:
            raise ValueError("Unsupported TIFF T4Options")
        if compression == 4 and _tag(raw, order, tags, 293, (0,)) != (0,):
            raise ValueError("Unsupported TIFF T6Options")
    associated = photometric == 2 and samples == 4 and depth == 8 and extras == (1,)
    if canvas and not associated:
        from .graphics_memory import native_color_table
    if depth == 16 and (
        photometric not in (0, 1, 2) or samples != (3 if photometric == 2 else 1)
        or predictor != 1 or extras
        or _tag(raw, order, tags, 339, (1,) * samples) != (1,) * samples
        or _tag(raw, order, tags, 266, (1,)) != (1,)
    ):
        raise ValueError("Unsupported 16-bit TIFF layout")
    tile_width = _scalar(_tag(raw, order, tags, 322, (width,)), "tile width")
    tile_height = _scalar(_tag(raw, order, tags, 323, (height,)), "tile length")
    tiled = 322 in tags or 323 in tags
    rgb_strips = not tiled and photometric == 2 and compression == 1 and planar == 1
    rgb16_strips = rgb_strips and depth == 16
    rgb8_strips = (rgb_strips and depth == 8 and samples == 3 and not extras
                   and _tag(raw, order, tags, 339, (1,) * samples) == (1,) * samples
                   and _tag(raw, order, tags, 266, (1,)) == (1,))
    if tiled:
        offsets = _tag(raw, order, tags, 324)
        counts = _tag(raw, order, tags, 325)
        if tile_width <= 0 or tile_height <= 0:
            raise ValueError("Invalid TIFF tile size")
        across = (width + tile_width - 1) // tile_width
        down = (height + tile_height - 1) // tile_height
        if across * down != len(offsets):
            raise ValueError("Invalid TIFF tile layout")
    else:
        rows_per_strip = _scalar(_tag(raw, order, tags, 278, (height,)), "rows per strip")
        if rows_per_strip <= 0:
            raise ValueError("Invalid TIFF rows per strip")
        offsets = _tag(raw, order, tags, 273)
        counts = _tag(raw, order, tags, 279, default=None)
        strips = (height + rows_per_strip - 1) // rows_per_strip
        if planar == 2 and len(offsets) == strips * samples and counts is not None and len(counts) == len(offsets):
            pass
        elif len(offsets) != strips:
            if not (compression == 1 and len(offsets) == 1 and strips > 1):
                raise ValueError("TIFF strip count does not match the image height")
            rows_per_strip = height
        if counts is not None and len(counts) != len(offsets) and compression == 1 and len(offsets) == 1:
            counts = counts[:1]
        if rgb16_strips and len(offsets) == 1:
            # With one uncompressed RGB16 strip, Native reads the raster
            # from StripOffsets even if StripByteCounts understates its size.
            counts = (min(width * height * 6, len(raw) - offsets[0]),)
        elif (counts is None or rgb8_strips) and compression == 1 and len(offsets) == 1:
            row_bytes = _row_bytes(width, samples, depth) if planar == 1 else samples * _row_bytes(width, 1, depth)
            counts = (row_bytes * height,)
        elif counts is None:
            raise ValueError("TIFF strip byte counts are missing")
        if rgb8_strips:
            # Native ignores the byte count for a single raw RGB8 strip.
            # In multi-strip images a positive short count blanks that strip.
            # Validate every offset before restricting reads to the raster.
            if len(offsets) != len(counts) or any(offset >= len(raw) or count <= 0
                                                  for offset, count in zip(offsets, counts)):
                raise ValueError("Invalid uncompressed RGB TIFF strip layout")
            counts = tuple(min(count, len(raw) - offset,
                               min(rows_per_strip, height - index * rows_per_strip) * width * 3)
                           for index, (offset, count) in enumerate(zip(offsets, counts)))
        tile_width, tile_height, across = width, min(rows_per_strip, height), 1
    if (not tiled and planar == 2 and samples > 1 and len(offsets) == strips * samples
            and counts is not None and len(counts) == len(offsets)):
        grouped_offsets, grouped_counts = [], []
        for row in range(strips):
            pieces = []
            for sample in range(samples):
                offset, count = offsets[sample * strips + row], counts[sample * strips + row]
                if offset < 0 or count < 0 or offset > len(raw) or offset + count > len(raw):
                    raise ValueError("TIFF image data exceeds the file")
                pieces.append(raw[offset:offset + count])
            grouped_offsets.append(0)
            grouped_counts.append(b"".join(pieces))
        spans = [(0, len(piece)) for piece in grouped_counts]
        planar_bytes = grouped_counts
    else:
        spans = _ranges(offsets, counts, len(raw))
        planar_bytes = None
    palette = _palette(raw, order, tags) if photometric == 3 else ()
    rgba = bytearray(width * height * 4)
    for index, (offset, count) in enumerate(spans):
        tile_x = (index % across) * tile_width
        tile_y = (index // across) * tile_height
        rows = min(tile_height, height - tile_y)
        columns = min(tile_width, width - tile_x)
        stored_rows = tile_height if tiled else rows
        stored_columns = tile_width if tiled else columns
        row_bytes = _row_bytes(stored_columns, samples if planar == 1 else 1, depth)
        planes = 1 if planar == 1 else samples
        expected = row_bytes * stored_rows * planes
        if expected > MAX_EXPANDED:
            raise ValueError("TIFF image exceeds the memory budget")
        if (rgb16_strips or rgb8_strips) and 0 < count < expected:
            # GGETCOLOR returns opaque black for every row of a short
            # strip, including its complete prefix. Other strips still draw.
            start = tile_y * width * 4
            rgba[start + 3:start + rows * width * 4:4] = b"\xff" * (rows * width)
            continue
        source = planar_bytes[index] if planar_bytes is not None else raw[offset:offset + count]
        if compression in (2, 3, 4):
            decoded = decode_ccitt(source, stored_columns, stored_rows, compression=compression,
                                  fill_order=fill_order, group3_options=group3_options)
        elif compression == 7:
            decoded = _jpeg_samples(source, jpeg_tables, stored_columns, stored_rows, samples)
        else:
            decoded = _decode_bytes((source,), compression, expected)
        # Native reads stored RGB8 samples directly in uncompressed strips.
        if predictor == 2 and not rgb8_strips:
            mutable = bytearray(decoded)
            for plane in range(planes):
                for row_index in range(stored_rows):
                    start = (plane * stored_rows + row_index) * row_bytes
                    _horizontal(memoryview(mutable)[start:start + row_bytes], stored_columns,
                                samples if planar == 1 else 1, depth)
            decoded = mutable
        if depth == 16:
            transitions = _UINT16_OUTPUT_TRANSITIONS[photometric]
            values = bytes(bisect_right(transitions, sample)
                           for (sample,) in struct.iter_unpack(order + "H", decoded))
        else:
            values = _rows(decoded, stored_columns, stored_rows, samples, depth, planar, bool(palette))
        for y in range(rows):
            target = ((tile_y + y) * width + tile_x) * 4
            for x in range(columns):
                start = ((y * stored_columns + x) * samples)
                components = values[start:start + samples]
                if associated:
                    red, green, blue, alpha = components
                    if alpha:
                        # The source is already premultiplied. Copy its channels once.
                        reciprocal = (255 << 16) // alpha
                        pixel = bytes((min(255, red * reciprocal >> 16),
                                       min(255, green * reciprocal >> 16),
                                       min(255, blue * reciprocal >> 16), alpha))
                    else:
                        pixel = bytes(4) if canvas else components
                else:
                    pixel = _rgb(components, palette, photometric, extras)
                    if canvas and pixel[3] != 255:
                        colors = native_color_table(pixel[3])
                        pixel = bytes((colors[pixel[0]], colors[pixel[1]], colors[pixel[2]], pixel[3]))
                rgba[target + x * 4:target + x * 4 + 4] = pixel
    return width, height, rgba
