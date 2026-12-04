"""Decode Windows ICO images that contain a DIB or a PNG payload.

The largest directory entry is selected, matching the image GDI+ returns for a
multi-image icon. A 32-bit DIB keeps its embedded alpha and ignores the AND
mask. Lower bit depths use the AND mask as transparency. PNG payloads are
decoded by the product PNG decoder and accept a directory width or height of
zero, which denotes 256 pixels.
"""
import struct

from .image_bmp import decode_bmp

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024


def _png(raw):
    from .raster_stdlib import decode_png
    image = decode_png(raw)
    width, height = image.size
    return width, height, bytearray(image.rgba_bytes())


def _mask(mask, width, height):
    stride = ((width + 31) // 32) * 4
    if len(mask) < stride * height:
        raise ValueError("Incomplete ICO AND mask")
    rgba_alpha = bytearray(width * height)
    for y in range(height):
        row = mask[(height - 1 - y) * stride:(height - y) * stride]
        for x in range(width):
            if row[x // 8] & (0x80 >> (x % 8)):
                rgba_alpha[y * width + x] = 1
    return rgba_alpha


def _dib(payload, declared_bits):
    if len(payload) < 40:
        raise ValueError("Incomplete ICO bitmap")
    header, width, signed_height, planes, bits = struct.unpack_from("<IiiHH", payload, 0)
    height = abs(signed_height)
    if header < 40 or planes != 1 or width <= 0 or height <= 0:
        raise ValueError("Invalid ICO bitmap header")
    # Icon XOR bitmaps are bottom-up. The DIB height counts the AND mask as a
    # second image except when the stored pixels already fill the declaration.
    image_height = height // 2 if height % 2 == 0 else height
    if not (width <= MAX_SIDE and image_height <= MAX_SIDE and width * image_height <= MAX_PIXELS):
        raise ValueError("ICO dimensions exceed the supported range")
    if bits not in (1, 4, 8, 24, 32):
        raise ValueError("Unsupported ICO bitmap depth")
    info = bytearray(payload)
    struct.pack_into("<i", info, 8, image_height if signed_height >= 0 else -image_height)
    xor_stride = ((width * bits + 31) // 32) * 4
    palette = (1 << bits) * 4 if bits <= 8 else 0
    if header == 40 and bits in (16, 32):
        palette = 0
    xor_size = header + palette + xor_stride * image_height
    if xor_size > len(payload):
        raise ValueError("Incomplete ICO bitmap pixels")
    used = bits
    struct.pack_into("<H", info, 14, used)
    bitmap = bytes(info[:xor_size])
    file_size = 14 + len(bitmap)
    bmp = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 14 + header + (palette if used <= 8 else 0)) + bitmap
    if used == 32:
        rgba = bytearray(width * image_height * 4)
        pixels = payload[header + palette:xor_size]
        for y in range(image_height):
            source = (image_height - 1 - y) * xor_stride if signed_height >= 0 else y * xor_stride
            row = pixels[source:source + width * 4]
            if len(row) < width * 4:
                raise ValueError("Incomplete ICO bitmap pixels")
            target = y * width * 4
            rgba[target:target + width * 4:4] = row[2:width * 4:4]
            rgba[target + 1:target + width * 4:4] = row[1:width * 4:4]
            rgba[target + 2:target + width * 4:4] = row[0:width * 4:4]
            rgba[target + 3:target + width * 4:4] = row[3:width * 4:4]
        return width, image_height, rgba
    try:
        decoded_width, decoded_height, rgba = decode_bmp(bmp)
    except ValueError as exc:
        raise ValueError("Invalid ICO bitmap pixels") from exc
    if (decoded_width, decoded_height) != (width, image_height):
        raise ValueError("ICO bitmap dimensions do not match its header")
    mask = payload[xor_size:]
    if mask:
        alpha = _mask(mask, width, image_height)
        for index, masked in enumerate(alpha):
            if masked:
                rgba[index * 4 + 3] = 0
    return width, image_height, rgba


def _entry_rank(entry):
    width, height, _colors, _planes, _bits, _size, _offset, _payload = entry
    return (256 if width == 0 else width) * (256 if height == 0 else height)


def decode_ico(raw):
    """Return width, height, and tightly packed straight RGBA bytes."""
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) < 6:
        raise ValueError("Invalid ICO header")
    raw = memoryview(raw).tobytes()
    reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
    if reserved or kind != 1 or not count or 6 + count * 16 > len(raw):
        raise ValueError("Invalid ICO directory")
    entries = []
    for index in range(count):
        width, height, colors, _reserved, planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", raw, 6 + index * 16)
        if not size or offset > len(raw) or size > len(raw) - offset:
            raise ValueError("ICO image data exceeds the file")
        payload = raw[offset:offset + size]
        if planes not in (0, 1):
            raise ValueError("Invalid ICO image planes")
        entries.append((width, height, colors, planes, bits, size, offset, payload))
    _width, _height, _colors, _planes, bits, _size, _offset, payload = max(entries, key=_entry_rank)
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return _png(payload)
    return _dib(payload, bits)
