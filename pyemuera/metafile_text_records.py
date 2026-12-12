"""Bounded decoding of WMF and EMF font and text records.

This module only decodes record payloads. Playback state, coordinate mapping,
font matching and rasterization belong to the caller.
"""

from dataclasses import dataclass
from struct import iter_unpack, unpack_from


_MAX_RECORD = 4 * 1024 * 1024
_MAX_TEXT_UNITS = 4096
_MAX_FONT_NAME = 4096
_ETO_OPAQUE = 0x0002
_ETO_CLIPPED = 0x0004
_ETO_GLYPH_INDEX = 0x0010
_ETO_NO_RECT = 0x0100
_ETO_PDY = 0x2000

_CHARSETS = {
    0: 'cp1252', 1: 'cp1252', 2: 'cp1252', 77: 'mac_roman',
    128: 'cp932', 129: 'cp949', 130: 'cp1361', 134: 'cp936',
    136: 'cp950', 161: 'cp1253', 162: 'cp1254', 163: 'cp1258',
    177: 'cp1255', 178: 'cp1256', 186: 'cp1257', 204: 'cp1251',
    222: 'cp874', 238: 'cp1250', 255: 'cp437',
}


@dataclass(frozen=True)
class LogFont:
    face: str
    height: int
    width: int
    escapement: int
    orientation: int
    weight: int
    italic: int
    underline: int
    strikeout: int
    charset: int
    quality: int
    pitch: int


@dataclass(frozen=True)
class TextOut:
    point: tuple
    text: object
    options: int
    rectangle: object
    spacing: object
    glyph_indices: object
    scale: object = None


def _view(payload):
    try:
        view = memoryview(payload).cast('B')
    except (TypeError, ValueError) as exc:
        raise ValueError('Record payload must be a contiguous byte buffer') from exc
    if len(view) > _MAX_RECORD:
        raise ValueError('Metafile text record exceeds the input budget')
    return view


def _need(view, offset, size, label):
    if offset < 0 or size < 0 or offset + size > len(view):
        raise ValueError(f'Truncated {label} record payload')


def _face(raw, *, wide, charset=0):
    if len(raw) > _MAX_FONT_NAME:
        raise ValueError('Metafile font name exceeds the input budget')
    if wide:
        raw = bytes(raw[:len(raw) - len(raw) % 2])
        terminator = next((i for i in range(0, len(raw), 2) if raw[i:i + 2] == b'\0\0'), len(raw))
        return raw[:terminator].decode('utf-16le', 'replace')
    raw = bytes(raw)
    terminator = raw.find(b'\0')
    return decode_ansi(raw[:terminator if terminator >= 0 else len(raw)], charset)


def wmf_font(payload):
    """Decode META_CREATEFONTINDIRECT's LOGFONT, including short names."""
    data = _view(payload)
    _need(data, 0, 18, 'WMF font')
    height, width, escapement, orientation, weight = unpack_from('<5h', data)
    italic, underline, strikeout, charset, _out, _clip, quality, pitch = unpack_from('<8B', data, 10)
    name = data[18:18 + _MAX_FONT_NAME]
    return LogFont(_face(name, wide=False, charset=charset), height, width, escapement,
                   orientation, weight, italic, underline, strikeout,
                   charset, quality, pitch)


def emf_font(payload):
    """Decode EMR_EXTCREATEFONTINDIRECTW payload (handle plus LOGFONTW)."""
    data = _view(payload)
    _need(data, 0, 4 + 92, 'EMF font')
    handle, = unpack_from('<I', data)
    height, width, escapement, orientation, weight = unpack_from('<5i', data, 4)
    italic, underline, strikeout, charset, _out, _clip, quality, pitch = unpack_from('<8B', data, 24)
    face = _face(data[32:96], wide=True)
    return handle, LogFont(face, height, width, escapement, orientation,
                           weight, italic, underline, strikeout, charset,
                           quality, pitch)


def decode_ansi(text, charset):
    """Decode a WMF ANSI byte string using its LOGFONT charset code page."""
    try:
        encoding = _CHARSETS.get(int(charset), 'cp1252')
        return bytes(text).decode(encoding, 'replace')
    except (LookupError, TypeError, ValueError) as exc:
        raise ValueError('Invalid ANSI text or charset') from exc


