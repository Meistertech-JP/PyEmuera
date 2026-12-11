"""Straight-RGBA coverage for the portable TIFF and ICO decoders."""
from hashlib import sha256
import json
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib
from pathlib import Path
from zipfile import ZipFile

from pyemuera.graphics_file import decode_portable, encode_png, read_bitmap
from pyemuera.graphics_memory import Bitmap
from pyemuera.image_ico import decode_ico
from pyemuera.image_tiff import decode_tiff


FIXTURE = Path(__file__).parent / 'fixtures/graphics_portable_formats.zip'


def _ico(*entries):
    offset = 6 + 16 * len(entries)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    for width, height, bits, payload in entries:
        directory.extend(struct.pack("<BBBBHHII", width, height, 0, 0, 1, bits, len(payload), offset))
        offset += len(payload)
    return bytes(directory) + b"".join(entry[3] for entry in entries)


def _tiff(width, height, samples, pixels, *, order="<", compression=1, photometric=2,
          predictor=1, extra=(), rows_per_strip=None, planar=1, depth=8, color_map=(),
          stored=None, fill_order=None, t4_options=None, t6_options=None, tile_size=None):
    rows_per_strip = height if rows_per_strip is None else rows_per_strip
    kind = {3: "H", 4: "I"}

    def pack(value_type, values):
        return struct.pack(order + kind[value_type] * len(values), *values)

    if stored is None:
        strips = []
        row_bytes = (width * samples * (depth or 1) + 7) // 8
        for start in range(0, height, rows_per_strip):
            count = min(rows_per_strip, height - start)
            strips.append(pixels[start * row_bytes:(start + count) * row_bytes])
        stored = [zlib.compress(strip) if compression in (8, 32946) else strip for strip in strips]
    offsets_tag, counts_tag = (273, 279) if tile_size is None else (324, 325)
    tags = [
        (256, 4, pack(4, (width,))), (257, 4, pack(4, (height,))),
        (259, 3, pack(3, (compression,))),
        (262, 3, pack(3, (photometric,))), (offsets_tag, 4, b""),
        (277, 3, pack(3, (samples,))),
        (counts_tag, 4, pack(4, tuple(len(strip) for strip in stored))),
        (284, 3, pack(3, (planar,))),
    ]
    if tile_size is None:
        tags.append((278, 4, pack(4, (rows_per_strip,))))
    else:
        tile_width, tile_height = tile_size
        tags.extend(((322, 4, pack(4, (tile_width,))), (323, 4, pack(4, (tile_height,)))))
    if fill_order is not None:
        tags.append((266, 3, pack(3, (fill_order,))))
    if t4_options is not None:
        tags.append((292, 4, pack(4, (t4_options,))))
    if t6_options is not None:
        tags.append((293, 4, pack(4, (t6_options,))))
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
        if tag == offsets_tag:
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


_EOFB = "000000000001000000000001"


def _fax_bytes(codes, fill_order=1):
    bits = "".join(codes.split())
    bits += "0" * (-len(bits) % 8)
    chunks = (bits[index:index + 8] for index in range(0, len(bits), 8))
    return bytes(int(chunk if fill_order == 1 else chunk[::-1], 2) for chunk in chunks)


