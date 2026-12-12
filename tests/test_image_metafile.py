import json
import os
import unittest
from base64 import b64decode
from functools import reduce
from hashlib import sha256
from math import cos, sin, tau
from operator import xor
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyemuera.errors import EraError, Unsupported
from pyemuera.graphics_file import decode_pixels, decode_portable, read_bitmap
from pyemuera.image_metafile import decode_metafile, metafile_format


def emf_record(kind, layout='', *values):
    payload = pack('<' + layout, *values)
    return pack('<II', kind, 8 + len(payload)) + payload


def emf(records, *, frame=(100, 80), bounds=(-2, -1, 13, 11)):
    # An independently authored base EMF header. The device has exactly
    # one pixel per ten frame units, with no optional header extensions.
    records = [*records, emf_record(14, 'III', 0, 16, 20)]
    header = pack('<II8iIIIIHHIII4i', 1, 88, *bounds, 0, 0, *frame,
                  0x464D4520, 0x10000, 88 + sum(map(len, records)), len(records) + 1,
                  4, 0, 0, 0, 0, 1000, 1000, 100, 100)
    return header + b''.join(records)


def wmf_record(kind, layout='', *values):
    payload = pack('<' + layout, *values)
    return pack('<IH', 3 + len(payload) // 2, kind) + payload


def wmf(records, *, bounds=(3, -2, 13, 6), inch=96):
    records = [*records, wmf_record(0)]
    placeable = pack('<IH4hHI', 0x9AC6CDD7, 0, *bounds, inch, 0)
    check = reduce(xor, unpack('<10H', placeable))
    words = [len(record) // 2 for record in records]
    header = pack('<HHHIHIH', 1, 9, 0x300, 9 + sum(words), 3, max(words), 0)
    return placeable + pack('<H', check) + header + b''.join(records)


def wmf_box(kind, left, top, right, bottom):
    return wmf_record(kind, '4h', bottom, right, top, left)


def emf_polygon(points, *, short=False):
    xs, ys = zip(*points)
    coordinates = [value for point in points for value in point]
    kind, point_layout = (86, '2h') if short else (3, '2i')
    return emf_record(kind, '4iI' + point_layout * len(points),
                      min(xs), min(ys), max(xs), max(ys), len(points), *coordinates)


def wmf_polygon(points):
    coordinates = [value for point in points for value in point]
    return wmf_record(0x0324, 'h' + '2h' * len(points), len(points), *coordinates)


HOLDOUTS = {
    'emf-overlap-clip': emf([
        emf_record(39, 'IIII', 1, 0, 0x00A040, 0),
        emf_record(37, 'I', 1),
        emf_record(43, '4i', -2, -1, 7, 6),
        emf_record(30, '4i', 2, 1, 10, 8),
        emf_record(38, 'IIiiI', 2, 0, 1, 0, 0xFF8000),
        emf_record(37, 'I', 2),
        emf_record(37, 'I', 0x80000005),  # NULL_BRUSH
        emf_record(40, 'I', 1),
        emf_record(43, '4i', 4, 3, 13, 11),
    ]),
    'emf-null-pen': emf([
        emf_record(37, 'I', 0x80000008),  # NULL_PEN
        emf_record(43, '4i', 2, 1, 8, 6),
        emf_record(37, 'I', 0x80000007),  # BLACK_PEN
        emf_record(43, '4i', 0, 6, 2, 8),
    ]),
    'wmf-anisotropic-clip': wmf([
        wmf_record(0x0103, 'h', 8),
        wmf_record(0x020B, 'hh', 1, -2),
        wmf_record(0x020C, 'hh', 16, 20),
        wmf_record(0x02FC, 'HIH', 0, 0x00A040, 0),
        wmf_record(0x012D, 'H', 0),
        wmf_box(0x041B, -3, 0, 12, 13),
        wmf_box(0x0416, 3, 1, 19, 15),
        wmf_record(0x02FA, 'HhhI', 0, 1, 0, 0xFF8000),
        wmf_record(0x012D, 'H', 1),
        wmf_box(0x041B, 6, 6, 25, 17),
    ]),
    'wmf-object-reuse': wmf([
        wmf_record(0x02FA, 'HhhI', 5, 0, 0, 0),
        wmf_record(0x012D, 'H', 0),
        wmf_box(0x041B, 0, 0, 9, 7),
        wmf_record(0x02FA, 'HhhI', 0, 0, 0, 0xFF8000),
        wmf_record(0x012D, 'H', 1),
        wmf_record(0x01F0, 'H', 0),
        wmf_record(0x02FC, 'HIH', 1, 0, 0),
        wmf_record(0x012D, 'H', 0),
        wmf_box(0x041B, 2, 2, 7, 6),
    ]),
}
GDI_PLUS_CANVASES = {
    # Width, height, SHA-256 of straight RGBA from Windows GDI+ canvas=True.
    'emf-overlap-clip': (11, 9, 'd9a4f3e4466126b23e6be5cc3fbacd22f49b431150c2b56ecd2d2f452beeb0fa'),
    'emf-null-pen': (11, 9, 'dfe9d4a6920a8f0a0c2edc34a39c0cad60ef78ab1c6794880be2dcecd9c2198e'),
    'wmf-anisotropic-clip': (10, 8, '3275a979b14b7caa1c9d78685de22a065cbc94754243504867443a0f184ad6f2'),
    'wmf-object-reuse': (10, 8, '6ba369f3e70f59c2be73b1171ecae54acce23b5edded091a585c906cdc428d2a'),
}


def vector_canvases():
    """Straight RGBA hashes from full Native Emuera GGETCOLOR readbacks."""
    triangle = [(1, 1), (9, 4), (4, 8)]
    concave = [(1, 1), (9, 1), (9, 8), (6, 8), (6, 4), (4, 5), (4, 8), (1, 8)]
    for kind in ('emf', 'wmf'):
        if kind == 'emf':
            move = lambda x, y: emf_record(27, '2i', x, y)
            line = lambda x, y: emf_record(54, '2i', x, y)
            pen = [emf_record(38, 'IIiiI', 1, 0, 1, 0, 0xFF7000), emf_record(37, 'I', 1)]
            null_pen = [emf_record(38, 'IIiiI', 1, 5, 1, 0, 0), emf_record(37, 'I', 1)]
            zero_pen = [emf_record(38, 'IIiiI', 2, 0, 0, 0, 0xFF7000), emf_record(37, 'I', 2)]
            brush = [emf_record(39, 'IIII', 2, 0, 0x42AC18, 0), emf_record(37, 'I', 2)]
            clip = emf_record(30, '4i', 2, 1, 8, 8)
            polygon = emf_polygon
            image = lambda records: emf(records, frame=(100, 90), bounds=(0, 0, 10, 9))
        else:
            move = lambda x, y: wmf_record(0x0214, '2h', y, x)
            line = lambda x, y: wmf_record(0x0213, '2h', y, x)
            pen = [wmf_record(0x02FA, 'HhhI', 0, 1, 0, 0xFF7000), wmf_record(0x012D, 'H', 0)]
            null_pen = [wmf_record(0x02FA, 'HhhI', 5, 1, 0, 0), wmf_record(0x012D, 'H', 0)]
            zero_pen = [wmf_record(0x02FA, 'HhhI', 0, 0, 0, 0xFF7000), wmf_record(0x012D, 'H', 1)]
            brush = [wmf_record(0x02FC, 'HIH', 0, 0x42AC18, 0), wmf_record(0x012D, 'H', 1)]
            clip = wmf_box(0x0416, 2, 1, 8, 8)
            polygon = wmf_polygon
            image = lambda records: wmf(records, bounds=(0, 0, 11, 10))
        cases = {
            'default-position': ([line(8, 0), line(8, 3), line(8, 3), line(4, 3)],
                                 'e5bab0bdfd018e65265f4bddea85aacc0a22043464b5c4b0ae96692ab1856faf'),
            'null-position': ([*null_pen, move(1, 1), line(6, 5), *zero_pen, line(6, 9)],
                              '76c45d8dd71a9319d995cb66ab1a93a981e2f360db07b3d05f1abd48fcb443ec'),
            'shallow-ties': ([*pen, move(1, 1), line(5, 3), move(9, 1), line(5, 3),
                              move(1, 8), line(5, 6), move(9, 8), line(5, 6)],
                             'aabd93b63400cef44623440f380313a9b40136d53b9dd44609ccdb9ced407364'),
            'steep-ties': ([*pen, move(1, 1), line(3, 5), move(9, 1), line(7, 5),
                            move(1, 8), line(3, 4), move(9, 8), line(7, 4)],
                           '759e1583e9a5137a0e8be1ee2c3d02bca6fc057c73890eef1b7c95eebf69ff49'),
            'concave-fill': ([*null_pen, *brush, polygon(concave)],
                             'e42ff5a3caa3921e933105c44e65507b28a54d154c3ffe4eae432bdf4b5c40c2'),
            'clipped-polygon-position': ([*pen, *brush, clip, move(1, 0), polygon(concave), line(8, 8)],
                                         '24574e8a9a5ccb372d91dbbf02aa09e5956adedae771b05d604f2a6a637f550f'),
            'explicitly-closed': ([*pen, *brush, polygon([*triangle, triangle[0]])],
                                  '31dfc9e864b061f45dd4216489202deb5b585fbc817f9d2da2bd7b6c33c838b7'),
            'crossed-polygon': ([*pen, *brush, polygon([(2, 1), (8, 8), (2, 8), (9, 1)])],
                                '6e16a8addce080f98f53c99ff1ad255005f448a936eed34e15de039b61734085'),
            'collinear-polygon': ([*pen, *brush, polygon([(1, 1), (4, 1), (9, 1)])],
                                  '11b4ffd477db0fd5a3692310c55146781a2a3a9e00248e85f8366e1db72132a5'),
        }
        if kind == 'emf':
            cases['polygon16'] = ([*pen, *brush, emf_polygon(triangle[::-1], short=True)],
                                  '31dfc9e864b061f45dd4216489202deb5b585fbc817f9d2da2bd7b6c33c838b7')
        for name, (records, digest) in cases.items():
            yield f'{kind}-{name}', image(records), digest


class MetafileTests(unittest.TestCase):
    def test_emf_geometric_pen_from_native_readback(self):
        fixture = Path(__file__).with_name('fixtures') / 'emf_geometric_pen.json'
        for case in json.loads(fixture.read_text(encoding='ascii')):
            with self.subTest(case=case['name']):
                bitmap = decode_portable(b64decode(case['emf_base64'], validate=True))
                self.assertEqual((bitmap.width, bitmap.height), tuple(case['size']))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_polygon_fill_modes_from_native_readback(self):
        self._assert_metafile_readback('metafile_polygon_fill.json')

    def test_polylines_from_native_readback(self):
        self._assert_metafile_readback('metafile_polylines.json')

    def test_cosmetic_pen_styles_from_native_readback(self):
        self._assert_metafile_readback('metafile_cosmetic_pen_styles.json')

    def test_geometric_pen_styles_from_native_readback(self):
        self._assert_metafile_readback('metafile_geometric_pen_styles.json')

    def test_ellipses_from_native_readback(self):
        self._assert_metafile_readback('metafile_ellipses.json')

    def test_emf_arcs_from_native_readback(self):
        self._assert_metafile_readback('metafile_arcs.json')

    def test_standard_wmf_from_native_readback(self):
        self._assert_metafile_readback('metafile_standard_wmf.json')

    def test_emf_unit_wide_pens_from_native_readback(self):
        self._assert_metafile_readback('emf_unit_wide_pens.json')

    def test_emf_transformed_elliptic_pens_from_native_readback(self):
        self._assert_metafile_readback('emf_transformed_elliptic_pens.json')

    def test_emf_transformed_round_pens_from_native_readback(self):
        self._assert_metafile_readback('emf_transformed_round_pens.json')

    def _assert_metafile_readback(self, filename):
        fixture = Path(__file__).with_name('fixtures') / filename
        for case in json.loads(fixture.read_text(encoding='ascii')):
            with self.subTest(case=case['name']):
                bitmap = decode_portable(b64decode(case['metafile_base64'], validate=True))
                self.assertEqual([bitmap.width, bitmap.height], case['size'])
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_emf_narrow_frame_from_native_readback(self):
        fixture = Path(__file__).with_name('fixtures') / 'emf_narrow_frame.json'
        for case in json.loads(fixture.read_text(encoding='ascii')):
            with self.subTest(case=case['name']):
                path = Mock()
                path.read_bytes.return_value = b64decode(case['emf_base64'], validate=True)
                with patch.object(os, 'name', 'posix'):
                    bitmap = read_bitmap(path, extended=True)
                if case['return'] == 0:
                    self.assertIsNone(bitmap)
                    continue
                self.assertIsNotNone(bitmap)
                self.assertEqual([bitmap.width, bitmap.height], case['size'])
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_emf_physical_frame_from_native_readback(self):
        fixture = Path(__file__).with_name('fixtures') / 'emf_physical_frame.json'
        for case in json.loads(fixture.read_text(encoding='ascii')):
            with self.subTest(case=case['name']):
                bitmap = decode_portable(b64decode(case['emf_base64'], validate=True))
                self.assertEqual([bitmap.width, bitmap.height], case['size'])
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_elliptic_polygon_pen_against_native_readback(self):
        fixture = Path(__file__).with_name('fixtures') / 'emf_elliptic_polygon_pen.json'
        for case in json.loads(fixture.read_text(encoding='ascii')):
            with self.subTest(case=case['name']):
                raw = b64decode(case['emf_base64'], validate=True)
                self.assertEqual(sha256(raw).hexdigest(), case['input_sha256'])
                bitmap = decode_portable(raw)
                self.assertEqual([bitmap.width, bitmap.height], case['size'])
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_emf_text_cursor_frame_from_native_readback(self):
        self._assert_emf_readback_with_blank_font('emf_text_cursor_frame.json')

    def test_emf_world_transform_from_native_readback(self):
        self._assert_emf_readback_with_blank_font('emf_world_transform.json')

    def _assert_emf_readback_with_blank_font(self, filename):
        fixture = Path(__file__).with_name('fixtures') / filename
        cases = json.loads(fixture.read_text(encoding='ascii'))
        # The only glyph-bearing input is transparent blank text with explicit
        # advances. Use a blank glyph so the current position test is portable.
        font = SimpleNamespace(ascent=7, descent=1, glyph=lambda _character: SimpleNamespace(
            left=0, top=0, width=0, height=0, coverage=b'', advance=3))
        with patch('pyemuera.metafile_text._load_font', return_value=font):
            for case in cases:
                with self.subTest(case=case['name']):
                    bitmap = decode_portable(b64decode(case['emf_base64'], validate=True))
                    self.assertEqual([bitmap.width, bitmap.height], case['size'])
                    self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), case['rgba_sha256'])

    def test_emf_world_transform_rejects_invalid_parameters(self):
        with self.assertRaisesRegex(ValueError, 'Non-finite EMF transform'):
            decode_metafile(emf([emf_record(35, '6f', 1, 0, 0, 1, float('nan'), 0)]))
        with self.assertRaisesRegex(ValueError, 'Invalid EMF world transform mode'):
            decode_metafile(emf([emf_record(36, '6fI', 1, 0, 0, 1, 0, 0, 5)]))
        with self.assertRaisesRegex(Unsupported, 'EMF transform exceeds the coordinate range'):
            decode_metafile(emf([emf_record(35, '6f', 1, 0, 0, 1, 1 << 21, 0)]))

    def test_wmf_text_fractional_mapping_from_native_readback(self):
        # Empty ETO_OPAQUE records let ERB observe the mapped edges without
        # relying on an installed font. These cases cover signed half ties.
        samples = (
            ((3, 4, 27, 24), 72, None, None, (5, 6, 12, 11), None, (32, 27),
             '939cf2f001c1d7101841f573d52f5ef81919af35b58f7ecb32785a737ab8123e'),
            ((-8, 3, 26, 35), 144, (0, -1), None, (5, 2, 20, 21), None, (23, 21),
             '255f45d1e6110f648c98f8300208b44b325d2b7b392c6506cd9a3b0eaebbad35'),
            ((0, 0, 19, 9), 48, (-7, -9), (64, 52), (-30, -30, 100, 100),
             (13, -3, 46, 40), (38, 18),
             '600f35932cd7fe15add5afe76386c9799a421df6cb2a302905e972fd76b6abb0'),
        )
        for bounds, inch, origin, extent, box, clip, size, digest in samples:
            with self.subTest(bounds=bounds, inch=inch):
                records = []
                if extent is not None:
                    records.append(wmf_record(0x0103, 'h', 8))
                if origin is not None:
                    records.append(wmf_record(0x020B, 'hh', *origin[::-1]))
                if extent is not None:
                    records.append(wmf_record(0x020C, 'hh', *extent[::-1]))
                if clip is not None:
                    records.append(wmf_box(0x0416, *clip))
                records.extend((wmf_record(0x0102, 'H', 1), wmf_record(0x0201, 'I', 0xC03020),
                                wmf_record(0x0A32, '3hH4h', 1, 1, 0, 2, *box)))
                bitmap = decode_portable(wmf(records, bounds=bounds, inch=inch))
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_wmf_text_current_position_from_native_readback(self):
        # Draw a line after an explicitly spaced run of blank glyphs to
        # observe the device current position independently of font metrics.
        samples = (
            ((28, 22), (-3, 0), (24, 20), (5, 10), ((3, 3), (3, 2)), 1, 0, (20, 10),
             'c854bec190d1fe4a9504c03ceb79aa5a9a5ecdd801b85018d85996c27b468942'),
            ((28, 20), (2, -3), (21, 27), (16, 14), ((3, 4), (2, 1)), 3, 0, (21, 14),
             'c71bcb4872bfb86cc034724a47ece1cd510bf6998109b36a8e33d51d0451aa86'),
            ((24, 21), (2, 2), (17, 25), (8, 14), ((2, 5),), 7, 0, (16, 22),
             '5146ecbdeb743d65ea473ccc50cbb44faaccde11b6a973d1db928beeca191331'),
            ((47, 25), (-3, 0), (20, 41), (7, 20), ((3, 4),), 1, 450, (15, 20),
             '3bcefeb8aafeba7731722c67249b2ee84ca16667264ea2f70211121bbd729b50'),
        )
        font = SimpleNamespace(ascent=7, descent=1, glyph=lambda _character: SimpleNamespace(
            left=0, top=0, width=0, height=0, coverage=b'', advance=3))
        for size, origin, extent, initial, spacing, align, angle, end, digest in samples:
            with self.subTest(size=size, align=align, angle=angle):
                style = pack('<5h8B', -8, 0, angle, angle, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
                records = [
                    wmf_record(0x0103, 'h', 8), wmf_record(0x020B, 'hh', *origin[::-1]),
                    wmf_record(0x020C, 'hh', *extent[::-1]), wmf_record(0x0102, 'H', 1),
                    wmf_record(0x02FB, '38s', style + b'Arial'), wmf_record(0x012D, 'H', 0),
                    wmf_record(0x02FA, 'HhhI', 0, 0, 0, 0x004090), wmf_record(0x012D, 'H', 1),
                    wmf_record(0x012E, 'H', align), wmf_record(0x0214, '2h', *initial[::-1]),
                ]
                records.extend(wmf_record(0x0A32, '3hH2s2h', 9, 2, 2, 0, b'  ', *pair) for pair in spacing)
                records.append(wmf_record(0x0213, '2h', *end[::-1]))
                with patch('pyemuera.metafile_fonts.select_font', return_value=font):
                    bitmap = decode_portable(wmf(records, bounds=(0, 0, *size)))
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_wmf_text_origin_clip_and_drawing_order(self):
        font = SimpleNamespace(ascent=3, descent=1)
        font.glyph = lambda _character: SimpleNamespace(left=0, top=3, width=4, height=3,
                                                        coverage=b'\xff' * 12, advance=4)
        style = pack('<5h8B', -10, 6, 0, 0, 700, 1, 0, 0, 0, 0, 0, 3, 0x31)
        records = [
            wmf_record(0x0103, 'h', 8), wmf_record(0x020B, '2h', 5, 10),
            wmf_record(0x020C, '2h', 13, 28),
            wmf_record(0x02FB, '38s', style + b'Monospace'), wmf_record(0x012D, 'H', 0),
            wmf_record(0x0102, 'H', 1),
            wmf_record(0x0209, 'I', 0x0000ff),
            wmf_record(0x0a32, '3hH4h2s', 7, 14, 1, 4, 14, 8, 18, 10, b'A\0'),
            wmf_record(0x0209, 'I', 0xff0000),
            wmf_record(0x0521, 'h2s2h', 1, b'B\0', 8, 16),
        ]
        raw = wmf(records, bounds=(0, 0, 14, 13))
        with patch('pyemuera.metafile_fonts.select_font', return_value=font) as find_font:
            bitmap = decode_metafile(raw)
        find_font.assert_called_with('Monospace', -10, width=6, weight=700, italic=True,
                                     pitch=0x31, charset=0)
        pixels = [tuple(pixel) for pixel in iter_unpack('4B', bitmap.bytes_rgba())]
        observed = {(index % 14, index // 14): pixel for index, pixel in enumerate(pixels) if pixel[3]}
        self.assertEqual(observed, {
            (2, 3): (255, 0, 0, 255), (2, 4): (255, 0, 0, 255),
            (3, 3): (0, 0, 255, 255), (3, 4): (0, 0, 255, 255), (3, 5): (0, 0, 255, 255),
            (4, 3): (0, 0, 255, 255), (4, 4): (0, 0, 255, 255), (4, 5): (0, 0, 255, 255),
        })

    def test_emf_text_pdy_updates_position_and_keeps_clip_local(self):
        font = SimpleNamespace(ascent=2, descent=1)
        font.glyph = lambda _character: SimpleNamespace(left=0, top=2, width=2, height=2,
                                                        coverage=b'\xff' * 4, advance=3)
        record = emf_record(84, '4iI2f2i3I4iI4s4i',
                            0, 0, 15, 13, 1, 1., 1., 10, 11, 2, 76, 0x2006,
                            3, 4, 10, 8, 80, '漢字'.encode('utf-16le'), 3, 1, 2, 0)
        raw = emf([emf_record(37, 'I', 0x80000011), emf_record(18, 'I', 1),
                   emf_record(25, 'I', 0x00ff00), emf_record(22, 'I', 25),
                   emf_record(27, '2i', 4, 6), record, emf_record(54, '2i', 12, 7)],
                  frame=(140, 120), bounds=(0, 0, 15, 13))
        with patch('pyemuera.metafile_fonts.select_font', return_value=font):
            bitmap = decode_metafile(raw)
        pixels = list(iter_unpack('4B', bitmap.bytes_rgba()))
        self.assertEqual(pixels[3 + 4 * 15], (0, 255, 0, 255))
        self.assertEqual(pixels[4 + 4 * 15], (0, 0, 0, 255))
        self.assertEqual(pixels[8 + 6 * 15], (0, 0, 0, 255))
        self.assertEqual(pixels[8 + 4 * 15], (0, 255, 0, 255))
        self.assertEqual(pixels[10 + 7 * 15], (0, 0, 0, 255))
        self.assertEqual(pixels[11 + 8 * 15], (0, 0, 0, 0))

    def test_metafile_text_rejects_invalid_offsets_and_lengths(self):
        with self.assertRaisesRegex(ValueError, 'WMF text exceeds the unit budget'):
            decode_metafile(wmf([wmf_record(0x0521, 'h2h', -1, 0, 0)]))
        with self.assertRaisesRegex(ValueError, 'Truncated EMF text record payload'):
            decode_metafile(emf([emf_record(84, '40s', bytes(40))]))
        with self.assertRaisesRegex(ValueError, 'Truncated EMF text string'):
            decode_metafile(emf([emf_record(84, '4iI2f2i4I', 0, 0, 0, 0, 1, 1., 1.,
                                                 0, 0, 1, 0xfffffffc, 0x100, 0)]))

    def test_emf_text_keeps_glyph_indices_and_spacing_as_separate_units(self):
        glyph = SimpleNamespace(left=0, top=2, width=2, height=2, coverage=b'\xff' * 4, advance=3)
        font = SimpleNamespace(ascent=2, descent=1, glyph=Mock(), glyph_at=Mock(return_value=glyph))
        # The two glyph indices would form a single Unicode scalar if decoded as text.
        record = emf_record(84, '4iI2f2i3I4iI2H4i', 0, 0, 15, 13, 1, 1., 1.,
                            4, 4, 2, 76, 0x2014, 3, 3, 12, 10, 80, 0xd800, 0xdc00, 4, 2, 2, 0)
        raw = emf([emf_record(18, 'I', 1), emf_record(24, 'I', 0x00ff00), record],
                  frame=(140, 120), bounds=(0, 0, 15, 13))
        with patch('pyemuera.metafile_fonts.select_font', return_value=font):
            bitmap = decode_metafile(raw)
        font.glyph.assert_not_called()
        self.assertEqual([item.args for item in font.glyph_at.call_args_list], [(0xd800,), (0xdc00,)])
        pixels = list(iter_unpack('4B', bitmap.bytes_rgba()))
        painted = {(i % bitmap.width, i // bitmap.width) for i, pixel in enumerate(pixels) if pixel[3]}
        self.assertEqual(painted, {(4, 4), (5, 4), (4, 5), (5, 5), (8, 6), (9, 6), (8, 7), (9, 7)})

    def test_metafile_text_opaque_rectangle_with_empty_text(self):
        # Native GGETCOLOR returns this exact rectangle for both formats, even
        # with a transparent background mode and no text to rasterize.
        background = 0xc03020
        wmf_image = wmf([wmf_record(0x0102, 'H', 1), wmf_record(0x0201, 'I', background),
                         wmf_record(0x0a32, '3hH4h', 4, 3, 0, 2, 2, 4, 18, 13)],
                        bounds=(0, 0, 51, 35))
        emf_image = emf([emf_record(18, 'I', 1), emf_record(25, 'I', background),
                         emf_record(84, '4iI2f2i3I4iI', 0, 0, 0, 0, 1, 1., 1.,
                                    3, 4, 0, 0, 2, 2, 4, 18, 13, 0)],
                        frame=(500, 340), bounds=(0, 0, 50, 34))
        expected = (bytes(51 * 4 * 4) + (bytes(2 * 4) + b'\x20\x30\xc0\xff' * 16
                                         + bytes((51 - 18) * 4)) * 9 + bytes(51 * 22 * 4))
        for raw in (wmf_image, emf_image):
            with self.subTest(signature=raw[:4]):
                bitmap = decode_metafile(raw)
                self.assertEqual((bitmap.width, bitmap.height), (51, 35))
                self.assertEqual(bitmap.bytes_rgba(), expected)
        standard = decode_metafile(wmf_image[22:])
        self.assertEqual((standard.width, standard.height), (16, 9))
        self.assertEqual(standard.bytes_rgba(), b'\x20\x30\xc0\xff' * (16 * 9))

    def test_standard_wmf_reflects_escapement_without_mirroring_text_cells(self):
        # Native readbacks use spaces and explicit advances to isolate the
        # cell geometry from glyph hinting. Fix the font metrics for this test.
        from pyemuera.metafile_fonts import _Font

        font = _Font.__new__(_Font)
        metrics = bytearray(78)
        pack_into('>2H', metrics, 74, 1854, 434)
        font.face = SimpleNamespace(units=2048, tables={b'OS/2': (0, len(metrics))},
                                    ascent=1854, descent=434, table=lambda _name: bytes(metrics))
        font.ascent, font.descent = 11, 3
        font.wmf_axial_metrics = lambda _pixels, _charset, *, upright: (12, 3)
        font.covers = lambda _character: True
        conditions = (
            (1, 0, -12, 1440, b'  ', (15, 15)), (-1, 0, -12, 1440, b'  ', (16, 15)),
            (1, 900, -12, 1440, b'  ', (15, 16)), (-1, 900, -12, 1440, b'  ', (15, 16)),
            (1, 900, -12, 1440, b'AB', (15, 16)), (-1, 900, -12, 1440, b'AB', (15, 16)),
            (1, 900, -16, 1440, b'AB', (19, 18)), (-1, 900, -16, 1440, b'AB', (19, 18)),
            (1, 900, -12, 1310, b'AB', (16, 18)), (-1, 900, -12, 1310, b'AB', (16, 18)),
        )
        # A black box reaches past the explicit 7 + 8 advance at 16 pixels.
        # Use the background color for the glyphs to observe the complete cell.
        empty = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=8)
        ink = {
            -12: SimpleNamespace(left=-1, top=9, width=10, height=9,
                                 coverage=(b'\x50' + b'\xff' * 7 + b'\x50' * 2) * 9, advance=8),
            -16: SimpleNamespace(left=1, top=12, width=9, height=12, coverage=b'\xff' * 108, advance=11),
        }
        for sign, angle, height, extent, text, size in conditions:
            with self.subTest(sign=sign, angle=angle, height=height, extent=extent):
                font.glyph = lambda ch: empty if ch == ' ' else ink[height]
                style = pack('<5h8B', height, 0, angle, angle, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
                records = [wmf_record(0x0103, 'h', 8), wmf_record(0x020c, '2h', sign * extent, 2560),
                           wmf_record(0x02fb, '38s', style + b'Arial'), wmf_record(0x012d, 'H', 0),
                           wmf_record(0x0102, 'H', 2), wmf_record(0x0201, 'I', 0xc03020),
                           wmf_record(0x0209, 'I', 0xc03020),
                           wmf_record(0x0a32, '3hH2s2h', 9, 7, 2, 0, text, 7, 8)]
                with patch('pyemuera.metafile_fonts.select_font', return_value=font) as select:
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(bitmap.bytes_rgba(), b'\x20\x30\xc0\xff' * (size[0] * size[1]))
                if extent == 1310:
                    self.assertTrue(any(call.args[1] == -13 for call in select.call_args_list))

    def test_standard_wmf_oblique_text_cell_from_native_readback(self):
        # Explicit advances and the selected native font metrics isolate the
        # background polygon from font selection and glyph rasterization.
        font = SimpleNamespace(ascent=11, descent=3, oblique_cell=(2161 * 12 / 2048, 697 * 12 / 2048),
                               glyph=lambda _character: SimpleNamespace(
                                   left=0, top=0, width=0, height=0, coverage=b'', advance=8))
        conditions = (
            (300, (2560, 1440), (26, 28), '46e3e0cb3d89dca464872c8ce2cfbf236bbf9d9f60a3f4045bdd0da20d595a62'),
            (450, (2560, 1440), (28, 28), 'ab4fd2e8c063b4e1b0dca3d692a513ff34a1e2b9f1043d92ac2908778c4f1a13'),
            (600, (2560, 1440), (28, 26), '9f7093b05115856b7b5c9887baafb83217df59c25d3115139e7bf28e82503a37'),
            (3150, (2560, 1440), (28, 28), 'bb39913c59c3189181a2478b64b190610cbfba15da5ab209192e686b55bc6ac7'),
            (300, (1280, 1440), (33, 32), 'a82de40655e2ab6f2eb4b49089e74e55bf20ab75db2956bbea9589de0b4cef2a'),
            (600, (2560, 720), (46, 42), '7a1fce0a7ad1131bdeb722712ff4b380247145a7a8cf5ff0c1d56cf398d434e1'),
        )
        for angle, extent, size, digest in conditions:
            with self.subTest(angle=angle, extent=extent):
                style = pack('<5h8B', -12, 0, angle, angle, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
                records = [wmf_record(0x0103, 'h', 8), wmf_record(0x020c, '2h', *extent[::-1]),
                           wmf_record(0x02fb, '38s', style + b'Arial'), wmf_record(0x012d, 'H', 0),
                           wmf_record(0x0102, 'H', 2), wmf_record(0x0201, 'I', 0xc03020),
                           wmf_record(0x0a32, '3hH2s2h', 9, 7, 2, 0, b'  ', 7, 8)]
                with patch('pyemuera.metafile_fonts.select_font', return_value=font):
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_standard_wmf_oblique_text_cell_keeps_visited_positions(self):
        # Spaces isolate the opaque cell and its recording frame from glyph hinting.
        glyph = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=8)
        font = SimpleNamespace(ascent=11, descent=3, oblique_cell=(2161 * 12 / 2048, 697 * 12 / 2048),
                               glyph=lambda _character: glyph)
        angle = 450
        style = pack('<5h8B', -12, 0, angle, angle, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
        conditions = (
            (1, (2560, 1440), 0, (0, 0), (18, 18),
             '2eea6e8af26b53404272348008ccf92bb04919935372c1fbe48d16dce11568ad'),
            (1, (2560, 1440), 2, (7, 0), (23, 23),
             'e69c4291ac3e748edf06ee275109d25ee5b701228ad616fa62fd46ef0fbe7a14'),
            (8, (1280, 1440), 6, (7, -15), (25, 25),
             '84446acba13990d66207384fae57bd37baa186e4125d1790c75ec2d5f3d27025'),
            (8, (2560, -1440), 0, (-5, -5), (22, 22),
             'dd93a5c077f8b9de1a16a0cfd0a52ff06ebb5992bce2078adb21d7250fcd4074'),
        )
        for mode, extent, align, advance, size, digest in conditions:
            with self.subTest(mode=mode, extent=extent, align=align, advance=advance):
                records = [wmf_record(0x0103, 'h', mode), wmf_record(0x020b, '2h', 2, -3),
                           wmf_record(0x020c, '2h', *extent[::-1]),
                           wmf_record(0x02fb, '38s', style + b'Arial'), wmf_record(0x012d, 'H', 0),
                           wmf_record(0x0102, 'H', 2), wmf_record(0x0201, 'I', 0xc03020),
                           wmf_record(0x012e, 'H', align), wmf_record(0x0214, '2h', 9, 7),
                           wmf_record(0x0a32, '3hH2s2h', 9, 7, 2, 0, b'  ', *advance)]
                with patch('pyemuera.metafile_fonts.select_font', return_value=font):
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_standard_wmf_centered_oblique_baseline_rounding(self):
        glyph = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=9)
        font = SimpleNamespace(ascent=17, descent=4, oblique_cell=(18, 8), glyph=lambda _character: glyph)
        style = pack('<5h8B', -17, 0, 3170, 3170, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
        records = [wmf_record(0x02fb, '38s', style + b'Tahoma'), wmf_record(0x012d, 'H', 0),
                   wmf_record(0x0102, 'H', 1), wmf_record(0x012e, 'H', 30),
                   wmf_record(0x0a32, '3hH2sh', 100, 100, 1, 0, b' \0', 9)]
        with patch('pyemuera.metafile_fonts.select_font', return_value=font):
            bitmap = decode_metafile(wmf(records)[22:])
        self.assertEqual((bitmap.width, bitmap.height), (29, 30))
        self.assertEqual(bitmap.bytes_rgba(), bytes(29 * 30 * 4))

    def test_standard_wmf_axial_text_uses_the_mapped_font_size(self):
        from pyemuera.metafile_text import _axial_advance_bounds

        self.assertEqual(_axial_advance_bounds(((5, 0), (-3, 0)), 2560 / 2200), (37, 0, 7))
        self.assertEqual(_axial_advance_bounds(((6, 0), (-11, 0), (7, 0)), 2560 / 1890), (43, -7, 10))
        self.assertEqual(_axial_advance_bounds(((0, 0),), 1), (0, 0, 1))

        def load_font(_face, height, **_attributes):
            ascent, descent, advance = {-8: (8, 2, 2), -12: (11, 3, 3), -24: (22, 5, 7)}[height]
            glyph = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=advance)
            return SimpleNamespace(ascent=ascent, descent=descent, glyph=lambda _character: glyph)

        conditions = (
            (b'Arial', -12, (1280, 1440), 0, False, (6, 15), 'd0be8d7d367834a9058bc698f34768ac929ca4e7cc1fa07f482c05d871f1ef01'),
            (b'Arial', -12, (2560, 720), 0, False, (14, 27), '28711694468e382a98fc3739f2f8d8a331b702aa678a092c18e005a453c2931e'),
            (b'Arial', -12, (2560, 720), 0, True, (15, 27), '97fb64970243e5ff5d2d5bdbaee6c8a2138b610069315c0616f2c460372fa688'),
            (b'Arial', -12, (2560, 720), 1800, True, (16, 27), '7b67306f67d27f25e7341961b9d8ef265bb01424161d332ce6a69b666a3fd2d2'),
            (b'Tahoma', -8, (2560, 960), 0, True, (15, 14), 'c38ddaab93d24d7e17079a3024d000e0ba8d02b5f571684bf7b3cb932b843cf4'),
            (b'Tahoma', -16, (2560, 2880), 1800, True, (16, 10), '43d70276e7c0db002a31dd8c0d88612f7d2066272f31e79664d03e7e4476f4a3'),
        )
        for face, height, extent, angle, explicit, size, digest in conditions:
            with self.subTest(extent=extent, angle=angle, explicit=explicit):
                style = pack('<5h8B', height, 0, angle, angle, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
                output = (wmf_record(0x0a32, '3hH2s2h', 9, 7, 2, 0, b'  ', 7, 8) if explicit
                          else wmf_record(0x0521, 'h2s2h', 2, b'  ', 9, 7))
                records = [wmf_record(0x0103, 'h', 8), wmf_record(0x020c, '2h', *extent[::-1]),
                           wmf_record(0x02fb, '38s', style + face), wmf_record(0x012d, 'H', 0),
                           wmf_record(0x0102, 'H', 2), wmf_record(0x0201, 'I', 0xc03020), output]
                with patch('pyemuera.metafile_fonts.select_font', side_effect=load_font):
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

        glyph = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=3)
        font = SimpleNamespace(ascent=13, descent=3, glyph=lambda _character: glyph,
                               wmf_axial_metrics=lambda *_args, **_options: (13, 3))
        cases = (
            (2200, -3, 0, (7, 8), 0, 18, '0cbdc4a225aa78174ed0da6f77ce6543145ee5fcd88b6b7a9033e96ae126815e'),
            (2200, -3, 0, (7, 8), 2, 18, 'f0280f0590ea02b2fc0b795dfb6782d3d4093e68f7022984fe7aeed5cbd040dc'),
            (2560, 0, 7, (3, 4), 6, 7, '8f6dbe39dd93bb8563271a1131d0e9af96e02f5d04fc96cfc4a422febf2b4692'),
        )
        for x_extent, x_origin, x, advances, alignment, width, digest in cases:
            with self.subTest(x_extent=x_extent, x_origin=x_origin, alignment=alignment):
                style = pack('<5h8B', -12, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
                records = [wmf_record(0x0103, 'h', 8), wmf_record(0x020b, '2h', 2, x_origin),
                           wmf_record(0x020c, '2h', 1310, x_extent), wmf_record(0x02fb, '38s', style + b'Arial'),
                           wmf_record(0x012d, 'H', 0), wmf_record(0x0102, 'H', 2),
                           wmf_record(0x0201, 'I', 0xc03020), wmf_record(0x012e, 'H', alignment),
                           wmf_record(0x0a32, '3hH2s2h', 9, x, 2, 0, b'  ', *advances)]
                with patch('pyemuera.metafile_fonts.select_font', return_value=font):
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), (width, 16))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_standard_wmf_upright_center_snaps_signed_half_advance(self):
        glyph = SimpleNamespace(left=0, top=0, width=0, height=0, coverage=b'', advance=3)
        font = SimpleNamespace(ascent=12, descent=3, glyph=lambda _character: glyph,
                               wmf_axial_metrics=lambda *_args, **_options: (12, 3))
        style = pack('<5h8B', -12, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 3, 0x22)
        background = bytes.fromhex('2030c0ff')
        for extent, advances, width, covered in ((3320, (-5, -3), 5, 5),
                                                 (1890, (-5, 3), 8, 7),
                                                 (1890, (5, -3), 8, 7)):
            with self.subTest(extent=extent, advances=advances):
                records = [wmf_record(0x0103, 'h', 8), wmf_record(0x020c, '2h', 1440, extent),
                           wmf_record(0x02fb, '38s', style + b'Arial'), wmf_record(0x012d, 'H', 0),
                           wmf_record(0x0102, 'H', 2), wmf_record(0x0201, 'I', 0xc03020),
                           wmf_record(0x012e, 'H', 6), wmf_record(0x0a32, '3hH2s2h', 9, 7, 2, 0, b'  ', *advances)]
                with patch('pyemuera.metafile_fonts.select_font', return_value=font):
                    bitmap = decode_metafile(wmf(records)[22:])
                self.assertEqual((bitmap.width, bitmap.height), (width, 15))
                self.assertEqual(bitmap.bytes_rgba(), (background * covered + bytes(4 * (width - covered))) * 15)

    def test_portable_truetype_outline_without_system_rasterizer(self):
        from pyemuera.metafile_fonts import _Face, _Font

        head = bytearray(54)
        pack_into('>H', head, 18, 1000)
        hhea = bytearray(36)
        pack_into('>2h', hhea, 4, 800, -200)
        pack_into('>H', hhea, 34, 2)
        glyph = pack('>5h2H4B8h', 1, 0, 0, 500, 700, 3, 0, 1, 1, 1, 1,
                     0, 500, 0, -500, 0, 0, 700, 0)
        name = 'Fixture Outline'.encode('utf-16be')
        windows_metrics = bytearray(78)
        pack_into('>H', windows_metrics, 4, 400)
        pack_into('>2H', windows_metrics, 74, 850, 220)
        device_metrics = pack('>3H4B2H2BHhh', 0, 1, 1, 1, 1, 1, 1, 12, 1, 10, 10, 10, 9, -3)
        tables = {
            b'head': head, b'hhea': hhea, b'maxp': pack('>IH', 0x00010000, 2),
            b'loca': pack('>3H', 0, 0, len(glyph) // 2), b'glyf': glyph,
            b'hmtx': pack('>4H', 500, 0, 600, 0),
            b'name': pack('>9H', 0, 1, 18, 3, 1, 0x409, 1, len(name), 0) + name,
            b'cmap': pack('>4HI2H6I', 0, 1, 3, 10, 12, 12, 0, 28, 0, 1, 65, 65, 1),
            b'OS/2': windows_metrics, b'VDMX': device_metrics,
        }
        directory = bytearray(pack('>I4H', 0x00010000, len(tables), 0, 0, 0))
        payload = bytearray()
        for tag, raw in sorted(tables.items()):
            offset = 12 + 16 * len(tables) + len(payload)
            directory.extend(pack('>4sIII', tag, 0, offset, len(raw)))
            payload.extend(raw + bytes(-len(raw) % 4))
        face = _Face(bytes(directory + payload), 0)
        font = _Font(face, -10, 0, 400, False)
        self.assertEqual((font.family, font.ascent, font.descent), ('Fixture Outline', 8, 2))
        self.assertTrue(font.covers('A'))
        self.assertFalse(font.covers('B'))
        self.assertEqual(tuple(font.glyph('A')), (0, 7, 5, 7, b'\xff' * 35, 6))
        self.assertEqual(font.wmf_axial_metrics(10, 0, upright=True), (9, 3))
        self.assertEqual(font.wmf_axial_metrics(10, 2, upright=True), (9, 2))
        self.assertEqual(font.wmf_axial_metrics(10, 0, upright=False), (9, 2))
        self.assertEqual(font.wmf_axial_metrics(10.4, 0, upright=True), (9, 3))
        self.assertEqual(font.wmf_axial_metrics(10.6, 0, upright=False), (9, 2))

    @unittest.skipUnless(os.name == 'nt', 'Windows GDI+ required')
    def test_windows_metafile_text_import_uses_drawing_canvas(self):
        from pyemuera.raster_windows import decode

        style = pack('<5h8B', -12, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 1, 0x22)
        raw = wmf([wmf_record(0x0102, 'H', 1), wmf_record(0x02fb, '24s', style + b'Arial'),
                   wmf_record(0x012d, 'H', 0), wmf_record(0x0209, 'I', 0x0000ff),
                   wmf_record(0x0a32, '3hH2s', 2, 2, 2, 0, b'AB')], bounds=(0, 0, 24, 16))
        path = Mock()
        path.read_bytes.return_value = raw
        observed = read_bitmap(path, extended=True)
        native_canvas = decode(raw, canvas=True)
        self.assertEqual(observed.source_format, 'wmf')
        self.assertTrue(any(observed.bytes_rgba()[3::4]))
        self.assertEqual(observed.bytes_rgba(), native_canvas.bytes_rgba())

    def test_held_out_canvases(self):
        for name, raw in HOLDOUTS.items():
            with self.subTest(name=name):
                bitmap = decode_metafile(raw)
                self.assertEqual(bitmap.source_format, name[:3])
                self.assertEqual((bitmap.width, bitmap.height, sha256(bitmap.bytes_rgba()).hexdigest()),
                                 GDI_PLUS_CANVASES[name])

    def test_vector_canvases_from_native_readback(self):
        for name, raw, digest in vector_canvases():
            with self.subTest(name=name):
                path = Mock()
                path.read_bytes.return_value = raw
                with patch.object(os, 'name', 'posix'):
                    bitmap = read_bitmap(path, extended=True)
                self.assertEqual(bitmap.source_format, name[:3])
                self.assertEqual((bitmap.width, bitmap.height), (11, 10))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_affine_one_pixel_polygon_joins_against_native_readback(self):
        # Digests of the 21-by-21 RGBA canvases read back with Emuera GGETCOLOR.
        cases = [
            ((.9, .15, .15, 1, 1.4, 4.75), 'bcc97b75fe7d9f0597212ffc1b0c54e49a5d1112ffeecaa46afd578fa0fba792'),
            ((.9, .15, .15, 1, 9.125, 1.7), 'deeb236e43886d39c58af199788add7dcf9a679131313f4ea159c6368f9ff372'),
            ((1.1, .15, .15, 1, 1.4, 4.75), 'a7fb02f99aa06bb603d401bd3b23d60dff66dc21c0b72a91ab41853f579b08e0'),
            ((1.1, .35, .35, .8, 1.4, 4.75), 'b26f5dd6a54bb80b22a12c7980bbc8fc351c93308e28f85fdf1f204e638c2ffb'),
            ((1.1, .35, .35, .8, 9.125, 4.75), '572c302b781abda49d3931b49238387b0fb24e550225eb4b4f7acf2c506b966f'),
            ((1.1, .35, .35, 1, 9.125, 4.75), 'f6ca77e8cbbc747e53ec5377f5e70f34bf363d3ebcc2b7871d7acdf8d784e546'),
        ]
        tools = [emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
                 emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2)]
        polygon = emf_polygon([(3, 10), (9, 10), (6, 17), (0, 13)])
        for matrix, expected in cases:
            with self.subTest(matrix=matrix):
                raw = emf([*tools, emf_record(35, '6f', *matrix), polygon],
                          frame=(202, 198), bounds=(0, 0, 28, 22))
                bitmap = decode_metafile(raw)
                self.assertEqual((bitmap.width, bitmap.height), (21, 21))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), expected)

    def test_affine_polygon_dense_outline_stays_within_vector_budget(self):
        points = [(int(290 + 250 * cos(tau * i / 2800)), int(290 + 250 * sin(tau * i / 2800)))
                  for i in range(2800)]
        raw = emf([
            emf_record(35, '6f', 1.1, .15, .15, .95, 4, 5),
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_polygon(points),
        ], frame=(6800, 6800), bounds=(0, 0, 680, 680))
        bitmap = decode_metafile(raw)
        self.assertEqual((bitmap.width, bitmap.height), (681, 681))

    def test_diagonal_one_pixel_polygon_pen_against_native_readback(self):
        raw = bytearray(emf([
            emf_record(35, '6f', -.845, -.63671875, -.50390625, 1.16, 22.0625, 6.4375),
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_polygon([(1, 2), (5, 1), (13, 4), (16, 10), (13, 18), (4, 15)]),
        ], bounds=(-35, -35, 100, 100)))
        pack_into('<4i', raw, 24, -11, 17, 301, 315)
        pack_into('<4i', raw, 72, 100, 100, 10, 10)
        bitmap = decode_metafile(bytes(raw))
        self.assertEqual((bitmap.width, bitmap.height), (32, 31))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '016a38b72c477c5637b8b3fb4caba1fd4a745e9a66b0ffe73e09c31c4d301c54')

    def test_anisotropic_two_pixel_polygon_pen_against_native_readback(self):
        tools = [emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
                 emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2)]
        cases = [
            ([*tools, emf_record(35, '6f', -1.8203125, .0390625, .09375, 1.338, 24.6875, 3.0625),
              emf_polygon([(4, 15), (13, 18), (16, 10), (13, 4), (5, 1), (1, 2)])],
             '011e31e4a60ad12365780e170c44968731b7e7b78908d69dc6a8e0d1a677d28e'),
            ([emf_record(30, '4i', 1, 1, 25, 24),
              emf_record(35, '6f', -.845, .3828125, -.52734375, -1.46875, 25.5, 21),
              *tools, emf_polygon([(1, 2), (15, 1), (12, 14)])],
             'c041a5a91790e769c94557fbfebf57e327bacc0712483b1b4ac09d15d0a1602d'),
            ([*tools, emf_record(35, '6f', 1.48828125, -.25390625, -.15234375, .61, 5.8125, 2.1875),
              emf_polygon([(17, 18), (2, 15), (16, 1), (1, 2)])],
             '4fd0d088ee67fc46a14ec87fe0384557fed192bb3a72becff63a79357b1ffc47'),
        ]
        # GGETCOLOR canvases for a widened X nib, a clipped widened Y nib
        # and a rounding boundary observed on the same Native fixture.
        for records, expected in cases:
            with self.subTest(expected=expected):
                raw = bytearray(emf(records, bounds=(-35, -35, 100, 100)))
                pack_into('<4i', raw, 24, -11, 17, 301, 315)
                pack_into('<4i', raw, 72, 100, 100, 10, 10)
                bitmap = decode_metafile(bytes(raw))
                self.assertEqual((bitmap.width, bitmap.height), (32, 31))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), expected)

    def test_affine_rectangle_with_thin_projected_axis_against_native_readback(self):
        raw = bytearray(emf([
            emf_record(35, '6f', 1.8, -.5, -.35, .65, 3.625, 3.25),
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_record(43, '4i', 0, 0, 8, 9),
            emf_polygon([(0, 13), (6, 17), (9, 10), (3, 10)]),
        ], bounds=(-30, -30, 100, 100)))
        pack_into('<4i', raw, 24, -5, -5, 260, 270)
        bitmap = decode_metafile(bytes(raw))
        self.assertEqual((bitmap.width, bitmap.height), (27, 28))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '80d9b9b49f0de882cf00cc6bd40ed32885bd9f43cf6f64f8458e877c06dc4927')

    def test_affine_rectangle_frame_rounding_against_native_readback(self):
        raw = bytearray(emf([
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_record(35, '6f', 1.63671875, -.4453125, -.51953125, .61, 5.0625, 2.0625),
            emf_record(43, '4i', 1, 1, 15, 14),
        ], bounds=(-35, -35, 100, 100)))
        pack_into('<4i', raw, 24, -11, 17, 301, 315)
        pack_into('<4i', raw, 72, 100, 100, 10, 10)
        # Exact fixture and full canvas from the Emuera GGETCOLOR readback.
        self.assertEqual(sha256(raw).hexdigest(),
                         '62d2b2df2a2936ac65a2ce5d1831236cc1a2fc599a37619aa9e2520094bc99e9')
        bitmap = decode_metafile(raw)
        self.assertEqual((bitmap.width, bitmap.height), (32, 31))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '6a07cd4eedfe8edfab35b397dd17cd7fb5b6008103c1fdef43c88fcac937318b')

    def test_affine_point_rounding_against_native_readback(self):
        tools = [emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
                 emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2)]
        cases = [
            ([emf_record(30, '4i', 1, 1, 25, 24), *tools,
              emf_record(35, '6f', 1.55859375, .3359375, .58203125, -.97, 5.75, 22),
              emf_record(43, '4i', 1, 1, 17, 18)],
             '423cbe8b1467752a7a031d8a277c67cf8799af2106be87c1e835c0b54fb0134b',
             '41f6a246b723733a2bbfe7f1f5dcc7e6f31b02dba45407f19fdb5d78d8b2c8c1'),
            ([*tools, emf_record(35, '6f', 2.22265625, .64453125, .6171875, .94, 6.1875, 4.8125),
              emf_polygon([(13, 18), (4, 15), (1, 2), (5, 1), (13, 4), (16, 10)])],
             '90caf9ee02db740cb569f603d407691cd41fbe05b332942841a51e2260935d84',
             'b17b8dd1cda5caa31330f713abdd0e4296c8c7acbd3e119cd0bfba3bb6ece09f'),
        ]
        for records, input_sha, output_sha in cases:
            with self.subTest(input_sha=input_sha):
                raw = bytearray(emf(records, bounds=(-35, -35, 100, 100)))
                pack_into('<4i', raw, 24, -11, 17, 301, 315)
                pack_into('<4i', raw, 72, 100, 100, 10, 10)
                self.assertEqual(sha256(raw).hexdigest(), input_sha)
                bitmap = decode_metafile(raw)
                self.assertEqual((bitmap.width, bitmap.height), (32, 31))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), output_sha)

    def test_affine_polygon_positive_slope_at_half_pixel(self):
        raw = bytearray(emf([
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_record(35, '6f', .94, -.26171875, .234375, .94, 5.3125, 3.6875),
            emf_polygon([(1, 2), (15, 1), (12, 14)]),
        ], bounds=(-35, -35, 100, 100)))
        pack_into('<4i', raw, 24, -11, 17, 301, 315)
        pack_into('<4i', raw, 72, 100, 100, 10, 10)
        self.assertEqual(sha256(raw).hexdigest(),
                         'd25d17c78e4805949668e8ccc5000bb90ded059b5e4d4adb0715212b512168f4')
        bitmap = decode_portable(bytes(raw))
        self.assertEqual((bitmap.width, bitmap.height), (32, 31))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '0dc985b76bced8dd9139c6bb68b69933c3c57c172b7ead6dfc8bd7eff05985f0')

    def test_affine_polygon_preserves_wide_edges_beside_projection_tie(self):
        raw = bytearray(emf([
            emf_record(30, '4i', 1, 1, 25, 24),
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_record(35, '6f', 1.89453125, -.18359375, .49609375, -.97, 3.875, 23.5),
            emf_polygon([(1, 2), (12, 14), (15, 1)]),
        ], bounds=(-35, -35, 100, 100)))
        pack_into('<4i', raw, 24, -11, 17, 301, 315)
        pack_into('<4i', raw, 72, 100, 100, 10, 10)
        bitmap = decode_metafile(bytes(raw))
        self.assertEqual((bitmap.width, bitmap.height), (32, 31))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '120c1ff6e0bbc6649d1dcd2c8dc5cb21c04972b0bee72c09447938503cee4b89')

    def test_affine_polygon_with_long_pen_axes_against_native_readback(self):
        raw = bytearray(emf([
            emf_record(39, '4I', 1, 0, 0xA0A020, 0), emf_record(37, 'I', 1),
            emf_record(38, '2I2iI', 2, 0, 1, 0, 0x0040F0), emf_record(37, 'I', 2),
            emf_record(35, '6f', 2.02734375, 1.421875, 1.34765625, -.845, 4.5, 22.5625),
            emf_polygon([(12, 14), (15, 1), (1, 2)]),
        ], bounds=(-35, -35, 100, 100)))
        pack_into('<4i', raw, 24, -11, 17, 301, 315)
        pack_into('<4i', raw, 72, 100, 100, 10, 10)
        self.assertEqual(sha256(raw).hexdigest(),
                         'abb508cf8c4b56ad0742efd28800c05a2853baaf571f59a959b68e70adcd8781')
        bitmap = decode_metafile(raw)
        self.assertEqual((bitmap.width, bitmap.height), (32, 31))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '93ea8f6e11dd60b0c058937fb02981e3a6ae03fea9b3d9d8d7456672f584e816')

    def test_wmf_vectors_with_unit_anisotropic_mapping(self):
        raw = wmf([
            wmf_record(0x0103, 'h', 8), wmf_record(0x020B, '2h', -2, 3), wmf_record(0x020C, '2h', 10, 11),
            wmf_record(0x0213, '2h', 1, 12),
            wmf_record(0x02FA, 'HhhI', 0, 1, 0, 0xFF7000), wmf_record(0x012D, 'H', 0),
            wmf_record(0x02FC, 'HIH', 0, 0x42AC18, 0), wmf_record(0x012D, 'H', 1),
            wmf_polygon([(4, -1), (12, 2), (7, 6)]),
        ], bounds=(3, -2, 14, 8))
        self.assertEqual(sha256(decode_metafile(raw).bytes_rgba()).hexdigest(),
                         'ab8342c24327d4b59554c66553967070125f33448acf58e3cf3dd6fcdf14c182')

    def test_unsupported_vector_scope(self):
        cases = [
            (emf([emf_polygon([(i, i) for i in range(16385)], short=True)]), 'point count'),
            (emf([emf_record(54, '2i', 32769, 0)]), 'coordinate range'),
            (wmf([wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 8, 10),
                  wmf_record(0x02FA, 'HhhI', 0, 1024, 0, 0), wmf_record(0x012D, 'H', 0),
                  wmf_polygon([(1, 1), (4, 1), (4, 4)])], inch=48), 'device outline range'),
        ]
        for raw, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(Unsupported, message):
                decode_metafile(raw)

    def test_wmf_lines_with_half_window_scale(self):
        records = [
            wmf_record(0x0103, 'h', 8), wmf_record(0x020B, '2h', 0, 0),
            wmf_record(0x020C, '2h', 10, 22),
            wmf_record(0x02FA, 'HhhI', 0, 1, 0, 0xFF7000), wmf_record(0x012D, 'H', 0),
        ]
        for (x0, y0), (x1, y1) in [((1, 1), (10, 1)), ((5, 2), (5, 9)), ((1, 9), (9, 1))]:
            records.extend((wmf_record(0x0214, '2h', y0, x0), wmf_record(0x0213, '2h', y1, x1)))
        raw = wmf(records, bounds=(0, 0, 11, 10))
        self.assertEqual(sha256(raw).hexdigest(),
                         '584f669e29541b1af6adb2e655931c30566d7472274e8d90ffb26acee7e0b038')
        bitmap = decode_metafile(raw)
        self.assertEqual((bitmap.width, bitmap.height), (11, 10))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         '95c31eb9c47668a56578626e97d2499e2235c47526d833e508e7beb4c69c4886')

    def test_wmf_polygon_with_half_window_scale(self):
        raw = wmf([
            wmf_record(0x0103, 'h', 8), wmf_record(0x020B, '2h', 0, 0),
            wmf_record(0x020C, '2h', 10, 22),
            wmf_record(0x02FA, 'HhhI', 0, 1, 0, 0xFF7000), wmf_record(0x012D, 'H', 0),
            wmf_record(0x02FC, 'HIH', 0, 0x42AC18, 0), wmf_record(0x012D, 'H', 1),
            wmf_polygon([(1, 1), (10, 2), (15, 7), (3, 8)]),
        ], bounds=(0, 0, 11, 10))
        self.assertEqual(sha256(raw).hexdigest(),
                         '8c89709a9a0df26e52af9492f626d9acbea9a0a93c1733cdefe2fbacfe8426a5')
        bitmap = decode_metafile(raw)
        self.assertEqual((bitmap.width, bitmap.height), (11, 10))
        self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(),
                         'e4c837b62368acd26654ddabcd3f346506d6250104dbc4f88c1f354f22ceb334')

    def test_malformed_vector_records(self):
        cases = [
            emf([emf_record(27, 'i', 1)]),
            emf([emf_record(3, '4i', 0, 0, 5, 5)]),
            emf([emf_record(86, '4iI4h', 0, 0, 5, 5, 3, 1, 2, 3, 4)]),
            wmf([wmf_record(0x0324, 'h', -1)]),
            wmf([wmf_record(0x0324, 'h6h', 2, 1, 2, 3, 4, 5, 6)]),
            emf([emf_record(8, '4iI', 0, 0, 5, 5, 1)]),
            emf([emf_record(8, '4iIII', 0, 0, 5, 5, 2, 6, 3)]),
            emf([emf_record(91, '4iIII6h', 0, 0, 5, 5, 1, 2, 3, 1, 1, 2, 2, 3, 3)]),
            wmf([wmf_record(0x0538, '2H2h', 1, 1, 3, 4)]),
            wmf([wmf_record(0x0538, '2H4h', 1, 3, 1, 2, 3, 4)]),
            emf([emf_record(6, '4iI', 0, 0, 5, 5, 0)]),
            emf([emf_record(87, '4iI2h', 0, 0, 5, 5, 1, 1, 2)]),
            emf([emf_record(90, '4iIII4h', 0, 0, 5, 5, 1, 3, 2, 1, 2, 3, 4)]),
            wmf([wmf_record(0x0325, 'h2h', 2, 1, 2)]),
        ]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode_metafile(raw)

    def test_vector_work_budget(self):
        line = emf_record(54, '2i', 5, 0)
        polygon = emf_polygon([(0, 0), (9, 1), (1, 7)])
        with patch('pyemuera.image_metafile._MAX_VECTOR_WORK', 10):
            with self.assertRaisesRegex(ValueError, 'vector work budget'):
                decode_metafile(emf([line, emf_record(27, '2i', 0, 0), line, line, emf_record(54, '2i', 0, 0)]))
            with self.assertRaisesRegex(ValueError, 'vector work budget'):
                decode_metafile(emf([polygon]))

    def test_extended_resource_import_uses_portable_dispatch(self):
        path = Mock()
        with patch.object(os, 'name', 'posix'):
            for name, raw in HOLDOUTS.items():
                with self.subTest(name=name):
                    path.read_bytes.return_value = raw
                    bitmap = read_bitmap(path, extended=True)
                    self.assertEqual(bitmap.bytes_rgba(), decode_portable(raw).bytes_rgba())
                    self.assertEqual((bitmap.width, bitmap.height, sha256(bitmap.bytes_rgba()).hexdigest()),
                                     GDI_PLUS_CANVASES[name])
                    self.assertIsNone(read_bitmap(path))
            path.read_bytes.return_value = wmf([wmf_record(0x0103, 'h', 7)])
            with self.assertRaises(Unsupported):
                read_bitmap(path, extended=True)
            path.read_bytes.return_value = HOLDOUTS['wmf-object-reuse'][:-2]
            self.assertIsNone(read_bitmap(path, extended=True))
            with self.assertRaises(EraError) as caught:
                decode_pixels(path.read_bytes())
            self.assertEqual(caught.exception.code, 'E_RESOURCE')

    @unittest.skipUnless(os.name == 'nt', 'Windows GDI+ required')
    def test_held_out_against_gdiplus(self):
        from pyemuera.raster_windows import decode

        for name, raw in HOLDOUTS.items():
            with self.subTest(name=name):
                native = decode(raw, canvas=True)
                portable = decode_metafile(raw)
                self.assertEqual((portable.width, portable.height), (native.width, native.height))
                self.assertEqual(portable.bytes_rgba(), native.bytes_rgba())

    def test_unsupported_records_and_parameters(self):
        samples = [
            emf([emf_record(70, 'II', 4, 0x2B464D45)]),  # EMF+ comment
            emf([emf_record(59)]),  # begin path
            wmf([wmf_record(0x0103, 'h', 7)]),  # isotropic mapping
            wmf([wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 0, 15)]),
            wmf([wmf_record(0x0103, 'h', 8), wmf_box(0x041B, 0, 0, 4, 4)]),
            wmf([wmf_record(0x0626, 'HH', 1, 0)]),  # unhandled escape
            wmf([wmf_record(0x02FC, 'HIH', 2, 0, 1)]),  # hatch brush
            emf([emf_record(38, 'IIiiI', 1, 7, 3, 0, 0)]),  # user-defined pen style
            wmf([wmf_record(0x0103, 'h', 9)])[22:],  # unknown mapping mode
        ]
        for raw in samples:
            with self.subTest(raw=raw[:12]):
                self.assertIn(metafile_format(raw), ('wmf', 'emf'))
                with self.assertRaises(Unsupported):
                    decode_metafile(raw)

    def test_malformed_streams(self):
        wmf_raw = HOLDOUTS['wmf-object-reuse']
        emf_raw = HOLDOUTS['emf-overlap-clip']
        bad_checksum = bytearray(wmf_raw)
        bad_checksum[20] ^= 1
        bad_count = bytearray(emf_raw)
        pack_into('<I', bad_count, 52, 3)
        bad_alignment = bytearray(emf_raw)
        pack_into('<I', bad_alignment, 92, 11)
        premature_eof = bytearray(emf_raw)
        premature_eof[88:108] = emf_record(14, 'III', 0, 16, 20)
        samples = [
            wmf_raw[:18], wmf_raw[:-1], emf_raw[:70], emf_raw + b'\0' * 4,
            bytes(bad_checksum), bytes(bad_count), bytes(bad_alignment), bytes(premature_eof),
            emf([emf_record(43, '2i', 3, 3)]),
            emf([emf_record(37, 'I', 1)]),
            wmf([wmf_record(0x012D, 'H', 0)]),
            wmf([], inch=0),
        ]
        for raw in samples:
            with self.subTest(raw=raw[:12]):
                with self.assertRaises(ValueError):
                    decode_metafile(raw)

    def test_wmf_embedded_emf_is_validated_without_replacing_wmf_playback(self):
        embedded = emf([emf_record(43, '4i', 1, 1, 6, 6)])
        checksum = reduce(xor, (word for (word,) in iter_unpack('<H', embedded)), 0xFFFF)
        comment = wmf_record(0x0626, 'HHIIIHIIIII', 15, 34 + len(embedded), 0x43464D57,
                             1, 0x10000, checksum, 0, 1, len(embedded), 0, len(embedded))
        comment = pack('<I', (len(comment) + len(embedded)) // 2) + comment[4:] + embedded
        rectangle = wmf_box(0x041B, 4, 0, 11, 5)
        raw = wmf([comment, rectangle])
        self.assertEqual(decode_metafile(raw).bytes_rgba(),
                         decode_metafile(wmf([rectangle])).bytes_rgba())
        damaged = bytearray(raw)
        damaged[62] ^= 1  # Checksum in the comment header.
        with self.assertRaisesRegex(ValueError, 'embedded EMF checksum'):
            decode_metafile(bytes(damaged))

    def test_wmf_explicit_anisotropic_mode_starts_at_logical_zero(self):
        mode = wmf_record(0x0103, 'h', 8)
        extent = wmf_record(0x020C, 'hh', 16, 20)
        draw = wmf_box(0x041B, 1, 1, 13, 11)
        inferred = wmf([mode, extent, draw])
        explicit = wmf([mode, wmf_record(0x020B, 'hh', 0, 0), extent, draw])
        bitmap = decode_metafile(inferred)
        self.assertEqual(bitmap.color(1, 1), 0xFF000000)
        self.assertEqual(bitmap.color(2, 2), 0xFFFFFFFF)
        self.assertEqual(bitmap.bytes_rgba(), decode_metafile(explicit).bytes_rgba())

    def test_wmf_placeable_rectangle_boundaries(self):
        # Canvas size and straight RGBA hashes come from GCREATEFROMFILE,
        # GWIDTH/GHEIGHT and GGETCOLOR on Emuera 1.824+v24.
        samples = (
            (1440, (0, 0, 24, 20), (20, 24), (3, 2, 19, 15), (2, 1),
             'd5953f0c4e8f8c1510a9c0b37278a3b3855b97c5cf8155f2f4efe96b63da630b'),
            (192, (0, 0, 19, 23), (19, 23), (1, 1, 13, 16), (9, 11),
             'e9a16b2548df8a6620dacac9646e40c0da4b44bcc892ef344c0570bb6d76aa25'),
            (192, (0, 0, 21, 9), (21, 9), (1, 1, 13, 8), (11, 5),
             '4ade7b54e61859c1c69c39cfd46ce26cdf5707cc92a5ca0b42e03cbfcf741389'),
            (1039, (0, 0, 92, 24), (92, 24), (0, 0, 90, 23), (9, 2),
             '88ca9c0b1c8dce71634dd7ed7fc799383afebb3868ef81ccf06ded706ace3d83'),
            (96, (0, 0, 101, 8), (128, 8), (12, 1, 80, 6), (101, 8),
             '90ce867fd6dd917cbbebf9d217eaf2d9efc394e736f414d0d2f14e7347f8938a'),
            (96, (0, 0, 83, 8), (128, 8), (10, 1, 80, 6), (83, 8),
             '84f6518d182dcdff9b1c21756c39fb8c46f9009ff91271da3d6696c5650ccbb4'),
            (96, (0, 0, 8, 8), (8, 8), (2, 3, 3, 4), (8, 8),
             '5341e6b2646979a70e57653007a1f310169421ec9bdd9f1a5648f75ade005af1'),
        )
        for inch, bounds, extent, box, dimensions, digest in samples:
            with self.subTest(inch=inch, bounds=bounds, box=box):
                records = [
                    wmf_record(0x0103, 'h', 8),
                    wmf_record(0x020B, 'hh', 0, 0),
                    wmf_record(0x020C, 'hh', *extent[::-1]),
                    wmf_record(0x02FC, 'HIH', 0, 0x2060C0, 0),
                    wmf_record(0x012D, 'H', 0),
                    wmf_box(0x041B, *box),
                ]
                bitmap = decode_portable(wmf(records, bounds=bounds, inch=inch))
                self.assertEqual((bitmap.width, bitmap.height), dimensions)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

        path = Mock()
        path.read_bytes.return_value = wmf([
            wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 8, 1),
            wmf_box(0x041B, 0, 0, 1, 7),
        ], bounds=(0, 0, 1, 8), inch=192)
        with patch.object(os, 'name', 'posix'):
            self.assertIsNone(read_bitmap(path, extended=True))

    def test_wmf_scaled_cosmetic_vectors_and_rectangle_pen(self):
        # Values read by ERB from the Emuera 1.824+v24 drawing canvas.
        cases = [
            (0, [wmf_record(0x0214, 'hh', 5, 2), wmf_record(0x0213, 'hh', 2, 10)],
             '9f35bf3fad993e90a67e63869c15d813fc83114b7ee59712b388c4a6d5eab86f'),
            (0, [wmf_polygon([(2, 2), (10, 5), (5, 8)])],
             '1e8ccfda5f91c472a3ded208a8bfd1fbe9db01d0829080c76d03aadf01b0f4a0'),
            (1, [wmf_box(0x041B, 2, 2, 10, 7)],
             '1c1c8721fbe0e2f7c17b7dc9ba3b727e92e639eef0909d5f23ce4e3f7729a34a'),
        ]
        for width, shapes, digest in cases:
            with self.subTest(width=width, operation=shapes[0][4:6].hex()):
                records = [
                    wmf_record(0x0103, 'h', 8),
                    wmf_record(0x020C, 'hh', 10, 14),
                    wmf_record(0x02FA, 'HhhI', 0, width, 0, 0x0080a0),
                    wmf_record(0x012D, 'H', 0),
                    wmf_record(0x02FC, 'HIH', 0, 0x2060c0, 0),
                    wmf_record(0x012D, 'H', 1),
                    *shapes,
                ]
                bitmap = decode_portable(wmf(records, bounds=(0, 0, 14, 10), inch=48))
                self.assertEqual((bitmap.width, bitmap.height), (28, 20))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_wmf_anisotropic_point_rectangle(self):
        # GGETCOLOR on Emuera 1.824+v24, all 1,024 pixels per image.
        for pen, expected in (
            (4, '3022f06668887c4f43527a3d13b0cbb9914e90265cf4279a8d282e2782608710'),
            (8, 'b5bbc1d6c47fd1cc23cf6411846855f99464b44a08ed3e4ded7fec5c11cd565f'),
            (17, '3056ada231d6dce7e382113619341fb1b3a9f2a97685fa483a75e6e7f046a59a'),
        ):
            with self.subTest(pen=pen):
                records = [
                    wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 48, 32),
                    wmf_record(0x02FA, 'HhhI', 0, pen, 0, 0x0080A0), wmf_record(0x012D, 'H', 0),
                    wmf_record(0x02FC, 'HIH', 0, 0x2060C0, 0), wmf_record(0x012D, 'H', 1),
                    wmf_box(0x041B, 12, 12, 13, 13),
                ]
                image = decode_portable(wmf(records, bounds=(0, 0, 32, 32)))
                self.assertEqual((image.width, image.height), (32, 32))
                self.assertEqual(sha256(image.bytes_rgba()).hexdigest(), expected)

    def test_wmf_collapsed_rectangle_pen(self):
        # RGBA from all 256 GGETCOLOR reads in each Native Emuera canvas.
        records = [
            wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 16, 16),
            wmf_record(0x02FA, 'HhhI', 0, 3, 0, 0x0080A0), wmf_record(0x012D, 'H', 0),
            wmf_record(0x02FC, 'HIH', 0, 0x2060C0, 0), wmf_record(0x012D, 'H', 1),
        ]
        for box, expected in (
            ((5, 5, 6, 12), '4b6656755f24d25924647d09a598a15a4abcdce0077df254f5c7999b5949a095'),
            ((5, 5, 12, 6), '68a45707b699f8ac83f756a03f73e893818787a6e646b3c9665bd1a8086793e7'),
            ((5, 5, 6, 6), '1d52ee78f7a89f675d9eabd34aed20d28998520ed51f552981c5afdadfa2eeef'),
            ((5, 5, 7, 12), 'edb11e8e0616c8e1bf703fa4cdde7fb11f623bfb972c7ec4beb2289353dc8d7b'),
        ):
            with self.subTest(box=box):
                image = decode_portable(wmf([*records, wmf_box(0x041B, *box)], bounds=(0, 0, 16, 16)))
                self.assertEqual((image.width, image.height), (16, 16))
                self.assertEqual(sha256(image.bytes_rgba()).hexdigest(), expected)

    def test_wmf_fractional_rectangle_pens_from_native_readback(self):
        # Emuera 1.824+v24 GGETCOLOR readbacks cover unequal edge widths,
        # threshold crossings, clipping, and a hollow rectangle.
        cases = [
            ((14, 10), 72, (11, 8), 1, (2, 2, 10, 7), None, False, (19, 13),
             'c001184929188b51a597a6747e31a6d6f71a90eb5560d06e9a8ccbdde2b36906'),
            ((28, 20), 96, (19, 9), 1, (2, 2, 16, 7), None, False, (28, 20),
             'd00e21a4c7ec7a6b22f10e71c0e859a935a3cb5aff40bc0c943cdb967f2eface'),
            ((24, 44), 96, (16, 16), 1, (1, 3, 15, 14), None, False, (24, 44),
             'f639a22b4bd5df01e5c9de3e9c1a4af57f989c3e3cbd0ee52b73d8b2ae3a712b'),
            ((24, 45), 96, (16, 16), 1, (1, 3, 15, 14), (2, 2, 15, 12), False, (24, 45),
             '1322d56424acb7efc0e160c843c1f84ae546cff3c78633e771a4b0bf0ef3753c'),
            ((20, 20), 96, (8, 8), 1, (1, 1, 7, 7), None, False, (20, 20),
             '527dd586e8704cace452ccc10bff41c40828905bef0af3b5e5b254afcb5c457b'),
            ((38, 18), 96, (7, 12), 1, (1, 1, 6, 11), (0, 2, 6, 11), False, (38, 18),
             '7e43779e7ae673e311456caec3e6b3c3bed614244f09c9c1f4b09ddd4692bd52'),
            ((38, 16), 96, (7, 32), 1, (1, 2, 6, 29), None, True, (38, 16),
             'e0752546265fb23b7453d925810f3104b15d66999a104f1bb4acb70f1fdfe1d1'),
            ((19, 27), 96, (39, 6), 5, (2, 0, 35, 6), None, False, (19, 27),
             '660fdf38ebd86ad30eb165b2cb694417b1c02a48ea50f8657be921345bf2cfcc'),
        ]
        for bounds, inch, extent, pen, box, clip, hollow, size, digest in cases:
            with self.subTest(bounds=bounds, extent=extent, pen=pen):
                records = [
                    wmf_record(0x0103, 'h', 8),
                    wmf_record(0x020C, 'hh', *extent[::-1]),
                    wmf_record(0x02FA, 'HhhI', 0, pen, 0, 0x0080A0),
                    wmf_record(0x012D, 'H', 0),
                    wmf_record(0x02FC, 'HIH', int(hollow), 0x2060C0, 0),
                    wmf_record(0x012D, 'H', 1),
                ]
                if clip is not None:
                    records.append(wmf_box(0x0416, *clip))
                records.append(wmf_box(0x041B, *box))
                bitmap = decode_portable(wmf(records, bounds=(0, 0, *bounds), inch=inch))
                self.assertEqual((bitmap.width, bitmap.height), size)
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_wmf_elliptic_vectors_from_native_readback(self):
        # Full GGETCOLOR canvases cover fractional scaling, collapsed ends,
        # thin projected pens, and the round joins on a reversing path.
        lines = [
            ((20, 15), (12, 15), 3, (2, 2), (10, 8),
             '584b34289bad9c4329ea410c7af32fb6b4272bf4086d61f5a117c345991c0d65'),
            ((20, 15), (13, 17), 3, (2, 2), (10, 8),
             'f2d04838f0d66f32b7634774f050c39943c2695d8726de5c4275345f70edef49'),
            ((30, 15), (7, 31), 1, (5, 3), (0, -1),
             '8b3f8f27ceb2fd37c9ec6b3f95408882a914a00f29805dd80ecea6bce13d6cda'),
            ((30, 20), (29, 31), 3, (8, 13), (8, 12),
             'c6f5a9a2f84cdf0801eba9aaa56bbcb956f0511adc510a221a9dca25c1fc8188'),
        ]
        figures = [
            ((30, 20), (17, 15), (-4, 2), 7, 0x0325, [(6, 7), (-2, 8), (-2, 12), (-2, 7), (7, 8)],
             'fc9e52aea981fc27c2b781cfec8792508c55ff86bfcb8967812e984171949e9d'),
            ((32, 21), (22, 24), (-1, -4), 3, 0x0324,
             [(15, 17), (18, 5), (20, 18), (13, 7), (-2, -6), (1, -1), (21, -4)],
             '204832adcf9880225effbc6a9b40b22f09719c47e5222e4b282d7c54c86204d2'),
        ]

        def prefix(extent, origin):
            return [wmf_record(0x0103, 'h', 8), wmf_record(0x020B, '2h', *origin[::-1]),
                    wmf_record(0x020C, '2h', *extent[::-1])]

        def pen(width, handle):
            return [wmf_record(0x02FA, 'HhhI', 0, width, 0, 0x00a040), wmf_record(0x012D, 'H', handle)]

        def check(size, records, digest):
            bitmap = decode_portable(wmf(records, bounds=(0, 0, *size)))
            self.assertEqual((bitmap.width, bitmap.height), size)
            self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

        for size, extent, width, start, end, digest in lines:
            with self.subTest(extent=extent, pen=width, start=start, end=end):
                records = [*prefix(extent, (0, 0)), *pen(width, 0),
                           wmf_record(0x0214, '2h', *start[::-1]), wmf_record(0x0213, '2h', *end[::-1])]
                check(size, records, digest)
        for size, extent, origin, width, operation, points, digest in figures:
            with self.subTest(operation=operation, extent=extent, pen=width):
                brush = [wmf_record(0x02FC, 'HIH', 0, 0xC04020, 0), wmf_record(0x012D, 'H', 0)]
                coords = [axis for point in points for axis in point]
                shape = wmf_record(operation, 'h'+'2h'*len(points), len(points), *coords)
                check(size, [*prefix(extent, origin), *brush, *pen(width, 1), shape], digest)

    def test_wmf_geometric_line_from_native_readback(self):
        # GGETCOLOR readbacks with a solid pen, including direction-dependent
        # ties, a zero-length line and a stroke crossing the clip.
        cases = [
            (2, (2, 1), (5, 7), None, '64ae711c8944056c327b53b6e0e005ca4b938d5efb21ad0690e3a3762e4de3fd'),
            (2, (9, 7), (6, 1), None, '12bfda6732a7c98f8632fcbe2e7150ad6d34395ca6c51e3a231cb730ea824a90'),
            (2, (6, 4), (6, 4), None, '09973f72221114b7aad97b8db265d44d482a0897838627294676fd47c3d24ec4'),
            (3, (3, 7), (8, 2), None, 'fc492a2c019f0fbe54160ea9a79c2e858eab2f1a27803130fec140ac146fc012'),
            (4, (-3, 0), (9, 6), (2, 2, 10, 8), 'f6db3eccd316cb9306ca3d846641fe7742f465a3d4bde48f97a7dbadc9b906a6'),
            (5, (7, 8), (7, 2), None, 'e021b26b68dd5f79933a18d9188f32a72bd9cbaf0faf301ca892f434cd739275'),
            (6, (2, 2), (8, 8), None, '723a519e387de5338eee67b6e56ddd70e7d7ac7f46e3a10fdda07a1540799610'),
        ]
        for width, start, end, clip, digest in cases:
            with self.subTest(width=width, start=start, end=end):
                records = [wmf_record(0x02FA, 'HhhI', 0, width, 0, 0x005080),
                           wmf_record(0x012D, 'H', 0)]
                if clip is not None:
                    records.append(wmf_box(0x0416, *clip))
                records.extend((wmf_record(0x0214, 'hh', *start[::-1]),
                                wmf_record(0x0213, 'hh', *end[::-1])))
                bitmap = decode_portable(wmf(records, bounds=(0, 0, 12, 10)))
                self.assertEqual((bitmap.width, bitmap.height), (12, 10))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_wmf_geometric_polygon_from_native_readback(self):
        cases = [
            (2, [(4, 14), (10, 4), (10, 4), (15, 16), (4, 14)], None,
             '388993fa2420b797c269fbe3cd6a499a5366f902bf7a719a97418e16ae9f6a43'),
            (3, [(2, 3), (19, 18), (4, 16), (16, 2), (20, 11)], None,
             '8c3fe1d55ef93719348b0c14137e2df8762bc2374ea1987c4018e67626924fd5'),
            (4, [(4, 13), (5, 7), (7, 20)], None,
             'dfc9c22da72d1dbe890065b7194bab7e0946ae791578baaaeb877dd1f3c920a3'),
            (5, [(-2, 2), (19, 3), (11, 12), (20, 17), (3, 18)], (2, 5, 20, 16),
             'bc3b1bc3dd22d88503198314a13f5202a8b1f06b4e4f3be79065745112e6ae1f'),
            (6, [(9, 21), (5, 1), (5, 18), (8, 23)], None,
             'f8ff6ea7f21abf0743ebf6e53194de091a185e2c4e9f305753aacc52045141c2'),
        ]
        for width, points, clip, digest in cases:
            with self.subTest(width=width):
                records = [wmf_record(0x02FA, 'HhhI', 0, width, 0, 0x005080),
                           wmf_record(0x012D, 'H', 0),
                           wmf_record(0x02FC, 'HIH', 0, 0x00c080, 0),
                           wmf_record(0x012D, 'H', 1)]
                if clip is not None:
                    records.append(wmf_box(0x0416, *clip))
                records.append(wmf_polygon(points))
                bitmap = decode_portable(wmf(records, bounds=(0, 0, 22, 22)))
                self.assertEqual((bitmap.width, bitmap.height), (22, 22))
                self.assertEqual(sha256(bitmap.bytes_rgba()).hexdigest(), digest)

    def test_canvas_and_repeated_paint_budgets(self):
        with self.assertRaisesRegex(ValueError, 'canvas budget'):
            decode_metafile(wmf([], bounds=(0, 0, 4096, 4096)))
        rectangle = wmf_box(0x041B, 0, 0, 2048, 2048)
        with self.assertRaisesRegex(ValueError, 'paint budget'):
            decode_metafile(wmf([rectangle] * 5, bounds=(0, 0, 2048, 2048)))
