"""Opt-in A07 oracle. Set SURVEY_REPO to the unpacked Survey or its Git checkout."""
import ctypes
from ctypes import wintypes as wt
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SURVEY = Path(os.environ.get("SURVEY_REPO") or ROOT.parent / "Emuera-Compatibility-Survey/repo").resolve()
BLOB = "598524a92f6f7d83d7696a627b06e042433650c8"
BUNDLE_HASH = "b0c2bd639868728e8b0b591c3da3d323a4537209300fb74d3829def4837cea85"
EXE_HASH = "14cf28c137c6b76396c4d02fcb23ba6a31132301ce1fe0fcbab8c9f1c29d8964"

SCRIPT = """@SYSTEM_TITLE
PRINTFORML A07SIZE={CLIENTWIDTH()},{CLIENTHEIGHT()}
OUTPUTLOG
INPUTMOUSEKEY 30000
PRINTFORML A07CLICK={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
PRINTFORML A07MOUSE={MOUSEX()},{MOUSEY()}
OUTPUTLOG
INPUTMOUSEKEY 30000
PRINTFORML A07WHEEL={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
OUTPUTLOG
INPUTMOUSEKEY 30000
PRINTFORML A07KEY={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
PRINTFORML A07HELD={GETKEYTRIGGERED(119)},{GETKEY(119)},{GETKEYTRIGGERED(119)}
OUTPUTLOG
INPUTMOUSEKEY 1000
PRINTFORML A07RELEASED={GETKEY(119)},{GETKEYTRIGGERED(119)}
PRINTFORML A07TIMER={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
OUTPUTLOG
QUIT
"""


def original(game):
    # An unpacked Survey includes the very same blob and needs no Git process.
    bundle = SURVEY / "vendor/emuera/Emuera1824-v24-with-notices.zip"
    blob = (bundle.read_bytes() if bundle.is_file() else
            subprocess.check_output(["git", "-C", str(SURVEY), "cat-file", "blob", BLOB]))
    if hashlib.sha256(blob).hexdigest() != BUNDLE_HASH:
        raise ValueError("Unexpected Survey Emuera1824+v24 bundle")
    with zipfile.ZipFile(io.BytesIO(blob)) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read("Emuera1824+v24.zip"))) as inner:
            image = inner.read("Emuera1824+v24/Emuera1824+v24.exe")
    if hashlib.sha256(image).hexdigest() != EXE_HASH:
        raise ValueError('Unexpected Emuera1824+v24 executable')
    exe = game / "Emuera1824+v24.exe"
    exe.write_bytes(image)
    (game / "ERB").mkdir()
    (game / "CSV").mkdir()
    (game / "ERB/Main.ERB").write_text(SCRIPT, encoding="utf-8-sig")
    (game / "CSV/GameBase.csv").write_text("コード,12345\n", encoding="utf-8-sig")
    shutil.copyfile(ROOT / "tests/fixtures/survey-platform-query/UIQUERY237_getkey_method_normal/emuera.config",
                    game / "emuera.config")
    return exe


