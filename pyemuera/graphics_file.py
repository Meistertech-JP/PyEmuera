"""Decode and save off-screen bitmap payloads without a GUI dependency."""

import re
import struct
import zlib

from .errors import EraError, Unsupported
from .graphics_memory import Bitmap, native_color_table
from .native_store import original_save_file, safe_overlay
from .resources1824 import graphics_resource_path
from .sprite_images import _bmp_layout, _png_dimensions


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_DIMENSION = 8192


def _bitmap_bmp(raw):
    width, signed_height, offset, stride, pixel_bytes = _bmp_layout(raw, None)
    height = abs(signed_height)
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        return None
    if pixel_bytes != 3:
        raise Unsupported('Off-screen BMP import supports 24-bit uncompressed BMP')
    rgba = bytearray(width * height * 4)
    for y in range(height):
        row = height - 1 - y if signed_height > 0 else y
        pixels = raw[offset + row * stride:offset + row * stride + width * 3]
        start = y * width * 4
        end = start + width * 4
        rgba[start:end:4] = pixels[2::3]
        rgba[start + 1:end:4] = pixels[1::3]
        rgba[start + 2:end:4] = pixels[0::3]
        rgba[start + 3:end:4] = b'\xff' * width
    return Bitmap(width, height, rgba=rgba)


def _paeth(left, above, diagonal):
    guess = left + above - diagonal
    distances = abs(guess - left), abs(guess - above), abs(guess - diagonal)
    return (left, above, diagonal)[distances.index(min(distances))]


def _unfilter(row, prior, kind, channels):
    if kind == 0:
        return
    if kind not in (1, 2, 3, 4):
        raise ValueError('PNG filter')
    for i, value in enumerate(row):
        left = row[i - channels] if i >= channels else 0
        above = prior[i]
        diagonal = prior[i - channels] if i >= channels else 0
        if kind == 1:
            predictor = left
        elif kind == 2:
            predictor = above
        elif kind == 3:
            predictor = (left + above) // 2
        else:
            predictor = _paeth(left, above, diagonal)
        row[i] = (value + predictor) & 255


def _bitmap_png(raw):
    width, height = _png_dimensions(raw, None)
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        return None
    depth, color_type, _, _, interlace = struct.unpack_from('>BBBBB', raw, 24)
    if depth != 8 or color_type not in (2, 6) or interlace:
        raise Unsupported('Off-screen PNG import supports non-interlaced 8-bit RGB and RGBA')
    chunks = []
    pos = 8
    while pos < len(raw):
        size, kind = struct.unpack_from('>I4s', raw, pos)
        if kind == b'tRNS':
            raise Unsupported('Off-screen RGB PNG import does not support tRNS')
        if kind == b'IDAT':
            chunks.append(raw[pos + 8:pos + 8 + size])
        pos += 12 + size
    channels = 4 if color_type == 6 else 3
    stride = width * channels + 1
    size = height * stride
    inflater = zlib.decompressobj()
    scanlines = inflater.decompress(b''.join(chunks), size + 1)
    if not inflater.eof or inflater.unused_data or len(scanlines) != size:
        raise ValueError('PNG data size')
    previous = bytes(stride - 1)
    rgba = bytearray(width * height * 4)
    for y in range(height):
        offset = y * stride
        row = bytearray(scanlines[offset + 1:offset + stride])
        _unfilter(row, previous, scanlines[offset], channels)
        start = y * width * 4
        end = start + width * 4
        if channels == 4:
            rgba[start:end] = row
        else:
            for index in range(3):
                rgba[start + index:end:4] = row[index::3]
            rgba[start + 3:end:4] = b'\xff' * width
        previous = row
    return Bitmap(width, height, rgba=rgba)


def _copy_png_for_native(bitmap):
    if bitmap is None:
        return None
    pixels = bitmap.rgba
    for offset in range(3, len(pixels), 4):
        alpha = pixels[offset]
        if alpha != 255:
            colors = native_color_table(alpha)
            for index in range(offset - 3, offset):
                pixels[index] = colors[pixels[index]]
    return bitmap


def decode_pixels(raw):
    """Decode straight RGBA for v2 sprites; bitmap imports apply native rounding."""
    import os
    if os.name == 'nt':
        from .raster_windows import decode
        bitmap = decode(raw)
    else:
        try:
            bitmap = decode_portable(raw)
        except (ValueError, zlib.error) as exc:
            raise EraError(str(exc), code='E_RESOURCE') from exc
    if bitmap is None:
        raise EraError('Image exceeds the graphics budget', code='E_RESOURCE')
    for signature, fmt in ((PNG_SIGNATURE, 'png'), (b'BM', 'bmp'), (b'GIF8', 'gif'),
                           (b'\xff\xd8\xff', 'jpeg'), (b'II*\x00', 'tiff'), (b'MM\x00*', 'tiff'),
                           (b'\x00\x00\x01\x00', 'ico')):
        if raw.startswith(signature):
            bitmap.source_format = fmt
            break
    else:
        from .image_metafile import metafile_format
        bitmap.source_format = metafile_format(raw) or bitmap.source_format
    return bitmap


