"""Fixed reference GUI checks. Run from the source root with unittest discover."""
import ast
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from reference_gui_support import create_tk_root
from tools.reference_gui.wire import Pipe, PROTOCOL, read_record, replay

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tools/reference_gui"
WORK = ROOT / ".work/3.2.0/reference-gui-tests"

# Deliberately a wire fixture. The separate integration test launches the product.
WIRE_FIXTURE = """
import json, sys, uuid
session = uuid.uuid4().hex
def write(**msg):
    print(json.dumps(dict(protocol='pyemuera.jsonl.2', session=session, epoch='1', **msg)), flush=True)
write(type='hello')
for line in sys.stdin:
    req = json.loads(line)
    if req['session'] != session:
        raise ValueError('wrong session')
    write(type='result', id=req['id'], ok=True, result={'session':session, 'method':req['method']})
    if req['method'] == 'shutdown':
        break
"""


class WireTest(unittest.TestCase):
    def test_public_boundary_and_line_limit(self):
        for path in HERE.glob("*.py"):
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(n, ast.ImportFrom):
                    self.assertFalse((n.module or "").startswith("pyemuera"), path)
                if isinstance(n, ast.Import):
                    self.assertFalse(any(a.name.startswith("pyemuera") for a in n.names), path)
        for line in (b"[]\n", b"12345678\n", b"{}"):
            with self.assertRaises(ValueError):
                read_record(io.BytesIO(line), 8)

    def test_trace_requires_matching_complete_live_exchange(self):
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            trace = Path(tmp) / "record.jsonl"
            cmd = [sys.executable, "-B", "-u", "-c", WIRE_FIXTURE]
            with trace.open("xb") as log:
                peer = Pipe(cmd, log)
                try:
                    hello = peer.receive(3)
                    for i, method in enumerate(("client.attach", "shutdown")):
                        peer.send(dict(protocol=PROTOCOL, session=hello["session"], epoch="1", method=method,
                                       id=str(i), params={}))
                        self.assertEqual(peer.receive(3)["result"]["method"], method)
                    with self.assertRaises(EOFError):
                        peer.receive(3)
                finally:
                    peer.close()
            self.assertEqual(replay(cmd, trace), {"sent":2, "received":3, "eof":0})
            lines = trace.read_text(encoding="utf-8").splitlines()
            truncated = Path(tmp) / "truncated.jsonl"
            truncated.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "trailing runtime message"):
                replay(cmd, truncated)