def wmf_text(payload, extended):
    """Decode META_TEXTOUT or META_EXTTEXTOUT payload (without WMF header)."""
    data = _view(payload)
    if not extended:
        # META_TEXTOUT stores StringLength, padded String, YStart, XStart.
        _need(data, 0, 2, 'WMF text')
        count, = unpack_from('<h', data)
        if count < 0 or count > _MAX_TEXT_UNITS:
            raise ValueError('WMF text exceeds the unit budget')
        string_end = 2 + count
        padded_end = string_end + (count & 1)
        _need(data, 0, padded_end + 4, 'WMF text')
        text = bytes(data[2:string_end])
        y, x = unpack_from('<hh', data, padded_end)
        if padded_end + 4 != len(data):
            raise ValueError('Unexpected trailing WMF text payload')
        return TextOut((x, y), text, 0, None, None, None)

    _need(data, 0, 8, 'WMF extended text')
    y, x, count = unpack_from('<hhh', data)
    if count < 0 or count > _MAX_TEXT_UNITS:
        raise ValueError('WMF text exceeds the unit budget')
    offset = 6
    options = 0
    rectangle = None
    _need(data, offset, 2, 'WMF extended text')
    options, = unpack_from('<H', data, offset)
    offset += 2
    if options & (_ETO_OPAQUE | _ETO_CLIPPED):
        _need(data, offset, 8, 'WMF text rectangle')
        rectangle = unpack_from('<4h', data, offset)
        offset += 8
    _need(data, offset, count, 'WMF text string')
    text = bytes(data[offset:offset + count])
    offset += count
    # WMF aligns the following optional Dx array to a WORD boundary.
    if offset & 1:
        _need(data, offset, 1, 'WMF text alignment')
        offset += 1
    spacing = None
    if offset < len(data):
        amount = count * 2
        _need(data, offset, amount, 'WMF text spacing')
        spacing = tuple((dx, 0) for (dx,) in iter_unpack('<h', data[offset:offset + amount]))
        offset += amount
    if offset != len(data):
        raise ValueError('Unexpected trailing WMF text payload')
    return TextOut((x, y), text, options, rectangle, spacing, None)


def emf_text(payload, unicode):
    """Decode EMR_EXTTEXTOUTA/W payload; offsets are record-relative."""
    data = _view(payload)
    _need(data, 0, 48, 'EMF text')
    mode, = unpack_from('<I', data, 16)
    if mode not in (1, 2):
        raise ValueError('Invalid EMF text graphics mode')
    ex_scale, ey_scale = unpack_from('<2f', data, 20)
    x, y, count, off_string, options = unpack_from('<2i3I', data, 28)
    cursor = 48
    rectangle = None
    if not options & _ETO_NO_RECT:
        _need(data, cursor, 16, 'EMF text rectangle')
        rectangle = unpack_from('<4i', data, cursor)
        cursor += 16
    _need(data, cursor, 4, 'EMF text spacing offset')
    off_dx, = unpack_from('<I', data, cursor)
    if count > _MAX_TEXT_UNITS:
        raise ValueError('EMF text exceeds the unit budget')
    char_size = 2 if unicode else 1
    if count * char_size > _MAX_RECORD:
        raise ValueError('EMF text exceeds the input budget')
    string_offset = off_string - 8
    string_size = count * char_size
    payload_start = cursor + 4
    if count and (string_offset < payload_start or string_offset % char_size):
        raise ValueError('Invalid EMF text string offset')
    if count:
        _need(data, string_offset, string_size, 'EMF text string')
    raw = bytes(data[string_offset:string_offset + string_size]) if count else b''
    glyphs = None
    if unicode and options & _ETO_GLYPH_INDEX:
        glyphs = unpack_from('<' + 'H' * count, raw)
        text = ''
    else:
        text = raw.decode('utf-16le', 'replace') if unicode else raw
    spacing = None
    if off_dx:
        dx_offset = off_dx - 8
        multiplier = 2 if options & _ETO_PDY else 1
        values_count = count * multiplier
        if dx_offset < payload_start or dx_offset % 4:
            raise ValueError('Invalid EMF text spacing offset')
        _need(data, dx_offset, values_count * 4, 'EMF text spacing')
        if count and (dx_offset < string_offset + string_size
                      and string_offset < dx_offset + values_count * 4):
            raise ValueError('Overlapping EMF text string and spacing')
        values = unpack_from('<' + 'i' * values_count, data, dx_offset)
        spacing = tuple(zip(values[::2], values[1::2])) if multiplier == 2 else tuple((v, 0) for v in values)
    scale = (ex_scale, ey_scale) if mode == 1 else None
    return TextOut((x, y), text, options, rectangle, spacing, glyphs, scale)
