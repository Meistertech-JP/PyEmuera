"""CPU rasterization and optional image codecs of Windows GDI+ (straight BGRA)."""
import ctypes as C
from contextlib import ExitStack, contextmanager
from functools import lru_cache

from .errors import EraError
from .graphics_memory import Bitmap, exchange_rb

P = C.c_void_p
I = C.c_int
U = C.c_uint
PIXEL_FORMAT = 0x26200A  # PixelFormat32bppARGB


class Startup(C.Structure):
    _fields_ = [('version', U), ('callback', P), ('no_thread', I), ('no_codecs', I)]


class Rect(C.Structure):
    _fields_ = [(key, I) for key in ('x', 'y', 'width', 'height')]


class BitmapData(C.Structure):
    _fields_ = [('width', U), ('height', U), ('stride', I), ('format', I),
                ('scan0', P), ('reserved', C.c_size_t)]


def status(code):
    if code:
        raise EraError(f'GDI+ image operation failed (status {code})', code='E_RESOURCE')


@lru_cache(maxsize=1)
def library():
    import atexit
    dll = C.WinDLL('gdiplus')
    signatures = {
        'GdiplusStartup': [P, P, P], 'GdiplusShutdown': [C.c_size_t],
        'GdipCreateBitmapFromScan0': [I, I, I, I, P, P], 'GdipDisposeImage': [P],
        'GdipGetImageGraphicsContext': [P, P], 'GdipDeleteGraphics': [P],
        'GdipSetPixelOffsetMode': [P, I], 'GdipSetInterpolationMode': [P, I],
        'GdipCreateFontFamilyFromName': [C.c_wchar_p, P, P], 'GdipGetGenericFontFamilySansSerif': [P],
        'GdipCreateFont': [P, C.c_float, I, I, P], 'GdipDeleteFont': [P], 'GdipDeleteFontFamily': [P],
        'GdipCreateImageAttributes': [P], 'GdipDisposeImageAttributes': [P],
        'GdipSetImageAttributesColorMatrix': [P, I, I, P, P, I],
        'GdipDrawImageRectRectI': [P, P] + [I] * 9 + [P, P, P],
        'GdipDrawImageRectI': [P, P, I, I, I, I],
        'GdipCreateBitmapFromStream': [P, P], 'GdipGetImageWidth': [P, P],
        'GdipGetImageHeight': [P, P], 'GdipBitmapLockBits': [P, P, U, I, P],
        'GdipBitmapUnlockBits': [P, P],
    }
    for name, args in signatures.items():
        getattr(dll, name).argtypes = args
    token = C.c_size_t()
    status(dll.GdiplusStartup(C.byref(token), C.byref(Startup(1)), None))
    atexit.register(dll.GdiplusShutdown, token)
    return dll


def can_create_font(name, size):
    api = library()
    family, font = P(), P()
    if api.GdipCreateFontFamilyFromName(name, None, C.byref(family)):
        if api.GdipGetGenericFontFamilySansSerif(C.byref(family)):
            return False
    try:
        if api.GdipCreateFont(family, size, 0, 2, C.byref(font)):
            return False
        api.GdipDeleteFont(font)
        return True
    finally:
        api.GdipDeleteFontFamily(family)


@contextmanager
def surface(bitmap, data):
    buffer = (C.c_ubyte * len(data)).from_buffer(data)
    handle = P()
    api = library()
    status(api.GdipCreateBitmapFromScan0(bitmap.width, bitmap.height, bitmap.width * 4,
                                         PIXEL_FORMAT, buffer, C.byref(handle)))
    try:
        yield handle, data
    finally:
        api.GdipDisposeImage(handle)


def draw(dest, source, target, crop, matrix):
    api = library()
    pixels = dest.native_pixels()
    x, y, width, height = target
    end_x, end_y = x + width, y + height
    # Keep uncertain GDI+ integer conversions, mirrored rectangles, self-draws,
    # and broad writes on the established full-copy transaction path.
    safe = (source is not dest and width > 0 and height > 0
            and all(-(1 << 20) <= n <= (1 << 20) for n in (x, y, width, height, end_x, end_y)))
    if safe:
        left, right = max(0, x), min(dest.width, end_x)
        top, bottom = max(0, y), min(dest.height, end_y)
        area = max(0, right - left) * max(0, bottom - top)
        safe = area * 2 < dest.width * dest.height
    if not safe:
        _draw_copy(api, dest, source, target, crop, matrix, pixels)
        return

    # GDI+ draws within this clipped destination rectangle; keep a bounded
    # rollback snapshot with a one-pixel guard for raster edge coverage.
    left, right = max(0, x - 1), min(dest.width, end_x + 1)
    top, bottom = max(0, y - 1), min(dest.height, end_y + 1)
    backup = ([bytes(pixels[(row * dest.width + left) * 4:
                            (row * dest.width + right) * 4])
               for row in range(top, bottom)] if right > left and bottom > top else [])
    source_pixels = source.native_pixels()
    try:
        _draw_surface(api, dest, source, target, crop, matrix, pixels, source_pixels)
    except BaseException:
        # Dispose GDI+ handles before rewriting the backing buffer.
        for row, saved in enumerate(backup, top):
            start = (row * dest.width + left) * 4
            pixels[start:start + len(saved)] = saved
        raise
    dest.replace_native_pixels(pixels)