class PortableTiffIcoTests(unittest.TestCase):
    def test_bigtiff_import_returns_failure_without_diagnostic(self):
        entries = ((256, 'I', (2,)), (257, 'I', (2,)), (258, 'H', (8, 8, 8)),
                   (259, 'H', (1,)), (262, 'H', (2,)), (273, 'Q', (232,)),
                   (277, 'H', (3,)), (278, 'I', (2,)), (279, 'Q', (12,)), (284, 'H', (1,)))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.tiff'
            for order, mark in (('<', b'II'), ('>', b'MM')):
                with self.subTest(order=order):
                    data = bytearray(mark + struct.pack(order + 'HHHQQ', 43, 8, 0, 16, len(entries)))
                    for tag, kind, values in entries:
                        kind_id = {'H': 3, 'I': 4, 'Q': 16}[kind]
                        data += struct.pack(order + 'HHQ', tag, kind_id, len(values))
                        data += struct.pack(order + kind * len(values), *values).ljust(8, b'\0')
                    data += bytes(8) + bytes.fromhex('ff000000ff000000ffffffff')
                    path.write_bytes(data)
                    self.assertIsNone(read_bitmap(path, extended=True))

    def test_native_rgb8_tiff_strip_sizes(self):
        fixture = FIXTURE.parent / 'tiff-rgb8-strips.zip'
        with ZipFile(fixture) as archive:
            expected = json.loads(archive.read('native.json'))
            for name, observation in expected.items():
                with self.subTest(name=name):
                    raw = archive.read(name + '.tiff')
                    self.assertEqual(sha256(raw).hexdigest(), observation['input_sha256'])
                    if observation['dimensions'] is None:
                        with self.assertRaises(ValueError):
                            decode_tiff(raw, canvas=True)
                        continue
                    width, height, rgba = decode_tiff(raw, canvas=True)
                    self.assertEqual([width, height], observation['dimensions'])
                    self.assertEqual(sha256(rgba).hexdigest(), observation['rgba_sha256'])

    def test_native_jpeg_compressed_and_cmyk_tiffs(self):
        cases = (
            ('tiff-jpeg-rgba.tiff', '2056fc8483993187bcd6cea4def91aa1eb4ed918eade8fc7448f786659340cd4',
             '8119780d0ee1cad92109572b331b004b7435f6bea5269021e0c30c416d66987c'),
            ('tiff-cmyk-raw.tiff', 'b66c9a56b4bf19b41564234a1dbbd05cd2be4d77dd6beb9788e04765122ff305',
             'eb0c80744bc63cb45d0ea09992dcf6c5be7481d6794d2a95c646542ae494026c'),
        )
        for name, input_sha, native_rgba_sha in cases:
            with self.subTest(name=name):
                raw = (FIXTURE.parent / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), input_sha)
                width, height, rgba = decode_tiff(raw, canvas=True)
                self.assertEqual((width, height), (16, 16))
                self.assertEqual(sha256(rgba).hexdigest(), native_rgba_sha)

    def test_tiff_layout_pixels(self):
        pixels = bytes((10, 20, 30, 40, 50, 60, 7, 8, 9, 1, 2, 3))
        for order in ("<", ">"):
            width, height, rgba = decode_tiff(_tiff(2, 2, 3, pixels, order=order, rows_per_strip=1))
            self.assertEqual((width, height), (2, 2))
            self.assertEqual(bytes(rgba), bytes((
                10, 20, 30, 255, 40, 50, 60, 255, 7, 8, 9, 255, 1, 2, 3, 255)))
        encoded = bytes((10, 20, 30, 30, 30, 30))
        width, height, rgba = decode_tiff(_tiff(2, 1, 3, encoded, compression=8, predictor=2))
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
                pixels = struct.pack(order + "3H", 65535, 32768, 16384) * 6
                black = bytes((0, 0, 0, 255)) * 6
                color = bytes((255, 128, 64, 255)) * 6
                for strips, rgba in (([pixels], black * 2),
                                     ([pixels[:18], pixels], black + color),
                                     ([pixels, pixels[:18]], color + black)):
                    raw = _tiff(3, 4, 3, b"", order=order, depth=16, stored=strips,
                                rows_per_strip=4 if len(strips) == 1 else 2)
                    self.assertEqual(decode_tiff(raw, canvas=True), (3, 4, rgba))
                empty = _tiff(3, 4, 3, b"", order=order, depth=16, stored=[b""])
                with self.assertRaisesRegex(ValueError, "Incomplete TIFF image data"):
                    decode_tiff(empty)
                # The declared count is still zero, but the full raster
                # now follows the strip offset. Native reads these pixels.
                self.assertEqual(decode_tiff(empty + pixels * 2), (3, 4, color * 2))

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

    def test_ccitt_modified_huffman_and_group3_from_native_readback(self):
        plain = 'b14353dd16733e323d5a098d0f71d63be4daf7161d6d8a50c91299397b7f0a7b'
        mixed = '153ea58cfb2a41f35b3d99f095552eadede55b5f3bb25680d58cf124951490d3'
        incomplete = 'cd7e17cfe568630e0452f22844c9d57eed237c1886429910ac7d73c147248327'
        cases = (
            (2, 1, 0, None, 'b16635087010f040', plain),
            (2, 2, 0, None, '8d66ac100e080f02', plain),
            (2, 1, 0, None, 'b16635', 'b3d2765cf0c79153ea3cc0335052aaaf8fbb8d4e72a5cf8519654fb1be63e900'),
            (3, 1, 0, 0, '001b1660026a10e00220007c10', plain),
            (3, 1, 0, 4, '0001b166000135087001100001f040', plain),
            (3, 1, 0, 1, '001d8b30017001880019a84380', mixed),
            (3, 2, 0, 5, '00801bcd00800e8011008059211c', mixed),
            (3, 1, 1, 0, '001b1660026a10e00220007c10',
             '13763ef640ccdf009bbfc00d0fecb90ea876684940e7f2415359ea26c8f87fb1'),
            (3, 1, 0, 0, '001b16', incomplete),
            (3, 1, 0, 1, '001d8b', incomplete),
        )
        for compression, order, photometric, options, data, expected in cases:
            with self.subTest(compression=compression, order=order, options=options, data=data):
                image = _tiff(20, 4, 1, None, compression=compression, photometric=photometric,
                              depth=1, stored=[bytes.fromhex(data)], fill_order=order, t4_options=options)
                bitmap = decode_portable(image)
                self.assertEqual((bitmap.width, bitmap.height), (20, 4))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), expected)

    def test_group4_two_dimensional_rows_and_independent_strips(self):
        rows = ("1111000011000", "0111100001100", "0000000111100",
                "0000000000000", "0000000000111")
        first_strip = (
            "001 00110101 011 001 1011 11 1 "  # H(W0,B4), H(W4,B2), V0
            "011 011 011 011 1 "               # four VR1, V0
            "0001 000010 1 1 "                 # pass, VL2, V0, V0
        )
        second_strip = "1 0000010 1 "  # V0, then VL3 and V0 on the last row
        for order in ("<", ">"):
            for fill_order in (1, 2):
                strips = tuple(_fax_bytes(segment + _EOFB, fill_order)
                               for segment in (first_strip, second_strip))
                for photometric in (0, 1):
                    with self.subTest(order=order, fill_order=fill_order, photometric=photometric):
                        data = _tiff(13, 5, 1, b"", order=order, depth=None, compression=4,
                                     photometric=photometric, rows_per_strip=3, stored=strips,
                                     fill_order=fill_order if fill_order == 2 else None)
                        expected = b"".join(bytes((level, level, level, 255)) for level in (
                            255 * (int(bit) == photometric) for row in rows for bit in row
                        ))
                        image = decode_portable(data)
                        self.assertEqual((image.width, image.height, image.rgba), (13, 5, expected))
                        self.assertEqual(decode_tiff(data, canvas=True), (13, 5, expected))

    def test_group4_tiles_use_stored_dimensions_and_fresh_reference_rows(self):
        white_tile = _fax_bytes("1" * 16 + _EOFB)
        # H(W0,B16) followed by two V0 codes for every subsequent row.
        black_tile = _fax_bytes("001 00110101 0000010111 " + "11" * 15 + _EOFB)
        data = _tiff(17, 3, 1, b"", depth=1, compression=4, photometric=0,
                     tile_size=(16, 16), stored=(black_tile, white_tile))
        expected = (b"\x00\x00\x00\xff" * 16 + b"\xff\xff\xff\xff") * 3
        self.assertEqual(decode_tiff(data), (17, 3, expected))

    def test_group4_repeated_makeup_and_zero_terminating_run(self):
        # H(W5120,B5), then H(W0,B5125). Both colours use the shared 2560 code.
        makeup = "000000011111 "
        rows = ("001 " + makeup * 2 + "00110101 0011 "
                "001 00110101 " + makeup * 2 + "0011 ")
        data = _tiff(5125, 2, 1, b"", depth=1, compression=4, photometric=0,
                     stored=(_fax_bytes(rows + _EOFB),))
        expected = b"\xff" * 5120 + b"\x00" * 5130
        self.assertEqual(decode_tiff(data)[2][::4], expected)

    def test_group4_rejects_damaged_data_and_unsupported_options(self):
        image = _tiff(13, 1, 1, b"", depth=1, compression=4, photometric=0,
                      stored=(_fax_bytes("1 " + _EOFB),))
        with self.assertRaises(ValueError):
            decode_tiff(image[:-1])
        with self.assertRaisesRegex(ValueError, "extension mode"):
            decode_tiff(_tiff(13, 1, 1, b"", depth=1, compression=4, photometric=0,
                              stored=(_fax_bytes("0000001 000"),)))
        for options in ({"fill_order": 3}, {"t6_options": 2}, {"t6_options": 4}, {"predictor": 2}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                decode_tiff(_tiff(13, 1, 1, b"", depth=1, compression=4, photometric=0,
                                  stored=(_fax_bytes("1 " + _EOFB),), **options))

    def test_group4_reads_complete_rows_with_optional_trailing_data(self):
        for tail in ("", _EOFB, _EOFB[:-8], _EOFB + "1"):
            with self.subTest(tail=tail):
                image = _tiff(13, 1, 1, b"", depth=1, compression=4, photometric=0,
                              stored=(_fax_bytes("1 " + tail),))
                self.assertEqual(decode_tiff(image), (13, 1, b"\xff" * (13 * 4)))

    def test_group4_preserves_completed_rows_and_recovers_at_the_next_strip(self):
        completed = "001 00110101 011 001 1011 11 1 "
        bad_rows = ("", "001 11011 ", "001 00110101 0000110111 ", "001 00110101 011 ")
        for photometric in (0, 1):
            for bad in bad_rows:
                with self.subTest(photometric=photometric, bad=bad):
                    stored = (_fax_bytes(completed + bad + _EOFB), _fax_bytes("1 " + _EOFB))
                    image = _tiff(13, 4, 1, b"", depth=1, compression=4, photometric=photometric,
                                  rows_per_strip=3, stored=stored)
                    values = decode_tiff(image)[2][::4]
                    bits = "1111000011000" + "1" * 26 + "0" * 13
                    self.assertEqual(values, bytes(255 * (int(bit) == photometric) for bit in bits))
        for code, bits in (("011", "0" * 13), ("001 00110101 011 011", "1111" + "0" * 9)):
            with self.subTest(code=code):
                image = _tiff(13, 1, 1, b"", depth=1, compression=4, photometric=0,
                              stored=(_fax_bytes(code + " " + _EOFB),))
                self.assertEqual(decode_tiff(image)[2][::4], bytes(255 * (bit == "0") for bit in bits))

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

    def test_ico_uses_last_image_and_actual_png_width(self):
        with ZipFile(FIXTURE) as archive:
            original = archive.read("png.ico")[22:]
        red = bytes.fromhex("aa3322ff")
        wide = encode_png(Bitmap(32, 1, 0xFFAA3322))
        entries = (16, 16, 32, original), (8, 1, 32, wide)
        width, height, pixels = decode_ico(_ico(*entries))
        self.assertEqual((width, height, pixels), (32, 1, red * 32))
        with self.assertRaisesRegex(ValueError, "narrower"):
            decode_ico(_ico(*reversed(entries)))

    def test_ico_canvas_draws_the_first_entry_with_the_selected_dimensions(self):
        blue = encode_png(Bitmap(2, 3, 0xFF1122AA))
        red = encode_png(Bitmap(2, 3, 0xFFAA2211))
        blob = _ico((2, 3, 32, blue), (2, 3, 32, red))
        self.assertEqual(decode_ico(blob), (2, 3, bytes.fromhex("aa2211ff") * 6))
        self.assertEqual(decode_ico(blob, canvas=True), (2, 3, bytes.fromhex("1122aaff") * 6))

    def test_ico_dib_height_with_and_without_a_second_mask_height(self):
        source = bytes.fromhex("090807ff")
        # The payload has two rows of four pixels. Both encodings are accepted.
        for height in (2, 4):
            with self.subTest(height=height):
                header = struct.pack("<IiiHHIIiiII", 40, 4, height, 1, 32, 0, 32, 0, 0, 0, 0)
                packed = header + bytes.fromhex("070809ff") * 8
                self.assertEqual(decode_ico(_ico((4, 2, 32, packed))), (4, 2, source * 8))

    def test_ico_palette_mask_can_overlap_xor_bytes(self):
        header = struct.pack("<IiiHHIIiiII", 40, 8, 2, 1, 8, 0, 8, 0, 0, 256, 0)
        palette = bytes(4) * 256
        # The last four XOR bytes start with 0x40. In the AND mask that clears x=1.
        dib = header + palette + bytes.fromhex("0000000040000000")
        _, _, pixels = decode_ico(_ico((8, 1, 32, dib)))
        self.assertEqual(pixels[3::4], bytes((255, 0, 255, 255, 255, 255, 255, 255)))


if __name__ == "__main__":
    unittest.main()
