"""Exercise portable image codecs without a Windows decoder or GUI dependency."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
from struct import pack_into
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from pyemuera import jpeg_cmyk, jpeg_stdlib
from pyemuera.graphics_file import _copy_png_for_native, decode_portable

FIXTURE = Path(__file__).parent / "fixtures/graphics_portable_formats.zip"


class PortableImageFormats(unittest.TestCase):
    def test_cmyk_display_calibration_integer_boundaries(self):
        grid = bytearray(16 ** 4 * 6)
        for vertex, rgb in (
            (0, (255, 256, 65535)), (54128, (321, 501, 65535)),
            (54384, (65535, 769, 1000)), (54400, (1024, 65024, 2048)),
            (58496, (65430, 34330, 29324)), (65535, (65535, 1, 256)),
        ):
            pack_into('>3H', grid, vertex * 6, *rgb)

        for inks, expected in (
            ((0, 0, 0, 0), (0, 1, 255)),
            ((224, 64, 128, 0), (97, 113, 82)),
            ((225, 64, 128, 0), (112, 105, 88)),
            ((255, 255, 255, 255), (255, 0, 1)),
        ):
            with self.subTest(inks=inks):
                self.assertEqual(jpeg_cmyk._interpolate(grid, inks), expected)

    def test_bmp_compression_and_packed_colors_match_native(self):
        fixture = FIXTURE.with_name("bmp-native-boundaries.zip")
        with ZipFile(fixture) as archive:
            manifest = json.loads(archive.read("native.json"))
            for name, expected in manifest["cases"].items():
                with self.subTest(name=name):
                    raw = archive.read(name)
                    self.assertEqual(sha256(raw).hexdigest(), expected["input_sha256"])
                    bitmap = decode_portable(raw)
                    self.assertEqual([bitmap.width, bitmap.height], expected["size"])
                    self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), expected["rgba_sha256"])

    def test_portable_exact_pixels_for_observed_native_raster_formats(self):
        with ZipFile(FIXTURE) as archive:
            expected = json.loads(archive.read("native-rgba-sha256.json"))
            for name, pixel_digest in expected.items():
                with self.subTest(name=name):
                    image = _copy_png_for_native(decode_portable(archive.read(name)))
                    self.assertEqual((image.width, image.height), (16, 16))
                    self.assertEqual(sha256(image.rgba).hexdigest(), pixel_digest)

    def test_jpeg_progressive_and_baseline_decode_the_same_coefficients(self):
        with ZipFile(FIXTURE) as archive:
            baseline = decode_portable(archive.read("base420.jpg"))
            progressive = decode_portable(archive.read("progress.jpg"))
            oriented = decode_portable(archive.read("oriented.jpg"))
            grayscale = decode_portable(archive.read("grayscale.jpg"))
            self.assertEqual((baseline.width, baseline.height), (16, 16))
            self.assertEqual(baseline.rgba, progressive.rgba)
            self.assertEqual(baseline.rgba, oriented.rgba)
            self.assertEqual(grayscale.rgba[0::4], grayscale.rgba[1::4])
            self.assertEqual(grayscale.rgba[0::4], grayscale.rgba[2::4])
            self.assertEqual(grayscale.rgba[3::4], b"\xff" * 256)

    def test_corrupt_jpeg_is_rejected(self):
        with ZipFile(FIXTURE) as archive, self.assertRaisesRegex(
                ValueError, "^Invalid JPEG segment length$"):
            decode_portable(archive.read("broken.jpg"))

    def test_jpeg_cmyk_and_ycck_ink_samples(self):
        adobe = b64decode(
            "/9j/7gAOQWRvYmUAZAAAAAAA/9sAQwABAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB"
            "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB/8AAFAgAAQABBEMRAE0RAFkRAEsRAP/EABUAAQEAAAAAAAAAAAAA"
            "AAAAAAkK/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAA4EQwBNAFkASwAAPwCoAiAh1ED/2Q=="
        )
        # Locked CMYK values from GDI+ before conversion to display RGB.
        def read_inks(raw):
            inks = bytearray()
            decode_inks = jpeg_stdlib._cmyk_components

            def record(*args):
                pixel = decode_inks(*args)
                inks.extend(pixel)
                return pixel

            with patch.object(jpeg_stdlib, "_cmyk_components", record):
                image = decode_portable(raw)
            self.assertEqual(len(inks), image.width * image.height * 4)
            return inks

        for transform in (None, 0, 1, 2, 3):
            with self.subTest(transform=transform):
                raw = (adobe[:2] + adobe[18:] if transform is None else
                       adobe[:17] + bytes((transform,)) + adobe[18:])
                expected = (47, 93, 174, 59) if transform in (None, 0) else (142, 230, 255, 59)
                self.assertEqual(read_inks(raw), bytes(expected))

        # Odd-sized, nonconstant YCCK 4:2:2 input, verified against Windows WIC.
        raw = FIXTURE.with_name("jpeg-cmyk-ycck-422.jpg").read_bytes()
        self.assertEqual(sha256(read_inks(raw)).hexdigest(),
                         "2c084dd068ac0ef1cbc49b700bdeab777a43f47c36b825579cddc233d30daebe")

    def test_jpeg_fixed_point_rounding_matches_gdiplus(self):
        # Synthetic JFIF header with unit quantization and small Huffman tables.
        header = (
            "/9j/4AAOSkZJRgABAQABAQAA/9sAQwABAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE"
            "BAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB/8QAFwAAAAQAAAAAAAAAAAAAAAAAAAMGCf"
            "/EABUQAAIAAAAAAAAAAAAAAAAAAAAy"
        )
        cases = (
            # All coefficients are zero except F[1, 1] = 2.
            ("ac", "/8AACwgAAQABAQERAP/aAAgBAQAAPwAMf//Z", (1, 1), "818181ff"),
            # DC = -4. The fourth row crosses the rounding threshold.
            ("dc", "/8AACwgABAABAQERAP/aAAgBAQAAPwAs/9k=", (1, 4),
             "808080ff" * 3 + "7f7f7fff"),
            # Y, Cb, Cr = (128, 161, 124), with DC terms only.
            ("ycbcr", "/8AAEQgAAQABAwERAAIRAAMRAP/aAAwDAQACAAMAAD8AA4QJ8//Z",
             (1, 1), "7a78baff"),
        )
        for name, scan, size, rgba in cases:
            with self.subTest(name=name):
                image = decode_portable(b64decode(header + scan))
                self.assertEqual((image.width, image.height), size)
                self.assertEqual(image.rgba, bytes.fromhex(rgba))

    def test_jpeg_vertical_subsampling_matches_native_pixels(self):
        marker = FIXTURE.with_name("jpeg-vertical-subsampling.jpg")
        image = decode_portable(marker.read_bytes())
        self.assertEqual((image.width, image.height), (65, 37))
        # Emuera 1.824+v24 GCREATEFROMFILE and GGETCOLOR, in row-major RGBA order.
        self.assertEqual(sha256(image.rgba).hexdigest(),
                         "6eee479df146d44ec8d37266f268ef2cdb139d20773ba47e06242e63e7ada8b4")
