"""G2 fixed wire tests. A real child runs ERB; the deterministic host measures in pixels."""
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", "-S", os.environ.get("PYEMUERA_TEST_PYZ") or str(ROOT/"run_pyemuera.py")]
CAPS = ["viewport","font.measure","input.edit"]


class Peer:
    def __init__(self, case, source, *, ack=True, width=320):
        temp = tempfile.TemporaryDirectory()
        case.addCleanup(temp.cleanup)
        self.game = Path(temp.name)
        if isinstance(source, Path):
            for folder in ("CSV", "ERB"):
                shutil.copytree(source / folder, self.game / folder)
            entry = []
        else:
            (self.game/"CSV").mkdir()
            (self.game/"ERB").mkdir()
            (self.game/"ERB/MAIN.ERB").write_text("@MAIN\n"+source+"\n",encoding="utf-8-sig")
            entry = ["--entry", "MAIN"]
        self.proc = subprocess.Popen([*CLI,str(self.game),*entry,"--jsonl-api","--jsonl-version","2"],
                                     stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        case.addCleanup(self.close)
        self.lines = queue.Queue()
        self.seen = []
        self.auto_ack = ack
        self.width = width
        self.counter = 0
        self.reader = threading.Thread(target=self.read,daemon=True)
        self.reader.start()
        hello = self.until(lambda m:m["type"] == "hello")
        case.assertEqual(hello["protocol"],"pyemuera.jsonl.2")
        self.session, self.epoch = hello["session"], hello["epoch"]

    def read(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(json.loads(line))
        finally:
            self.lines.put(None)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)
        self.reader.join(1)
        for stream in (self.proc.stdin,self.proc.stdout,self.proc.stderr):
            stream.close()

    def send(self, method, params=None, **fields):
        self.counter += 1
        rid = str(self.counter)
        request = dict(protocol="pyemuera.jsonl.2", session=self.session, epoch=self.epoch,
                       id=rid, method=method, params=params or {})
        request.update(fields)
        self.proc.stdin.write((json.dumps(request)+"\n").encode())
        self.proc.stdin.flush()
        return rid

    def until(self, predicate):
        end = time.monotonic()+8
        while True:
            msg = self.lines.get(timeout=max(0,end-time.monotonic()))
            if msg is None:
                raise AssertionError("Unexpected EOF: "+self.proc.stderr.read().decode("utf-8","replace"))
            self.seen.append(msg)
            if msg.get("event") == "state.changed":
                self.epoch = msg["epoch"]
            if msg.get("event") == "host.request":
                op = msg["operation"]
                if op == "font.measure":
                    result = dict(width=len(msg["params"]["text"])*9,height=19,ascent=15,descent=4)
                elif op == "viewport":
                    result = dict(width=self.width,height=120,dpi=96,focused=True)
                elif op == "input.edit":
                    result = {"text":msg["params"]["text"]}
                else:
                    raise AssertionError(op)
                self.send("host.reply", {"request_id":msg["request_id"],"result":result})
            if self.auto_ack and msg.get("event") == "frame.present":
                self.send("frame.ack", {"frame_id":msg["frame_id"]})
            if predicate(msg):
                return msg
            if msg.get("event") == "diagnostic":
                raise AssertionError(msg)

    def call(self, method, params=None, **fields):
        rid = self.send(method,params,**fields)
        return self.until(lambda m:m.get("id") == rid)

    def event(self, name):
        return self.until(lambda m:m.get("event") == name)

    def attach(self):
        return self.call("client.attach", {"host_capabilities":CAPS})

    def right_click(self, wait):
        frame = next(m for m in reversed(self.seen) if m.get("event") == "frame.present")
        return self.call("input.pointer", {
            "input_id": wait["input_id"], "frame_id": frame["frame_id"],
            "layout_revision": frame["layout_revision"],
            "x": 300, "y": 100, "action": "down", "button": 3,
        })


class SessionProcess(unittest.TestCase):
    def test_attach_two_screens_inputs_and_eof(self):
        p = Peer(self,'PRINTBUTTON "決定", 7\nPRINTL\nINPUT\nA = RESULT\nPRINTL next\nINPUT 9\nPRINTFORML done={RESULT}\nQUIT')
        self.assertEqual(p.call("get_state")["result"]["phase"],"detached")
        self.assertEqual(p.call("client.attach")["error"]["code"],"missing_capability")
        self.assertTrue(p.attach()["ok"])
        first = p.event("input.requested")
        self.assertEqual(first["kind"],"integer")
        self.assertEqual(p.call("get_state",epoch="0")["error"]["code"],"stale_epoch")
        frame = [m for m in p.seen if m.get("event")=="frame.present"][-1]
        snap = p.call("display.snapshot",{"snapshot_id":frame["snapshot_id"]})["result"]
        button = next(h for h in snap["hit_regions"] if h["value"]=="7")
        point = dict(input_id=first["input_id"],frame_id=frame["frame_id"],layout_revision="0",
                     x=button["x"],y=button["y"],action="down",button=1)
        self.assertEqual(p.call("input.pointer",point)["error"]["code"],"stale_layout")
        point["layout_revision"] = frame["layout_revision"]
        self.assertTrue(p.call("input.pointer",point)["result"]["accepted"])
        second = p.event("input.requested")
        self.assertNotEqual(second["input_id"],first["input_id"])
        self.assertEqual(p.call("get_variable",{"name":"A"})["result"]["variable"]["value"],"7")
        val = {"type":"integer","value":""}
        self.assertEqual(p.call("input.submit",dict(input_id=first["input_id"],value=val))["error"]["code"],"stale_input")
        self.assertTrue(p.call("input.submit",dict(input_id=second["input_id"],value=val))["ok"])
        self.assertEqual(p.event("session.ended")["reason"],"normal")
        self.assertEqual(p.call("get_variable",{"name":"RESULT"})["result"]["variable"]["value"],"9")
        p.proc.stdin.close()
        self.assertEqual(p.proc.wait(timeout=3),0)
        seq = [int(m["seq"]) for m in p.seen if m["type"]=="event"]
        self.assertEqual(seq,list(range(1,len(seq)+1)))

    def test_click_numeric_buttons_during_string_wait(self):
        # Match the variant's implicit numbered menu, followed by an explicit
        # integer button. An INPUTS command receives text in both cases.
        game = ('PRINTFORML [{34,3}] Select\nINPUTS\nSTR:0 = %RESULTS%\n'
                'PRINTBUTTON "Confirm", 999\nPRINTL\nINPUTS\nSTR:1 = %RESULTS%\n'
                'PRINTBUTTON "Keep spelling", "0034"\nPRINTL\nINPUTS\nQUIT')
        p = Peer(self, game)
        self.assertTrue(p.attach()["ok"])
        for text, button_type in (("34", "integer"), ("999", "integer"), ("0034", "string")):
            wait = p.event("input.requested")
            self.assertEqual(wait["kind"], "string")
            frame = next(m for m in reversed(p.seen) if m.get("event") == "frame.present")
            snap = p.call("display.snapshot", {"snapshot_id": frame["snapshot_id"]})["result"]
            hit = next(h for h in snap["hit_regions"] if h["value"] == text)
            self.assertEqual(hit["value_type"], button_type)
            if text == "34":
                invalid = p.call("input.submit", {"input_id": wait["input_id"],
                                 "value": {"type": "integer", "value": text}})
                self.assertEqual(invalid["error"]["code"], "invalid_input")
            click = p.call("input.pointer", {"input_id": wait["input_id"], "frame_id": frame["frame_id"],
                           "layout_revision": frame["layout_revision"], "x": hit["x"],
                           "y": hit["y"] - frame["scroll_y"], "action": "down", "button": 1})
            self.assertTrue(click.get("result", {}).get("accepted"), click)
        self.assertEqual(p.event("session.ended")["reason"], "normal")
        for name, expected in (("STR:0", "34"), ("STR:1", "999"), ("RESULTS", "0034")):
            got = p.call("get_variable", {"name": name})
            self.assertEqual(got["result"]["variable"]["value"], expected)

    def test_running_query_and_full_frame_window_shutdown(self):
        p = Peer(self,'A = 44\nPRINTL alpha\nAWAIT 250\nPRINTL beta\nAWAIT 0\nPRINTL gamma\nAWAIT 0\nQUIT',ack=False)
        p.attach()
        first = p.event("frame.present")
        self.assertEqual(p.call("get_state")["result"]["phase"],"running")
        self.assertEqual(p.call("get_variable",{"name":"A"})["result"]["variable"]["value"],"44")
        p.event("frame.present")
        snap = p.call("display.snapshot",{"snapshot_id":first["snapshot_id"]})["result"]
        self.assertEqual([n["text"] for n in snap["nodes"]][-1],"alpha")
        self.assertTrue(p.call("shutdown")["ok"])
        self.assertEqual(p.proc.wait(timeout=3),0)

    def test_forced_zero_twait_presents_and_accepts_shutdown(self):
        p = Peer(self, "A=1\nPRINTL BEFORE\nTWAIT 0,1\nA=2\nPRINTL AFTER\nQUIT", ack=False)
        self.assertTrue(p.attach()["ok"])
        frame = p.event("frame.present")
        # The host owns the snapshot until it acknowledges the frame.
        reply = p.call("display.snapshot", {"snapshot_id": frame["snapshot_id"]})
        self.assertTrue(reply["ok"], reply)
        self.assertEqual([n["text"] for n in reply["result"]["nodes"]][-1], "BEFORE")
        ack = p.call("frame.ack", {"frame_id": frame["frame_id"]})
        self.assertTrue(ack["ok"], ack)
        state = p.call("get_state")["result"]
        self.assertEqual(state["phase"], "running")
        self.assertIsNone(state["input"])
        value = p.call("get_variable", {"name": "A"})["result"]["variable"]
        self.assertEqual(value["value"], "1")
        self.assertTrue(p.call("shutdown")["ok"])
        self.assertEqual(p.proc.wait(timeout=3), 0)
        self.assertFalse(any(m.get("event") == "input.requested" for m in p.seen))

    def test_bad_utf8_json_and_oversize_recover(self):
        p = Peer(self,"QUIT")
        for raw,code in ((b"\xff\n","invalid_json"),(b"{\n","invalid_json"),
                         (b"x"*1048576+b"\n","line_too_large")):
            p.proc.stdin.write(raw)
            p.proc.stdin.flush()
            self.assertEqual(p.until(lambda m:m["type"]=="error")["error"]["code"],code)
        p.proc.stdin.close()
        self.assertEqual(p.event("session.ended")["reason"],"eof")
        self.assertEqual(p.proc.wait(timeout=3),0)

    def test_timed_input_and_string_preservation(self):
        p = Peer(self,'TINPUT 400, 23, 0\nA = RESULT\nINPUTS\nQUIT')
        p.attach()
        first = p.event("input.requested")
        self.assertEqual(p.event("input.expired")["input_id"],first["input_id"])
        second = p.event("input.requested")
        self.assertEqual(p.call("get_variable",{"name":"A"})["result"]["variable"]["value"],"23")
        value = "原文 / 007"
        self.assertTrue(p.call("input.submit",{"input_id":second["input_id"],"value":{"type":"string","value":value}})["ok"])
        p.event("session.ended")
        self.assertEqual(p.call("get_variable",{"name":"RESULTS"})["result"]["variable"]["value"],value)

    def test_right_click_matches_native_message_skip_until_value_wait(self):
        fixtures = ROOT / "tests/fixtures/survey-message-skip-host"
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            shutil.copytree(fixtures / "ERB", game / "ERB")
            shutil.copytree(fixtures / "csv", game / "CSV")
            peer = Peer(self, game, width=760)
        shutil.copyfile(fixtures / "emuera.config", peer.game / "emuera.config")
        self.assertTrue(peer.attach()["ok"])
        first = peer.event("input.requested")
        self.assertEqual(first["kind"], "wait")
        self.assertTrue(peer.right_click(first)["result"]["accepted"])
        timed = peer.event("input.requested")
        self.assertEqual(timed["kind"], "timed_string")
        self.assertFalse(peer.right_click(timed)["result"]["accepted"])
        self.assertEqual(peer.event("input.expired")["input_id"], timed["input_id"])
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        expected = (fixtures / "native-right-click.log").read_bytes().decode("utf-16").splitlines()
        actual = (peer.game / ".pyemuera/logs/emuera.log").read_bytes().decode("utf-16").splitlines()
        self.assertEqual(actual, expected)

    def test_escape_skips_wait_and_stops_at_forcewait(self):
        peer = Peer(self, "WAIT\nA=MESSKIP()\nWAIT\nB=MESSKIP()\nFORCEWAIT\nC=MESSKIP()\nQUIT")
        self.assertTrue(peer.attach()["ok"])
        first = peer.event("input.requested")
        response = peer.call("input.key", {"input_id": first["input_id"], "keycode": 27, "down": True})
        self.assertTrue(response["result"]["accepted"])
        forced = peer.event("input.requested")
        for name in ("A", "B"):
            observed = peer.call("get_variable", {"name": name})["result"]["variable"]["value"]
            self.assertEqual(observed, "1")
        release = peer.call("input.submit", {"input_id": forced["input_id"],
                                             "value": {"type": "string", "value": ""}})
        self.assertTrue(release["result"]["accepted"])
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        observed = peer.call("get_variable", {"name": "C"})["result"]["variable"]["value"]
        self.assertEqual(observed, "0")

    def test_translation_entry_runs_without_game(self):
        proc = subprocess.run([*CLI,"--translation-jsonl"],input=b'{"id":"end","method":"shutdown","params":{}}\n',
                              capture_output=True,timeout=5)
        self.assertEqual(proc.returncode,0,proc.stderr)
        records = list(map(json.loads,proc.stdout.splitlines()))
        self.assertEqual(records[0]["protocol"],"pyemuera.translation.1")
        self.assertTrue(next(r for r in records if r.get("id") == "end")["ok"])

    def test_layout_read_before_first_presentation(self):
        p = Peer(self, "REDRAW 0\nPRINTL abcdef\nRESULTS '= HTML_GETPRINTEDSTR()\nINPUT\nQUIT", width=27)
        p.attach()
        p.event("input.requested")
        html = p.call("get_variable", {"name":"RESULTS"})["result"]["variable"]["value"]
        self.assertEqual(html, "<p align='left'><nobr>abc<br>def</nobr></p>")
        self.assertEqual(sum(m.get("event") == "frame.present" for m in p.seen), 1)
        self.assertEqual(sum(m.get("operation") == "viewport" for m in p.seen), 1)

    def test_pop_pending_html_flushes_wrapped_button_without_committing_a_line(self):
        p = Peer(self, "REDRAW 0\nPRINT [2]abc\nRESULTS '= HTML_POPPRINTINGSTR()\n"
                       "RESULTS:1 '= HTML_POPPRINTINGSTR()\nINPUT\nQUIT", width=27)
        p.attach()
        p.event("input.requested")
        def result(index):
            return p.call("get_variable", {"name":f"RESULTS:{index}"})["result"]["variable"]["value"]
        self.assertEqual(result(0), "<button value='2'>[2]</button><br><button value='2'>abc</button>")
        self.assertEqual(result(1), "")
        frame = next(m for m in p.seen if m.get("event") == "frame.present")
        self.assertFalse(any("abc" in n.get("text", "") for n in frame["nodes"]))

    def test_single_line_and_measured_rules_are_readable_from_erb(self):
        p = Peer(self, "REDRAW 0\nPRINT pre\nPRINTSINGLE [2]abcdef\n"
                       "RESULTS '= HTML_GETPRINTEDSTR()\nRESULTS:1 '= GETLINESTR(\"ab\")\n"
                       "CUSTOMDRAWLINE ab\nINPUT\nQUIT", width=27)
        p.attach()
        p.event("input.requested")
        def value(name):
            return p.call("get_variable", {"name":name})["result"]["variable"]["value"]
        self.assertEqual(value("RESULTS:0"), "<p align='left'><nobr><button value='2'>[2]abcdef</button></nobr></p>")
        # Config.WindowX is 760, the native TextRenderer margin is 18/6 px,
        # and the host in this test measures each character at 9 px.
        rule = "ab" * 42
        self.assertEqual(value("RESULTS:1"), rule)
        history = p.call("display.history", {})["result"]["lines"]
        start = history.index("pre")
        self.assertEqual(history[start+1], "[2]abcdef")
        self.assertEqual("".join(history[start+2:]), rule)

    def test_plain_and_explicit_button_boundaries_survive_print_buffer_readback(self):
        p = Peer(self, 'PRINTPLAIN [9]\nPRINTBUTTON "a", 2\nPRINTBUTTON "b", 2\n'
                       'PRINTLC [3]three\nRESULTS \'= HTML_POPPRINTINGSTR()\nINPUT\nQUIT', width=1000)
        p.attach()
        p.event("input.requested")
        value = p.call("get_variable", {"name":"RESULTS"})["result"]["variable"]["value"]
        self.assertTrue(value.startswith("[9]<button value='2'>a</button><button value='2'>b</button>"))
        self.assertIn("<button value='3'>[3]three", value)

    def test_shutdown_with_unread_stdout_pipe(self):
        with subprocess.Popen([*CLI, ".", "--jsonl-api", "--jsonl-version", "2"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                hello = json.loads(proc.stdout.readline())
                def send(method, params):
                    message = dict(protocol=hello["protocol"], session=hello["session"], epoch=hello["epoch"],
                                   method=method, id=method, params=params)
                    proc.stdin.write((json.dumps(message)+"\n").encode("utf-8"))
                    proc.stdin.flush()
                # A missing capability is quoted in the error, filling the real stdout pipe.
                send("client.attach", {"required_capabilities":["x" * 500000]})
                self.assertEqual(proc.stdout.read(1), b"{")
                send("shutdown", {})
                self.assertEqual(proc.wait(timeout=3), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_viewport_patch_history_scroll_and_input_edit(self):
        p = Peer(self, 'REDRAW 0\nREPEAT 48\nPRINTFORML line{COUNT}\nREND\nINPUTS\nQUIT')
        p.attach()
        wait = p.event("input.requested")
        first = next(m for m in p.seen if m.get("event") == "frame.present")
        self.assertLess(len(first["rows"]), 10)
        self.assertGreater(first["scroll_y"], 0)
        self.assertEqual(first["nodes"][-1]["text"], "line47")
        params = {"snapshot_id":first["frame_id"], "limit":4}
        page = p.call("display.history",params)["result"]
        self.assertEqual(page["lines"][1:], ["line0","line1","line2"])
        self.assertEqual(p.call("display.history", dict(params,cursor=page["next_cursor"]))["result"]["lines"][0], "line3")
        p.call("display.subscribe", {"enabled":True, "scroll_y":0})
        p.event("frame.present")
        patch = [m for m in p.seen if m.get("event") == "display.patch"][-1]
        self.assertEqual(patch["base_frame_id"], first["frame_id"])
        self.assertTrue(patch["rows"]["remove"])
        self.assertEqual(patch["nodes"]["upsert"][1]["text"], "line0")
        edit = {"input_id":wait["input_id"], "text":"編集"}
        self.assertEqual(p.call("input.edit",edit)["result"], {"text":"編集"})
        self.assertEqual(p.call("get_state")["result"]["input"]["input_id"], wait["input_id"])

    def test_running_redraw_flush_reuse_clear_and_final_ack(self):
        p = Peer(self, """AWAIT 240
PRINT prefix
PRINTL -visible
REDRAW 0
PRINTL obsolete
CLEARLINE 1
REUSELASTLINE temporary
REDRAW 2
PRINT final
AWAIT 0
PRINTL -done
QUIT""", ack=False)
        p.attach()
        def frame(number):
            def matches(m):
                return m.get("event") == "frame.present" and m["frame_id"] == str(number)
            return next((m for m in p.seen if matches(m)), None) or p.until(matches)
        def read_frame(number):
            f = frame(number)
            return f, p.call("display.snapshot", {"frame_id":f["frame_id"]})["result"]
        def ack(f):
            self.assertTrue(p.call("frame.ack", {"frame_id":f["frame_id"]})["ok"])
        first, empty = read_frame(1)
        self.assertNotIn("prefix", [n["text"] for n in empty["nodes"]])
        ack(first)
        auto, visible = read_frame(2)
        self.assertEqual(visible["nodes"][-1]["text"], "prefix-visible")
        forced = frame(3)
        # Two outstanding frames keep the partial-line AWAIT from overtaking this read.
        visible = p.call("display.history", {"snapshot_id":auto["snapshot_id"]})["result"]
        self.assertEqual(visible["lines"][-1], "prefix-visible")
        snap = p.call("display.snapshot", {"frame_id":forced["frame_id"]})["result"]
        self.assertEqual([n["text"] for n in snap["nodes"]][-2:], ["prefix-visible","temporary"])
        ack(auto)
        partial = frame(4)
        history = p.call("display.history", {"frame_id":partial["frame_id"]})["result"]
        self.assertEqual(history["current"], "final")
        self.assertEqual(history["lines"][-1], "temporary")
        ack(forced)
        final = frame(5)
        self.assertEqual(p.event("session.ended")["reason"], "normal")
        snapshot = p.call("display.snapshot", {"frame_id":final["frame_id"]})["result"]
        texts = [n["text"] for n in snapshot["nodes"]]
        self.assertEqual(texts[-1], "final-done")
        self.assertNotIn("temporary", texts)
        ack(partial)
        ack(final)
        self.assertEqual(p.call("frame.ack", {"frame_id":final["frame_id"]})["error"]["code"], "stale_frame")
        self.assertEqual(p.call("display.snapshot", {"frame_id":partial["frame_id"]})["error"]["code"], "stale_snapshot")

    def test_scoped_reload_preserves_caller_wait_and_reboot_replaces_vm(self):
        p = Peer(self, "A = 55\nINPUT\nCALL TARGET\nINPUT\nQUIT")
        target = p.game/"ERB/TARGET.ERB"
        target.write_text("@TARGET\nB = 11\n", encoding="utf-8-sig")
        p.attach()
        initial = p.event("input.requested")
        invoke = lambda action, **args: p.call("app.invoke", dict(action=action, **args))
        old_epoch = p.epoch
        target.write_text("@TARGET\n#DIM\n", encoding="utf-8-sig")
        failed = invoke("reload_files", paths=["ERB/TARGET.ERB"])
        self.assertFalse(failed["ok"], failed)
        self.assertEqual(p.call("get_state")["result"]["input"], {k:initial[k] for k in ("input_id","kind","default")})
        target.write_text("@TARGET\nB = 22\n", encoding="utf-8-sig")
        main = p.game/"ERB/MAIN.ERB"
        before = main.read_bytes()
        main.write_text("@MAIN\n#DIM\n", encoding="utf-8-sig")
        self.assertTrue(invoke("reload_files", paths=["ERB/TARGET.ERB"])["ok"])
        modal = p.event("input.requested")
        self.assertEqual(modal["kind"],"key_wait")
        self.assertNotEqual(p.epoch,old_epoch)
        self.assertEqual(p.call("get_state",epoch=old_epoch)["error"]["code"],"stale_epoch")
        self.assertTrue(p.call("input.key", dict(input_id=modal["input_id"], keycode=13, down=True))["ok"])
        restored = p.event("input.requested")
        self.assertEqual(restored["kind"],"integer")
        self.assertNotEqual(restored["input_id"], initial["input_id"])
        val = {"type":"integer","value":"3"}
        self.assertEqual(p.call("input.submit",dict(input_id=initial["input_id"],value=val))["error"]["code"],"stale_input")
        self.assertTrue(p.call("input.submit",dict(input_id=restored["input_id"],value=val))["ok"])
        p.event("input.requested")
        self.assertEqual(p.call("get_variable",{"name":"B"})["result"]["variable"]["value"],"22")
        main.write_bytes(before)
        self.assertTrue(invoke("reboot")["ok"])
        p.event("input.requested")
        self.assertEqual(p.call("get_variable",{"name":"B"})["result"]["variable"]["value"],"0")
        self.assertTrue(invoke("exit")["ok"])
        self.assertEqual(p.event("session.ended")["reason"],"app_exit")


if __name__ == "__main__":
    unittest.main()

