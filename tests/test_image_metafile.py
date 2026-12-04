import os
import unittest
from functools import reduce
from hashlib import sha256
from operator import xor
from struct import iter_unpack, pack, pack_into, unpack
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


class MetafileTests(unittest.TestCase):
    def test_held_out_canvases(self):
        for name, raw in HOLDOUTS.items():
            with self.subTest(name=name):
                bitmap = decode_metafile(raw)
                self.assertEqual(bitmap.source_format, name[:3])
                self.assertEqual((bitmap.width, bitmap.height, sha256(bitmap.bytes_rgba()).hexdigest()),
                                 GDI_PLUS_CANVASES[name])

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
            emf([emf_record(35, '6f', 1, 0, 0, 1, 0, 0)]),  # world transform
            emf([emf_record(59)]),  # begin path
            emf([emf_record(43, '4i', 1, 1, 8, 6)], frame=(98, 80)),
            emf([emf_record(43, '4i', 0, 0, 8, 6)], frame=(95, 80)),
            wmf([wmf_record(0x0103, 'h', 7)]),  # isotropic mapping
            wmf([wmf_record(0x0103, 'h', 8), wmf_record(0x020C, 'hh', 13, 15)]),
            wmf([wmf_box(0x041B, 0, 0, 1, 1)]),  # sub-two-pixel rectangle
            wmf([wmf_record(0x0626, 'HH', 1, 0)]),  # unhandled escape
            wmf([wmf_record(0x02FC, 'HIH', 2, 0, 1)]),  # hatch brush
            wmf([], inch=144),
            wmf([])[22:],  # standard WMF without placeable header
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

    def test_canvas_and_repeated_paint_budgets(self):
        with self.assertRaisesRegex(ValueError, 'canvas budget'):
            decode_metafile(wmf([], bounds=(0, 0, 4096, 4096)))
        rectangle = wmf_box(0x041B, 0, 0, 2048, 2048)
        with self.assertRaisesRegex(ValueError, 'paint budget'):
            decode_metafile(wmf([rectangle] * 5, bounds=(0, 0, 2048, 2048)))
