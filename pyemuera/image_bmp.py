"""Decode the portable subset of Windows DIB bitmap files into straight RGBA."""
import struct

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024


def _channel(value, mask):
    if not mask:
        return 255
    shift = (mask & -mask).bit_length() - 1
    maximum = mask >> shift
    channel = (value & mask) >> shift
    if maximum == 31:
        return (channel << 3) | (channel >> 2)
    if maximum == 63:
        return (channel << 2) | (channel >> 4)
    return channel * 255 // maximum


def _decode_rle(data, width, signed_height, bits, palette):
    # GDI+ clears pixels skipped by a delta or early end to opaque black.
    height = abs(signed_height)
    rgba = bytearray(b"\0\0\0\xff") * (width * height)
    position = x = y = 0
    while position < len(data):
        if position + 2 > len(data):
            raise ValueError("Incomplete BMP run")
        count, code = data[position:position + 2]
        position += 2
        if not count and code <= 2:
            if code == 1:
                break
            if code == 0:
                x = 0
                y += 1
            else:
                if position + 2 > len(data):
                    raise ValueError("Incomplete BMP delta")
                dx, dy = data[position:position + 2]
                position += 2
                x += dx
                y += dy
            if x > width or y > height:
                raise ValueError("BMP delta outside the image")
            continue
        if count:
            if bits == 8:
                indices = bytes((code,)) * count
            else:
                pair = bytes((code >> 4, code & 15))
                indices = (pair * ((count + 1) // 2))[:count]
        else:
            count = code
            size = count if bits == 8 else (count + 1) // 2
            aligned = size + size % 2
            if position + aligned > len(data):
                raise ValueError("Incomplete literal BMP run")
            values = data[position:position + size]
            position += aligned
            if bits == 8:
                indices = values
            else:
                indices = bytes(nibble for value in values for nibble in (value >> 4, value & 15))[:count]
        if y >= height or x + count > width:
            raise ValueError("BMP run outside the image")
        try:
            pixels = b"".join(palette[i] for i in indices)
        except IndexError:
            raise ValueError("BMP palette index outside color table") from None
        row = y if signed_height < 0 else height - 1 - y
        start = (row * width + x) * 4
        rgba[start:start + len(pixels)] = pixels
        x += count
    return rgba


def decode_bmp(raw):
    if len(raw) < 26 or raw[:2] != b"BM":
        raise ValueError("Invalid BMP header")
    declared, offset, header = struct.unpack_from("<I4xII", raw, 2)
    if header == 12:
        width, signed_height, planes, bits = struct.unpack_from("<4H", raw, 18)
        compression = 0
        color_count, palette_stride = 0, 3
        if bits not in (1, 4, 8, 24):
            raise ValueError("Unsupported BMP core pixel depth")
    elif 40 <= header <= len(raw) - 14:
        width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", raw, 18)
        color_count, palette_stride = struct.unpack_from("<I", raw, 46)[0], 4
    else:
        raise ValueError("Invalid BMP header size")
    height = abs(signed_height)
    if not (14 + header <= offset <= len(raw)
            and planes == 1 and 0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE
            and width * height <= MAX_PIXELS):
        raise ValueError("Invalid BMP dimensions or data offset")
    if declared and not offset <= declared <= len(raw):
        raise ValueError("BMP file size exceeds available data")
    end = declared or len(raw)
    stride = ((width * bits + 31) // 32) * 4
    rle = compression in (1, 2)
    if compression not in (0, 1, 2, 3, 6) or bits not in (1, 4, 8, 16, 24, 32):
        raise ValueError("Unsupported BMP compression or pixel depth")
    if rle and bits != (8 if compression == 1 else 4):
        raise ValueError("Invalid BMP RLE pixel depth")
    if (not rle and offset + height * stride > end) or (compression in (3, 6) and bits not in (16, 32)):
        raise ValueError("Invalid BMP row size or bit fields")
    masks = ()
    if compression in (3, 6):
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
        count = color_count or (1 << bits)
        start = 14 + header
        palette_end = start + palette_stride * count
        if count > 1 << bits or palette_end > offset:
            raise ValueError("BMP color table exceeds available data")
        palette = tuple(bytes((raw[i+2], raw[i+1], raw[i], 255))
                        for i in range(start, palette_end, palette_stride))
    if rle:
        return width, height, _decode_rle(memoryview(raw)[offset:end], width, signed_height, bits, palette)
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
