"""Actual Tk -> public runtime pipe -> ERB -> next displayed frame. No private runtime imports."""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from reference_gui_support import create_tk_root
from tools.reference_gui.__main__ import default_engine
from tools.reference_gui.wire import Pipe, replay

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work/3.5.0/reference-gui-tests"


def backend_path():
    override = os.environ.get("PYEMUERA_TEST_PYZ")
    return (Path(override) if override else ROOT / "run_pyemuera.py").resolve(strict=True)


def glyph_pixels(app, rgb, width, height, node_id, predicate):
    top = round(app.canvas.canvasy(0))
    for row in app.frame_rows:
        for fragment in row["fragments"]:
            if fragment["node_id"] != node_id:
                continue
            left, y = fragment["x"], fragment["y"] - top
            for py in range(max(0, y), min(height, y + fragment["height"])):
                for px in range(max(0, left), min(width, left + fragment["width"])):
                    offset = 3 * (py * width + px)
                    color = rgb[offset:offset + 3]
                    if predicate(*color):
                        yield px, py, list(color)


def native_capture(canvas, path):
    """Read the mapped Windows canvas client surface, including Tk drawing."""
    import ctypes
    from ctypes import wintypes as wt

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                    ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
                    ("image_size", wt.DWORD), ("xpels", wt.LONG), ("ypels", wt.LONG),
                    ("colors", wt.DWORD), ("important", wt.DWORD)]
    u, g = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
    handle = wt.HANDLE
    def function(lib, name, ret, *args):
        f = getattr(lib, name)
        f.restype, f.argtypes = ret, args
        return f
    getdc = function(u, "GetDC", handle, handle)
    release = function(u, "ReleaseDC", ctypes.c_int, handle, handle)
    memdc = function(g, "CreateCompatibleDC", handle, handle)
    bitmap = function(g, "CreateCompatibleBitmap", handle, handle, ctypes.c_int, ctypes.c_int)
    select = function(g, "SelectObject", handle, handle, handle)
    delete = function(g, "DeleteObject", wt.BOOL, handle)
    close = function(g, "DeleteDC", wt.BOOL, handle)
    blit = function(g, "BitBlt", wt.BOOL, handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                    handle, ctypes.c_int, ctypes.c_int, wt.DWORD)
    read = function(g, "GetDIBits", ctypes.c_int, handle, handle, wt.UINT, wt.UINT,
                    ctypes.c_void_p, ctypes.POINTER(BitmapInfo), wt.UINT)
    hwnd = canvas.winfo_id()
    w, h = canvas.winfo_width(), canvas.winfo_height()
    dc = getdc(hwnd)
    mem = memdc(dc)
    bm = bitmap(dc, w, h)
    old = select(mem, bm)
    try:
        if not blit(mem, 0, 0, w, h, dc, 0, 0, 0x00CC0020):
            raise ctypes.WinError(ctypes.get_last_error())
        select(mem, old)
        info = BitmapInfo(ctypes.sizeof(BitmapInfo), w, -h, 1, 32)
        buffer = (ctypes.c_ubyte * (4*w*h))()
        if read(dc, bm, 0, h, buffer, ctypes.byref(info), 0) != h:
            raise ctypes.WinError(ctypes.get_last_error())
        raw = bytes(buffer)
    finally:
        select(mem, old)
        delete(bm)
        close(mem)
        release(hwnd, dc)
    rgb = bytearray(3*w*h)
    rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]
    def chunk(kind, data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    scan = b"".join(b"\0"+rgb[i:i+3*w] for i in range(0,len(rgb),3*w))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))
                     +chunk(b"IDAT",zlib.compress(scan))+chunk(b"IEND",b""))
    return bytes(rgb), w, h


