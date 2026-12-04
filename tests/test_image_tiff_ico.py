"""Straight-RGBA coverage for the portable TIFF and ICO decoders."""
import struct
import unittest
import zlib
from pathlib import Path
from zipfile import ZipFile

from pyemuera.image_ico import decode_ico
from pyemuera.image_tiff import decode_tiff


FIXTURE = Path(__file__).parent / 'fixtures/graphics_portable_formats.zip'


def _tiff(width, height, samples, pixels, *, order="<", compression=1, photometric=2,
          predictor=1, extra=(), rows_per_strip=None, planar=1, depth=8, color_map=()):
    rows_per_strip = height if rows_per_strip is None else rows_per_strip
    kind = {3: "H", 4: "I"}

    def pack(value_type, values):
        return struct.pack(order + kind[value_type] * len(values), *values)

    strips = []
    row_bytes = (width * samples * (depth or 1) + 7) // 8
    for start in range(0, height, rows_per_strip):
        count = min(rows_per_strip, height - start)
        strips.append(pixels[start * row_bytes:(start + count) * row_bytes])
    stored = [zlib.compress(strip) if compression in (8, 32946) else strip for strip in strips]
    tags = [
        (256, 4, pack(4, (width,))), (257, 4, pack(4, (height,))),
        (259, 3, pack(3, (compression,))),
        (262, 3, pack(3, (photometric,))), (273, 4, b""),
        (277, 3, pack(3, (samples,))), (278, 4, pack(4, (rows_per_strip,))),
        (279, 4, pack(4, tuple(len(strip) for strip in stored))),
        (284, 3, pack(3, (planar,))),
    ]
    if depth is not None:
        tags.append((258, 3, pack(3, (depth,) * samples)))
    if color_map:
        tags.append((320, 3, pack(3, color_map)))
    if extra:
        tags.append((338, 3, pack(3, extra)))
    if predictor != 1:
        tags.append((317, 3, pack(3, (predictor,))))
    tags.sort()
    directory = 2 + 12 * len(tags) + 4
    data_at = 8 + directory
    body, overflow = bytearray(struct.pack(order + "H", len(tags))), bytearray()
    strip_slot = None
    for tag, value_type, payload in tags:
        count = len(payload) // struct.calcsize(kind[value_type])
        if tag == 273:
            strip_slot = len(body) + 8
            body += struct.pack(order + "HHI", tag, value_type, len(stored)) + b"\0\0\0\0"
            continue
        if len(payload) <= 4:
            body += struct.pack(order + "HHI", tag, value_type, count) + payload.ljust(4, b"\0")
        else:
            body += struct.pack(order + "HHI", tag, value_type, count)
            body += struct.pack(order + "I", data_at + len(overflow))
            overflow += payload + b"\0" * (len(payload) % 2)
    body += struct.pack(order + "I", 0)
    offsets = []
    image = bytearray()
    for strip in stored:
        offsets.append(data_at + len(overflow) + len(image))
        image += strip
    if len(stored) == 1:
        struct.pack_into(order + "I", body, strip_slot, offsets[0])
    else:
        struct.pack_into(order + "I", body, strip_slot, data_at + len(overflow))
        image = pack(4, tuple(offsets)) + b"\0" * (len(stored) * 4 % 2) + image
        # Offsets were calculated before this table was inserted. Rebuild them.
        table = len(stored) * 4 + len(stored) * 4 % 2
        offsets = [offset + table for offset in offsets]
        image = pack(4, tuple(offsets)) + b"\0" * (len(stored) * 4 % 2) + b"".join(stored)
    mark = b"II" if order == "<" else b"MM"
    return mark + struct.pack(order + "HI", 42, 8) + body + overflow + image


