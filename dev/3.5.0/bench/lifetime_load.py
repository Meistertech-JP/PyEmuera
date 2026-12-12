"""Generated ERB workload and loopback translation responder for lifetime.py."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import struct
import threading
import weakref
import zlib

SOURCE = """@SYSTEM_TITLE
REDRAW 0
A = GCREATE(19,320,180)
A = CBGSETG(19,48,-40,1)
A = CBGSETSPRITE("badge",8,-10,-1)
B = 0
REPEAT 100000
    REDRAW 0
    IF COUNT % 5 == 0
        CLEARLINE 20
    ENDIF
    A = GCLEAR(19,0xFF140000 + B)
    PRINTFORML Voyage {B}
    REDRAW 1
    INPUT
    B = RESULT
REND
QUIT
"""


def create_game(game):
    for folder in ("ERB", "CSV", "resources"):
        (game / folder).mkdir(parents=True)
    (game / "ERB/Main.ERB").write_text(SOURCE, encoding="utf-8-sig")
    (game / "resources/badge.csv").write_text("badge,badge.png\n", encoding="utf-8-sig")

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 24, 24, 8, 6, 0, 0, 0)
    rows = (b"\0" + b"\x20\x80\xca\xff"*24)*24
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    (game / "resources/badge.png").write_bytes(png)


class Responder(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = message["messages"][-1]["content"].replace("Voyage", "航海")
        body = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": text}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def responder(path):
    with HTTPServer(("127.0.0.1", 0), Responder) as server:
        profile = dict(id="test", model="fixture", transport="openai_chat", source_lang="en",
                       target_lang="ja", base_url=f"http://127.0.0.1:{server.server_port}")
        path.write_text(json.dumps(profile), encoding="utf-8")
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield path
        finally:
            server.shutdown()
            thread.join(2)


def translated(app, number):
    def ready():
        return (app.input and app.input["kind"] == "integer" and not app.frames and
                f"航海 {number}" in app.transcript.get().splitlines())
    app.wait(ready, f"translation {number}")
    dynamic = [image for image in app.pictures.images.values() if image.width() == 320]
    if len(dynamic) != 1 or dynamic[0].get(0, 0) != (20, number // 256, number % 256):
        raise AssertionError(f"Wrong Tk image at input {number}")
    if not (app.photo_cache.items and app.asset_cache.items):
        raise AssertionError("No file-backed cache activity")
    if not all(unit.is_current(app.nodes) for unit in app.translated.values()):
        raise AssertionError("Stale overlay")


def send(app, number):
    app.entry_text.set(str(number))
    app.submit()
    translated(app, number)


def cycle_pane(app):
    wait = app.input["input_id"]
    app.entry_text.set("27")
    transcript = app.transcript.get()
    if not transcript or not app.translated:
        raise AssertionError("Empty transcript")
    refs = []
    for detached in (True, False):
        widget = app.translation_text_widget
        refs.append(weakref.ref(widget))
        app.toggle_detached()
        app.wait(lambda: app.translation_text_widget.winfo_ismapped() and not app.frames
                 and app.viewport_job is None and app.viewport_size == (
                     app.canvas.winfo_width(), app.canvas.winfo_height()), "move view")
        if (app.translation_detached != detached or widget.winfo_exists() or app.entry_text.get() != "27"
                or app.input["input_id"] != wait or app.translation_text_widget.get("1.0", "end-1c") != transcript):
            raise AssertionError(("Pane lifetime or wait changed", wait, app.input["input_id"],
                                  detached, app.translation_detached, app.entry_text.get(),
                                  transcript, app.transcript.get(), app.viewport_size))
    app.entry_text.set("")
    app.counts["round_trips"] += 1
    return refs


def settings(app, scope, *, reboot=False):
    app.settings(scope)
    app.wait(lambda: app.settings_window and app.settings_window.winfo_ismapped(), scope)
    dialog = app.settings_window
    if len(dialog.fields) != (64 if scope == "main" else 7):
        raise AssertionError((scope, len(dialog.fields)))
    dialog.buttons["reboot" if reboot else "cancel"].invoke()
    app.wait(lambda: app.settings_window is None and not dialog.winfo_exists(), "dismiss")
    app.counts[scope + "_dialogs"] += 1
    return weakref.ref(dialog)


def dialogs(app):
    refs = []
    app.open_debug()
    app.wait(lambda: app.debug_window and not app.debug_window.busy and not app.pending, "debug open")
    for _ in range(4):
        refs.extend(cycle_pane(app))
        refs.append(settings(app, "main"))
        refs.append(settings(app, "debug"))
    app.debug_window.close()
    app.wait(lambda: app.debug_window is None and not app.pending, "debug close")
    return refs


def reload_and_reboot(app, number):
    wait, epoch = app.input["input_id"], app.epoch
    # Same request as the menu after confirmation. No system dialog or keyboard.
    app.rpc("app.invoke", {"action": "reload_all"})
    app.wait(lambda: app.epoch != epoch and app.input and app.input["kind"] == "key_wait"
             and not app.frames, "reload confirmation")
    app.submit(value={"type": "string", "value": ""})
    app.wait(lambda: app.input and app.input["kind"] == "integer" and app.input["input_id"] != wait
             and not app.frames, "restored input")
    app.counts["reloads"] += 1
    send(app, number)
    epoch = app.epoch
    settings(app, "main", reboot=True)
    app.wait(lambda: app.epoch != epoch, "new epoch")
    translated(app, 0)
    if app.transcript.get().count("航海") != 1 or any(app.input_history):
        raise AssertionError("Old history survived reboot")
    app.counts["reboots"] += 1
