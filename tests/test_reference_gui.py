"""Fixed reference GUI checks. Run from the source root with unittest discover."""
import ast
import base64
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
WORK = ROOT / ".work/3.5.0/reference-gui-tests"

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


class GuiReceiveTest(unittest.TestCase):
    """Drive the real queue dispatcher without sleeping or accessing a display."""

    def setUp(self):
        import queue
        from unittest.mock import Mock, patch
        from tools.reference_gui import client

        self.clock = Mock()
        self.clock.perf_counter.return_value = 20.
        timer = patch.object(client, "time", self.clock)
        timer.start()
        self.addCleanup(timer.stop)
        self.app = app = client.Client.__new__(client.Client)
        app.closed = app.runtime_failed = False
        app.frames = []
        app.runtime = SimpleNamespace(incoming=queue.Queue(), error=None)
        app.translation = SimpleNamespace(incoming=queue.Queue(), error=None)
        app.handle = Mock()
        app.on_translation = Mock()
        app.root = Mock()
        app.poll()

    def poll_at(self, seconds, msg=None):
        self.clock.perf_counter.return_value = 20. + seconds
        if msg is not None:
            self.app.runtime.incoming.put(msg)
        self.app.poll()
        delay, callback = self.app.root.after.call_args.args
        self.assertEqual(callback, self.app.poll)
        return delay

    def test_measure_reply_burst_expires_even_without_input(self):
        self.assertEqual(self.poll_at(.001, {"event":"host.request", "operation":"font.measure"}), 0)
        self.assertEqual(self.poll_at(.002), 1)
        self.assertEqual(self.poll_at(.062), 8)

    def test_continuous_replies_yield_and_preserve_both_queues(self):
        batch = [{"event":"host.request", "operation":"font.measure", "request_id":i} for i in range(17)]
        for msg in batch:
            self.app.runtime.incoming.put(msg)
        self.app.translation.incoming.put({"event":"translation.result"})
        self.assertEqual(self.poll_at(.002), 0)
        self.assertEqual(self.app.handle.call_count, 16)
        self.app.on_translation.assert_called_once_with({"event":"translation.result"})
        self.assertEqual(self.poll_at(.005), 1)
        self.assertEqual([c.args[0] for c in self.app.handle.call_args_list], batch)

    def test_frame_cadence_and_idle_recovery(self):
        self.assertEqual(self.poll_at(.100, {"event":"frame.present"}), 1)
        self.app.frames.append("pending")
        self.assertEqual(self.poll_at(.250), 1)
        self.app.frames.clear()
        self.assertEqual(self.poll_at(.251), 8)

    def test_translation_traffic_does_not_start_a_runtime_burst(self):
        self.app.translation.incoming.put({"event":"host.request", "operation":"font.measure"})
        self.assertEqual(self.poll_at(.100), 8)
        self.assertEqual(self.app.on_translation.call_count, 1)

    def test_close_during_dispatch_cancels_reschedule(self):
        self.app.handle.side_effect = lambda _: setattr(self.app, "closed", True)
        self.app.runtime.incoming.put({"event":"host.request", "operation":"font.measure"})
        self.app.root.after.reset_mock()
        self.app.poll()
        self.app.root.after.assert_not_called()
        self.assertIsNone(self.app.poll_job)

    def test_interrupted_turn_never_dispatches_inside_the_wait(self):
        import queue
        from unittest.mock import Mock, patch
        from tools.reference_gui import wire

        runtime = self.app.runtime = Pipe.__new__(Pipe)
        runtime.incoming, runtime.error = queue.Queue(), None
        first = {"event": "host.request", "operation": "font.measure"}
        second = {"event": "frame.present"}
        user = Mock()

        def wake(*args):
            self.assertIsNotNone(runtime._waiter)
            self.assertEqual(args, (0, None, 1, 0x04FF, 4))
            runtime.incoming.put(second)
            self.app.handle.assert_called_once_with(first)
            return 0

        user.MsgWaitForMultipleObjectsEx.side_effect = wake
        with patch.object(wire, "_user", user):
            self.assertEqual(self.poll_at(.001, first), 0)
            self.assertIsNone(runtime._waiter)
            self.app.handle.assert_called_once_with(first)
            self.assertEqual(self.poll_at(.006), 1)
            self.assertEqual([c.args[0] for c in self.app.handle.call_args_list], [first, second])
            user.MsgWaitForMultipleObjectsEx.assert_called_once()

    def test_deadline_and_portable_fallback(self):
        import queue
        from unittest.mock import Mock, patch
        from tools.reference_gui import wire

        runtime = self.app.runtime = Pipe.__new__(Pipe)
        runtime.incoming, runtime.error = queue.Queue(), None
        with patch.object(wire, "_user", None):
            self.assertIsNone(runtime.wait_for_activity())
            self.assertEqual(self.poll_at(.001, {"event": "frame.present"}), 1)
        user = Mock()
        with patch.object(wire, "_user", user):
            user.MsgWaitForMultipleObjectsEx.return_value = -1
            self.assertIsNone(runtime.wait_for_activity())
            self.assertIsNone(runtime._waiter)
            user.MsgWaitForMultipleObjectsEx.return_value = 258
            self.clock.perf_counter.side_effect = [20.004, 20.006]
            self.assertEqual(self.poll_at(.004), 1)
            self.assertIsNone(runtime._waiter)
            self.clock.perf_counter.side_effect = None
            self.assertEqual(self.poll_at(.09), 8)
            runtime.incoming.put({})
            self.assertTrue(runtime.wait_for_activity())
            self.assertIsNone(runtime._waiter)
            self.assertEqual(user.MsgWaitForMultipleObjectsEx.call_count, 2)

    def test_reader_wakes_owner_after_publication_only(self):
        from unittest.mock import Mock, patch
        import queue
        import threading
        from tools.reference_gui import wire

        runtime = Pipe.__new__(Pipe)
        runtime.incoming, runtime.stopped = queue.Queue(), threading.Event()
        runtime.proc = SimpleNamespace(stdout=None)
        runtime._waiter, runtime.trace = 1234, None
        message = {"event": "host.request"}
        user = Mock()

        def signal(tid, *params):
            self.assertEqual((tid, params), (1234, (0, 0, 0)))
            self.assertIs(runtime.incoming.get_nowait(), message)
            runtime._waiter = None
            return 0  # A missed signal must never cause a duplicate enqueue.

        user.PostThreadMessageW.side_effect = signal
        with patch.object(wire, "_user", user), patch.object(
                wire, "read_record", side_effect=[message, {"next": 1}, EOFError()]):
            runtime._read()
        user.PostThreadMessageW.assert_called_once()
        self.assertIsInstance(runtime.error, EOFError)
        self.assertEqual(runtime.incoming.get_nowait(), {"next": 1})
        self.assertTrue(runtime.incoming.empty())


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

    def test_asset_pipeline_reassembles_by_offset_and_bounds_outstanding_requests(self):
        from tools.reference_gui.chunks import CHUNK, fetch

        pixels = b"".join(bytes((i,)) * CHUNK for i in range(5)) + b"tail"
        identity = {"asset_id": "fixture", "asset_revision": "7"}
        queue, ready = [], []
        def request(method, params, callback, on_error=None):
            self.assertEqual(method, "asset.read")
            queue.append((params, callback))
            self.assertLessEqual(len(queue), 4)
        def reply(params, callback, **invalid):
            start = params["offset"]
            part = pixels[start:start + params["length"]]
            answer = dict(params, total_bytes=len(pixels), data=base64.b64encode(part).decode("ascii"))
            callback(dict(answer, **invalid))

        fetch(request, "asset.read", identity, len(pixels), ready.append, size=len(pixels))
        self.assertEqual(len(queue), 4)
        while queue:
            params, callback = queue.pop()
            self.assertEqual(ready, [])
            reply(params, callback)
        self.assertEqual(ready, [pixels])
        for invalid in ({"offset": 1}, {"length": CHUNK - 1}, {"asset_revision": "8"},
                        {"data": "!"}, {"total_bytes": len(pixels) + 1}):
            ready.clear()
            fetch(request, "asset.read", identity, len(pixels), ready.append, size=len(pixels))
            with self.assertRaises(ValueError):
                reply(*queue[0], **invalid)
            self.assertEqual(ready, [])
            queue.clear()
        fetch(request, "asset.read", identity, len(pixels), ready.append, size=len(pixels))
        params, callback = queue.pop()
        reply(params, callback)
        with self.assertRaises(ValueError):
            reply(params, callback)
        self.assertEqual(ready, [])

    def test_asset_chunk_failure_is_terminal_and_ignores_late_replies(self):
        from tools.reference_gui.chunks import CHUNK, fetch

        size = CHUNK * 5
        identity = {"asset_id": "broken", "asset_revision": "2"}
        queued, completed, failed = [], [], []

        def request(method, params, callback, on_error=None):
            queued.append((params, callback, on_error))

        fetch(request, "asset.read", identity, size, completed.append, size=size,
              failed=failed.append)
        self.assertEqual(len(queued), 4)
        _, _, on_error = queued[1]
        on_error(RuntimeError("remote read failed"))
        self.assertEqual([str(error) for error in failed], ["remote read failed"])
        self.assertEqual(completed, [])
        # Remaining callbacks must not publish partial data or enqueue more reads.
        for params, callback, _ in queued:
            callback(dict(params, total_bytes=size,
                          data=base64.b64encode(bytes(params["length"])).decode("ascii")))
        self.assertEqual(len(queued), 4)
        self.assertEqual(completed, [])
        self.assertEqual(len(failed), 1)

    def test_failed_asset_request_routes_to_fetch_failure_callback(self):
        from tools.reference_gui.client import Client

        errors = []
        model = SimpleNamespace(
            epoch="3", session="session", diagnostics=SimpleNamespace(editor_request=None),
            pending={"17": ("3", lambda result: self.fail("failed request succeeded"), errors.append)},
            status=SimpleNamespace(set=lambda value: self.fail("error callback was bypassed")),
        )
        Client.handle(model, {"protocol": PROTOCOL, "session": "session", "epoch": "3",
                              "type": "result", "id": "17", "ok": False,
                              "error": {"code": "asset_unavailable"}})
        self.assertEqual(len(errors), 1)
        self.assertIn("asset_unavailable", str(errors[0]))

    def test_view_patch_needs_matching_base_and_recovers_from_invalid_order(self):
        from tools.reference_gui.client import Client

        model = SimpleNamespace(snapshot={"frame_id": "1", "nodes": [{"node_id": "x"}], "rows": [],
                                          "scene": {"assets": []}})
        frame = dict(frame_id="2", snapshot_id="2", document_revision="9", layout_revision="5", scroll_y=1)
        node = {"node_id": "y"}
        diffs = dict(nodes=dict(remove=["x"], upsert=[node], order=["y"]),
                     rows=dict(remove=[], upsert=[], order=None))
        view = dict(frame, width=40, height=40, content_height=41, background="#000",
                    hit_regions=[], tooltip={})
        patch = dict(frame, **diffs, view=view, operation="patch", base_frame_id="1")
        restored = Client.apply_patch(model, frame, patch)
        self.assertEqual(restored, dict(view, nodes=[node], rows=[], scene={"assets": []}))
        self.assertEqual(model.snapshot["nodes"], [{"node_id": "x"}])
        for invalid in (None, dict(patch, operation="snapshot"), dict(patch, base_frame_id="0"),
                        dict(patch, nodes=dict(diffs["nodes"], order=["x"]))):
            self.assertIsNone(Client.apply_patch(model, frame, invalid))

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
        view = {"nodes":[node],"rows":[{"row_id":"1","fragments":[fragment(0,2,9,7),fragment(2,4,41,38)]}],
                "background":"#eedddd", "content_height":1400, "width":600}
        app.render(frame, view)
        items = app.canvas.find_withtag("displayed")
        self.assertEqual([app.canvas.itemcget(i,"text") for i in items], ["日本","Wi"])
        self.assertEqual([app.canvas.coords(i) for i in items], [[9.,7.],[41.,38.]])
        self.assertEqual(self.sent[-1]["method"],"frame.ack")
        app.render(dict(frame, frame_id="3"), view)
        self.assertEqual(app.canvas.find_withtag("displayed"), items)
        self.assertEqual([m["params"]["frame_id"] for m in self.sent[-2:]], ["2", "3"])
        app.canvas.yview_moveto(.35)
        app.input = {"input_id":"i","kind":"integer"}
        app.pointer(SimpleNamespace(x=10,y=3))
        params = self.sent[-1]["params"]
        self.assertEqual((params["x"],params["y"],params["scroll_y"]),(10,3,round(app.canvas.canvasy(0))))
        self.assertGreater(params["scroll_y"], 0)
        self.assertEqual((params["frame_id"],params["layout_revision"]),("3","7"))
        app.submit()
        self.assertEqual(self.sent[-1]["params"]["value"], {"type":"integer","value":""})
        self.assertEqual(app.host.perform("input.edit", {"text":"冬"}), {"text":"冬"})
        self.assertEqual(app.entry.get(), "冬")
        before = app.canvas.find_withtag("displayed")
        with self.assertRaises(KeyError):
            app.render(frame, dict(view,nodes=[]))
        self.assertEqual(before, app.canvas.find_withtag("displayed"))

    @unittest.skipUnless(os.name == "nt", "WinForms pointer fallback requires Windows")
    def test_pointer_query_uses_native_screen_origin_when_windows_has_no_input_desktop(self):
        import ctypes as c
        from ctypes import wintypes
        from unittest.mock import Mock, patch
        from tools.reference_gui.tk_host import TkHost

        canvas = self.app.canvas
        origin = (canvas.winfo_rootx(), canvas.winfo_rooty())
        user = SimpleNamespace(GetKeyState=Mock(), GetKeyboardState=Mock(), GetCursorPos=Mock())
        with patch.object(c, 'WinDLL', return_value=user):
            host = TkHost(self.root, canvas, self.app.entry)

        def cursor_result(pointer):
            point = c.cast(pointer, c.POINTER(wintypes.POINT)).contents
            point.x, point.y = origin[0] + 12, origin[1] + 34
            return True

        user.GetCursorPos.side_effect = cursor_result
        self.assertEqual(host.perform('pointer.position', {}), {'x': 12, 'y': 34})
        user.GetCursorPos.side_effect = None
        user.GetCursorPos.return_value = False
        self.assertEqual(host.perform('pointer.position', {}), {'x': -origin[0], 'y': -origin[1]})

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

    def test_x11_keys_and_wheel_use_emuera_input_codes(self):
        if self.root.tk.call("tk", "windowingsystem") != "x11":
            self.skipTest("X11 Tk input requires an X11 display")
        app = self.app
        app.attached = True
        app.entry.focus_force()
        self.root.update()
        app.input = {"kind": "mousekey", "input_id": "wait"}
        app.frame = {"frame_id": "3", "layout_revision": "17"}
        self.sent.clear()
        app.entry.event_generate("<KeyPress-a>")
        self.assertEqual(app.host.perform("key.state", {"keycode": 65}), {"state": -32768})
        app.entry.event_generate("<KeyRelease-a>")
        self.assertEqual(app.host.perform("key.state", {"keycode": 65}), {"state": 0})
        app.canvas.event_generate("<ButtonPress-4>", x=7, y=9)
        app.canvas.event_generate("<ButtonPress-5>", x=7, y=9)
        keys = [message["params"] for message in self.sent if message["method"] == "input.key"]
        wheels = [message["params"] for message in self.sent if message["method"] == "input.pointer"]
        keyboard_state = bytearray(256)
        keyboard_state[65] = 0x80
        self.assertEqual(keys, [
            {"keycode": 65, "keydata": 65, "down": True, "input_id": "wait",
             "keyboard_state": keyboard_state.hex()},
            {"keycode": 65, "keydata": 65, "down": False, "keyboard_state": bytes(256).hex()},
        ])
        self.assertEqual([(m["action"], m["delta"], m["input_id"]) for m in wheels],
                         [("wheel", 120, "wait"), ("wheel", -120, "wait")])

    def test_file_reentry_reuses_raw_pixels_and_tk_picture_across_wire_revisions(self):
        app = self.app
        app.photo_cache.limit = 4

        def present(number, revision=None, digest=None):
            ref = {"asset_id": "resource:resources/pixel.png", "asset_revision": revision}
            meta = dict(ref, source_sha256=digest, width=1, height=1, stride=4,
                        total_bytes=4, format="RGBA8", alpha="straight")
            scene = {"assets": [meta], "layers": [{"normal": ref, "x": 0, "y": -1, "depth": 1}]}
            app.frames.append({"frame_id": str(number), "document_revision": "1",
                               "layout_revision": "1", "nodes": [], "rows": [], "width": 500,
                               "height": 100, "content_height": 100, "background": "#000000",
                               "scene": scene if revision else {}})
            app.next_frame()

        def send_pixel(pixel):
            request = self.sent[-1]
            self.assertEqual(request["method"], "asset.read")
            app.handle({"protocol": PROTOCOL, "session": app.session, "epoch": app.epoch,
                        "type": "result", "id": request["id"], "ok": True,
                        "result": dict(request["params"], total_bytes=4,
                                       data=base64.b64encode(pixel).decode("ascii"))})

        present(1, "7", "7" * 64)
        send_pixel(b"\xff\x00\x00\xff")
        original, = app.pictures.images.values()
        original_name = str(original)
        present(2)
        self.assertFalse(app.assets)
        present(3, "9", "7" * 64)
        self.assertEqual(self.sent[-1]["method"], "frame.ack")
        reused, = app.pictures.images.values()
        self.assertIs(original, reused)
        self.assertIn(("resource:resources/pixel.png", "9"), app.assets)
        present(4, "10", "8" * 64)
        send_pixel(b"\x00\x00\xff\xff")
        changed, = app.pictures.images.values()
        self.assertIsNot(original, changed)
        self.assertEqual(changed.get(0, 0), (0, 0, 255))
        self.assertNotIn(original_name, self.root.tk.call("image", "names"))
        self.assertIsNone(original.name)
        self.assertEqual([msg["method"] for msg in self.sent].count("asset.read"), 2)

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
