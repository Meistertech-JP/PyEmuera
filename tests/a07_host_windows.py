"""Opt-in Windows foreground test of reference Tk -> JSONL v2 -> ERB -> visible text."""
import ctypes
from ctypes import wintypes as wt
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.reference_gui.client import Client
from tools.reference_gui.wire import Pipe

SCRIPT = """@MAIN
PRINTL Start
INPUTMOUSEKEY
PRINTFORML click={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
INPUTMOUSEKEY
PRINTFORML wheel={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
INPUTMOUSEKEY
PRINTFORML key={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
PRINTFORML held={GETKEYTRIGGERED(119)},{GETKEY(119)},{GETKEYTRIGGERED(119)}
INPUT
PRINTFORML inactive={ISACTIVE()},{GETKEY(A++)},{A}
INPUT
CLEARTEXTBOX
PRINTFORML released={ISACTIVE()},{GETKEY(119)},{GETKEYTRIGGERED(119)}
PRINTFORML client={CLIENTWIDTH()},{CLIENTHEIGHT()}
PRINTFORML pointer={MOUSEX()},{MOUSEY()}
INPUTMOUSEKEY 150
PRINTFORML timer={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
INPUT
QUIT
"""


def run(game):
    (game / "ERB").mkdir()
    (game / "CSV").mkdir()
    (game / "ERB/Main.ERB").write_text(SCRIPT, encoding="utf-8-sig")
    (game / "CSV/GameBase.csv").write_text("コード,12345\n", encoding="utf-8-sig")
    root = tk.Tk()
    root.geometry("460x240+35+45")
    command = [sys.executable, "-B", "-S", "-u", str(ROOT / "run_pyemuera.py"),
               str(game), "--entry", "MAIN", "--jsonl-api", "--jsonl-version", "2"]
    trace = io.BytesIO()
    peer = Pipe(command, trace)
    observed = []
    user = ctypes.WinDLL("user32", use_last_error=True)

    def bind(name, ret, *args):
        fn = getattr(user, name)
        fn.restype, fn.argtypes = ret, args
        return fn

    foreground = bind("GetForegroundWindow", wt.HWND)
    ancestor = bind("GetAncestor", wt.HWND, wt.HWND, wt.UINT)
    at = bind("WindowFromPoint", wt.HWND, wt.POINT)
    getpos = bind("GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))
    move = bind("SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)
    mouse = bind("mouse_event", None, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t)
    key = bind("keybd_event", None, wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t)
    held = bind("GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
    old = wt.POINT()
    if not getpos(ctypes.byref(old)):
        raise ctypes.WinError()
    last = None
    pressed = False
    try:
        app = Client(root, peer)
        def exchanges(operation):
            with peer.trace_lock:
                records = [json.loads(line)["message"] for line in trace.getvalue().splitlines()]
            requests = {r["request_id"]: r for r in records if r.get("event") == "host.request"
                        and r["operation"] == operation}
            return [(requests[p["request_id"]]["params"], p["result"]) for r in records
                    if r.get("method") == "host.reply" and (p := r["params"])["request_id"] in requests
                    and "result" in p]

        def wait(pred, label):
            end = time.monotonic() + 12
            while time.monotonic() < end:
                root.update()
                if pred():
                    return
                if peer.error or app.status.get().startswith("Runtime error:"):
                    break
                time.sleep(.004)
            raise AssertionError((label, app.status.get(), str(peer.error), list(app.nodes)[-4:]))

        def checkpoint(prefix, next_kind):
            def ready():
                return app.input and app.input["kind"] == next_kind and any(
                    n.get("text", "").startswith(prefix) for n in app.nodes.values())
            wait(ready, prefix)
            text = next(n["text"] for n in app.nodes.values() if n.get("text", "").startswith(prefix))
            observed.append(text)
            return text

        def guard(top, point=None):
            if foreground() != top or (point and ancestor(at(wt.POINT(*point)), 2) != top):
                raise RuntimeError("Owned test window is not the active target")

        def locate(x, y):
            nonlocal last
            screen = (app.canvas.winfo_rootx() + x, app.canvas.winfo_rooty() + y)
            guard(main, screen)
            if not move(*screen):
                raise ctypes.WinError()
            last = screen
            wait(lambda: tuple(app.canvas.winfo_pointerxy()) == screen, "cursor")
            guard(main, screen)

        def resume_integer():
            app.request("input.submit", {"input_id": app.input["input_id"],
                        "value": {"type": "integer", "value": "0"}})

        checkpoint("Start", "mousekey")
        params, metric = next((p,r) for p,r in exchanges("font.measure") if p["text"] == "Start")
        item = next(i for i in app.canvas.find_all() if app.canvas.type(i) == "text"
                    and app.canvas.itemcget(i, "text") == "Start")
        bounds = app.canvas.bbox(item)
        assert metric["width"] == app.host.font(params["style"]).measure("Start")
        assert abs((bounds[2] - bounds[0]) - metric["width"]) <= 3 and metric["height"] > 0
        edit_results = []
        app.request("input.edit", {"input_id": app.input["input_id"], "text": "A07 draft"},
                    edit_results.append)
        wait(lambda: edit_results, "edit field")
        assert edit_results == [{"text": "A07 draft"}] and app.entry.get() == "A07 draft"
        # Match the pinned original picture box for a direct comparison of all
        # five RESULT cells, independently of OS chrome or current font metrics.
        width = root.winfo_width() + 760 - app.canvas.winfo_width()
        height = root.winfo_height() + 461 - app.canvas.winfo_height()
        root.geometry(f"{width}x{height}+35+45")
        wait(lambda: app.viewport_size == (760, 461), "matching original viewport")
        root.lift()
        app.entry.focus_force()
        main = ancestor(app.canvas.winfo_id(), 2)
        wait(lambda: foreground() == main and app.host.viewport()["focused"], "owned foreground")
        if any(held(vk) < 0 for vk in (1, 2, 4, 16, 17, 18, 91, 92, 119)):
            raise RuntimeError("An input used by the test is already held")
        w, h = app.canvas.winfo_width(), app.canvas.winfo_height()
        locate(69, 44)
        mouse(2, 0, 0, 0, 0)
        mouse(4, 0, 0, 0, 0)
        assert checkpoint("click=", "mousekey") == f"click=1,1048576,69,{44-h},-1"
        locate(31, 52)
        mouse(0x0800, 0, 0, 120, 0)
        assert checkpoint("wheel=", "mousekey") == f"wheel=2,120,31,{52-h},0"
        guard(main)
        key(119, 0, 0, 0)
        pressed = True
        assert checkpoint("held=", "integer") == "held=1,1,0"
        assert checkpoint("key=", "integer") == "key=3,119,119,0,0"

        other = tk.Toplevel(root)
        other.geometry("180x80+550+50")
        other.title("A07 owned focus target")
        other.update()
        other.focus_force()
        second = ancestor(other.winfo_id(), 2)
        wait(lambda: foreground() == second and not app.host.viewport()["focused"], "focus loss")
        guard(second)
        key(119, 0, 2, 0)
        pressed = False
        root.update()
        app.send_viewport()
        resume_integer()
        assert checkpoint("inactive=", "integer") == "inactive=0,0,0"
        other.destroy()
        root.geometry("520x320+35+45")
        root.lift()
        app.entry.focus_force()
        wait(lambda: foreground() == main and app.canvas.winfo_height() != h
             and app.viewport_size == (app.canvas.winfo_width(), app.canvas.winfo_height()),
             "resize and focus regain")
        w2, h2 = app.canvas.winfo_width(), app.canvas.winfo_height()
        locate(22, 51)
        app.send_viewport()
        resume_integer()
        assert checkpoint("released=", "integer") == "released=1,0,0"
        assert checkpoint("client=", "integer") == f"client={w2},{h2}"
        reported = checkpoint("pointer=", "integer")
        points = [reply for _, reply in exchanges("pointer.position")]
        assert len(points) == 2
        assert reported == f"pointer={points[0]['x']},{points[1]['y']-h2}", (reported, points, h2)
        assert exchanges("input.edit") == [({"text": "A07 draft"}, {"text": "A07 draft"}),
                                            ({"text": ""}, {"text": ""})]
        assert checkpoint("timer=", "integer") == "timer=4,0,0,0,0"
        return {"initial_canvas": [w,h], "resized_canvas": [w2,h2], "visible_erb": observed,
                "pointer_samples_top_left": points, "input_edit_confirmed": True,
                "font_measure": metric, "canvas_text_bbox": bounds,
                "actions": ["left click", "wheel +120", "F8 down", "transfer to owned window",
                            "F8 up outside client", "restore focus", "resize", "move pointer"]}
    finally:
        if pressed:
            key(119, 0, 2, 0)
        now = wt.POINT()
        if last and getpos(ctypes.byref(now)) and (now.x,now.y) == last:
            move(old.x, old.y)
        peer.close()
        root.destroy()


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Interactive Windows desktop required")
    work = ROOT / ".work/3.2.0/a07-host"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        print(json.dumps(run(Path(tmp)), ensure_ascii=False))
