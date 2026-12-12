"""Native title, reload selection and Save-and-reboot effects in a disposable game."""
import ctypes
import json
from pathlib import Path
import subprocess
import time

from host_probe_a08_dialogs import Modal
from host_probe_a08_native import OwnedWindows, native_game, wait_for

SCRIPT = """@SYSTEM_TITLE
WINDOW_TITLE = A08 actions
PRINTL A08_TITLE
PRINTFORML A08_WIDTH={CLIENTWIDTH()}
OUTPUTLOG
A = 41
REPEAT 5
INPUT
LOCALS = VALUE
CALLFORM %LOCALS%
CALL STATICVALUE
PRINTFORML A08_STATIC={B}
PRINTFORML A08_RESULT={A}
OUTPUTLOG
REND
QUIT
"""


def launch_menu(proc, item):
    helper = Path(__file__).with_name("host_probe_a08_menu.ps1")
    return subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-File",str(helper),
                             "-GameProcess",str(proc.pid),"-Item",item],
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def check_helper(helper):
    try:
        out = helper.communicate(timeout=7)[0]
    except subprocess.TimeoutExpired:
        helper.kill()
        helper.wait()
        raise
    if helper.returncode:
        raise RuntimeError(out.decode("cp932","replace"))



def check_preview(proc, windows, needle):
    helper = launch_menu(proc,"clipboard")
    try:
        clip = windows.find(None,lambda h:windows.text(h)=="ClipBoardDialog","original log preview")
        windows.find(clip,lambda h:needle in windows.text(h),f"log preview: {needle}")
        windows.post_owned(clip,0x10)
    finally:
        check_helper(helper)


def run(order=("reload_files","reload_folder","reload_all")):
    with native_game() as (game, exe):
        (game/"ERB/MAIN.ERB").write_text(SCRIPT,"utf-8-sig")
        value = game/"ERB/VALUE.ERB"
        value.write_text("@VALUE\nA += 1\nRETURN\n@STATICVALUE\nB = 1\nRETURN\n","utf-8-sig")
        proc = subprocess.Popen([str(exe)], cwd=game)
        w = OwnedWindows(proc)
        log = game/"emuera.log"
        def lines():
            try:
                return log.read_text("utf-16").splitlines()
            except (OSError,UnicodeError):
                return []
        def rich():
            frame = w.find(None, lambda h:w.text(h) == "A08 actions", "game window")
            return w.find(frame,lambda h:"RICHEDIT" in w.cls(h),"game input")
        try:
            wait_for(lambda:"A08_WIDTH=760" in lines(),"native boot")
            results = {}
            total = 41
            for ix, action in enumerate(order,2):
                value.write_text(f"@VALUE\nA += {ix}\nRETURN\n@STATICVALUE\nB = {ix}\nRETURN\n","utf-8-sig")
                helper = launch_menu(proc,action)
                with Modal(proc, value=value if action=="reload_files" else None):
                    check_helper(helper)
                # WinForms finishes the synchronous reload on its UI thread; acknowledge
                # the intermediate key wait, then the restored integer input.
                check_preview(proc,w,"再読み込み完了")
                entry = rich()
                w.enter(entry,"")
                time.sleep(.15)
                wait_for(lambda: w.text(entry) == "", "reload acknowledgement")
                w.enter(entry,"0")
                total += ix
                marker = f"A08_RESULT={total}"
                try:
                    wait_for(lambda:marker in lines(), f"{action}: {marker}")
                except RuntimeError as exc:
                    w.enter(entry,"@OUTPUT")
                    time.sleep(.2)
                    raise RuntimeError(f"{action} observed {lines()}, input {w.text(entry)!r}") from exc
                results[action] = {"dynamic_sum":total, "static_target":int([l for l in lines() if l.startswith("A08_STATIC=")][-1].split("=")[1])}
            with Modal(proc,accept=False):
                check_helper(launch_menu(proc,"title"))
            w.enter(rich(),"0")
            total += 4
            wait_for(lambda:f"A08_RESULT={total}" in lines(),"cancel retained execution")
            export = game/"selected.log"
            with Modal(proc,value=export):
                check_helper(launch_menu(proc,"log"))
            wait_for(export.is_file,"export")
            assert f"A08_RESULT={total}" in export.read_text("utf-16")
            check_preview(proc,w,f"A08_RESULT={total}")
            with Modal(proc):
                check_helper(launch_menu(proc,"title"))
            wait_for(lambda:"A08_TITLE" in lines() and not any("A08_RESULT" in s for s in lines()),"title cleared history")
            w.enter(rich(),"@CONFIG")
            dialog = w.find(None,lambda h:w.text(h)=="ConfigDialog","config")
            tabs = w.find(dialog,lambda h:"SYSTABCONTROL32" in w.cls(h),"tabs")
            w.message(tabs,0x1330,2)
            field = w.find(dialog,lambda h:".EDIT." in w.cls(h) and w.text(h)=="760","width")
            b = ctypes.create_unicode_buffer("824")
            w.message(field,0xC,0,ctypes.addressof(b))
            save = w.find(dialog,lambda h:"BUTTON" in w.cls(h) and w.text(h)=="保存して再起動","Save-and-reboot")
            w.post_owned(save,0xF5)
            wait_for(lambda:"A08_WIDTH=824" in lines(),"reboot into changed geometry",10)
            assert "ウィンドウ幅:824" in (game/"emuera.config").read_text("cp932")
            restored_title = lines()
            w.enter(rich(),"0")
            wait_for(lambda:any("A08_RESULT=" in line for line in lines()),"new session executes")
            with Modal(proc):
                check_helper(launch_menu(proc,"reboot"))
            wait_for(lambda:"A08_WIDTH=824" in lines() and not any("A08_RESULT=" in line for line in lines()),
                     "menu reboot clears log")
            with Modal(proc):
                check_helper(launch_menu(proc,"exit"))
            exit_code = proc.wait(timeout=5)
            assert exit_code == 0
            return {"menu_reboot":True, "exit_code":exit_code, "saved_log_bom":export.read_bytes()[:2].hex(),
                    "clipboard_preview_result":total, "replacement_calls":results,"after_title_cancel":total,"title_history":restored_title,
                    "save_reboot_width":824}
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=4)


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
