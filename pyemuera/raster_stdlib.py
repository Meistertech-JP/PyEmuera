"""Small RGBA raster and PNG codec, implemented with Python's standard library.

This is purpose-built code for the experimental GUI, not a Pillow substitute.
PNG: non-interlaced 8-bit grey/RGB/grey-alpha/RGBA and 1/2/4/8-bit palettes.
All five PNG filters, palette transparency and RGB/grey tRNS are supported.
Additional legal PNG sample sizes and Adam7 use png_extra. APNG animation and colour-management transforms are unsupported.
Reference: https://www.w3.org/TR/png-3/ (no third-party codec code is included).
"""
from __future__ import annotations

from array import array
from enum import IntEnum
from pathlib import Path
import re
import struct
import sys
import zlib


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_SIDE = 8192
MAX_PIXELS = 32 * 1024 * 1024
_LITTLE = sys.byteorder == 'little'
_ALPHA_RUNS = re.compile(b'\x00+|\xff+|[^\x00\xff]+')
_SOLID_RUNS = re.compile(rb'(.{4})\1{7,}', re.DOTALL)


class Transpose(IntEnum):
    FLIP_LEFT_RIGHT = 0
    FLIP_TOP_BOTTOM = 1


class Resampling(IntEnum):
    NEAREST = 0
    BILINEAR = 1


def _pack(color):
    r, g, b, a = color
    return int(r) | (int(g) << 8) | (int(b) << 16) | (int(a) << 24)


def _unpack(pixel):
    return pixel & 255, (pixel >> 8) & 255, (pixel >> 16) & 255, pixel >> 24


def _dimensions(width, height):
    width, height = int(width), int(height)
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError('Unsupported raster dimensions')
    return width, height


def _chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)


def _from_rgba(width, height, data):
    result = Raster(width, height)
    result.pixels = array('I')
    result.pixels.frombytes(data)
    if not _LITTLE:
        result.pixels.byteswap()
    if len(result.pixels) != width * height:
        raise ValueError('RGBA byte count mismatch')
    result._opaque = None
    result._solid = None
    return result


def _unfilter_paeth(row, previous, bpp):
    """Undo Paeth independently for each byte position within a pixel."""
    # A zero residual keeps an identical left/upper-left pair in sync. This
    # applies independently to colour and alpha, including packed-index PNGs.
    if row.count(0) == len(row):
        return previous
    lanes = []
    for lane in range(bpp):
        residual = row[lane::bpp]
        above_row = previous[lane::bpp]
        start = len(residual) - len(residual.lstrip(b'\0'))
        if start == len(residual):
            decoded = above_row
        else:
            # Greyscale artwork stored as RGB often has identical channels.
            for prior_residual, prior_above, prior_decoded in lanes:
                if residual == prior_residual and above_row == prior_above:
                    decoded = prior_decoded
                    break
            else:
                # Leave the leading zero residuals and any synchronized tail
                # as a bulk copy of the previous row.
                decoded = above_row[:]
                last = len(residual.rstrip(b'\0'))
                upper_left = left = above_row[start - 1] if start else 0
                for i in range(start, len(residual)):
                    above = above_row[i]
                    if left == upper_left:
                        if i >= last:
                            break
                        predictor = above
                    elif above == upper_left or left == above:
                        predictor = left
                    else:
                        # Compare 3*c-a-b with both endpoints. At the outer
                        # boundaries the endpoint wins the tie against c.
                        threshold = 3 * upper_left - left - above
                        if left < above:
                            predictor = above if threshold <= left else left if threshold >= above else upper_left
                        else:
                            predictor = left if threshold <= above else above if threshold >= left else upper_left
                    left = (residual[i] + predictor) & 255
                    decoded[i] = left
                    upper_left = above
        row[lane::bpp] = decoded
        lanes.append((residual, above_row, decoded))
    return row




