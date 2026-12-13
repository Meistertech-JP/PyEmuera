"""Independent runtime and translation CLIs, exercised through their public pipes."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from test_jsonl_v2_process import CLI, Peer, ROOT
from tools.reference_gui.wire import Pipe

FIXTURE = ROOT / "tests/fixtures/translation_runtime"


class RuntimeTranslation(unittest.TestCase):
    def setUp(self):
        work = ROOT / ".work/3.5.0/translation-tests"
        work.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temp.cleanup)
        for ctx in (patch.object(tempfile, "tempdir", temp.name),
                    patch.dict(os.environ, dict(TMP=temp.name, TEMP=temp.name, TMPDIR=temp.name,
                                                PYTHONDONTWRITEBYTECODE="1"))):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.started = threading.Event()
        self.release = threading.Event()
        self.prompts = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path != "/v1/models":
                    self.send_error(404)
                    return
                data = b'{"data":[{"id":"fixture"}]}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["content-length"])))
                text = req["messages"][-1]["content"]
                fixture.prompts.append(text)
                if "Slow" in text:
                    fixture.started.set()
                    fixture.release.wait(8)
                for src, dst in (("Open", "開く"), ("Room", "部屋"), ("Score", "得点")):
                    text = text.replace(src, dst)
                reply = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
                data = json.dumps(reply).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(http.server_close)
        self.addCleanup(thread.join, 1)
        self.addCleanup(http.shutdown)
        self.addCleanup(self.release.set)
        cfg = Path(temp.name) / "profile.json"
        cfg.write_text(json.dumps({"id": "fixed", "transport": "openai_chat", "model": "fixture",
                                   "base_url": f"http://127.0.0.1:{http.server_port}",
                                   "source_lang": "en", "target_lang": "ja"}), encoding="utf-8")
        self.service = Pipe([*CLI, "--translation-jsonl", "--profile", str(cfg)])
        self.addCleanup(self.service.close, grace=0)
        self.assertEqual("pyemuera.translation.1", self.service.receive(5)["protocol"])
        self.events = []
        self.next_id = 0

    def receive(self, predicate):
        deadline = time.monotonic() + 6
        while True:
            record = self.service.receive(max(0, deadline - time.monotonic()))
            self.assertNotEqual("error", record["type"], record)
            self.assertNotEqual("translation.failed", record.get("event"), record)
            self.events.append(record)
            if predicate(record):
                return record

    def call(self, method, **params):
        self.next_id += 1
        self.service.send(dict(method=method, params=params, id=self.next_id))
        return self.receive(lambda r: r.get("id") == self.next_id)["result"]

    def observe(self, game, nodes, **options):
        return self.call("observe", session=game.session, epoch=game.epoch, nodes=nodes,
                         visible=[n["node_id"] for n in nodes], **options)["job_ids"]

    def results(self, ids):
        for job_id in ids:
            def done(record):
                return record.get("job_id") == job_id and record.get("event") == "translation.result"
            if not any(done(m) for m in self.events):
                self.receive(done)
        return [m for m in self.events if m.get("job_id") in ids and m.get("event") == "translation.result"]

    def game(self, route, after="QUIT"):
        game = Peer(self, f"CALL {route}\n{after}")
        for relative in ("CSV/GameBase.csv", "ERB/Routes.ERB"):
            (game.game / relative).write_bytes((FIXTURE / relative).read_bytes())
        game.attach()
        return game

    def test_executed_text_buttons_html_and_user_input(self):
        game = self.game("STRUCTURES", """OUTPUTLOG