def decode_portable(raw):
    """Decode an image through the portable playback backend."""
    if raw.startswith(PNG_SIGNATURE):
        from .raster_stdlib import decode_png
        image = decode_png(raw)
        return Bitmap(*image.size, rgba=bytearray(image.rgba_bytes()))
    if raw.startswith(b'BM'):
        from .image_bmp import decode_bmp
        width, height, rgba = decode_bmp(raw)
    elif raw.startswith((b'GIF87a', b'GIF89a')):
        from .image_gif import decode_gif
        width, height, rgba = decode_gif(raw)
    elif raw.startswith(b'\xff\xd8\xff'):
        from .jpeg_stdlib import decode_jpeg
        width, height, rgba = decode_jpeg(raw)
    elif raw.startswith((b'II*\x00', b'MM\x00*')):
        from .image_tiff import decode_tiff
        width, height, rgba = decode_tiff(raw)
    elif raw.startswith(b'\x00\x00\x01\x00'):
        from .image_ico import decode_ico
        width, height, rgba = decode_ico(raw)
    else:
        from .image_metafile import decode_metafile, metafile_format
        if metafile_format(raw):
            return decode_metafile(raw)
        raise Unsupported('No portable decoder is available for this image format')
    return Bitmap(width, height, rgba=rgba)


def read_bitmap(path, *, extended=False):
    if path is None:
        return None
    try:
        raw = path.read_bytes()
        if extended:
            # Emuera's off-screen import rejects BigTIFF and returns zero.
            if raw.startswith((b'II+\x00', b'MM\x00+')):
                return None
            from .image_metafile import decode_metafile, metafile_format

            vector_format = metafile_format(raw)
            if vector_format:
                import os
                if os.name == 'nt':
                    from .raster_windows import decode
                    bitmap = decode(raw, canvas=True)
                    bitmap.source_format = vector_format
                    return bitmap
                return _copy_png_for_native(decode_metafile(raw))
            if raw.startswith(b'\x00\x00\x01\x00'):
                import os
                if os.name == 'nt':
                    from .raster_windows import decode
                    bitmap = decode(raw, canvas=True)
                    bitmap.source_format = 'ico'
                    return bitmap
                from .image_ico import decode_ico
                width, height, rgba = decode_ico(raw, canvas=True)
                return _copy_png_for_native(Bitmap(width, height, rgba=rgba, source_format='ico'))
            if raw.startswith((b'II*\x00', b'MM\x00*')):
                import os
                if os.name == 'nt':
                    from .raster_windows import decode
                    bitmap = decode(raw, canvas=True)
                    bitmap.source_format = 'tiff'
                    return bitmap
                from .image_tiff import decode_tiff
                width, height, rgba = decode_tiff(raw, canvas=True)
                return Bitmap(width, height, rgba=rgba, source_format='tiff')
            return _copy_png_for_native(decode_pixels(raw))
        if raw.startswith(b'BM'):
            return _bitmap_bmp(raw)
        if raw.startswith(PNG_SIGNATURE):
            return _copy_png_for_native(_bitmap_png(raw))
        if raw.startswith((b'GIF8', b'\xff\xd8\xff', b'II*\x00', b'MM\x00*', b'\x00\x00\x01\x00')):
            raise Unsupported('Image format is unavailable for off-screen import')
    except (OSError, ValueError, zlib.error):
        return None
    except EraError as exc:
        if exc.code != 'E_RESOURCE':
            raise
    return None


def _png_chunk(kind, payload):
    return (struct.pack('>I', len(payload)) + kind + payload
            + struct.pack('>I', zlib.crc32(payload, zlib.crc32(kind))))


def encode_png(bitmap):
    compressor = zlib.compressobj()
    data = []
    for y in range(bitmap.height):
        data.append(compressor.compress(b'\0' + bitmap.rgba_row(y)))
    data.append(compressor.flush())
    header = struct.pack('>IIBBBBB', bitmap.width, bitmap.height, 8, 6, 0, 0, 0)
    return (PNG_SIGNATURE + _png_chunk(b'IHDR', header)
            + _png_chunk(b'IDAT', b''.join(data)) + _png_chunk(b'IEND', b''))


def _output_path(vm, name):
    return safe_overlay(vm.data.root, 'native-saves', name)


def save_bitmap(vm, slot, bitmap):
    if bitmap is None:
        return 0
    path = _output_path(vm, f'img{slot:04d}.png')
    try:
        vm.saves.atomic_write(path, encode_png(bitmap))
    except EraError as exc:
        if exc.code != 'E_SAVE_IO':
            raise
        return 0
    return 1


def load_slot(vm, slot):
    name = f'img{slot:04d}.png'
    overlay = _output_path(vm, name)
    return read_bitmap(overlay if overlay.is_file() else original_save_file(vm, name),
                       extended=getattr(vm, "graphics_enabled", False))


def load_resource(vm, filename):
    path = graphics_resource_path(vm, filename)
    if path is not None:
        name = path.name.lower()
        if re.fullmatch(r'img[0-9]{4,10}\.png', name):
            original = original_save_file(vm, name)
            if original.parent.resolve() == path.parent:
                overlay = _output_path(vm, name)
                if overlay.is_file():
                    path = overlay
    return read_bitmap(path, extended=getattr(vm, "graphics_enabled", False))