class PortableTiffIcoTests(unittest.TestCase):
    def test_tiff_layout_pixels(self):
        pixels = bytes((10, 20, 30, 40, 50, 60, 7, 8, 9, 1, 2, 3))
        for order in ("<", ">"):
            width, height, rgba = decode_tiff(_tiff(2, 2, 3, pixels, order=order, rows_per_strip=1))
            self.assertEqual((width, height), (2, 2))
            self.assertEqual(bytes(rgba), bytes((
                10, 20, 30, 255, 40, 50, 60, 255, 7, 8, 9, 255, 1, 2, 3, 255)))
        encoded = bytes((10, 20, 30, 30, 30, 30))
        width, height, rgba = decode_tiff(_tiff(2, 1, 3, encoded, predictor=2))
        self.assertEqual(bytes(rgba), bytes((10, 20, 30, 255, 40, 50, 60, 255)))
        alpha = bytes((1, 2, 3, 4, 5, 6, 7, 128))
        for extra in ((), (0,), (2,)):
            with self.subTest(extra=extra):
                _width, _height, rgba = decode_tiff(_tiff(2, 1, 4, alpha, extra=extra))
                self.assertEqual(bytes(rgba), alpha)
        gray = bytes((0, 255))
        _width, _height, rgba = decode_tiff(_tiff(2, 1, 1, gray, photometric=1))
        self.assertEqual(bytes(rgba), bytes((0, 0, 0, 255, 255, 255, 255, 255)))

    def test_associated_tiff_alpha_is_copied_without_round_tripping(self):
        # Native GGETCOLOR for an already premultiplied TIFF. The 16.16
        # reciprocal makes the fully scaled green 254 instead of 255 at alpha 7.
        data = _tiff(2, 1, 4, bytes((3, 7, 9, 7, 0, 0, 255, 0)), extra=(1,))
        self.assertEqual(decode_tiff(data), (2, 1, bytes((109, 254, 255, 7, 0, 0, 255, 0))))
        self.assertEqual(decode_tiff(data, canvas=True), (2, 1, bytes((109, 254, 255, 7, 0, 0, 0, 0))))

    def test_gray16_emulates_native_quantization_boundaries(self):
        samples = (0, 124, 125, 126, 127, 128, 379, 32758, 32759, 32776, 32777, 65535)
        cases = (
            (0, "<", [255, 255, 254, 254, 254, 254, 254, 128, 128, 128, 127, 0]),
            (1, ">", [0, 0, 0, 0, 1, 1, 2, 127, 128, 128, 128, 255]),
        )
        for photometric, order, levels in cases:
            with self.subTest(photometric=photometric):
                pixels = struct.pack(order + "12H", *samples)
                data = _tiff(6, 2, 1, pixels, order=order, rows_per_strip=1,
                             depth=16, photometric=photometric)
                width, height, rgba = decode_tiff(data)
                self.assertEqual((width, height), (6, 2))
                self.assertEqual([list(rgba[n::4]) for n in range(3)], [levels] * 3)
                self.assertEqual(rgba[3::4], bytes([255]) * len(samples))

    def test_rgb16_emulates_native_quantization_boundaries(self):
        samples = (0, 155, 156, 32507, 32508, 32768, 65149, 65534, 65535)
        levels = [0, 0, 1, 126, 127, 128, 254, 255, 255]
        expected = bytes(channel for i in range(0, len(levels), 3)
                         for channel in (*levels[i:i + 3], 255))
        for order in ("<", ">"):
            with self.subTest(order=order):
                raw = _tiff(3, 1, 3, struct.pack(order + "9H", *samples), order=order, depth=16)
                self.assertEqual(decode_tiff(raw), (3, 1, expected))

    def test_packed_tiff_rows_and_palette_indices(self):
        # BitsPerSample defaults to 1. Each three-pixel scanline has five pad bits.
        bilevel = _tiff(3, 2, 1, bytes((0b10100000, 0b01000000)), depth=None, photometric=1)
        width, height, rgba = decode_tiff(bilevel)
        self.assertEqual((width, height), (3, 2))
        self.assertEqual(list(rgba[::4]), [255, 0, 255, 0, 255, 0])
        self.assertEqual(list(rgba[3::4]), [255] * 6)

        # Palette entries address their original packed index, not a scaled channel.
        color_map = (0, 65535, 0, 65535, 0, 0, 0, 65535, 0, 0, 65535, 0)
        indexed = _tiff(3, 2, 1, bytes((0b01101100, 0b11100100)), depth=2,
                        photometric=3, color_map=color_map, compression=8)
        width, height, rgba = decode_tiff(indexed)
        self.assertEqual((width, height), (3, 2))
        self.assertEqual(bytes(rgba), bytes((
            255, 0, 0, 255, 0, 0, 255, 255, 255, 255, 0, 255,
            255, 255, 0, 255, 0, 0, 255, 255, 255, 0, 0, 255,
        )))

    def test_tiff_deflate_rejects_decoded_strip_length_mismatch(self):
        image = bytearray(_tiff(2, 1, 1, bytes((10, 30)), photometric=1, compression=8))
        count = struct.unpack_from('<H', image, 8)[0]
        for index in range(count):
            field = 10 + 12 * index
            if struct.unpack_from('<H', image, field)[0] == 256:
                struct.pack_into('<I', image, field + 8, 1)
                break
        with self.assertRaisesRegex(ValueError, 'strip size'):
            decode_tiff(image)

    def test_tiff_rejects_unsupported_or_damaged_input(self):
        for blob in (b"", b"II\x2b\x00" + bytes(20), b"MM\x00\x2a\x00\x00\x00\x04"):
            with self.assertRaises(ValueError):
                decode_tiff(blob)
        pixels = bytes((1, 2, 3, 4, 5, 6))
        with self.assertRaises(ValueError):
            decode_tiff(_tiff(2, 1, 3, pixels, compression=7))
        with self.assertRaises(ValueError):
            decode_tiff(_tiff(2, 1, 3, pixels, photometric=6))

    def test_ico_directory_selection_and_rejection(self):
        with ZipFile(FIXTURE) as archive:
            png = archive.read("png.ico")
        width, height, first = decode_ico(png)
        self.assertEqual((width, height), (16, 16))
        directory = struct.pack("<BBBBHHII", 8, 8, 0, 0, 1, 32, len(png) - 22, 22)
        smaller = bytearray(png[:6] + directory + png[22:])
        struct.pack_into("<H", smaller, 4, 1)
        _width, _height, second = decode_ico(smaller)
        self.assertEqual(second, first)
        both = struct.pack("<HHH", 0, 1, 2) + directory + struct.pack(
            "<BBBBHHII", 16, 16, 0, 0, 1, 32, len(png) - 22, 22 + 16) + png[22:]
        _width, _height, selected = decode_ico(both)
        self.assertEqual(selected, first)
        for blob in (b"", b"\x00\x00\x02\x00\x01\x00" + bytes(16), b"\x00\x00\x01\x00\x00\x00",
                     b"\x00\x00\x01\x00\x01\x00" + bytes(16)):
            with self.assertRaises(ValueError):
                decode_ico(blob)


if __name__ == "__main__":
    unittest.main()
