"""Tk measurements and host operations. All methods run on the Tk thread."""
from __future__ import annotations

import struct
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import zlib

from .virtual_keys import VirtualKeys
from .font_choice import TkFonts


def rgba_image(widget, width, height, data):
    """Pass exact RGB through PPM when opaque, otherwise preserve RGBA via PNG."""
    stride = width * 4
    if not (width > 0 and height > 0 and len(data) == height * stride):
        raise ValueError("RGBA dimensions and byte count differ")
    count = width * height
    if data[3::4].count(255) == count:
        rgb = bytearray(count * 3)
        rgb[::3], rgb[1::3], rgb[2::3] = data[::4], data[1::4], data[2::4]
        ppm = f"P6\n{width} {height}\n255\n".encode("ascii") + rgb
        return tk.PhotoImage(master=widget, data=ppm, format="ppm")
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    scanlines = b"".join(b"\0" + data[y:y + stride] for y in range(0, len(data), stride))
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(scanlines, 1)) + chunk(b"IEND", b"")
    return tk.PhotoImage(master=widget, data=png, format="png")


class TkHost:
    def __init__(self, root, canvas, entry):
        self.root, self.canvas, self.entry = root, canvas, entry
        self.owner = threading.get_ident()
        self.display_size = (canvas.winfo_width(), canvas.winfo_height())
        self.default_font = tkfont.nametofont("TkDefaultFont", root=root)
        self.selection = TkFonts(root)
        self.game_language = "JAPANESE"
        self.game_face = "ＭＳ ゴシック"
        self.fonts = {}
        self.get_key_state = None
        self.get_keyboard_state = None
        self.virtual_keys = None
        self.screen_pointer = canvas.winfo_pointerxy
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            user = ctypes.WinDLL("user32")
            self.get_key_state = user.GetKeyState
            self.get_key_state.restype = ctypes.c_short
            self.get_key_state.argtypes = [ctypes.c_int]
            self.keyboard_buffer = (ctypes.c_ubyte * 256)()
            self.get_keyboard_state = user.GetKeyboardState
            self.get_keyboard_state.restype = wintypes.BOOL
            self.get_keyboard_state.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
            get_cursor_position = user.GetCursorPos
            get_cursor_position.restype = wintypes.BOOL
            get_cursor_position.argtypes = [ctypes.POINTER(wintypes.POINT)]

            def screen_pointer():
                point = wintypes.POINT()
                if get_cursor_position(ctypes.byref(point)):
                    return point.x, point.y
                # WinForms Cursor.Position returns the screen origin when the
                # input desktop is unavailable. Apply the usual client offset.
                return 0, 0

            self.screen_pointer = screen_pointer
        elif root.tk.call("tk", "windowingsystem") == "x11":
            self.virtual_keys = VirtualKeys()
            root.bind("<FocusOut>", lambda event: root.after_idle(self.release_unfocused_keys), add=True)

    def focused(self):
        widget = self.root.focus_displayof()
        return widget is not None and widget.winfo_toplevel() == self.root

    def release_unfocused_keys(self):
        if not self.focused():
            self.virtual_keys.pressed.clear()

    def bind_windows_extra_buttons(self):
        """Tk 8.6 does not translate WM_XBUTTONDOWN for a Canvas on Windows."""
        import ctypes as c
        hwnd = self.canvas.winfo_id()
        dll = c.WinDLL("comctl32", use_last_error=True)
        args = (c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t)
        subclass = c.WINFUNCTYPE(c.c_ssize_t, *args, c.c_size_t, c.c_size_t)
        dll.SetWindowSubclass.argtypes = [c.c_void_p, subclass, c.c_size_t, c.c_size_t]
        dll.SetWindowSubclass.restype = c.c_int
        dll.RemoveWindowSubclass.argtypes = [c.c_void_p, subclass, c.c_size_t]
        dll.RemoveWindowSubclass.restype = c.c_int
        dll.DefSubclassProc.argtypes = args
        dll.DefSubclassProc.restype = c.c_ssize_t

        @subclass
        def receive(window, message, wparam, lparam, ident, data):
            if message in (0x020B, 0x020D):  # WM_XBUTTONDOWN, WM_XBUTTONDBLCLK
                extra = wparam >> 16
                if extra in (1, 2):
                    self.canvas.event_generate(f"<ButtonPress-{extra + 3}>", when="tail",
                                               x=c.c_short(lparam).value, y=c.c_short(lparam >> 16).value)
                    return 1
            if message == 0x0082:  # WM_NCDESTROY
                dll.RemoveWindowSubclass(window, self._subclass, ident)
            return dll.DefSubclassProc(window, message, wparam, lparam)

        self._subclass = receive
        if not dll.SetWindowSubclass(hwnd, receive, 1, 0):
            raise c.WinError(c.get_last_error())

    @property
    def capabilities(self):
        names = ["viewport", "font.measure", "font.language", "input.edit", "pointer.position"]
        if self.get_key_state is not None or self.virtual_keys is not None:
            names.append("key.state")
        return names

    def font_report(self):
        family, reason = self.selection.resolve(self.game_face, self.game_language)
        actual = self.font({"family": self.game_face}).actual("family")
        return {"requested": self.game_face, "selected": family, "resolved": actual,
                "reason": reason, "language": self.game_language}

    def font(self, style):
        family, _ = self.selection.resolve(style.get("family") or "", style.get("language", self.game_language))
        size = style.get("size_px")
        size = self.default_font.actual("size") if size is None else -max(1, int(size))
        key = (family, size, bool(style.get("bold")), bool(style.get("italic")),
               bool(style.get("underline")), bool(style.get("overstrike")))
        if key not in self.fonts:
            self.fonts[key] = tkfont.Font(root=self.root, family=family, size=size,
                                         weight="bold" if key[2] else "normal",
                                         slant="italic" if key[3] else "roman",
                                         underline=key[4], overstrike=key[5])
        return self.fonts[key]

    def viewport(self):
        viewable = bool(self.canvas.winfo_viewable()) and self.root.state() in ("normal", "zoomed")
        if viewable:
            self.display_size = self.canvas.winfo_width(), self.canvas.winfo_height()
        width, height = self.display_size
        focused = viewable and self.focused()
        result = {"width": width, "height": height,
                  "dpi": self.canvas.winfo_fpixels("1i"), "focused": focused}
        keys = self.keyboard_state() if focused else None
        if keys is not None:
            result["keyboard_state"] = keys
        return result

    def keyboard_state(self):
        if self.virtual_keys is not None:
            return self.virtual_keys.snapshot()
        if self.get_keyboard_state is not None and self.get_keyboard_state(self.keyboard_buffer):
            return bytes(state & 0x81 for state in self.keyboard_buffer).hex()
        return None

    def perform(self, operation, args):
        if threading.get_ident() != self.owner:
            raise RuntimeError("Tk host requests must run on the GUI thread")
        if operation == "font.measure":
            font = self.font(args.get("style", {}))
            return {"width": font.measure(args["text"]), "height": font.metrics("linespace"),
                    "ascent": font.metrics("ascent"), "descent": font.metrics("descent")}
        if operation == "viewport":
            return self.viewport()
        if operation == "pointer.position":
            x, y = self.screen_pointer()
            return {"x": x - self.canvas.winfo_rootx(), "y": y - self.canvas.winfo_rooty()}
        if operation == "key.state" and (self.get_key_state is not None or self.virtual_keys is not None):
            vk = args["keycode"]
            if type(vk) is not int or not 0 <= vk <= 255:
                raise ValueError("Invalid virtual key")
            state = self.get_key_state if self.get_key_state is not None else self.virtual_keys.state
            return {"state": state(vk)}
        if operation == "input.edit":
            self.entry.delete(0, tk.END)
            self.entry.insert(0, args["text"])
            return {"text": self.entry.get()}
        raise ValueError(f"Unsupported host operation {operation!r}")