class ProductTest(unittest.TestCase):
    def test_source_and_packaged_launchers(self):
        from tools.build_pyz import build
        embedded = getattr(sys.modules[default_engine.__module__].__loader__, "archive", None)
        if embedded:
            self.assertEqual(default_engine(ROOT), backend_path())

        def check_folder(folder, expected):
            # Check source / extracted runtime resolution independently of
            # the GUI embedded in the executable running this suite.
            actual = subprocess.check_output(
                [sys.executable, "-B", "-S", "-c",
                 "import sys; from pathlib import Path; "
                 "from tools.reference_gui.wire import default_engine; "
                 "print(default_engine(Path(sys.argv[1])).name)", str(folder)],
                cwd=ROOT, text=True)
            self.assertEqual(actual.strip(), expected)

        check_folder(ROOT, "run_pyemuera.py")
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as temp:
            root = Path(temp)
            if os.environ.get("PYEMUERA_TEST_PYZ"):
                shutil.copyfile(backend_path(), root/"PyEmuera.pyz")
            else:
                build(ROOT, root/"PyEmuera.pyz")
            client = root/"tools/reference_gui"
            shutil.copytree(ROOT/"tools/reference_gui", client)
            check_folder(root, "PyEmuera.pyz")
            trace = root/"record.jsonl"
            cmd = [sys.executable, "-B", "-S", "-u", str(client), str(root)]
            peer = Pipe(cmd + ["--stdio", "--record", str(trace)])
            try:
                hello = peer.receive(5)
                self.assertEqual(hello["protocol"], "pyemuera.jsonl.2")
                peer.send({"protocol":hello["protocol"], "session":hello["session"], "epoch":hello["epoch"],
                           "id":"1", "method":"shutdown", "params":{}})
                reply = peer.receive(5)
                self.assertTrue(reply["ok"], reply)
                self.assertEqual(peer.proc.wait(timeout=5), 0)
            finally:
                peer.close()
            result = subprocess.run(cmd + ["--replay", str(trace)], capture_output=True, timeout=8)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_tk_runtime_button_and_next_frame(self):
        root = create_tk_root(self)
        from tools.reference_gui.client import Client
        engine = backend_path()
        digest = hashlib.sha256(engine.read_bytes()).hexdigest()
        evidence = WORK / "pyz" / digest if os.environ.get("PYEMUERA_TEST_PYZ") else WORK
        evidence.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=evidence) as tmp:
            game = Path(tmp)
            (game/"ERB").mkdir()
            (game/"CSV").mkdir()
            (game/"CSV/GameBase.csv").write_text("コード,12345\n",encoding="utf-8-sig")
            (game/"ERB/Main.ERB").write_text(
                '@MAIN\nREDRAW 0\nA = GCREATE(19, 5, 5)\nA = GCLEAR(19, 0xFF14B852)\n'
                'A = CBGSETG(19, 220, -4, 1)\nPRINTL History opening\n' + 'PRINTL\n' * 10 +
                'SETCOLOR 255, 0, 0\nPRINTBUTTON "Choose seven", 7\nPRINTL\n'
                'INPUT\nSETCOLOR 0, 200, 255\nPRINTFORML Selected {RESULT}\nQUIT\n', encoding="utf-8-sig")
            prompts = []
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass
                def do_POST(self):
                    request = json.loads(self.rfile.read(int(self.headers["content-length"])))
                    source = request["messages"][-1]["content"]
                    prompts.append(source)
                    body = json.dumps({"choices":[{"finish_reason":"stop",
                        "message":{"content":source.replace("Choose seven","七を選ぶ")}}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            http = ThreadingHTTPServer(("127.0.0.1",0),Handler)
            thread = threading.Thread(target=http.serve_forever,kwargs={"poll_interval":0.02},daemon=True)
            thread.start()
            self.addCleanup(http.server_close)
            self.addCleanup(thread.join,1)
            self.addCleanup(http.shutdown)
            profile = game/"profile.json"
            profile.write_text(json.dumps({"id":"local-test", "transport":"openai_chat", "model":"fixture",
                "base_url":f"http://127.0.0.1:{http.server_port}","source_lang":"en","target_lang":"ja"}),encoding="utf-8")
            root.geometry("460x220")
            trace_path = evidence / "runtime-tk.jsonl"
            trace = trace_path.open("wb")
            self.addCleanup(trace.close)
            base = [sys.executable,"-B","-S","-u",str(engine)]
            command = base + [str(game),"--entry","MAIN","--jsonl-api","--jsonl-version","2"]
            peer = Pipe(command,trace)
            self.addCleanup(peer.close)
            translation = Pipe(base + ["--translation-jsonl","--profile",str(profile)])
            self.addCleanup(translation.close)
            self.assertEqual((peer.proc.args[4], translation.proc.args[4]), (str(engine), str(engine)))
            app = Client(root, peer, translation)
            def wait(predicate, *, waiting_for_exit=False):
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    root.update()
                    if predicate():
                        return
                    if app.status.get().startswith("Runtime error:"):
                        self.fail(app.status.get())
                    # When exit is itself the predicate, a second poll can see
                    # the transition between checks and report a false failure.
                    if not waiting_for_exit and peer.proc.poll() is not None:
                        break
                    time.sleep(.003)
                self.fail(f"Runtime/Tk did not reach checkpoint; status={app.status.get()}, frame={app.frame.get('frame_id')}")
            wait(lambda: app.input and app.frame and "七を選ぶ" in app.transcript.get())
            wait(lambda: app.viewport_size == (app.canvas.winfo_width(), app.canvas.winfo_height()))
            self.assertIn("Choose seven",prompts)
            wait_id = app.input["input_id"]
            app.scroll("moveto", 0)
            wait(lambda: any(n["text"] == "History opening" for n in app.nodes.values()))
            app.scroll("moveto", 1)
            wait(lambda: any(n["text"] == "Choose seven" for n in app.nodes.values())
                 and "七を選ぶ" in app.transcript.get())
            self.assertEqual(app.input["input_id"], wait_id)
            item = next(i for i in app.canvas.find_withtag("displayed")
                        if app.canvas.type(i) == "text" and app.canvas.itemcget(i,"text") == "Choose seven")
            x,y = (round(v)+3 for v in app.canvas.coords(item))
            y -= round(app.canvas.canvasy(0))
            frame_id = app.frame["frame_id"]
            layout_revision = app.frame["layout_revision"]
            scroll_y = round(app.canvas.canvasy(0))
            capture = {"python":sys.version, "tk":root.tk.call("info","patchlevel"),
                       "runtime":peer.proc.args[4], "translation":translation.proc.args[4],
                       "engine_file_sha256":digest, "translated_label":app.transcript.get()}
            if os.name=="nt":
                rgb,w,h=native_capture(app.canvas, evidence/"runtime-button.png")
                button = app.hit_nodes[item]
                red = list(glyph_pixels(app, rgb, w, h, button["node_id"],
                                        lambda r,g,b: r>100 and g<40 and b<40))
                self.assertGreater(len(red),8,"Button fragment must contain red glyph pixels")
                x, y, clicked = red[len(red) // 2]
                green=sum(1 for i in range(0,len(rgb),3) if rgb[i:i+3]==bytes((20,184,82)))
                self.assertEqual(green,25,"5x5 published background bitmap missing from client-surface pixels")
                native_capture(root, evidence/"runtime-window.png")
                capture.update(width=w, height=h, red_pixels=len(red), green_pixels=green,
                               click_rgb=clicked, rgb_sha256=hashlib.sha256(rgb).hexdigest(), frame=frame_id,
                               capture="Win32 GetDC/BitBlt of real reference canvas")
            app.canvas.event_generate("<ButtonPress-1>",x=x,y=y)
            app.canvas.event_generate("<ButtonRelease-1>",x=x,y=y)
            wait(lambda: any(n["text"] == "Selected 7" for n in app.nodes.values()))
            self.assertNotEqual(frame_id, app.frame["frame_id"])
            if os.name == "nt":
                node = next(n for n in app.nodes.values() if n["text"] == "Selected 7")
                rgb,w,h = native_capture(app.canvas, evidence/"runtime-selected.png")
                cyan = list(glyph_pixels(app, rgb, w, h, node["node_id"],
                                         lambda r,g,b: r<40 and g>100 and b>140))
                self.assertGreater(len(cyan),8,"Selected 7 must be painted in the ERB result fragment")
                capture.update(result=node["text"], result_frame=app.frame["frame_id"], result_pixels=len(cyan),
                               result_rgb_sha256=hashlib.sha256(rgb).hexdigest())
            app.request("shutdown")
            wait(lambda: peer.proc.poll() is not None, waiting_for_exit=True)
            self.assertEqual(peer.proc.returncode,0)
            peer.close()
            trace.flush()
            sent = [r["message"] for line in trace_path.read_bytes().splitlines()
                    if (r := json.loads(line))["direction"] == "sent"]
            reads = [m["params"] for m in sent if m["method"] == "asset.read"]
            self.assertEqual([(r["asset_id"], r["offset"]) for r in reads], [("g:19", 0)])
            pointer = {"x":x, "y":y, "scroll_y":scroll_y, "frame_id":frame_id, "layout_revision":layout_revision,
                       "input_id":wait_id, "action":"down", "button":1}
            self.assertEqual([m["params"] for m in sent if m["method"] == "input.pointer"], [pointer])
            app.translate("shutdown",{})
            counts = replay(command, trace_path)
            self.assertGreater(counts["received"], 6)
            capture.update(pointer=pointer, replay=counts)
            (evidence/"runtime-capture.json").write_text(json.dumps(capture, ensure_ascii=False, indent=2),
                                                        encoding="utf-8")


class KeyboardProductTest(unittest.TestCase):
    def launch(self, script, *, config=None, hidden=False):
        import gc
        # Finalize any Tk objects left by earlier test windows on the GUI
        # thread before starting a new pipe reader.
        gc.collect()
        self.window = create_tk_root(self)
        from tools.reference_gui.menus import GameClient

        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        game = Path(tmp.name)
        (game / "CSV").mkdir()
        (game / "ERB").mkdir()
        (game / "ERB/Main.ERB").write_text("@MAIN\n" + script + "\nQUIT\n", encoding="utf-8-sig")
        if config is not None:
            (game / "emuera.config").write_text(config, encoding="utf-8-sig")
        if hidden:
            self.window.withdraw()
        peer = Pipe([sys.executable, "-B", "-S", str(backend_path()), str(game),
                     "--entry", "MAIN", "--jsonl-api", "--jsonl-version", "2"])
        self.addCleanup(peer.close)
        self.app = GameClient(self.window, peer, game=game)
        self.until(lambda: self.app.input and self.app.frame and self.app.menubar)
        self.addCleanup(self.app.request, "shutdown")
        if not hidden:
            self.app.entry.focus_force()
            self.window.update()

    def until(self, check):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.window.update()
            if check():
                return
            time.sleep(.004)
        self.fail(f"Expected input or frame did not arrive: {self.app.input}, {self.app.status.get()}")

    def key(self, keysym):
        for action in ("KeyPress", "KeyRelease"):
            self.app.entry.event_generate(f"<{action}-{keysym}>")
        self.window.update()

    def click_blank(self):
        for action in ("ButtonPress", "ButtonRelease"):
            self.app.canvas.event_generate(f"<{action}-1>", x=self.app.canvas.winfo_width() - 5, y=4)
        self.window.update()

    def text_visible(self, text):
        canvas = self.app.canvas
        return any(canvas.type(item) == "text" and canvas.itemcget(item, "text") == text
                   for item in canvas.find_withtag("displayed"))

    def test_hidden_start_uses_configured_viewport_for_first_erb_query(self):
        config = "ウィンドウ幅:760\nウィンドウ高さ:480\n一行の高さ:19\n"
        self.launch("A=CLIENTWIDTH()\nB=CLIENTHEIGHT()\nPRINTFORML {A}x{B}\nOUTPUTLOG\nINPUTS",
                    config=config, hidden=True)
        log = self.app.game / ".pyemuera/logs/emuera.log"
        self.assertIn("760x461", log.read_text(encoding="utf-16").splitlines())
        self.assertFalse(self.app.last_viewport["focused"])

        self.window.deiconify()
        self.until(lambda: self.app.canvas.winfo_viewable())
        self.window.geometry("760x600")
        self.until(lambda: self.app.last_viewport["height"] != 461)
        self.assertEqual(self.app.last_viewport["height"], self.app.canvas.winfo_height())

    def test_printw_page_keys_and_backlog_click(self):
        self.launch("".join(f"PRINTL row {i}\n" for i in range(80)) + "PRINTW pause\nINPUTS")
        self.until(lambda: self.text_visible("pause") and self.app.canvas.yview()[1] == 1)
        wait = self.app.input["input_id"]
        bottom = self.app.canvas.canvasy(0)
        step = self.app.frame_rows[-1]["height"]
        def page_up():
            self.key("Prior")
            self.until(lambda: self.app.frame.get("scroll_y") == bottom - 10 * step)
            self.assertEqual(self.app.input["input_id"], wait)
        page_up()
        self.key("Next")
        self.until(lambda: self.text_visible("pause") and self.app.frame.get("scroll_y") == bottom)
        page_up()
        self.click_blank()
        self.until(lambda: self.text_visible("pause") and self.app.frame.get("scroll_y") == bottom)
        self.assertEqual(self.app.input["input_id"], wait)
        self.click_blank()
        self.until(lambda: self.app.input and self.app.input["kind"] == "string")

    def test_printw_blank_click_advances_once(self):
        self.launch("PRINTW first\nPRINTW second\nINPUTMOUSEKEY\nPRINTFORML primitive={RESULT:0}\nINPUTS")
        self.until(lambda: self.text_visible("first"))
        self.key("a")
        self.assertEqual(self.app.entry.get(), "a")
        self.click_blank()
        self.until(lambda: self.text_visible("second") and self.app.input and self.app.input["input_id"] == "2")
        self.key("Return")
        self.until(lambda: self.app.input and self.app.input["kind"] == "mousekey")
        self.key("Prior")
        self.until(lambda: self.text_visible("primitive=3") and self.app.input and self.app.input["kind"] == "string")
        self.key("Up")
        self.assertEqual(self.app.entry.get(), "a")

    def test_oneinputs_commits_typed_character_without_return(self):
        self.launch("ONEINPUTS\nPRINTFORML single=%RESULTS%\nTONEINPUTS 20000,\"timeout\",0\n"
                    "PRINTFORML pasted=%RESULTS%\nINPUTS")
        self.key("k")
        self.until(lambda: self.text_visible("single=k") and self.app.input and self.app.input["kind"] == "timed_one_string")
        self.app.entry.insert(0, "東京")
        self.until(lambda: self.text_visible("pasted=東") and self.app.input and self.app.input["kind"] == "string")
        self.assertEqual(self.app.entry.get(), "")

    def test_up_down_restore_selected_history_and_oneinputs_recall(self):
        self.launch("INPUTS\nINPUTS\nONEINPUTS\nPRINTFORML recalled=%RESULTS%\nINPUTS")
        for letter in "abc":
            self.key(letter)
        self.key("Return")
        self.until(lambda: self.app.input and self.app.input["input_id"] == "2")
        self.key("Up")
        self.assertEqual(self.app.entry.get(), "abc")
        self.assertTrue(self.app.entry.selection_present())
        self.key("Down")
        self.assertEqual(self.app.entry.get(), "")
        self.key("Up")
        self.key("Return")
        self.until(lambda: self.app.input and self.app.input["kind"] == "one_string")
        self.key("Up")
        self.until(lambda: self.text_visible("recalled=a") and self.app.input and self.app.input["kind"] == "string")
        self.key("Up")
        self.assertEqual(self.app.entry.get(), "abc")

    def test_clicked_input_value_is_available_in_history(self):
        self.launch('PRINTBUTTON "Choose seven", 7\nINPUT\nPRINTFORML choice={RESULT}\nINPUTS')
        self.until(lambda: self.text_visible("Choose seven"))
        hit = next(r for r in self.app.hover_regions if str(r["value"]) == "7")
        self.app.canvas.event_generate("<ButtonPress-1>", x=hit["x"] + 1,
                                       y=hit["y"] + 1 - int(self.app.canvas.canvasy(0)))
        self.until(lambda: self.text_visible("choice=7") and self.app.input and self.app.input["kind"] == "string")
        self.key("Up")
        self.assertEqual(self.app.entry.get(), "7")


if __name__ == "__main__":
    unittest.main()
