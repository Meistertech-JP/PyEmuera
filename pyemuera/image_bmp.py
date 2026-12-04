"""Decode the portable subset of Windows DIB bitmap files into straight RGBA."""
import struct

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024


def _channel(value, mask):
    if not mask:
        return 255
    shift = (mask & -mask).bit_length() - 1
    maximum = mask >> shift
    return ((value & mask) >> shift) * 255 // maximum


def decode_bmp(raw):
    if len(raw) < 54 or raw[:2] != b"BM":
        raise ValueError("Invalid BMP header")
    declared, offset, header = struct.unpack_from("<I4xII", raw, 2)
    width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", raw, 18)
    height = abs(signed_height)
    if not (40 <= header <= len(raw) - 14 and 14 + header <= offset <= len(raw)
            and planes == 1 and 0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE
            and width * height <= MAX_PIXELS):
        raise ValueError("Invalid BMP dimensions or data offset")
    if declared and not offset <= declared <= len(raw):
        raise ValueError("BMP file size exceeds available data")
    end = declared or len(raw)
    stride = ((width * bits + 31) // 32) * 4
    if compression not in (0, 3, 6) or bits not in (1, 4, 8, 16, 24, 32):
        raise ValueError("Unsupported BMP compression or pixel depth")
    if offset + height * stride > end or (compression and bits not in (16, 32)):
        raise ValueError("Invalid BMP row size or bit fields")
    masks = ()
    if compression:
        mask_count = 4 if compression == 6 or header >= 56 else 3
        if 54 + mask_count * 4 > offset:
            raise ValueError("Incomplete BMP channel masks")
        masks = struct.unpack_from("<" + "I" * mask_count, raw, 54)
        used = 0
        for index, mask in enumerate(masks):
            if index == 3 and mask == 0:
                continue
            low = mask & -mask
            if not mask or mask >> bits or mask & used or mask & (mask + low):
                raise ValueError("Invalid BMP channel masks")
            used |= mask
    elif bits == 16:
        masks = (0x7c00, 0x03e0, 0x001f)
    palette = ()
    if bits <= 8:
        count = struct.unpack_from("<I", raw, 46)[0] or (1 << bits)
        start = 14 + header
        if count > 1 << bits or start + 4 * count > offset:
            raise ValueError("BMP color table exceeds available data")
        palette = tuple(bytes((raw[i+2], raw[i+1], raw[i], 255))
                        for i in range(start, start + 4 * count, 4))
    rgba = bytearray(width * height * 4)
    view = memoryview(raw)
    for y in range(height):
        source = y if signed_height < 0 else height - 1 - y
        start = offset + source * stride
        target = y * width * 4
        stop = target + width * 4
        row = view[start:start + stride]
        if palette:
            index_mask = (1 << bits) - 1
            try:
                rgba[target:stop] = b"".join(
                    palette[(row[x*bits//8] >> (8 - bits - x*bits % 8)) & index_mask]
                    for x in range(width))
            except IndexError:
                raise ValueError("BMP palette index outside color table") from None
        elif masks:
            size = bits // 8
            for x in range(width):
                pixel = int.from_bytes(row[x * size:(x + 1) * size], "little")
                channels = [_channel(pixel, mask) for mask in masks]
                if len(channels) == 3:
                    channels.append(255)
                rgba[target + x*4:target + x*4 + 4] = bytes(channels)
        else:
            size = bits // 8
            rgba[target:stop:4] = row[2:width * size:size]
            rgba[target + 1:stop:4] = row[1:width * size:size]
            rgba[target + 2:stop:4] = row[:width * size:size]
            rgba[target + 3:stop:4] = b"\xff" * width
    return width, height, rgba