def decode_png(blob):
    if blob[:8] != PNG_SIGNATURE:
        raise ValueError('Only PNG image files are supported')
    position, header, palette, transparency, ended = 8, None, None, None, False
    compressed = bytearray()
    while position + 12 <= len(blob):
        size = struct.unpack_from('>I', blob, position)[0]
        kind = blob[position + 4:position + 8]
        if size > len(blob) - position - 12:
            raise ValueError('Truncated PNG chunk')
        data = blob[position + 8:position + 8 + size]
        checksum = struct.unpack_from('>I', blob, position + 8 + size)[0]
        if zlib.crc32(kind + data) & 0xffffffff != checksum:
            raise ValueError('PNG checksum mismatch')
        if kind == b'IHDR':
            if header is not None or position != 8 or size != 13:
                raise ValueError('Invalid PNG header')
            header = struct.unpack('>IIBBBBB', data)
        elif kind == b'PLTE':
            palette = data
        elif kind == b'tRNS':
            transparency = data
        elif kind == b'IDAT':
            compressed.extend(data)
        elif kind == b'IEND':
            ended = True
            break
        elif kind and not kind[0] & 32:
            raise ValueError('Unsupported critical PNG chunk')
        position += size + 12
    if header is None or not ended:
        raise ValueError('Incomplete PNG image')
    width, height, depth, color, compression, filtering, interlace = header
    width, height = _dimensions(width, height)
    if compression or filtering:
        raise ValueError('Unsupported PNG compression or filter method')
    if interlace or depth == 16 or (color == 0 and depth in (1, 2, 4)):
        from .png_extra import decode_png_extra
        rgba = decode_png_extra(width, height, depth, color, interlace, palette, transparency, compressed)
        return _from_rgba(width, height, rgba)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if channels is None or (color == 3 and depth not in (1, 2, 4, 8)) or (color != 3 and depth != 8):
        raise ValueError('Unsupported PNG colour type or bit depth')
    stride = (width * channels * depth + 7) // 8
    bpp = max(1, (channels * depth + 7) // 8)
    expected = (stride + 1) * height
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError('Invalid PNG compressed data') from exc
    if len(raw) != expected or not decoder.eof or decoder.unused_data:
        raise ValueError('Invalid PNG decompressed length')
    previous = bytearray(stride)
    scanlines = bytearray(stride * height)
    # Independent byte-lane sums use Python's C-backed big integers. Masking
    # low seven bits before adding prevents carry between adjacent bytes.
    low = int.from_bytes(b'\x7f' * stride, 'little')
    high = int.from_bytes(b'\x80' * stride, 'little')
    limit = (1 << (stride * 8)) - 1
    for y in range(height):
        offset = y * (stride + 1)
        method = raw[offset]
        row = bytearray(raw[offset + 1:offset + 1 + stride])
        if method == 1:
            value = int.from_bytes(row, 'little')
            distance = bpp
            while distance < stride:
                shifted = (value << (distance * 8)) & limit
                value = ((value & low) + (shifted & low)) ^ ((value ^ shifted) & high)
                distance *= 2
            row = bytearray(value.to_bytes(stride, 'little'))
        elif method == 2:
            first, second = int.from_bytes(row, 'little'), int.from_bytes(previous, 'little')
            value = ((first & low) + (second & low)) ^ ((first ^ second) & high)
            row = bytearray(value.to_bytes(stride, 'little'))
        elif method == 3:
            for i in range(stride):
                row[i] = (row[i] + ((row[i - bpp] if i >= bpp else 0) + previous[i]) // 2) & 255
        elif method == 4:
            row = _unfilter_paeth(row, previous, bpp)
        elif method != 0:
            raise ValueError('Unknown PNG filter')
        scanlines[y * stride:(y + 1) * stride] = row
        previous = row
    count = width * height
    if color == 6:
        return _from_rgba(width, height, scanlines)
    rgba = bytearray(count * 4)
    if color == 2:
        rgba[0::4], rgba[1::4], rgba[2::4] = scanlines[0::3], scanlines[1::3], scanlines[2::3]
        rgba[3::4] = b'\xff' * count
        if transparency is not None:
            if len(transparency) != 6:
                raise ValueError('Invalid RGB transparency')
            key = struct.unpack('>HHH', transparency)
            for i in range(count):
                if tuple(scanlines[i * 3:i * 3 + 3]) == key:
                    rgba[i * 4 + 3] = 0
    elif color in (0, 4):
        grey = scanlines if color == 0 else scanlines[0::2]
        rgba[0::4] = grey
        rgba[1::4] = grey
        rgba[2::4] = grey
        rgba[3::4] = b'\xff' * count if color == 0 else scanlines[1::2]
        if color == 0 and transparency is not None:
            if len(transparency) != 2:
                raise ValueError('Invalid grey transparency')
            key = struct.unpack('>H', transparency)[0]
            for i, value in enumerate(grey):
                if value == key:
                    rgba[i * 4 + 3] = 0
    else:
        if not palette or len(palette) % 3 or len(palette) > 768:
            raise ValueError('Invalid PNG palette')
        entries = [bytes((*palette[i:i + 3], transparency[i // 3] if transparency and i // 3 < len(transparency) else 255)) for i in range(0, len(palette), 3)]
        mask = (1 << depth) - 1
        for y in range(height):
            for x in range(width):
                index = (scanlines[y * stride + x * depth // 8] >> (8 - depth - x * depth % 8)) & mask
                if index >= len(entries):
                    raise ValueError('PNG palette index out of bounds')
                start = (y * width + x) * 4
                rgba[start:start + 4] = entries[index]
    return _from_rgba(width, height, rgba)


class Raster:
    mode = 'RGBA'

    def __init__(self, width, height, color=(0, 0, 0, 0)):
        self.width, self.height = _dimensions(width, height)
        self.size = self.width, self.height
        self.pixels = array('I', [_pack(color)]) * (self.width * self.height)
        self.version = 0
        self._opaque = color[3] == 255
        self._solid = tuple(color)
        self._alpha_spans = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def changed(self):
        self.version += 1
        self._opaque = None
        self._solid = None
        self._alpha_spans = None

    def is_opaque(self):
        if self._opaque is None:
            self._opaque = all(value >> 24 == 255 for value in self.pixels)
        return self._opaque

    def _alpha_span_rows(self):
        """Cache transparent, opaque and flat runs at a bounded memory cost.

        Rounded panels and portraits are mostly opaque or transparent. A
        Python loop over every pixel on every redraw is unnecessary: only
        their antialiased edges require individual arithmetic. Flat translucent
        panels use the existing exact integer-lane blend. Regex scans bytes in
        C; compact row arrays retain at most 64 runs per row.
        A highly fragmented row uses the ordinary pixel loop instead.
        """
        if self._alpha_spans is None:
            raw = self.rgba_bytes()
            alpha = raw[3::4]
            rows = []
            for y in range(self.height):
                row = alpha[y * self.width:(y + 1) * self.width]
                spans = array('I')
                for match in _ALPHA_RUNS.finditer(row):
                    a = row[match.start()]
                    kind = 0 if a == 0 else 2 if a == 255 else 1
                    if kind == 1:
                        begin = match.start()
                        pixels = raw[(y * self.width + begin) * 4:(y * self.width + match.end()) * 4]
                        cursor = begin
                        for solid in _SOLID_RUNS.finditer(pixels):
                            # The byte search can start between RGBA pixels.
                            # Round inward to retain complete identical pixels.
                            lo = begin + (solid.start() + 3) // 4
                            hi = begin + solid.end() // 4
                            if cursor < lo:
                                spans.extend((lo | (1 << 30), 0))
                            pixel = self.pixels[y * self.width + lo]
                            spans.extend((hi | (3 << 30), pixel))
                            cursor = hi
                            if len(spans) > 128:
                                break
                        if cursor < match.end():
                            spans.extend((match.end() | (1 << 30), 0))
                    else:
                        spans.extend((match.end() | (kind << 30), 0))
                    if len(spans) > 128:
                        spans = None
                        break
                rows.append(spans)
            self._alpha_spans = rows
        return self._alpha_spans

    def copy(self):
        result = Raster(*self.size)
        result.pixels = self.pixels[:]
        result._opaque = self._opaque
        result._solid = self._solid
        return result

    def convert(self, mode):
        if mode != 'RGBA':
            raise ValueError('This raster stores RGBA only')
        return self.copy()

    def getpixel(self, point):
        x, y = point
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError('Pixel outside raster')
        return _unpack(self.pixels[y * self.width + x])

    def putpixel(self, point, color):
        x, y = point
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError('Pixel outside raster')
        self.pixels[y * self.width + x] = _pack(color)
        self.changed()

    def getdata(self):
        return map(_unpack, self.pixels)

    def putdata(self, data):
        values = array('I', map(_pack, data))
        if len(values) != len(self.pixels):
            raise ValueError('Pixel count mismatch')
        self.pixels = values
        self.changed()

    def paste(self, color, box=None):
        left, top, right, bottom = box or (0, 0, *self.size)
        left, top, right, bottom = max(0, left), max(0, top), min(self.width, right), min(self.height, bottom)
        if left >= right or top >= bottom:
            return
        pixel = _pack(color)
        if left == 0 and right == self.width and top == 0 and bottom == self.height:
            self.pixels = array('I', [pixel]) * len(self.pixels)
            self.changed()
            self._opaque = color[3] == 255
            self._solid = tuple(color)
            return
        row = array('I', [pixel]) * (right - left)
        for y in range(top, bottom):
            self.pixels[y * self.width + left:y * self.width + right] = row
        self.changed()

    def crop(self, box):
        left, top, right, bottom = map(int, box)
        result = Raster(right - left, bottom - top)
        x0, y0, x1, y1 = max(0, left), max(0, top), min(self.width, right), min(self.height, bottom)
        if x0 >= x1 or y0 >= y1:
            return result
        for y in range(y0, y1):
            start = (y - top) * result.width + x0 - left
            result.pixels[start:start + x1 - x0] = self.pixels[y * self.width + x0:y * self.width + x1]
        result._opaque = self._opaque if (x0, y0, x1, y1) == (left, top, right, bottom) else None
        result._solid = self._solid if (x0, y0, x1, y1) == (left, top, right, bottom) else None
        return result

    def transpose(self, method):
        result = Raster(*self.size)
        for y in range(self.height):
            row = self.pixels[y * self.width:(y + 1) * self.width]
            if method == Transpose.FLIP_LEFT_RIGHT:
                row.reverse()
                dest_y = y
            elif method == Transpose.FLIP_TOP_BOTTOM:
                dest_y = self.height - y - 1
            else:
                raise ValueError('Unsupported transpose')
            result.pixels[dest_y * self.width:(dest_y + 1) * self.width] = row
        result._opaque = self._opaque
        result._solid = self._solid
        return result

    def resize(self, size, resample=Resampling.BILINEAR):
        width, height = _dimensions(*size)
        if (width, height) == self.size:
            return self.copy()
        if self._solid is not None:
            return Raster(width, height, self._solid)
        result = Raster(width, height)
        source, target = self.pixels, result.pixels
        if resample == Resampling.NEAREST:
            xs = [min(self.width - 1, (2 * x + 1) * self.width // (2 * width)) for x in range(width)]
            for y in range(height):
                sy = min(self.height - 1, (2 * y + 1) * self.height // (2 * height)) * self.width
                target[y * width:(y + 1) * width] = array('I', (source[sy + x] for x in xs))
            result._opaque = self._opaque
        else:
            def positions(old, new):
                items = []
                for i in range(new):
                    scaled = max(0, min((old - 1) * 256, ((2 * i + 1) * old * 128 // new) - 128))
                    base, fraction = scaled >> 8, scaled & 255
                    items.append((base, min(old - 1, base + 1), fraction))
                return items
            xs, ys = positions(self.width, width), positions(self.height, height)
            opaque = self.is_opaque()
            # Interpolation is separable, without an intermediate rounding.
            # Keep only the two horizontal rows needed by the current output
            # row instead of premultiplying an entire large source bitmap.
            rounding = 32768 | (32768 << 24) | (32768 << 48)
            def horizontal(yy):
                row = source[yy * self.width:(yy + 1) * self.width]
                if opaque:
                    packed = [(p & 255) | ((p & 0xff00) << 16) | ((p & 0xff0000) << 32) for p in row]
                else:
                    packed = []
                    for p in row:
                        a = p >> 24
                        packed.append(((p & 255) * a) | ((((p >> 8) & 255) * a) << 32) | ((((p >> 16) & 255) * a) << 64) | (a << 96))
                return [packed[x0] * (256 - fx) + packed[x1] * fx for x0, x1, fx in xs]
            rows = {}
            for y, (y0, y1, fy) in enumerate(ys):
                first = rows.get(y0)
                if first is None:
                    first = horizontal(y0)
                second = first if y1 == y0 else rows.get(y1)
                if second is None:
                    second = horizontal(y1)
                rows = {y0: first, y1: second}
                top, lower = 256 - fy, fy
                dest = y * width
                for x, (upper, below) in enumerate(zip(first, second)):
                    value = upper * top + below * lower
                    if opaque:
                        value += rounding
                        target[dest + x] = ((value >> 16) & 255) | ((value >> 32) & 0xff00) | ((value >> 48) & 0xff0000) | 0xff000000
                    else:
                        alpha = value >> 96
                        if alpha:
                            half = alpha // 2
                            r = ((value & 0xffffffff) + half) // alpha
                            g = (((value >> 32) & 0xffffffff) + half) // alpha
                            b = (((value >> 64) & 0xffffffff) + half) // alpha
                            a = (alpha + 32768) >> 16
                            target[dest + x] = r | (g << 8) | (b << 16) | (a << 24)
            result._opaque = opaque
        result._solid = None
        return result

    def alpha_composite(self, source, position=(0, 0)):
        x, y = map(int, position)
        left, top, right, bottom = max(0, x), max(0, y), min(self.width, x + source.width), min(self.height, y + source.height)
        if left >= right or top >= bottom:
            return
        if source is self:
            source = self.copy()
        src, dest, width = source.pixels, self.pixels, right - left
        opaque_source = source.is_opaque()
        opaque_dest = self.is_opaque()
        if source._solid is not None and opaque_dest and 0 < source._solid[3] < 255:
            self._blend_solid_opaque(source._solid, left, top, right, bottom)
            return
        # Small glyphs do not amortize a row index. Larger sprites reuse it
        # across redraws through the host's existing transformed-image cache.
        rows = source._alpha_span_rows() if not opaque_source and source.width * source.height >= 4096 else None
        for yy in range(top, bottom):
            si = (yy - y) * source.width + left - x
            di = yy * self.width + left
            if opaque_source:
                dest[di:di + width] = src[si:si + width]
                continue
            spans = rows[yy - y] if rows is not None else None
            if spans is None:
                spans = (source.width | (1 << 30), 0)
            start = 0
            for index in range(0, len(spans), 2):
                span = spans[index]
                stop, kind = span & 0x3fffffff, span >> 30
                lo, hi = max(start, left - x), min(stop, right - x)
                start = stop
                if lo >= hi or kind == 0:
                    continue
                begin, end = lo - (left - x), hi - (left - x)
                if kind == 2:
                    dest[di + begin:di + end] = src[si + begin:si + end]
                    continue
                if kind == 3 and opaque_dest:
                    self._blend_solid_opaque(_unpack(spans[index + 1]), x + lo, yy, x + hi, yy + 1)
                    continue
                for offset in range(begin, end):
                    s = src[si + offset]
                    sa = s >> 24
                    if sa == 0:
                        continue
                    if sa == 255:
                        dest[di + offset] = s
                        continue
                    d = dest[di + offset]
                    da = d >> 24
                    if da == 0:
                        dest[di + offset] = s
                        continue
                    inv = 255 - sa
                    if opaque_dest or da == 255:
                        r = ((s & 255) * sa + (d & 255) * inv + 127) // 255
                        g = (((s >> 8) & 255) * sa + ((d >> 8) & 255) * inv + 127) // 255
                        b = (((s >> 16) & 255) * sa + ((d >> 16) & 255) * inv + 127) // 255
                        dest[di + offset] = r | (g << 8) | (b << 16) | 0xff000000
                    else:
                        alpha = sa * 255 + da * inv
                        half = alpha // 2
                        r = ((s & 255) * sa * 255 + (d & 255) * da * inv + half) // alpha
                        g = (((s >> 8) & 255) * sa * 255 + ((d >> 8) & 255) * da * inv + half) // alpha
                        b = (((s >> 16) & 255) * sa * 255 + ((d >> 16) & 255) * da * inv + half) // alpha
                        dest[di + offset] = r | (g << 8) | (b << 16) | (((alpha + 127) // 255) << 24)
        self.changed()
        if opaque_dest:
            self._opaque = True

    def _blend_solid_opaque(self, color, left, top, right, bottom):
        """Blend a solid colour into an already clipped opaque region."""
        r, g, b, a = color
        inverse = 255 - a
        full_rows = left == 0 and right == self.width
        pixels = (right - left) * (bottom - top) if full_rows else right - left
        starts = (
            (top * self.width,)
            if full_rows
            else range(top * self.width + left, bottom * self.width + left, self.width)
        )
        if pixels >= 4096:
            # Apply the integer blend independently to each byte lane. Limit
            # temporary buffers to 65,536 pixels even for very large images.
            tables = tuple(
                bytes((channel * a + value * inverse + 127) // 255 for value in range(256))
                for channel in (r, g, b, 255)
            )
            for start in starts:
                stop = start + pixels
                for offset in range(start, stop, 65536):
                    end = min(offset + 65536, stop)
                    values = self.pixels[offset:end]
                    if not _LITTLE:
                        values.byteswap()
                    rgba = values.tobytes()
                    result = bytearray(len(rgba))
                    for lane, table in enumerate(tables):
                        result[lane::4] = rgba[lane::4].translate(table)
                    values = array('I')
                    values.frombytes(result)
                    if not _LITTLE:
                        values.byteswap()
                    self.pixels[offset:end] = values
        else:
            # Small spans avoid building four tables. Each 16-bit lane can
            # hold the largest weighted byte plus the rounding adjustment.
            byte_count = pixels * 4
            unit = int.from_bytes(b'\x01\x00' * byte_count, 'little')
            low_mask, rounding = unit * 255, unit * 128
            source = int.from_bytes(bytes((r, 0, g, 0, b, 0, 255, 0)) * pixels, 'little') * a
            for start in starts:
                values = self.pixels[start:start + pixels]
                if not _LITTLE:
                    values.byteswap()
                wide = bytearray(byte_count * 2)
                wide[::2] = values.tobytes()
                weighted = int.from_bytes(wide, 'little') * inverse + source + rounding
                weighted += (weighted >> 8) & low_mask
                output = weighted.to_bytes(byte_count * 2, 'little')[1::2]
                values = array('I')
                values.frombytes(output)
                if not _LITTLE:
                    values.byteswap()
                self.pixels[start:start + pixels] = values
        self.changed()
        self._opaque = True

    def rgba_bytes(self):
        pixels = self.pixels if _LITTLE else self.pixels[:]
        if not _LITTLE:
            pixels.byteswap()
        return pixels.tobytes()

    def png_bytes(self):
        raw = self.rgba_bytes()
        stride = self.width * 4
        scan = bytearray((stride + 1) * self.height)
        for y in range(self.height):
            scan[y * (stride + 1) + 1:(y + 1) * (stride + 1)] = raw[y * stride:(y + 1) * stride]
        header = struct.pack('>IIBBBBB', self.width, self.height, 8, 6, 0, 0, 0)
        return PNG_SIGNATURE + _chunk(b'IHDR', header) + _chunk(b'IDAT', zlib.compress(scan, 6)) + _chunk(b'IEND', b'')

    def ppm_bytes(self):
        """Opaque frame transport for Tk PhotoImage; alpha is already composited."""
        raw = self.rgba_bytes()
        rgb = bytearray(self.width * self.height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[0::4], raw[1::4], raw[2::4]
        return f'P6\n{self.width} {self.height}\n255\n'.encode('ascii') + rgb

    def save(self, path):
        Path(path).write_bytes(self.png_bytes())


def new(mode, size, color=(0, 0, 0, 0)):
    if mode != 'RGBA':
        raise ValueError('This raster stores RGBA only')
    return Raster(*size, color)


def open(path):
    return decode_png(Path(path).read_bytes())


def frombytes(mode, size, data):
    if mode != 'RGBA':
        raise ValueError('This raster stores RGBA only')
    _dimensions(*size)
    return _from_rgba(*size, data)
