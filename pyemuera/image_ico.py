"""Decode Windows ICO images that contain a DIB or a PNG payload.

Emuera loads ICO through GDI+. The last image determines the dimensions.
Drawing into those dimensions uses the first matching image. A 32-bit DIB
keeps its embedded alpha. A lower bit depth uses the tail of the directory
entry as an AND mask.
"""
import struct

from .image_bmp import decode_bmp

MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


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


def _dib_layout(raw, offset, size, directory_height):
    if size < 40:
        raise ValueError("Incomplete ICO bitmap")
    header, width, signed_height, planes, bits = struct.unpack_from("<IiiHH", raw, offset)
    height = abs(signed_height)
    if not 40 <= header <= size or planes != 1 or width <= 0 or height <= 0:
        raise ValueError("Invalid ICO bitmap header")
    if bits not in (1, 4, 8, 24, 32):
        raise ValueError("Unsupported ICO bitmap depth")
    xor_stride = ((width * bits + 31) // 32) * 4
    palette = (1 << bits) * 4 if bits <= 8 else 0
    pixel_offset = header + palette
    image_height = max(1, height // 2)
    if (image_height < directory_height <= height
            and pixel_offset + xor_stride * directory_height <= size):
        image_height = directory_height
    if not (width <= MAX_SIDE and image_height <= MAX_SIDE and width * image_height <= MAX_PIXELS):
        raise ValueError("ICO dimensions exceed the supported range")
    xor_end = pixel_offset + xor_stride * image_height
    if xor_end > size:
        raise ValueError("Incomplete ICO bitmap pixels")
    return width, image_height, signed_height, bits, pixel_offset, xor_stride, xor_end


def _dib(payload, directory_height):
    width, image_height, signed_height, bits, pixel_offset, xor_stride, xor_end = _dib_layout(
        payload, 0, len(payload), directory_height)
    if bits == 32:
        rgba = bytearray(width * image_height * 4)
        pixels = payload[pixel_offset:xor_end]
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
    info = bytearray(payload[:xor_end])
    struct.pack_into("<i", info, 8, image_height if signed_height >= 0 else -image_height)
    bmp = struct.pack("<2sIHHI", b"BM", 14 + len(info), 0, 0, 14 + pixel_offset) + info
    try:
        decoded_width, decoded_height, rgba = decode_bmp(bmp)
    except ValueError as exc:
        raise ValueError("Invalid ICO bitmap pixels") from exc
    if (decoded_width, decoded_height) != (width, image_height):
        raise ValueError("ICO bitmap dimensions do not match its header")
    mask_size = ((width + 31) // 32) * 4 * image_height
    # For an entry with no separate mask, the tail can overlap the XOR bytes.
    alpha = _mask(payload[-mask_size:], width, image_height)
    for index, masked in enumerate(alpha):
        if masked:
            rgba[index * 4 + 3] = 0
    return width, image_height, rgba


def decode_ico(raw, *, canvas=False):
    """Return width, height, and tightly packed straight RGBA bytes."""
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) < 6:
        raise ValueError("Invalid ICO header")
    raw = memoryview(raw).tobytes()
    reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
    if reserved or kind != 1 or not count or 6 + count * 16 > len(raw):
        raise ValueError("Invalid ICO directory")
    first_size = None
    last_size = None
    first_by_size = {}
    for index in range(count):
        _width, height, _colors, _reserved, planes, _bits, size, offset = struct.unpack_from(
            "<BBBBHHII", raw, 6 + index * 16)
        if not size or offset > len(raw) or size > len(raw) - offset:
            raise ValueError("ICO image data exceeds the file")
        if planes not in (0, 1):
            raise ValueError("Invalid ICO image planes")
        height = height or 256
        png = size >= 24 and raw.startswith(PNG_MAGIC, offset)
        if png:
            dimensions = struct.unpack_from(">II", raw, offset + 16)
        else:
            try:
                dimensions = _dib_layout(raw, offset, size, height)[:2]
            except ValueError:
                continue
        if first_size is None:
            first_size = dimensions
        last_size = dimensions
        selected = offset, size, height, png
        first_by_size.setdefault(dimensions, selected)
    if last_size is None:
        raise ValueError("ICO has no supported image data")
    if selected[3] and last_size[0] < first_size[0]:
        raise ValueError("ICO PNG is narrower than the initial image")
    offset, size, height, png = first_by_size[last_size] if canvas else selected
    payload = raw[offset:offset + size]
    if png:
        return _png(payload)
    return _dib(payload, height)