class TkTest(unittest.TestCase):
    def setUp(self):
        self.root = create_tk_root(self)
        from tools.reference_gui.client import Client
        import queue
        self.sent = []
        self.peer = SimpleNamespace(send=self.sent.append, incoming=queue.Queue(), error=None)
        self.app = Client(self.root, self.peer)
        self.root.update()
        self.app.session, self.app.epoch = "fixture", "1"

    def test_measured_fragments_scroll_and_real_entry(self):
        app = self.app
        style = {"family":"Segoe UI", "size_px":20, "bold":True, "color":"#123456", "focus_color":"#999999"}
        metrics = app.host.perform("font.measure", {"text":"日本Wi","style":style})
        self.assertEqual(metrics["width"], app.host.font(style).measure("日本Wi"))
        self.assertGreater(metrics["height"], 0)
        self.assertEqual(app.host.viewport()["width"], app.canvas.winfo_width())
        text = "日本Wi"
        node = {"node_id":"n","node_revision":"2","type":"button","value":"17","value_type":"integer",
                "text":text,"style":style}
        def fragment(start, end, x, y):
            return {"node_id":"n","start":start,"end":end,"x":x,"y":y,"width":60,"height":27}
        frame = {"frame_id":"2", "layout_revision":"7"}
        view = {"nodes":[node],"rows":[{"fragments":[fragment(0,2,9,7),fragment(2,4,41,38)]}],
                "background":"#eedddd", "content_height":1400, "width":600}
        app.render(frame, view)
        items = app.canvas.find_withtag("displayed")
        self.assertEqual([app.canvas.itemcget(i,"text") for i in items], ["日本","Wi"])
        self.assertEqual([app.canvas.coords(i) for i in items], [[9.,7.],[41.,38.]])
        self.assertEqual(self.sent[-1]["method"],"frame.ack")
        app.canvas.yview_moveto(.35)
        app.input = {"input_id":"i","kind":"integer"}
        app.pointer(SimpleNamespace(x=10,y=3))
        params = self.sent[-1]["params"]
        self.assertEqual((params["x"],params["y"],params["scroll_y"]),(10,3,round(app.canvas.canvasy(0))))
        self.assertGreater(params["scroll_y"], 0)
        self.assertEqual((params["frame_id"],params["layout_revision"]),("2","7"))
        app.submit()
        self.assertEqual(self.sent[-1]["params"]["value"], {"type":"integer","value":""})
        self.assertEqual(app.host.perform("input.edit", {"text":"冬"}), {"text":"冬"})
        self.assertEqual(app.entry.get(), "冬")
        before = app.canvas.find_withtag("displayed")
        with self.assertRaises(KeyError):
            app.render(frame, dict(view,nodes=[]))
        self.assertEqual(before, app.canvas.find_withtag("displayed"))

    @unittest.skipUnless(os.name == "nt", "WM_XBUTTONDOWN requires Windows")
    def test_extra_mouse_buttons_arrive_from_canvas_hwnd(self):
        import ctypes as c
        send = c.WinDLL("user32").SendMessageW
        send.argtypes = [c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t]
        send.restype = c.c_ssize_t
        app = self.app
        app.input = {"kind":"mousekey", "input_id":"wait"}
        app.frame = {"frame_id":"3", "layout_revision":"17"}
        for extra in (1, 2):
            self.assertEqual(send(app.canvas.winfo_id(), 0x020B, extra << 16, (14 << 16) | 11), 1)
            self.root.update()
            self.assertEqual(self.sent[-1]["method"], "input.pointer")
            self.assertEqual(self.sent[-1]["params"], {
                "x":11, "y":14, "button":extra + 3, "action":"down", "frame_id":"3",
                "layout_revision":"17", "input_id":"wait", "scroll_y":0})

    @unittest.skipUnless(os.name == "nt", "Virtual keys are measured on Windows")
    def test_return_in_entry_preserves_key_history_and_empty_input(self):
        app = self.app
        app.attached = True
        app.entry.focus_force()
        self.root.update()
        app.input = {"kind":"integer", "input_id":"number"}
        self.sent.clear()
        for event in ("<KeyPress-Return>", "<KeyRelease-Return>"):
            app.entry.event_generate(event)
        self.root.update()
        calls = [msg for msg in self.sent if msg["method"].startswith("input.")]
        self.assertEqual([m["method"] for m in calls], ["input.key", "input.submit", "input.key"])
        self.assertEqual(calls[1]["params"]["value"], {"type":"integer", "value":""})
        state = app.host.perform("key.state", {"keycode":13})["state"]
        self.assertEqual([m["params"]["down"] for m in (calls[0], calls[2])], [True, False])
        for m in (calls[0], calls[2]):
            self.assertEqual(m["params"]["keycode"], 13)
            self.assertEqual(m["params"]["keydata"] & 0xffff, 13)
            self.assertEqual(m["params"]["state"], state)
            self.assertNotIn("input_id", m["params"])

    def test_waiting_animation_and_hover_use_published_rgba(self):
        app = self.app
        canvas = app.canvas
        size = {"width":1, "height":1}
        assets = {("red","1"):(size,b"\xff\x00\x00\xff"), ("blue","1"):(size,b"\x00\x00\xff\xff")}
        red, blue = ({"asset_id":name, "asset_revision":"1"} for name in ("red", "blue"))
        def present(fid, index):
            sprite = {"frames":[dict(red, duration_ms=40), dict(blue, duration_ms=40)],
                      "start_ms":"0","current_frame":index}
            scene = {"layers":[{"normal":sprite,"selected":blue,"x":0,"y":0,"button":255,"depth":1}],
                     "button_map":blue,"animation_timer_ms":10}
            app.render({"frame_id":fid}, {"width":10,"height":10,"content_height":10,"nodes":[],
                                        "rows":[],"background":"#000000","scene":scene}, assets)
        def color():
            item, = canvas.find_withtag("displayed")
            return self.root.tk.call(canvas.itemcget(item, "image"), "get", 0, 0)
        present("1", 0)
        self.assertEqual(color(), (255, 0, 0))
        end = time.monotonic() + .15
        while time.monotonic() < end:
            self.root.update()
            self.assertEqual(color(), (255, 0, 0))
            time.sleep(.004)
        app.pictures.hover(0, 9, 10)
        self.assertEqual(color(), (0, 0, 255))
        app.pictures.hover(1, 9, 10)
        self.assertEqual(color(), (255, 0, 0))
        present("2", 1)
        self.assertEqual(color(), (0, 0, 255))


if __name__ == "__main__":
    unittest.main()
