"""Off-screen bitmap state visible to ERB independently of a GUI."""

from dataclasses import dataclass, field
from functools import cache


@dataclass
class Bitmap:
    width: int
    height: int
    background: int = 0
    pixels: dict = field(default_factory=dict)
    rgba: bytearray | None = None

    revision: int = field(default=1, compare=False)
    source_format: str = field(default='bitmap', compare=False)
    brush: int | None = None
    font: tuple | None = None
    changed_pixel: tuple | None = field(default=None, compare=False)
    _bgra: bytearray | None = field(default=None, init=False, repr=False, compare=False)

    def is_uniform_background(self):
        """A clear or fresh bitmap with no overrides or raster backing."""
        return self.rgba is None and self._bgra is None and not self.pixels

    def bytes_rgba(self):
        if self.rgba is not None:
            return bytes(self.rgba)
        if self._bgra is not None:
            return bytes(exchange_rb(self._bgra))
        return b''.join(self.rgba_row(y) for y in range(self.height))

    def native_pixels(self):
        """Return the current straight BGRA surface for GDI+ source reads."""
        if self._bgra is None:
            if self.rgba is None and not self.pixels:
                self._bgra = bytearray(_as_bgra(self.background) * (self.width * self.height))
            else:
                self._bgra = exchange_rb(self.bytes_rgba())
            self.rgba = None
            self.pixels.clear()
        return self._bgra

    def replace_native_pixels(self, data):
        self._replace_pixels(data)
        self.rgba, self._bgra = None, data

    def replace_rgba(self, data):
        self._replace_pixels(data)
        self.rgba, self._bgra = bytearray(data), None

    def _replace_pixels(self, data):
        if len(data) != self.width * self.height * 4:
            raise ValueError('RGBA8 byte count differs from bitmap dimensions')
        self.changed_pixel = None
        self.pixels.clear()
        self.revision += 1

    def clear(self, color):
        self.changed_pixel = None
        self.revision += 1
        alpha = color >> 24
        if alpha == 255:
            self.background = color
        else:
            channels = native_color_table(alpha)
            self.background = ((alpha << 24) | (channels[(color >> 16) & 255] << 16)
                               | (channels[(color >> 8) & 255] << 8) | channels[color & 255])
        self.pixels.clear()
        self.rgba = self._bgra = None

    def color(self, x, y):
        if self._bgra is not None:
            i = (y * self.width + x) * 4
            blue, green, red, alpha = self._bgra[i:i + 4]
            return (alpha << 24) | (red << 16) | (green << 8) | blue
        if self.rgba is not None:
            i = (y * self.width + x) * 4
            red, green, blue, alpha = self.rgba[i:i + 4]
            return (alpha << 24) | (red << 16) | (green << 8) | blue
        return self.pixels.get(y, {}).get(x, self.background)

    def set_color(self, x, y, color):
        self.changed_pixel = (x, y)
        self.revision += 1
        if self.rgba is not None:
            i = (y * self.width + x) * 4
            self.rgba[i:i + 4] = _as_rgba(color)
        elif self._bgra is not None:
            i = (y * self.width + x) * 4
            self._bgra[i:i + 4] = _as_bgra(color)
        elif color == self.background:
            row = self.pixels.get(y)
            if row is not None:
                row.pop(x, None)
                if not row:
                    del self.pixels[y]
        else:
            self.pixels.setdefault(y, {})[x] = color

    def rgba_row(self, y):
        width = self.width * 4
        if self.rgba is not None:
            return self.rgba[y * width:(y + 1) * width]
        if self._bgra is not None:
            return exchange_rb(self._bgra[y * width:(y + 1) * width])
        row = bytearray(_as_rgba(self.background) * self.width)
        for x, color in self.pixels.get(y, {}).items():
            row[4 * x:4 * (x + 1)] = _as_rgba(color)
        return row


def exchange_rb(data):
    result = bytearray(data)
    result[::4], result[2::4] = data[2::4], data[::4]
    return result


def _as_rgba(color):
    return bytes(((color >> 16) & 255, (color >> 8) & 255, color & 255, color >> 24))


def _as_bgra(color):
    return color.to_bytes(4, "little")


@cache
def native_color_table(alpha):
    """Channel conversion when GDI+ draws or clears a 32-bit ARGB bitmap."""
    if not alpha:
        return bytes(256)
    # Premultiplication rounds to eight bits. Unpremultiplication uses a
    # truncated 16.16 reciprocal, including for channels equal to 255.
    reciprocal = (255 << 16) // alpha
    return bytes((((component * alpha + 127) // 255) * reciprocal) >> 16
                 for component in range(256))


def bitmap_slots(vm):
    if not hasattr(vm, 'graphics_bitmaps'):
        vm.graphics_bitmaps = {}
    return vm.graphics_bitmaps
