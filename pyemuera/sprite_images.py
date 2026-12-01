"""Read sprite image dimensions and uncompressed BMP pixels."""

import struct
import zlib

from .errors import EraError, Unsupported


def _bad_image(location):
    return EraError('Invalid sprite image', location, code='E_RESOURCE')


def _bmp_layout(raw, location):
    if len(raw) < 54:
        raise _bad_image(location)
    file_size, offset, dib_size = struct.unpack_from('<I4xII', raw, 2)
    width, height, planes, bits, compression = struct.unpack_from('<iiHHI', raw, 18)
    if dib_size < 40 or width <= 0 or not height or planes != 1:
        raise _bad_image(location)
    if compression != 0 or bits not in (24, 32):
        raise Unsupported('Sprite BMP requires uncompressed 24- or 32-bit pixels', location)
    stride = ((width * bits + 31) // 32) * 4
    if not 14 + dib_size <= offset <= file_size <= len(raw) or offset + stride * abs(height) > file_size:
        raise _bad_image(location)
    return width, height, offset, stride, bits // 8


def dimensions(raw, location):
    if raw.startswith(b'BM'):
        width, height, _, _, _ = _bmp_layout(raw, location)
        return width, abs(height)
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return _png_dimensions(raw, location)
    raise Unsupported('Unsupported sprite image format (expected BMP or PNG)', location)


def bmp_rgb(raw, x, y):
    if not raw.startswith(b'BM'):
        raise Unsupported('SPRITEGETCOLOR currently supports uncompressed BMP resources')
    _, height, offset, stride, pixel_bytes = _bmp_layout(raw, None)
    row = height - 1 - y if height > 0 else y
    pixel = offset + row * stride + x * pixel_bytes
    blue, green, red = raw[pixel:pixel + 3]
    return red, green, blue


def _png_dimensions(raw, location):
    position, dimensions, image_data = 8, None, False
    while position + 12 <= len(raw):
        length, kind = struct.unpack_from('>I4s', raw, position)
        end = position + 8 + length
        if end + 4 > len(raw):
            break
        if zlib.crc32(memoryview(raw)[position + 4:end]) != struct.unpack_from('>I', raw, end)[0]:
            break
        if position == 8:
            if kind != b'IHDR' or length != 13:
                break
            width, height, depth, color, compression, filter_method, interlace = struct.unpack_from(
                '>IIBBBBB', raw, position + 8
            )
            depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
            if (not 0 < width < 2**31 or not 0 < height < 2**31 or depth not in depths.get(color, ())
                    or compression or filter_method or interlace not in (0, 1)):
                break
            dimensions = width, height
        elif kind == b'IDAT':
            image_data |= length > 0
        elif kind == b'IEND':
            if not length and image_data and end + 4 == len(raw):
                return dimensions
            break
        position = end + 4
    raise _bad_image(location)
