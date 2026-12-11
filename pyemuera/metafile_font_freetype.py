"""Optional system rasterizer for installed fonts with CFF outlines.

FreeType is loaded only from the host's normal library search path. The
portable TrueType renderer does not depend on this adapter.
"""

import ctypes as C
from functools import lru_cache
from os import fsencode, getenv, walk
from pathlib import Path
import sys
from threading import Lock
from typing import NamedTuple


class Glyph(NamedTuple):
    left: int
    top: int
    width: int
    height: int
    coverage: bytes
    advance: int


class _Vector(C.Structure):
    _fields_ = [('x', C.c_long), ('y', C.c_long)]


class _Bitmap(C.Structure):
    _fields_ = [('rows', C.c_uint), ('width', C.c_uint), ('pitch', C.c_int),
                ('buffer', C.c_void_p), ('num_grays', C.c_ushort), ('pixel_mode', C.c_ubyte),
                ('palette_mode', C.c_ubyte), ('palette', C.c_void_p)]


class _Slot(C.Structure):
    _fields_ = [('library', C.c_void_p), ('face', C.c_void_p), ('next', C.c_void_p),
                ('glyph_index', C.c_uint), ('generic', C.c_void_p * 2),
                ('metrics', C.c_long * 8), ('linear_horizontal_advance', C.c_long),
                ('linear_vertical_advance', C.c_long), ('advance', _Vector), ('format', C.c_uint),
                ('bitmap', _Bitmap), ('bitmap_left', C.c_int), ('bitmap_top', C.c_int)]


class _Face(C.Structure):
    _fields_ = [('num_faces', C.c_long), ('face_index', C.c_long), ('face_flags', C.c_long),
                ('style_flags', C.c_long), ('num_glyphs', C.c_long),
                ('family_name', C.c_char_p), ('style_name', C.c_char_p),
                ('num_fixed_sizes', C.c_int), ('available_sizes', C.c_void_p),
                ('num_charmaps', C.c_int), ('charmaps', C.c_void_p), ('generic', C.c_void_p * 2),
                ('bbox', C.c_long * 4), ('units_per_em', C.c_ushort), ('ascender', C.c_short),
                ('descender', C.c_short), ('height', C.c_short), ('max_advance_width', C.c_short),
                ('max_advance_height', C.c_short), ('underline_position', C.c_short),
                ('underline_thickness', C.c_short), ('glyph', C.POINTER(_Slot))]


@lru_cache(maxsize=1)
def _library():
    signatures = {
        'FT_Init_FreeType': (C.c_int, C.POINTER(C.c_void_p)),
        'FT_New_Face': (C.c_int, C.c_void_p, C.c_char_p, C.c_long, C.POINTER(C.POINTER(_Face))),
        'FT_Done_Face': (C.c_int, C.POINTER(_Face)),
        'FT_Set_Pixel_Sizes': (C.c_int, C.POINTER(_Face), C.c_uint, C.c_uint),
        'FT_Get_Char_Index': (C.c_uint, C.POINTER(_Face), C.c_ulong),
        'FT_Load_Glyph': (C.c_int, C.POINTER(_Face), C.c_uint, C.c_int32),
        'FT_Render_Glyph': (C.c_int, C.POINTER(_Slot), C.c_uint),
        'FT_GlyphSlot_Embolden': (None, C.POINTER(_Slot)),
        'FT_GlyphSlot_Oblique': (None, C.POINTER(_Slot)),
    }
    for name in ('libfreetype.so.6', 'libfreetype.6.dylib'):
        try:
            api = C.CDLL(name)
            for symbol, (result, *parameters) in signatures.items():
                entry = getattr(api, symbol)
                entry.restype = result
                entry.argtypes = parameters
        except (OSError, AttributeError):
            continue
        library = C.c_void_p()
        if api.FT_Init_FreeType(C.byref(library)) == 0:
            return api, library
    return None


_face_lock = Lock()