def _draw_copy(api, dest, source, target, crop, matrix, original_pixels):
    """Legacy atomic path for geometries where bounded rollback is uncertain."""
    pixels = original_pixels.copy()
    _draw_surface(api, dest, source, target, crop, matrix, pixels, source.native_pixels())
    dest.replace_native_pixels(pixels)


def _draw_surface(api, dest, source, target, crop, matrix, pixels, source_pixels):
    """Render one GDI+ draw; both transactional paths share these semantics."""
    with ExitStack() as stack:
        dst, _ = stack.enter_context(surface(dest, pixels))
        src, _ = stack.enter_context(surface(source, source_pixels))
        graphics, attrs = P(), P()
        status(api.GdipGetImageGraphicsContext(dst, C.byref(graphics)))
        stack.callback(api.GdipDeleteGraphics, graphics)
        # GraphicsImage.GCreate configures subsequent draws this way. Its
        # GCreateFromF initial copy happens before these modes are set.
        status(api.GdipSetPixelOffsetMode(graphics, 4))  # PixelOffsetMode.Half
        status(api.GdipSetInterpolationMode(graphics, 4))  # InterpolationMode.Bicubic
        if matrix is not None:
            status(api.GdipCreateImageAttributes(C.byref(attrs)))
            stack.callback(api.GdipDisposeImageAttributes, attrs)
            coeff = (C.c_float * 25)(*(v / 256 for row in matrix for v in row))
            status(api.GdipSetImageAttributesColorMatrix(attrs, 1, 1, coeff, None, 0))
        status(api.GdipDrawImageRectRectI(graphics, src, *target, *crop, 2, attrs, None, None))


def decode(raw, *, canvas=False):
    """Decode the exact bytes supplied; GDI+ retains the stream until disposal."""
    api = library()
    create = C.WinDLL('shlwapi').SHCreateMemStream
    create.argtypes, create.restype = [C.c_char_p, U], P
    stream = create(raw, len(raw))
    if not stream:
        raise EraError('Unable to allocate image stream', code='E_RESOURCE')
    with ExitStack() as stack:
        vtable = C.cast(stream, C.POINTER(C.POINTER(P))).contents
        release = C.WINFUNCTYPE(U, P)(vtable[2])
        stack.callback(release, stream)
        handle = P()
        status(api.GdipCreateBitmapFromStream(stream, C.byref(handle)))
        stack.callback(api.GdipDisposeImage, handle)
        w, h = U(), U()
        status(api.GdipGetImageWidth(handle, C.byref(w)))
        status(api.GdipGetImageHeight(handle, C.byref(h)))
        w, h = w.value, h.value
        if not (0 < w <= 8192 and 0 < h <= 8192):
            raise EraError('Image dimensions outside the graphics budget', code='E_RESOURCE')
        if canvas:
            # GraphicsImage.GCreateFromF draws the decoded image into a fresh
            # ARGB bitmap. Locking as straight ARGB before drawing loses
            # precision when the source is already premultiplied.
            bitmap = Bitmap(w, h)
            pixels = bitmap.native_pixels()
            dest, _ = stack.enter_context(surface(bitmap, pixels))
            graphics = P()
            status(api.GdipGetImageGraphicsContext(dest, C.byref(graphics)))
            stack.callback(api.GdipDeleteGraphics, graphics)
            status(api.GdipDrawImageRectI(graphics, handle, 0, 0, w, h))
            return bitmap
        bits = BitmapData()
        status(api.GdipBitmapLockBits(handle, C.byref(Rect(0, 0, w, h)), 1, PIXEL_FORMAT, C.byref(bits)))
        stack.callback(api.GdipBitmapUnlockBits, handle, C.byref(bits))
        bgra = b''.join(C.string_at(bits.scan0 + y * bits.stride, 4 * w) for y in range(h))
        return Bitmap(w, h, rgba=exchange_rb(bgra))

