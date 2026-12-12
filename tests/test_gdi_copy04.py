"""R04 checks for transactional, bounded-copy GDI+ draws."""
import os
import random
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from pyemuera.graphics_memory import Bitmap


@unittest.skipUnless(os.name == 'nt', 'Windows GDI+ required')
class GdiCopy04(unittest.TestCase):
    def _original_draw(self, dest, source, target, crop, matrix):
        """Pre-R04 implementation retained as the pixel-for-pixel oracle."""
        from ctypes import byref, c_float, c_void_p
        from contextlib import ExitStack
        from pyemuera.raster_windows import library, status, surface

        api = library()
        pixels = dest.native_pixels().copy()
        with ExitStack() as stack:
            dst, _ = stack.enter_context(surface(dest, pixels))
            src, _ = stack.enter_context(surface(source, source.native_pixels()))
            graphics, attrs = c_void_p(), c_void_p()
            status(api.GdipGetImageGraphicsContext(dst, byref(graphics)))
            stack.callback(api.GdipDeleteGraphics, graphics)
            status(api.GdipSetPixelOffsetMode(graphics, 4))
            status(api.GdipSetInterpolationMode(graphics, 4))
            if matrix is not None:
                status(api.GdipCreateImageAttributes(byref(attrs)))
                stack.callback(api.GdipDisposeImageAttributes, attrs)
                coeff = (c_float * 25)(*(v / 256 for row in matrix for v in row))
                status(api.GdipSetImageAttributesColorMatrix(attrs, 1, 1, coeff, None, 0))
            status(api.GdipDrawImageRectRectI(graphics, src, *target, *crop, 2, attrs, None, None))
        dest.replace_native_pixels(pixels)

    def test_pixels_match_copy_based_oracle(self):
        from pyemuera.raster_windows import draw
        rng = random.Random(404)
        matrices = (None, [[256 if i == j else 0 for j in range(5)] for i in range(5)],
                    [[128 if i == j else 0 for j in range(5)] for i in range(5)])
        for case in range(45):
            width, height = rng.randint(5, 23), rng.randint(4, 19)
            source = Bitmap(rng.randint(3, 20), rng.randint(3, 16))
            dest = Bitmap(width, height)
            for bitmap in (source, dest):
                bitmap.replace_native_pixels(bytearray(rng.randbytes(bitmap.width * bitmap.height * 4)))
            if case % 9 == 0:
                source = dest
            target = (rng.randint(-4, width + 1), rng.randint(-4, height + 1),
                      rng.choice((-1, 1)) * rng.randint(1, width + 6),
                      rng.choice((-1, 1)) * rng.randint(1, height + 6))
            crop = (0, 0, source.width, source.height)
            matrix = matrices[case % len(matrices)]
            expected, actual = Bitmap(width, height), Bitmap(width, height)
            expected.replace_native_pixels(bytearray(dest.native_pixels()))
            actual.replace_native_pixels(bytearray(dest.native_pixels()))
            oracle_source = expected if source is dest else source
            actual_source = actual if source is dest else source
            self._original_draw(expected, oracle_source, target, crop, matrix)
            draw(actual, actual_source, target, crop, matrix)
            self.assertEqual(actual.native_pixels(), expected.native_pixels(), f'case {case}')

        source, expected, actual = Bitmap(2, 2), Bitmap(8, 6), Bitmap(8, 6)
        self._original_draw(expected, source, (-50, 1, 3, 2), (0, 0, 2, 2), None)
        draw(actual, source, (-50, 1, 3, 2), (0, 0, 2, 2), None)
        self.assertEqual(actual.native_pixels(), expected.native_pixels())

    def test_gdi_failure_rolls_back_pixels_and_revision(self):
        from pyemuera import raster_windows as raster

        class Api:
            def __getattr__(self, name):
                if name == 'GdipGetImageGraphicsContext':
                    return lambda image, out: setattr(out._obj, 'value', 1) or 0
                if name == 'GdipDrawImageRectRectI':
                    def fail(*args):
                        pixels[0:4] = b'FAIL'
                        return 1
                    return fail
                if name == 'GdipDeleteGraphics':
                    def disposed(*args):
                        self.saw_modified_buffer_during_disposal = bytes(pixels[0:4]) == b'FAIL'
                        return 0
                    return disposed
                return lambda *args: 0

        dest, source = Bitmap(8, 6), Bitmap(2, 2)
        api = Api()
        dest.replace_native_pixels(bytearray(range(8 * 6 * 4)))
        before, revision = bytes(dest.native_pixels()), dest.revision
        pixels = None

        @contextmanager
        def fake_surface(bitmap, data):
            nonlocal pixels
            if bitmap is dest:
                pixels = data
            yield (1 if bitmap is dest else 2), data

        with patch.object(raster, 'library', return_value=api), patch.object(raster, 'surface', fake_surface):
            with self.assertRaises(raster.EraError):
                raster.draw(dest, source, (0, 0, 4, 3), (0, 0, 2, 2), None)
        self.assertEqual(bytes(dest.native_pixels()), before)
        self.assertEqual(dest.revision, revision)
        self.assertTrue(api.saw_modified_buffer_during_disposal)

    def test_uncertain_geometry_uses_legacy_full_copy_path(self):
        from pyemuera import raster_windows as raster
        source, dest = Bitmap(4, 4), Bitmap(8, 6)
        cases = (
            (source, (4, 1, -3, 3)),       # mirrored/negative dimensions
            (source, (0, 0, 8, 6)),        # broad destination coverage
            (source, (1 << 21, 0, 2, 2)), # unsafe C-int conversion range
            (dest, (1, 1, 2, 2)),          # self draw
        )
        with patch.object(raster, 'library', return_value=object()), \
                patch.object(raster, '_draw_copy') as legacy:
            for input_bitmap, target in cases:
                raster.draw(dest, input_bitmap, target, (0, 0, 4, 4), None)
        self.assertEqual(legacy.call_count, len(cases))

if __name__ == '__main__':
    unittest.main()