SAVEDATA 10, "translation fixture"
STR:2 = changed
LOADDATA 10
QUIT
@EVENTLOAD
B = 1
QUIT""")
        wait = game.event("input.requested")
        self.assertTrue(game.call("host.update", {"width": 960, "height": 720, "dpi": 96})["ok"])
        game.event("frame.present")
        before = game.call("display.snapshot")["result"]
        nodes = before["nodes"]
        jobs = self.observe(game, nodes, stable=True)
        results = self.results(jobs)
        by_source = {m["source_text"]: m for m in results}
        joint = by_source["Open/Mira/17"]
        self.assertGreaterEqual(len(joint["source_refs"]), 2)
        self.assertEqual("開く/Mira/17", joint["translated_text"])
        buttons = [(n["text"], n["value_type"], n["value"]) for n in nodes if n["type"] == "button"]
        self.assertEqual([("Open", "integer", "7"), ("Room", "string", "7"),
                          ("[1] Room", "integer", "1")], buttons)
        self.assertEqual("text", next(n for n in nodes if n.get("text") == "[2] Room")["type"])
        for label in ("Open", "Room", "[1] Room", "[2] Room", "Score  12/30 ■■□□", "Room heading", "Open Room"):
            self.assertIn(label, by_source)
            self.assertNotEqual(label, by_source[label]["translated_text"])
        self.assertNotIn("┌──7──┐", by_source)
        self.assertEqual("title", by_source["Open Room"]["overlays"][0]["field"])
        self.assertIn("得点  12/30 ■■□□", {m["translated_text"] for m in results})
        self.assertTrue(next(n for n in nodes if n.get("text") == "Room heading")["style"]["bold"])
        self.assertEqual(before, game.call("display.snapshot")["result"])
        original_html = game.call("get_variable", {"name": "STR"})["result"]["variable"]["value"]
        self.assertIn("title='Open Room'", original_html)
        self.assertIn("┌──7──┐", original_html)
        for prompt, typed in enumerate(("go n", "ミラ007", "")):
            if prompt:
                wait = game.event("input.requested")
            self.assertTrue(game.call("input.submit", {"input_id": wait["input_id"],
                                "value": {"type": "string", "value": typed}})["ok"])
        self.assertEqual("normal", game.event("session.ended")["reason"])
        for name, expected in (("STR:1", "go n"), ("STR:2", "ミラ007"), ("RESULTS", ""),
                               ("STR:3", original_html)):
            self.assertEqual(expected, game.call("get_variable", {"name": name})["result"]["variable"]["value"])
        self.assertEqual("1", game.call("get_variable", {"name": "B"})["result"]["variable"]["value"])
        log = (game.game / ".pyemuera/logs/emuera.log").read_text(encoding="utf-16")
        self.assertIn("Open/Mira/17", log)
        self.assertNotIn("開く/Mira/17", log)
        self.assertTrue(self.call("shutdown")["closed"])
        self.assertEqual(0, self.service.proc.wait(timeout=3))

    def test_page_wait_and_timed_default_while_http_is_still_blocked(self):
        game = self.game("PAGES")
        page = game.event("input.requested")
        self.assertEqual("wait", page["kind"])
        old = [n for n in game.call("display.snapshot")["result"]["nodes"] if n.get("text") == "Slow page"]
        job, = self.observe(game, old, stable="printw")
        self.assertTrue(self.started.wait(3))
        key = {"keycode": 13, "down": True}
        self.assertTrue(game.call("input.key", dict(key, input_id=page["input_id"]))["ok"])
        second = game.event("input.requested")
        self.assertEqual("wait", second["kind"])
        self.assertNotEqual(page["input_id"], second["input_id"])
        rows = game.call("display.snapshot")["result"]["nodes"]
        next_page = [n for n in rows if n.get("text") == "Open next page"]
        queued, = self.observe(game, next_page, stable="printw")
        self.assertTrue(game.call("input.key", dict(key, input_id=second["input_id"]))["ok"])
        timed = game.event("input.requested")
        self.assertEqual("17", timed["default"])
        current = game.call("display.snapshot")["result"]["nodes"]
        deleted = sorted({n["node_id"] for n in old + next_page} - {n["node_id"] for n in current})
        new = self.observe(game, current, stable="timed", deleted=deleted)
        cancelled = {m["job_id"] for m in self.events if m.get("event") == "translation.cancelled"}
        self.assertEqual({job, queued}, cancelled)
        self.assertEqual(timed["input_id"], game.event("input.expired")["input_id"])
        self.assertEqual("normal", game.event("session.ended")["reason"])
        self.assertEqual("17", game.call("get_variable", {"name": "A"})["result"]["variable"]["value"])
        self.release.set()
        self.assertIn("開く timed page", [m["translated_text"] for m in self.results(new)])
        self.assertFalse(any(m.get("event") == "translation.result" and m["job_id"] in cancelled for m in self.events))
        self.assertTrue(self.call("shutdown")["closed"])
        self.assertEqual(0, self.service.proc.wait(timeout=3))

    def test_timed_choice_accepts_input_while_translation_is_running(self):
        self.assertTrue(self.call("probe"))
        game = self.game("PAGES")
        first = game.event("input.requested")
        old = [n for n in game.call("display.snapshot")["result"]["nodes"] if n.get("text") == "Slow page"]
        self.observe(game, old, stable="printw")
        self.assertTrue(self.started.wait(3))
        key = {"keycode": 13, "down": True}
        self.assertTrue(game.call("input.key", dict(key, input_id=first["input_id"]))["ok"])
        next_page = game.event("input.requested")
        self.assertTrue(game.call("input.key", dict(key, input_id=next_page["input_id"]))["ok"])
        timed = game.event("input.requested")
        value = {"type": "integer", "value": "23"}
        self.assertTrue(game.call("input.submit", {"input_id": timed["input_id"], "value": value})["ok"])
        self.assertEqual("normal", game.event("session.ended")["reason"])
        self.assertEqual("23", game.call("get_variable", {"name": "A"})["result"]["variable"]["value"])
        self.assertTrue(self.call("shutdown")["closed"])
        self.assertEqual(0, self.service.proc.wait(timeout=3))
