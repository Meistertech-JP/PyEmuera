"""G1 feasibility probe. Run explicitly in an interactive Windows Tk session."""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import platform
import struct
import sys
import time
import tkinter as tk
from tkinter import font
import zlib


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def spin(root, condition, label):
    deadline = time.monotonic() + 2
    while not condition():
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for " + label)
        root.update()
        time.sleep(0.005)


def measure(root, canvas):
    face = font.Font(root, family="Segoe UI", size=-20)
    text = "Wii 日本"
    width = face.measure(text)
    advances = [face.measure(s) for s in ("iiii", "WWWW")]
    node = canvas.create_text(0, 0, anchor="nw", font=face, text=text)
    box = canvas.bbox(node)
    require(0 < advances[0] < advances[1], "Font advances are not proportional")
    require(abs(box[2] - box[0] - width) <= 3 and face.metrics("linespace") > 0,
            "Canvas and measured advance disagree")
    return dict(text=text, actual=face.actual(), advance_px=width, advances_px=advances,
                metrics=face.metrics(), canvas_bbox=box, dpi=root.winfo_fpixels("1i"))


def image_probe(root, canvas):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rgba = bytes([11, 22, 33, 255, 255, 0, 0, 128, 0, 0, 0, 0])
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 3, 1, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"\0" + rgba)) + chunk(b"IEND", b""))
    image = tk.PhotoImage(master=root, data=base64.b64encode(png), format="png")
    dest = tk.PhotoImage(master=root, width=3, height=1)
    dest.put("#0000ff", to=(0, 0, 3, 1))
    root.tk.call(str(dest), "copy", str(image), "-compositingrule", "overlay")
    canvas.create_image(2, 35, anchor="nw", image=dest)
    canvas.update_idletasks()
    pixels = [dest.get(i, 0) for i in range(3)]
    require((image.width(), image.height()) == (3, 1) and image.transparency_get(2, 0),
            "Decoded PNG size/transparency mismatch")
    require(pixels == [(11, 22, 33), (128, 0, 127), (0, 0, 255)], f"RGB mismatch: {pixels}")
    return dict(png_sha256=hashlib.sha256(png).hexdigest(), size=[3, 1], source_rgba=list(rgba),
                composited_rgb=pixels, transparent_pixel=2)


def input_probe(root, canvas):
    api = ctypes.WinDLL("user32", use_last_error=True)

    def bind(name, restype, *argtypes):
        fn = getattr(api, name)
        fn.argtypes, fn.restype = argtypes, restype
        return fn

    foreground = bind("GetForegroundWindow", wintypes.HWND)
    ancestor = bind("GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    key_state = bind("GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
    key_event = bind("keybd_event", None, wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)
    get_cursor = bind("GetCursorPos", wintypes.BOOL, ctypes.POINTER(wintypes.POINT))
    move = bind("SetCursorPos", wintypes.BOOL, ctypes.c_int, ctypes.c_int)
    at_point = bind("WindowFromPoint", wintypes.HWND, wintypes.POINT)

    def cursor():
        point = wintypes.POINT()
        require(get_cursor(ctypes.byref(point)), "GetCursorPos failed")
        return point.x, point.y

    hwnd = canvas.winfo_id()
    top = ancestor(hwnd, 2)
    events = []
    canvas.bind("<Motion>", lambda e: events.append(("move", e.x, e.y)))
    canvas.bind("<KeyPress-F8>", lambda e: events.append(("down", e.keycode, bool(key_state(0x77) & 0x8000))))
    canvas.bind("<KeyRelease-F8>", lambda e: events.append(("up", e.keycode, bool(key_state(0x77) & 0x8000))))
    root.lift()
    canvas.focus_force()
    spin(root, lambda: root.focus_get() == canvas and foreground() == top, "own foreground canvas")
    old = cursor()
    x, y = 24, 45
    screen = (canvas.winfo_rootx() + x, canvas.winfo_rooty() + y)
    if screen == old:
        x += 1
        screen = (screen[0] + 1, screen[1])
    require(ancestor(at_point(wintypes.POINT(*screen)), 2) == top, "Test pixel is covered")
    pressed = False
    try:
        # Tk can translate the first native move across a window boundary into Enter.
        require(move(screen[0] + 2, screen[1]), "SetCursorPos (entry) failed")
        started = time.monotonic()
        spin(root, lambda: time.monotonic() - started > .10, "window entry")
        events.clear()
        require(move(*screen), "SetCursorPos failed")
        try:
            spin(root, lambda: ("move", x, y) in events, "native pointer motion")
        except RuntimeError as exc:
            raise RuntimeError(f"{exc}; cursor={cursor()}, target={screen}, tk={root.winfo_pointerxy()}, "
                               f"canvas_origin={(canvas.winfo_rootx(), canvas.winfo_rooty())}, "
                               f"events={events[-5:]}, foreground={foreground() == top}") from exc
        require(cursor() == screen and root.focus_get() == canvas and foreground() == top,
                "Own window lost input focus")
        require(not any(key_state(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0x77)),
                "Modifier or probe key already held")
        key_event(0x77, 0, 0, 0)
        pressed = True
        spin(root, lambda: ("down", 0x77, True) in events, "native F8 down")
        key_event(0x77, 0, 2, 0)
        pressed = False
        spin(root, lambda: ("up", 0x77, False) in events, "native F8 up")
    finally:
        if pressed:
            key_event(0x77, 0, 2, 0)
        if cursor() == screen:
            move(*old)
    return dict(route="Win32 pointer motion and injected F8 down/up to the focused Tk canvas",
                client=[canvas.winfo_width(), canvas.winfo_height()], pointer_top_left=[x, y],
                key_transitions=[e for e in events if e[0] != "move"], foreground_checked=True)


def main():
    require(sys.platform == "win32", "Interactive Windows desktop required")
    root = tk.Tk()
    try:
        root.title("PyEmuera G1 host probe")
        canvas = tk.Canvas(root, width=260, height=120, borderwidth=0, highlightthickness=0)
        canvas.pack()
        root.update()
        result = dict(python=platform.python_version(), os=platform.platform(),
                      tk=root.tk.call("package", "provide", "Tk"), font=measure(root, canvas),
                      png=image_probe(root, canvas), input=input_probe(root, canvas))
        print(json.dumps(result, ensure_ascii=True, indent=2))
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
