"""Observe folder recursion and the timed-input deadline through the native reload UI."""
import ctypes
import subprocess
import time

from host_probe_a08_actions import check_helper, launch_menu
from host_probe_a08_dialogs import Modal
from host_probe_a08_native import OwnedWindows, native_game, wait_for

ERB = """@SYSTEM_TITLE
WINDOW_TITLE = A08 reload edges
PRINTL READY
OUTPUTLOG
INPUT
LOCALS = NESTED
TRYCALLFORM %LOCALS%
PRINTFORML NESTED={B}
OUTPUTLOG
INPUT
PRINTL TIMED
OUTPUTLOG
TINPUTS 4500, "expired", 0
PRINTFORML TIMER=%RESULTS%
OUTPUTLOG
INPUT
QUIT
"""


def run():
    observation = {}
    for recursive in (False, True):
        with native_game() as (game, exe):
            (game/"ERB/MAIN.ERB").write_text(ERB,"utf-8-sig")
            with (game/"emuera.config").open("a",encoding="cp932") as f:
                f.write("サブディレクトリを検索する:"+("YES" if recursive else "NO")+"\n")
            proc = subprocess.Popen([str(exe)],cwd=game)
            w = OwnedWindows(proc)
            def log():
                try:
                    return (game/"emuera.log").read_text("utf-16").splitlines()
                except (OSError,UnicodeError):
                    return []
            try:
                wait_for(lambda:"READY" in log(),"start")
                main = w.find(None,lambda h:w.text(h)=="A08 reload edges","game window")
                entry = w.find(main,lambda h:"RICHEDIT" in w.cls(h),"game input")
                folder = game/"ERB/Inner"
                folder.mkdir()
                (folder/"NEW.ERB").write_text("@NESTED\nB = 17\nRETURN\n","utf-8-sig")
                with Modal(proc):
                    check_helper(launch_menu(proc,"reload_folder"))
                w.enter(entry,"")
                time.sleep(.15)
                w.enter(entry,"0")
                expected = 17 if recursive else 0
                wait_for(lambda:f"NESTED={expected}" in log(),f"recursive={recursive}")
                observation["recursive" if recursive else "top_only"] = expected
                if recursive:
                    continue
                w.enter(entry,"0")
                wait_for(lambda:"TIMED" in log(),"timed string input")
                with Modal(proc):
                    check_helper(launch_menu(proc,"reload_all"))
                time.sleep(4.8)
                assert "TIMER=expired" not in log(),log()
                start = time.monotonic()
                w.enter(entry,"")
                wait_for(lambda:"TIMER=expired" in log(),"expired input resumption",3)
                observation["timed_default"] = "expired"
                observation["deadline_elapsed_while_modal"] = time.monotonic()-start < 3
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=4)
    return observation
