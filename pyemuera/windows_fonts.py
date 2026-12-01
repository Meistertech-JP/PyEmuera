"""Query the GDI+ installed font collection without changing the console font."""

import ctypes
from ctypes import wintypes


class _StartupInput(ctypes.Structure):
    _fields_ = [
        ('version', wintypes.UINT),
        ('debug_callback', ctypes.c_void_p),
        ('suppress_background_thread', wintypes.BOOL),
        ('suppress_external_codecs', wintypes.BOOL),
    ]


def installed_family_names():
    # .NET Framework FontFamily.Name uses its current UI culture's LCID.
    # Use the launching Windows user's UI language for the standalone engine.
    api = ctypes.WinDLL('gdiplus.dll', winmode=0x00000800)  # System32
    kernel = ctypes.WinDLL('kernel32.dll', winmode=0x00000800)
    user_ui_language = kernel.GetUserDefaultUILanguage
    user_ui_language.argtypes = ()
    user_ui_language.restype = wintypes.WORD
    language = user_ui_language()
    handle = ctypes.c_void_p
    number = ctypes.c_int
    pointer = ctypes.POINTER
    reference = ctypes.byref
    api.GdiplusStartup.argtypes = (pointer(ctypes.c_size_t), pointer(_StartupInput), handle)
    api.GdiplusShutdown.argtypes = (ctypes.c_size_t,)
    api.GdiplusShutdown.restype = None
    api.GdipNewInstalledFontCollection.argtypes = (pointer(handle),)
    api.GdipGetFontCollectionFamilyCount.argtypes = (handle, pointer(number))
    api.GdipGetFontCollectionFamilyList.argtypes = (handle, number, pointer(handle), pointer(number))
    api.GdipGetFamilyName.argtypes = (handle, wintypes.LPWSTR, wintypes.WORD)

    def check(status):
        if status != 0:
            raise OSError(f'GDI+ font collection status {status}')

    token = ctypes.c_size_t()
    check(api.GdiplusStartup(reference(token), reference(_StartupInput(1)), None))
    try:
        collection = handle()
        check(api.GdipNewInstalledFontCollection(reference(collection)))
        count = number()
        check(api.GdipGetFontCollectionFamilyCount(collection, reference(count)))
        if not count.value:
            return frozenset()
        families = (handle * count.value)()
        found = number()
        check(api.GdipGetFontCollectionFamilyList(collection, count.value, families, reference(found)))
        # The installed collection owns these pointers. No family is cloned.
        name = ctypes.create_unicode_buffer(32)  # LF_FACESIZE
        names = set()
        for family in families[:found.value]:
            check(api.GdipGetFamilyName(family, name, language))
            names.add(name.value)
        return frozenset(names)
    finally:
        api.GdiplusShutdown(token)