class Font:
    def __init__(self, path, index, height, width, weight, italic):
        loaded = _library()
        if loaded is None:
            raise ValueError('System FreeType is unavailable')
        self._api, library = loaded
        self._face = C.POINTER(_Face)()
        with _face_lock:
            error = self._api.FT_New_Face(library, fsencode(path), index, C.byref(self._face))
        if error:
            raise ValueError('FreeType could not open the installed font')
        face = self._face.contents
        units = face.units_per_em
        line_units = face.ascender - face.descender
        if not units or not line_units:
            self.close()
            raise ValueError('The font does not expose scalable outlines')
        pixels = abs(height) if height < 0 else max(1, round(height * units / line_units))
        # A CJK fullwidth character advances by one em. A LOGFONT width can
        # independently scale that horizontal em size.
        if self._api.FT_Set_Pixel_Sizes(self._face, width, pixels):
            self.close()
            raise ValueError('FreeType rejected the requested font size')
        self.family = (face.family_name or b'').decode('utf-8', 'replace')
        self.face_count = min(face.num_faces, 32)
        self.ascent = max(0, round(face.ascender * pixels / units))
        self.descent = max(0, round(-face.descender * pixels / units))
        padding = units // 64
        self.oblique_cell = (max(0, face.bbox[3] + padding) * pixels / units,
                             max(0, padding - face.bbox[1]) * pixels / units)
        self.bold = bool(face.style_flags & 2)
        self.italic = bool(face.style_flags & 1)
        self._embolden = weight >= 600 and not self.bold
        self._oblique = italic and not self.italic
        self._lock = Lock()

    def close(self):
        if self._face:
            with _face_lock:
                self._api.FT_Done_Face(self._face)
            self._face = C.POINTER(_Face)()

    def __del__(self):
        if getattr(self, '_face', None):
            self.close()

    def covers(self, character):
        with self._lock:
            return bool(self._api.FT_Get_Char_Index(self._face, ord(character)))

    def glyph(self, character):
        """Return None when this installed face has no matching character."""
        with self._lock:
            glyph_id = self._api.FT_Get_Char_Index(self._face, ord(character))
            return self._render_glyph(glyph_id) if glyph_id else None

    def glyph_at(self, glyph_id):
        with self._lock:
            if glyph_id >= self._face.contents.num_glyphs:
                glyph_id = 0
            return self._render_glyph(glyph_id)

    def _render_glyph(self, glyph_id):
        api, face = self._api, self._face
        if api.FT_Load_Glyph(face, glyph_id, 8):  # FT_LOAD_NO_BITMAP
            return None
        slot = face.contents.glyph
        if self._embolden:
            api.FT_GlyphSlot_Embolden(slot)
        if self._oblique:
            api.FT_GlyphSlot_Oblique(slot)
        if api.FT_Render_Glyph(slot, 0):  # FT_RENDER_MODE_NORMAL
            return None
        image = slot.contents
        bitmap = image.bitmap
        width, height, pitch = bitmap.width, bitmap.rows, bitmap.pitch
        if max(width, height, abs(pitch)) > 1024:
            raise ValueError('Metafile glyph exceeds the pixel budget')
        pixels = b''
        if width and height:
            if bitmap.pixel_mode != 2 or width > abs(pitch) or not bitmap.buffer:
                return None
            pixels = b''.join(C.string_at(bitmap.buffer + pitch * row, width) for row in range(height))
        return Glyph(image.bitmap_left, image.bitmap_top, width, height, pixels, round(image.advance.x / 64))


@lru_cache(maxsize=1)
def _installed_paths():
    if sys.platform == 'win32':
        roots = (Path(getenv('SystemRoot', r'C:\Windows')) / 'Fonts',
                 Path(getenv('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'Microsoft/Windows/Fonts')
    elif sys.platform == 'darwin':
        roots = (Path('/System/Library/Fonts'), Path('/Library/Fonts'), Path.home() / 'Library/Fonts')
    else:
        roots = (Path('/usr/share/fonts'), Path('/usr/local/share/fonts'),
                 Path.home() / '.local/share/fonts', Path.home() / '.fonts')
    paths = []
    for root in roots:
        for directory, children, files in walk(root):
            children.sort()
            for name in sorted(files):
                path = Path(directory) / name
                if path.suffix.lower() in ('.otf', '.otc', '.ttf', '.ttc'):
                    paths.append(path)
                    if len(paths) >= 1024:
                        return tuple(paths)
    return tuple(paths)


@lru_cache(maxsize=32)
def select_system_font(face, height, width, weight, italic, pitch, charset, characters):
    """Select an installed outline face covering the requested characters."""
    if _library() is None:
        return None
    requested = face.casefold()
    family = pitch & 0xF0
    want_mono = requested in ('consolas', 'courier new', 'lucida console') or pitch & 3 == 1 or family == 0x30
    want_serif = ('times' in requested or 'serif' in requested or family == 0x10)
    if requested in ('arial', 'tahoma', 'segoe ui', 'verdana', 'helvetica'):
        want_serif = False
    match = None
    best = None
    for path in _installed_paths():
        count = 1
        index = 0
        while index < count:
            try:
                font = Font(path, index, height, width, weight, italic)
            except (OSError, ValueError):
                break
            index += 1
            count = font.face_count
            if not all(font.covers(c) for c in characters):
                font.close()
                continue
            name = font.family.casefold()
            mono = 'mono' in name or 'fixed' in name
            serif = 'serif' in name and 'sans' not in name
            japanese = name.endswith(' jp') or 'japanese' in name
            # Prefer the face, then the charset or generic family, then style.
            score = (bool(requested) and (requested == name),
                     (charset == 128 or 'ゴシック' in requested or '明朝' in requested) and japanese,
                     want_mono == mono,
                     want_serif == serif,
                     (weight >= 600) == font.bold, bool(italic) == font.italic)
            if best is None or score > best:
                if match is not None:
                    match.close()
                best, match = score, font
            else:
                font.close()
    return match