def run(game):
    user = ctypes.WinDLL("user32", use_last_error=True)
    enum_handler = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def bind(name, result, *args):
        f = getattr(user, name)
        f.restype, f.argtypes = result, args
        return f
    windows = bind("EnumWindows", wt.BOOL, enum_handler, wt.LPARAM)
    children = bind("EnumChildWindows", wt.BOOL, wt.HWND, enum_handler, wt.LPARAM)
    winpid = bind("GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
    rect = bind("GetClientRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
    screen = bind("ClientToScreen", wt.BOOL, wt.HWND, ctypes.POINTER(wt.POINT))
    foreground = bind("GetForegroundWindow", wt.HWND)
    activate = bind("SetForegroundWindow", wt.BOOL, wt.HWND)
    at = bind("WindowFromPoint", wt.HWND, wt.POINT)
    move = bind("SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)
    getpos = bind("GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))
    key = bind("keybd_event", None, wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t)
    mouse = bind("mouse_event", None, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t)
    held = bind("GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
    exe = original(game)
    proc = subprocess.Popen([str(exe)], cwd=game)
    old = wt.POINT()
    if not getpos(ctypes.byref(old)):
        raise ctypes.WinError()
    last = None
    pressed = False
    try:
        def log():
            path = game / "emuera.log"
            if not path.exists():
                return {}
            try:
                data = path.read_bytes()
            except PermissionError:
                return {}
            text = data.decode("utf-16" if data.startswith(b"\xff\xfe") else "cp932", errors="replace")
            return {k: [int(i) for i in v.split(",")] for k,v in re.findall(r"^A07(\w+)=([-0-9,]+)\s*$", text, re.M)}

        def wait(field):
            end = time.monotonic() + 12
            while time.monotonic() < end:
                state = log()
                if field in state:
                    return state[field]
                if proc.poll() is not None:
                    break
                time.sleep(.015)
            raise AssertionError(("Missing native checkpoint", field, log(), proc.poll()))

        size = wait("SIZE")
        mains, canvas = [], []
        @enum_handler
        def own(hwnd, _):
            pid = wt.DWORD()
            winpid(hwnd, ctypes.byref(pid))
            if pid.value == proc.pid:
                mains.append(hwnd)
            return True
        windows(own, 0)
        for top in mains:
            @enum_handler
            def match(hwnd, _):
                r = wt.RECT()
                if rect(hwnd, ctypes.byref(r)) and [r.right,r.bottom] == size:
                    canvas.append((top,hwnd))
                return True
            children(top, match, 0)
        if len(canvas) != 1:
            raise RuntimeError(("Cannot uniquely identify owned picture box", size, canvas))
        top, pic = canvas[0]
        activate(top)
        time.sleep(.1)
        if foreground() != top or any(held(v) < 0 for v in (1,2,4,16,17,18,91,92,119)):
            raise RuntimeError("Input is not available exclusively to the owned native window")
        def point(x,y):
            nonlocal last
            p = wt.POINT(x,y)
            if not screen(pic, ctypes.byref(p)) or foreground() != top or at(p) != pic:
                raise RuntimeError("Native picture box is covered or inactive")
            if not move(p.x,p.y):
                raise ctypes.WinError()
            last = (p.x,p.y)
            time.sleep(.04)
            if at(p) != pic or foreground() != top:
                raise RuntimeError("Native input target changed")
        point(69,44)
        mouse(2,0,0,0,0)
        mouse(4,0,0,0,0)
        assert wait("CLICK") == [1,1048576,69,44-size[1],-1]
        assert wait("MOUSE") == [69,44-size[1]]
        point(31,52)
        mouse(0x800,0,0,120,0)
        assert wait("WHEEL") == [2,120,31,52-size[1],0]
        if foreground() != top:
            raise RuntimeError("Native window lost focus")
        key(119,0,0,0)
        pressed = True
        assert wait("HELD") == [1,1,0]
        key(119,0,2,0)
        pressed = False
        assert wait("KEY") == [3,119,119,0,0]
        assert wait("RELEASED") == [0,0]
        assert wait("TIMER") == [4,0,0,0,0]
        return {"original_exe_sha256": EXE_HASH, "observed_erb": log()}
    finally:
        if pressed:
            key(119,0,2,0)
        now = wt.POINT()
        if last and getpos(ctypes.byref(now)) and (now.x,now.y) == last:
            move(old.x, old.y)
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=3)
        # Windows can keep a mapped image briefly after its process handle
        # signals. Retry only this verified fixture executable before cleanup.
        until = time.monotonic() + 3
        while True:
            try:
                exe.unlink()
                break
            except PermissionError:
                if time.monotonic() >= until:
                    raise
                time.sleep(.05)


if __name__ == "__main__":
    work = ROOT / ".work/3.2.0/a07-host"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        print(json.dumps(run(Path(tmp))))
