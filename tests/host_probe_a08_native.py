"""Opt-in A08 WinForms oracle. Run only on an interactive Windows desktop."""
import ctypes
from contextlib import contextmanager
from ctypes import wintypes as wt
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(os.environ.get("SURVEY_REPO", ROOT.parent / "Emuera-Compatibility-Survey/repo")).resolve()
PIN = "a7da3263559a2f9723f3d79daf6e3327c49e818e"
EXE_SHA = "14cf28c137c6b76396c4d02fcb23ba6a31132301ce1fe0fcbab8c9f1c29d8964"

ERB = """@SYSTEM_TITLE
A = 7
WINDOW_TITLE = A08 native
DEBUGPRINTL discarded
DEBUGCLEAR
DEBUGPRINT 原文
DEBUGPRINTFORML ={A}
PRINTFORML A08_START width={CLIENTWIDTH()} font={GETCONFIG("フォントサイズ")}
OUTPUTLOG
INPUT
PRINTFORML A08_END A={A} width={CLIENTWIDTH()} font={GETCONFIG("フォントサイズ")}
OUTPUTLOG
INPUT
QUIT
"""


def wait_for(read, label, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = read()
        if value:
            return value
        time.sleep(.03)
    raise RuntimeError("Timed out waiting for " + label)


class OwnedWindows:
    def __init__(self, process):
        self.process = process
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.cb = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def bind(name, returns, *args):
            fn = getattr(self.user, name)
            fn.restype, fn.argtypes = returns, args
            return fn
        self.enum = bind("EnumWindows", wt.BOOL, self.cb, wt.LPARAM)
        self.children = bind("EnumChildWindows", wt.BOOL, wt.HWND, self.cb, wt.LPARAM)
        self.pid = bind("GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
        self.name = bind("GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
        self.send = bind("SendMessageTimeoutW", wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                         wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t))
        self.post = bind("PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.visible = bind("IsWindowVisible", wt.BOOL, wt.HWND)
        self.style = bind("GetWindowLongW", wt.LONG, wt.HWND, ctypes.c_int)

    def owned(self, hwnd):
        owner = wt.DWORD()
        return self.pid(hwnd, ctypes.byref(owner)) and owner.value == self.process.pid and self.process.poll() is None

    def message(self, hwnd, msg, w=0, l=0):
        if not self.owned(hwnd):
            raise RuntimeError("Window ownership changed")
        value = ctypes.c_size_t()
        if not self.send(hwnd, msg, w, l, 2, 1500, ctypes.byref(value)):
            raise RuntimeError(f"Window did not respond to {msg:#x}")
        return value.value

    def post_owned(self, hwnd, msg, w=0, l=0):
        if not self.owned(hwnd) or not self.post(hwnd, msg, w, l):
            raise RuntimeError("Cannot post to probe window")

    def windows(self, parent=None):
        result = []
        @self.cb
        def callback(hwnd, _):
            if self.owned(hwnd) and self.visible(hwnd):
                result.append(hwnd)
            return True
        self.enum(callback, 0) if parent is None else self.children(parent, callback, 0)
        return result

    def text(self, hwnd):
        buf = ctypes.create_unicode_buffer(4096)
        self.message(hwnd, 0xD, len(buf), ctypes.addressof(buf))
        return buf.value

    def cls(self, hwnd):
        buf = ctypes.create_unicode_buffer(128)
        self.name(hwnd, buf, len(buf))
        return buf.value.upper()

    def find(self, parent, predicate, label):
        def find_one():
            for hwnd in self.windows(parent):
                try:
                    if predicate(hwnd):
                        return hwnd
                except RuntimeError:
                    # Menu popups may be destroyed between enumeration and WM_GETTEXT.
                    if self.owned(hwnd) and self.visible(hwnd):
                        raise
            return None
        return wait_for(find_one, label)

    def enter(self, hwnd, text):
        buf = ctypes.create_unicode_buffer(text)
        self.message(hwnd, 0xC, 0, ctypes.addressof(buf))
        self.post_owned(hwnd, 0x100, 13, 0x1c0001)
        self.post_owned(hwnd, 0x101, 13, 0xc01c0001)


def sample(game, exe, width):
    proc = subprocess.Popen([str(exe), "-Debug"], cwd=game)
    windows = OwnedWindows(proc)
    try:
        log = game/"emuera.log"
        start = f"A08_START width={width} font=18"
        wait_for(lambda: log.exists() and start in log.read_text("utf-16"), start, 10)
        title = "A08 native (Debug Mode)"
        main = windows.find(None, lambda h: windows.text(h) == title, "ERB window title")
        debug = windows.find(None, lambda h: "デバッグウインドウ" in windows.text(h), "debug window")
        # Opening native debug settings temporarily releases TopMost, even when canceled.
        from host_probe_a08_actions import launch_menu, check_helper
        top_before = bool(windows.style(debug,-20) & 8)
        prior_config = (game/"debug/debug.config").read_bytes() if (game/"debug/debug.config").exists() else None
        helper = launch_menu(proc,"debug_config")
        try:
            settings = windows.find(None,lambda h:windows.text(h)=="ConfigDialog", "native debug settings")
            top_during = bool(windows.style(debug,-20) & 8)
            cancel = windows.find(settings,lambda h:"BUTTON" in windows.cls(h) and windows.text(h)=="キャンセル","Cancel")
            windows.post_owned(cancel,0xF5)
            wait_for(lambda:not windows.owned(settings),"native debug settings dismissed")
        finally:
            check_helper(helper)
        top_after = bool(windows.style(debug,-20) & 8)
        assert [top_before,top_during,top_after]==[True,False,True]
        after_config = (game/"debug/debug.config").read_bytes() if (game/"debug/debug.config").exists() else None
        assert after_config==prior_config
        tabs = windows.find(debug, lambda h: "SYSTABCONTROL32" in windows.cls(h), "debug tabs")
        windows.message(tabs, 0x1330, 2)  # TCM_SETCURFOCUS selects the console page.
        edit = windows.find(debug, lambda h: ".EDIT." in windows.cls(h) and not windows.style(h,-16) & 4,
                            "single-line debug command field")
        transcript = windows.find(debug, lambda h: ".EDIT." in windows.cls(h) and windows.style(h,-16) & 4,
                                  "multiline debug console")
        windows.enter(edit, "A + 1")
        wait_for(lambda: "8" in windows.text(transcript).splitlines(), "native expression value")
        windows.enter(edit, "A = 9")
        wait_for(lambda: "A = 9" in windows.text(transcript), "native assignment")
        windows.enter(edit, "INPUT")
        wait_for(lambda: "INPUT" in windows.text(transcript) and "使用できません" in windows.text(transcript),
                 "native input-command rejection")
        windows.post_owned(debug, 0x10)  # WM_CLOSE persists watchlist and diagnostic console.
        output = game/"debug/console.log"
        wait_for(lambda: output.exists() and "INPUT" in output.read_text("cp932"), "debug log persistence")
        native_console = output.read_text("cp932").splitlines()
        assert "原文=7" in native_console and "discarded" not in native_console
        rich = windows.find(main, lambda h: "RICHEDIT" in windows.cls(h), "main input field")
        if width == 760:
            windows.enter(rich, "@CONFIG")
            dialog = windows.find(None, lambda h: windows.text(h) == "ConfigDialog", "native settings")
            tabs = windows.find(dialog, lambda h: "SYSTABCONTROL32" in windows.cls(h), "settings tabs")
            windows.message(tabs, 0x1330, 2)  # ConfigDialog's Window tab
            field = windows.find(dialog, lambda h: ".EDIT." in windows.cls(h) and windows.text(h) == "760",
                                 "configured window width")
            value = ctypes.create_unicode_buffer("800")
            windows.message(field, 0xC, 0, ctypes.addressof(value))
            save = windows.find(dialog, lambda h: "BUTTON" in windows.cls(h) and windows.text(h) == "保存",
                                "native Save button")
            windows.post_owned(save, 0xF5)  # BM_CLICK
            wait_for(lambda: not windows.owned(dialog), "settings window dismissal")
            config = (game/"emuera.config").read_text("cp932")
            assert "ウィンドウ幅:800" in config
        windows.enter(rich, "0")
        end = f"A08_END A=9 width={width} font=18"
        wait_for(lambda: end in log.read_text("utf-16"), end)
        saved = (game/"debug/watchlist.csv").read_bytes()
        assert saved == "A\r\n".encode("cp932")
        return {"caption":windows.text(main), "topmost":[top_before,top_during,top_after], "log":[start, end], "console":native_console,
                "native_save_button":width == 760, "watch_bytes_hex":saved.hex(), "output_log_bom":log.read_bytes()[:2].hex()}
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=4)


@contextmanager
def native_game():
    work = ROOT/".work/3.2.0/host-probe-temp"
    work.mkdir(parents=True, exist_ok=True)
    outer = subprocess.check_output(["git","-C",str(REPO),"show",PIN+":vendor/emuera/Emuera1824-v24-with-notices.zip"])
    with ZipFile(io.BytesIO(outer)) as bundle, ZipFile(io.BytesIO(bundle.read("Emuera1824+v24.zip"))) as archive:
        image = archive.read("Emuera1824+v24/Emuera1824+v24.exe")
    if hashlib.sha256(image).hexdigest() != EXE_SHA:
        raise RuntimeError("Original executable digest mismatch")
    temp = tempfile.TemporaryDirectory(dir=work)
    try:
        game = Path(temp.name)
        for sub in ("CSV", "ERB", "debug"):
            (game/sub).mkdir()
        exe = game/"Emuera1824+v24.exe"
        exe.write_bytes(image)
        (game/"CSV/GameBase.csv").write_text("コード,12345\n",encoding="utf-8-sig")
        (game/"CSV/_fixed.config").write_text("フォントサイズ:18\n",encoding="cp932")
        (game/"emuera.config").write_text("ウィンドウ幅:760\nフォントサイズ:24\n",encoding="cp932")
        (game/"debug/watchlist.csv").write_bytes(b"A\r\n\r\n")
        (game/"ERB/MAIN.ERB").write_text(ERB, encoding="utf-8-sig")
        yield game, exe
    finally:
        end = time.monotonic() + 5
        while True:
            try:
                temp.cleanup()
                break
            except PermissionError:
                if time.monotonic() >= end:
                    raise
                time.sleep(.1)


def run():
    with native_game() as (game, exe):
        first = sample(game, exe, 760)
        second = sample(game, exe, 800)
        return {"survey_commit":PIN, "native_exe_sha256":EXE_SHA, "first_start":first, "second_start":second}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
