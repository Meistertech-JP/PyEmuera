"""Portable TrueType outlines for metafile text playback."""

from bisect import bisect_left
from functools import lru_cache
from math import ceil, floor, hypot
from mmap import ACCESS_READ, mmap
from struct import Struct, error as LayoutError
from unicodedata import normalize

from .errors import Unsupported
from .metafile_font_freetype import Glyph, _installed_paths


_U16 = Struct('>H')
_I16 = Struct('>h')
_U32 = Struct('>I')
_DIRECTORY = Struct('>4sIII')
_GROUP = Struct('>3I')
_VDMX_ENTRY = Struct('>Hhh')
_MAX_POINTS = 8192
_MAX_FILE = 96 * 1024 * 1024
_MAX_TABLE = 4 * 1024 * 1024


def _at(data, reader, offset):
    return reader.unpack_from(data, offset)[0]


def _span(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError('Invalid TrueType table range')
    return data[offset:offset + size]


def _square_vdmx_metrics(data, pixels, charset):
    """Read one hinted vertical metric pair for the square-pixel WMF device."""
    if len(data) < 6 or not 1 <= pixels <= 255:
        return None
    version, groups, ratios = Struct('>3H').unpack_from(data)
    if version not in (0, 1) or not groups or 6 + 6 * ratios > len(data):
        return None
    for index in range(ratios):
        subset, x, y_min, y_max = data[6 + 4 * index:10 + 4 * index]
        ansi_subset = 0 if charset == 2 else 1
        if version == 0 and (charset not in (0, 1, 2) or subset != ansi_subset):
            continue
        square = x > 0 and y_min <= x <= y_max
        if not square and (x, y_min, y_max) != (0, 0, 0):
            continue
        offset = _at(data, _U16, 6 + 4 * ratios + 2 * index)
        if offset < 6 + 6 * ratios or offset + 4 > len(data):
            return None
        count, first, last = Struct('>H2B').unpack_from(data, offset)
        start = offset + 4
        if not first <= pixels <= last or start + count * _VDMX_ENTRY.size > len(data):
            return None
        entry = bisect_left(range(count), pixels, key=lambda i: _at(data, _U16, start + i * _VDMX_ENTRY.size))
        if entry == count:
            return None
        height, ascent, descent = _VDMX_ENTRY.unpack_from(data, start + entry * _VDMX_ENTRY.size)
        if height == pixels and ascent >= 0 >= descent and ascent != descent:
            return ascent, -descent
        return None
    return None


class _Face:
    def __init__(self, data, index):
        self.data = data
        base = 0
        self.count = 1
        if data[:4] == b'ttcf':
            self.count = min(_at(data, _U32, 8), 32)
            if index >= self.count:
                raise ValueError('Font collection index is absent')
            base = _at(data, _U32, 12 + index * 4)
        if data[base:base + 4] not in (b'\0\1\0\0', b'true'):
            raise ValueError('Font does not contain TrueType outlines')
        count = _at(data, _U16, base + 4)
        if not 0 < count <= 256:
            raise ValueError('Invalid TrueType table count')
        self.tables = {}
        for i in range(count):
            tag, _, offset, size = _DIRECTORY.unpack_from(data, base + 12 + 16 * i)
            if offset + size > len(data):
                raise ValueError('Invalid TrueType table directory')
            self.tables[tag] = (offset, size)
        head, hhea = self.table(b'head'), self.table(b'hhea')
        self.units = _at(head, _U16, 18)
        self.glyph_count = _at(self.table(b'maxp'), _U16, 4)
        self.metrics_count = _at(hhea, _U16, 34)
        self.loc_size = 4 if _at(head, _I16, 50) else 2
        self.ascent = _at(hhea, _I16, 4)
        self.descent = -_at(hhea, _I16, 6)
        if (not 16 <= self.units <= 16384 or not 0 < self.metrics_count <= self.glyph_count
                or min(self.ascent, self.descent) < 0 or self.ascent + self.descent == 0):
            raise ValueError('Invalid TrueType metrics')
        self.locations = self.table(b'loca')
        self.metrics = self.table(b'hmtx')
        self.glyf = self.tables[b'glyf']
        self.map = self._unicode_map()
        self.family, self.legacy_family, self.aliases, self.legacy_aliases = self._names()
        self.italic = bool(_at(head, _U16, 44) & 2)
        self.weight = 700 if _at(head, _U16, 44) & 1 else 400
        if b'OS/2' in self.tables:
            self.weight = _at(self.table(b'OS/2'), _U16, 4) or self.weight

    def table(self, tag):
        start, size = self.tables[tag]
        if size > _MAX_TABLE:
            raise ValueError('TrueType metadata exceeds the table budget')
        return _span(self.data, start, size)

    def _names(self):
        data = self.table(b'name')
        count, start = Struct('>HH').unpack_from(data, 2)
        choice = None
        legacy = None
        aliases = set()
        legacy_aliases = set()
        for i in range(min(count, 2048)):
            platform, _, language, field, size, offset = Struct('>6H').unpack_from(data, 6 + 12 * i)
            if field not in (1, 16) or platform not in (0, 3) or size > 512:
                continue
            name = _span(data, start + offset, size).decode('utf-16be', 'replace').strip('\0 ')
            score = (field == 16, language == 0x409)
            if name:
                aliases.add(_normalize(name))
                if field == 1:
                    legacy_aliases.add(_normalize(name))
                    if legacy is None or score > legacy[0]:
                        legacy = score, name
            if name and (choice is None or score > choice[0]):
                choice = score, name
        return (choice[1] if choice else '', legacy[1] if legacy else '',
                frozenset(aliases), frozenset(legacy_aliases))

    def _unicode_map(self):
        cmap = self.table(b'cmap')
        count = _at(cmap, _U16, 2)
        best = None
        for i in range(min(count, 256)):
            platform, encoding, offset = Struct('>HHI').unpack_from(cmap, 4 + i * 8)
            if platform != 0 and (platform, encoding) not in ((3, 1), (3, 10)):
                continue
            fmt = _at(cmap, _U16, offset)
            if fmt not in (4, 12):
                continue
            size = _at(cmap, _U32 if fmt == 12 else _U16, offset + (4 if fmt == 12 else 2))
            data = _span(cmap, offset, size)
            if best is None or fmt > best[0]:
                best = fmt, data
        if best is None:
            raise ValueError('Installed TrueType face has no supported Unicode map')
        return best

    def index(self, character):
        code = ord(character)
        fmt, data = self.map
        if fmt == 12:
            count = _at(data, _U32, 12)
            if not 0 < count <= (len(data) - 16) // 12:
                raise ValueError('Invalid TrueType Unicode map group count')
            found = bisect_left(range(count), code, key=lambda i: _at(data, _U32, 20 + 12 * i))
            if found < count:
                start, stop, index = _GROUP.unpack_from(data, 16 + 12 * found)
                if start <= code <= stop:
                    return index + code - start
            return 0
        if code >= 0xffff:
            return 0
        count = _at(data, _U16, 6) // 2
        found = bisect_left(range(count), code, key=lambda i: _at(data, _U16, 14 + 2 * i))
        if found == count or code < _at(data, _U16, 16 + 2 * (count + found)):
            return 0
        delta = _at(data, _I16, 16 + 2 * (2 * count + found))
        slot = 16 + 2 * (3 * count + found)
        offset = _at(data, _U16, slot)
        if offset == 0:
            return (code + delta) & 0xffff
        start = _at(data, _U16, 16 + 2 * (count + found))
        index = _at(data, _U16, slot + offset + 2 * (code - start))
        return (index + delta) & 0xffff if index else 0

    def advance(self, glyph):
        return _at(self.metrics, _U16, 4 * min(glyph, self.metrics_count - 1))

    def outline(self, glyph, visited=(), remaining=None):
        if remaining is None:
            remaining = [256]
        remaining[0] -= 1
        if glyph >= self.glyph_count or glyph in visited or len(visited) >= 12 or remaining[0] < 0:
            raise ValueError('Invalid or recursive TrueType glyph')
        reader = _U32 if self.loc_size == 4 else _U16
        factor = 1 if self.loc_size == 4 else 2
        start = _at(self.locations, reader, self.loc_size * glyph) * factor
        stop = _at(self.locations, reader, self.loc_size * (glyph + 1)) * factor
        base, size = self.glyf
        if not 0 <= start <= stop <= size or stop - start > 1024 * 1024:
            raise ValueError('Invalid TrueType glyph range')
        if start == stop:
            return []
        data = _span(self.data, base + start, stop - start)
        count = _at(data, _I16, 0)
        if count >= 0:
            return _simple_contours(data, count)
        result = []
        cursor = 10
        for _ in range(64):
            flags, child = Struct('>2H').unpack_from(data, cursor)
            cursor += 4
            combiners = self.outline(child, (*visited, glyph), remaining)
            fmt = ('h' if flags & 2 else 'H') if flags & 1 else ('b' if flags & 2 else 'B')
            reader = Struct('>' + fmt * 2)
            x, y = reader.unpack_from(data, cursor)
            cursor += reader.size
            a, b, c, d = 1., 0., 0., 1.
            if flags & 0x08:
                a = d = _at(data, _I16, cursor) / 16384
                cursor += 2
            elif flags & 0x40:
                a, d = (value / 16384 for value in Struct('>2h').unpack_from(data, cursor))
                cursor += 4
            elif flags & 0x80:
                a, b, c, d = (value / 16384 for value in Struct('>4h').unpack_from(data, cursor))
                cursor += 8
            transformed = [[(a * u + c * v, b * u + d * v, on) for u, v, on in contour]
                           for contour in combiners]
            if flags & 2:
                if flags & 0x0800:
                    x, y = a * x + c * y, b * x + d * y
            else:
                parent = [p for contour in result for p in contour]
                children = [p for contour in transformed for p in contour]
                if x >= len(parent) or y >= len(children):
                    raise ValueError('Invalid compound TrueType point attachment')
                x, y = parent[x][0] - children[y][0], parent[x][1] - children[y][1]
            result.extend([[(u + x, v + y, on) for u, v, on in contour] for contour in transformed])
            if sum(map(len, result)) > _MAX_POINTS:
                raise ValueError('Compound TrueType glyph exceeds the point budget')
            if not flags & 0x20:
                return result
        raise ValueError('Compound TrueType glyph exceeds the component budget')


def _simple_contours(data, count):
    if not count:
        return []
    if count > 512:
        raise ValueError('TrueType glyph exceeds the contour budget')
    ends = Struct('>' + 'H' * count).unpack_from(data, 10)
    if ends[-1] >= _MAX_POINTS or tuple(sorted(set(ends))) != ends:
        raise ValueError('Invalid TrueType contour endpoints')
    cursor = 10 + 2 * count
    cursor += 2 + _at(data, _U16, cursor)
    flags = []
    while len(flags) < ends[-1] + 1:
        flag = data[cursor]
        cursor += 1
        run = 1
        if flag & 8:
            run += data[cursor]
            cursor += 1
        flags.extend([flag] * run)
    if len(flags) != ends[-1] + 1:
        raise ValueError('Invalid TrueType point flag repeat')
    axes = []
    for short, same in ((2, 16), (4, 32)):
        position = 0
        axis = []
        for flag in flags:
            if flag & short:
                position += data[cursor] if flag & same else -data[cursor]
                cursor += 1
            elif not flag & same:
                position += _at(data, _I16, cursor)
                cursor += 2
            axis.append(position)
        axes.append(axis)
    points = list(zip(*axes, (bool(flag & 1) for flag in flags)))
    return [points[first:last + 1] for first, last in zip((0, *(end + 1 for end in ends)), ends)]


def _curve_edges(points):
    vertices = []
    for index, (x, y, on) in enumerate(points):
        vertices.append((x, y, on))
        u, v, next_on = points[(index + 1) % len(points)]
        if not on and not next_on:
            vertices.append(((x + u) / 2, (y + v) / 2, True))
    first = next(i for i, vertex in enumerate(vertices) if vertex[2])
    vertices = vertices[first:] + vertices[:first + 1]
    start = vertices[0][:2]
    for i in range(1, len(vertices)):
        x, y, on = vertices[i]
        if on:
            yield *start, x, y
            start = x, y
        else:
            end_x, end_y, _ = vertices[i + 1]
            old = start
            steps = max(2, min(24, ceil(hypot(start[0] + end_x - 2 * x, start[1] + end_y - 2 * y))))
            for step in range(1, steps):
                t = step / steps
                other = 1 - t
                point = (other * other * old[0] + 2 * t * other * x + t * t * end_x,
                         other * other * old[1] + 2 * t * other * y + t * t * end_y)
                yield *start, *point
                start = point


def _coverage(edges, left, top, width, height):
    if width * height > 262144 or len(edges) * height > 1000000:
        raise ValueError('TrueType scan conversion exceeds the work budget')
    pixels = bytearray(width * height)
    for row in range(height * 4):
        y = top - (row + .5) / 4
        stops = sorted((x0 + (x1 - x0) * (y - y0) / (y1 - y0), 1 if y1 > y0 else -1)
                       for x0, y0, x1, y1 in edges if min(y0, y1) <= y < max(y0, y1))
        winding = 0
        previous_x = 0
        for x, step in stops:
            if winding:
                first = max(0, ceil(4 * (previous_x - left) - .5))
                end = min(width * 4, ceil(4 * (x - left) - .5))
                for column in range(first, end):
                    pixels[(row // 4) * width + column // 4] += 1
            winding += step
            previous_x = x
    return bytes((count * 255 + 8) // 16 for count in pixels)


class _Font:
    def __init__(self, face, height, width, weight, italic):
        self.face = face
        self.family = face.legacy_family or face.family
        self.scale_y = abs(height) / (face.units if height < 0 else face.ascent + face.descent)
        self.scale_x = self.scale_y if not width else width / max(1, face.advance(face.index('0')))
        self.ascent = round(self.scale_y * face.ascent)
        self.descent = round(self.scale_y * face.descent)
        head = face.table(b'head')
        padding = face.units // 64
        self.oblique_cell = (max(0, _at(head, _I16, 42) + padding) * self.scale_y,
                             max(0, padding - _at(head, _I16, 38)) * self.scale_y)
        self.shear = .2 if italic and not face.italic else 0.
        self.enlarge = 1 if weight >= 600 and face.weight < 600 else 0

    def wmf_axial_metrics(self, em_pixels, charset, *, upright):
        face = self.face
        _, size = face.tables.get(b'VDMX', (0, 0))
        if upright and 0 < size <= _MAX_TABLE:
            hinted = _square_vdmx_metrics(face.table(b'VDMX'), floor(em_pixels + .5), charset)
            if hinted is not None:
                return hinted
        ascent, descent = self._windows_extents()
        return floor(em_pixels * ascent / face.units + .5), floor(em_pixels * descent / face.units + .5)

    def wmf_quarter_turn_metrics(self, em_pixels):
        units = self.face.units
        padding = units // 64
        # The rotated cell encloses each padded extent on the 28.4 device grid.
        ascent, descent = self._windows_extents()
        scale = em_pixels * 16 / units
        return ((floor((ascent + padding) * scale + .5) + 15) // 16,
                (floor((descent + padding) * scale + .5) + 15) // 16)

    def _windows_extents(self):
        face = self.face
        ascent, descent = face.ascent, face.descent
        if b'OS/2' in face.tables:
            os2 = face.table(b'OS/2')
            if len(os2) >= 78:
                win_ascent, win_descent = Struct('>2H').unpack_from(os2, 74)
                if win_ascent or win_descent:
                    ascent, descent = win_ascent, win_descent
        return ascent, descent

    def covers(self, character):
        return bool(self.face.index(character))

    def glyph(self, character):
        glyph = self.face.index(character) or self.face.index('\ufffd') or self.face.index('?')
        return self._render_glyph(glyph)

    def glyph_at(self, glyph):
        if glyph >= self.face.glyph_count:
            glyph = 0
        return self._render_glyph(glyph)

    def _render_glyph(self, glyph):
        try:
            contours = self.face.outline(glyph)
            advance = round(self.face.advance(glyph) * self.scale_x) + self.enlarge
            edges = []
            for contour in contours:
                edges.extend(_curve_edges([(x * self.scale_x + y * self.scale_y * self.shear,
                                           y * self.scale_y, on) for x, y, on in contour]))
                if len(edges) > 32768:
                    raise ValueError('TrueType glyph exceeds the edge budget')
            if not edges:
                return Glyph(0, 0, 0, 0, b'', advance)
            xs = [e[i] for e in edges for i in (0, 2)]
            ys = [e[i] for e in edges for i in (1, 3)]
            left, top = floor(min(xs)), ceil(max(ys))
            width, height = ceil(max(xs)) - left, top - floor(min(ys))
            pixels = _coverage(edges, left, top, width, height)
        except (IndexError, LayoutError, ValueError) as exc:
            raise Unsupported('Unable to rasterize the installed TrueType glyph') from exc
        if self.enlarge and width and height:
            bold = bytearray((width + 1) * height)
            for row in range(height):
                target = row * (width + 1)
                for column in range(width):
                    alpha = pixels[row * width + column]
                    bold[target + column] = max(bold[target + column], alpha)
                    bold[target + column + 1] = alpha
            pixels = bytes(bold)
            width += 1
        return Glyph(left, top, width, height, pixels, advance)


def _open_face(path, index):
    data = None
    try:
        if not 0 < path.stat().st_size <= _MAX_FILE:
            return None
        with path.open('rb') as stream:
            data = mmap(stream.fileno(), 0, access=ACCESS_READ)
        return _Face(data, index)
    except (OSError, KeyError, IndexError, LayoutError, ValueError):
        if data is not None:
            data.close()
        return None


def _normalize(name):
    return ' '.join(normalize('NFKC', name).casefold().split())


@lru_cache(maxsize=1)
def _registry():
    faces = []
    for path in _installed_paths():
        first = _open_face(path, 0)
        if first is None:
            continue
        for index in range(first.count):
            face = first if index == 0 else _open_face(path, index)
            if face is not None:
                faces.append((path, index, _normalize(face.family), face.aliases,
                              face.legacy_aliases, face.weight, face.italic))
    return tuple(faces)


@lru_cache(maxsize=32)
def select_font(face, height, *, width=0, weight=400, italic=False, pitch=0, charset=0, characters=''):
    """Choose an installed TrueType face without loading an OS font library."""
    name = _normalize(face)
    mono = name in ('consolas', 'courier new', 'lucida console') or pitch & 3 == 1 or pitch & 0xf0 == 0x30
    serif = 'times' in name or 'serif' in name or pitch & 0xf0 == 0x10
    if name in ('arial', 'tahoma', 'segoe ui', 'verdana', 'helvetica'):
        serif = False

    def score(entry):
        _, _, family, aliases, legacy_aliases, font_weight, font_italic = entry
        return (name in legacy_aliases, name in aliases,
                (charset == 128 or 'ゴシック' in name or '明朝' in name)
                and any(part in family for part in ('gothic', 'meiryo', 'mincho', 'cjk')),
                mono == any(part in family for part in ('mono', 'fixed', 'consolas', 'courier')),
                serif == ('serif' in family and 'sans' not in family or 'times' in family),
                italic == font_italic, -abs(weight - font_weight))

    for path, index, *_ in sorted(_registry(), key=score, reverse=True):
        font = _open_face(path, index)
        if font is not None and all(font.index(character) for character in characters):
            return _Font(font, height, width, weight, italic)
    raise Unsupported('No installed TrueType outline font found')
