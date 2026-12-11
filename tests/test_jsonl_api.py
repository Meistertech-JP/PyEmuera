from __future__ import annotations
import io, json, shutil, tempfile, threading, time, unittest
from pathlib import Path
from pyemuera.cli import parser
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.jsonl_api import JsonlSession, PROTOCOL_VERSION
from pyemuera.program import Program
from pyemuera.runtime import VM

def game(source, chara=False):
    root = Path(tempfile.mkdtemp())
    (root / "ERB").mkdir(); (root / "CSV").mkdir()
    (root / "ERB" / "Main.ERB").write_text(source, encoding="utf-8", newline=chr(10))
    (root / "CSV" / "ABL.csv").write_text("0,skill"+chr(10), encoding="utf-8")
    if chara:
        (root / "CSV" / "Chara0.csv").write_text("名前,Tester"+chr(10), encoding="utf-8")
    return root

class JsonlApi(unittest.TestCase):
    def options(self, root):
        return parser().parse_args([str(root), "--jsonl-api", "--no-wait", "--seed", "1", "--entry", "MAIN"])
    def session(self, source, *, chara=False, interrupts=None):
        root = game(source, chara=chara)
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        stdin = io.StringIO()
        stdin.close = lambda: None
        session = JsonlSession(self.options(root), stdin=stdin, stdout=io.StringIO(), interrupts=interrupts)
        self.addCleanup(session._shutdown)
        return session
    def session_with_await(self, source):
        """A session where AWAIT really sleeps, holding the running phase."""
        root = game(source)
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        stdin = io.StringIO()
        stdin.close = lambda: None
        options = parser().parse_args([str(root), "--jsonl-api", "--seed", "1", "--entry", "MAIN"])
        session = JsonlSession(options, stdin=stdin, stdout=io.StringIO())
        self.addCleanup(session._shutdown)
        return session
    def messages(self, session):
        return [json.loads(line) for line in session.stdout.getvalue().splitlines() if line]
    def request(self, session, method, params=None, ok=True):
        body = {"protocol": PROTOCOL_VERSION, "session": session.session_id, "id": method, "method": method, "params": params or {}}
        session._handle_line(json.dumps(body, ensure_ascii=False))
        message = self.messages(session)[-1]
        self.assertEqual(message.get("ok"), ok, message)
        return message

    def test_normal_path(self):
        source = "@MAIN" + chr(10) + "PRINTBUTTON " + chr(34) + "Go" + chr(34) + ", 7" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "INPUTS" + chr(10) + "STR '= RESULTS" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)

        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        self.assertEqual(state["protocol"], PROTOCOL_VERSION)
        self.assertIsNone(state.get("error"), state)
        self.assertEqual(state["phase"], "input")
        choices = self.request(session, "get_choices")["result"]["choices"]
        self.assertEqual(choices[0]["id"], "choice-1")
        self.assertEqual(choices[0]["label"], "Go")
        self.assertEqual(choices[0]["value"]["value"], "7")
        session.ready.clear()
        menu = self.request(session, "input", {"revision": state["revision"], "value": {"type": "integer", "value": 7}})["result"]
        self.assertEqual(menu["choices"], [])
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 7)
        raw = "ja" + chr(0x65e5) + chr(10) + "next"
        number = self.request(session, "get_variable", {"name": "A"})["result"]["variable"]
        self.assertEqual(number["value"], "7")
        current = self.request(session, "get_state")["result"]
        self.assertEqual(current["choices"], [])
        session.ready.clear()
        done = self.request(session, "input", {"revision": current["revision"], "value": {"type": "string", "value": raw}})["result"]
        self.assertEqual(done["choices"], [])
        self.assertTrue(session.ready.wait(2))
        text = self.request(session, "get_variable", {"name": "STR"})["result"]["variable"]
        final = self.request(session, "get_state")["result"]
        self.assertIsNone(final.get("error"), final)
        self.assertEqual(final["phase"], "exited")
        self.assertEqual(final["choices"], [])
        number = self.request(session, "get_variable", {"name": "A"})["result"]["variable"]
        self.assertEqual(number["type"], "integer")
        self.assertEqual(number["value"], "7")
        self.assertEqual(text["value"], raw)

    def test_stale_invalid_and_closed(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        self.assertEqual(state["phase"], "input")
        stale = self.request(session, "input", {"revision": state["revision"] - 1, "value": {"type": "integer", "value": 1}}, ok=False)
        self.assertEqual(stale["error"]["code"], "stale_revision")
        invalid = self.request(session, "input", {"revision": state["revision"], "value": {"type": "string", "value": "x"}}, ok=False)
        self.assertEqual(invalid["error"]["code"], "invalid_input")
        menu = self.request(session, "input", {"revision": state["revision"], "value": {"type": "integer", "value": 0}})["result"]
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        done = self.request(session, "get_state")["result"]
        self.assertEqual(done["phase"], "exited")
        closed = self.request(session, "input", {"revision": done["revision"], "value": {"type": "integer", "value": 4}}, ok=False)
        self.assertEqual(closed["error"]["code"], "session_closed")

    def test_shutdown_during_input_wait_does_not_report_input_eof(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))

        reply = self.request(session, "shutdown")

        self.assertEqual(reply["result"]["phase"], "closed")
        self.assertIsNone(reply["result"]["error"])
        self.assertEqual(session.phase, "closed")
        self.assertIsNone(session.error)
        messages = self.messages(session)
        self.assertEqual(messages[-1]["id"], "shutdown")
        self.assertFalse(any(item.get("event") == "eof" for item in messages))
        self.assertFalse(any(
            item.get("event") == "session"
            and (item.get("error") or {}).get("code") == "E_INPUT_EOF"
            for item in messages
        ))
        self.assertFalse(session.worker.is_alive())

    def test_forced_zero_twait_accepts_shutdown_without_erb_input(self):
        session = self.session_with_await("@MAIN\nINPUT\nA=1\nTWAIT 0,1\nA=2\nQUIT\n")
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        self.request(session, "input", {
            "revision": state["revision"], "value": {"type": "integer", "value": 0},
        })
        session.worker.join(0.2)
        self.assertTrue(session.worker.is_alive())
        value = self.request(session, "get_variable", {"name": "A"})["result"]["variable"]
        self.assertEqual(value["value"], "1")
        state = self.request(session, "get_state")["result"]
        reply = self.request(session, "input", {"revision": state["revision"]}, ok=False)
        self.assertEqual(reply["error"]["code"], "not_waiting")
        reply = self.request(session, "shutdown")
        self.assertEqual(reply["result"]["phase"], "closed")
        self.assertIsNone(reply["result"]["error"])
        self.assertFalse(session.worker.is_alive())
        self.assertEqual(session.vm.get("A"), 1)

    def test_shutdown_preserves_preexisting_game_error(self):
        session = self.session("@MAIN" + chr(10) + "QUIT" + chr(10))
        session.options.game = str(Path(session.options.game) / "missing-game")
        session._start()
        self.assertEqual(session.phase, "error")
        original_error = dict(session.error)
        self.assertEqual(original_error["code"], "E_PATH")

        reply = self.request(session, "shutdown")

        self.assertEqual(reply["result"]["phase"], "closed")
        self.assertEqual(reply["result"]["error"], original_error)
        self.assertEqual(session.error, original_error)
        session_events = [item for item in self.messages(session) if item.get("event") == "session"]
        self.assertEqual(len(session_events), 1)
        self.assertEqual(session_events[0]["error"]["code"], "E_PATH")
        self.assertFalse(any(
            (item.get("error") or {}).get("code") == "E_INPUT_EOF"
            for item in self.messages(session)
        ))

    def test_shutdown_after_host_interrupt_preserves_interrupt(self):
        class Observed:
            def __init__(self):
                self.received = {"signal": "SIGINT", "number": 2}

        session = self.session(
            "@MAIN" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10),
            interrupts=Observed(),
        )
        session._start()
        self.assertTrue(session.ready.wait(2))
        session._check_interrupt()

        reply = self.request(session, "shutdown", ok=False)

        self.assertEqual(reply["error"]["code"], "interrupted")
        self.assertEqual(session.phase, "error")
        self.assertEqual(session.error["code"], "E_INTERRUPTED")
        events = [item for item in self.messages(session) if item.get("event") == "interrupt"]
        self.assertEqual(len(events), 1)
        self.assertFalse(any(
            (item.get("error") or {}).get("code") == "E_INPUT_EOF"
            for item in self.messages(session)
        ))

    def test_foreign_session_cannot_consume_wait_at_same_revision(self):
        source = "@MAIN\nINPUT\nA = RESULT\nQUIT\n"
        first, second = self.session(source), self.session(source)
        for session in (first, second):
            session._start()
            self.addCleanup(self.request, session, "shutdown")
            self.assertTrue(session.ready.wait(2))
        self.assertNotEqual(first.session_id, second.session_id)
        before = self.request(first, "get_state")["result"]
        other = self.request(second, "get_state")["result"]
        self.assertEqual(before["revision"], other["revision"])
        params = {"revision": before["revision"], "value": {"type": "integer", "value": "45"}}
        first._handle_line(json.dumps({
            "protocol": PROTOCOL_VERSION, "session": second.session_id,
            "id": "foreign", "method": "input", "params": params,
        }))
        response = self.messages(first)[-1]
        self.assertEqual(response["id"], "foreign")
        self.assertFalse(response["ok"])
        self.assertEqual(response["error"]["code"], "unknown_session")
        self.assertEqual(self.request(first, "get_state")["result"], before)
        self.request(first, "input", params)
        first.worker.join(2)
        self.assertFalse(first.worker.is_alive())
        self.assertEqual(self.request(first, "get_variable", {"name": "A"})["result"]["variable"]["value"], "45")
        self.assertEqual(self.request(second, "get_state")["result"], other)

    def test_same_revision_input_accepted_once(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "INPUT" + chr(10) + "B = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        first = self.request(session, "input", {"revision": state["revision"], "value": {"type": "integer", "value": 3}})
        self.assertTrue(first["ok"])
        second = self.request(session, "input", {"revision": state["revision"], "value": {"type": "integer", "value": 9}}, ok=False)
        self.assertEqual(second["error"]["code"], "not_waiting")
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 3)
        current = self.request(session, "get_state")["result"]
        self.assertEqual(current["phase"], "input")
        late = self.request(session, "input", {"revision": state["revision"], "value": {"type": "integer", "value": 9}}, ok=False)
        self.assertEqual(late["error"]["code"], "stale_revision")
        self.request(session, "input", {"revision": current["revision"], "value": {"type": "integer", "value": 9}})
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("B"), 9)

    def test_input_wait_event_reports_current_kind(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "INPUTS" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        messages = self.messages(session)
        first_wait = [m for m in messages if m.get("event") == "input_wait"][-1]
        self.assertEqual(first_wait["input"]["kind"], "integer")
        self.request(session, "input", {"revision": first_wait["revision"], "value": {"type": "integer", "value": 1}})
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        messages = self.messages(session)
        second_wait = [m for m in messages if m.get("event") == "input_wait"][-1]
        self.assertEqual(second_wait["input"]["kind"], "string")

    def test_eof_closes_session_and_reports_terminal_phase(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        session._finish_eof()
        messages = self.messages(session)
        eof_event = messages[-1]
        self.assertEqual(eof_event.get("event"), "eof")
        self.assertIn(eof_event["phase"], {"exited", "closed"})
        self.assertNotEqual(eof_event["phase"], "input")
        state = self.request(session, "get_state")["result"]
        self.assertIn(state["phase"], {"exited", "closed"})

    def test_eof_process_status_reflects_game_result(self):
        from pyemuera.jsonl_api import serve

        for command, expected in (("INPUT", 1), ("QUIT", 0)):
            with self.subTest(command=command):
                root = game(f"@MAIN\n{command}\nQUIT\n")
                self.addCleanup(shutil.rmtree, root)
                output = io.StringIO()
                code = serve(self.options(root), stdin=io.StringIO(""), stdout=output)
                final = json.loads(output.getvalue().splitlines()[-1])
                self.assertEqual(final["event"], "eof")
                self.assertEqual(code, expected)
                if expected:
                    self.assertEqual(final["error"]["code"], "E_INPUT_EOF")

    def test_immediate_input_at_event_is_accepted(self):
        """Audit P1: input_wait event must pre-arm the acceptance queue."""
        import io as _io
        class EventProbe(_io.StringIO):
            def __init__(self):
                super().__init__()
                self.session = None
                self.probe_result = None
            def write(self, text):
                result = super().write(text)
                if (self.probe_result is None
                        and '"event":"input_wait"' in text):
                    s = self.session
                    try:
                        s._submit_input({
                            "revision": s.revision,
                            "value": {"type": "integer", "value": 42},
                        })
                        self.probe_result = {"accepted": True}
                    except Exception as exc:
                        self.probe_result = {"accepted": False, "error": str(exc)}
                return result

        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        root = game(source)
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        stdout = EventProbe()
        stdin = _io.StringIO()
        stdin.close = lambda: None
        session = JsonlSession(
            self.options(root), stdin=stdin, stdout=stdout
        )
        stdout.session = session
        session._start()
        self.assertTrue(session.ready.wait(2))
        self.assertIsNotNone(stdout.probe_result)
        self.assertTrue(stdout.probe_result["accepted"], stdout.probe_result)
        for _ in range(50):
            if session.phase == "exited":
                break
            time.sleep(0.1)
        self.assertEqual(session.phase, "exited")

    def test_int64_values_roundtrip_as_decimal_strings(self):
        """Audit P1: JavaScript-safe int64 representation."""
        values = [
            0, -1,
            9007199254740991, 9007199254740992, 9007199254740993,
            9223372036854775807, -9223372036854775808,
        ]
        for value in values:
            with self.subTest(value=value):
                source = ("@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10)
                          + "QUIT" + chr(10))
                session = self.session(source)
                session._start()
                self.assertTrue(session.ready.wait(2))
                state = self.request(session, "get_state")["result"]
                reply = self.request(session, "input", {
                    "revision": state["revision"],
                    "value": {"type": "integer", "value": str(value)},
                })
                self.assertTrue(reply["ok"])
                for _ in range(50):
                    if session.phase == "exited":
                        break
                    time.sleep(0.1)
                self.assertEqual(session.phase, "exited")
            var = self.request(session, "get_variable", {"name": "A"})["result"]["variable"]
            self.assertEqual(var["type"], "integer")
            self.assertEqual(var["value"], str(value))
            self.assertEqual(int(var["value"]), value)

    def test_int64_input_accepts_json_number_and_string(self):
        """Integer input accepts both JSON numbers and decimal strings."""
        source = ("@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10)
                  + "INPUT" + chr(10) + "B = RESULT" + chr(10) + "QUIT" + chr(10))
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        num = self.request(session, "input", {
            "revision": state["revision"],
            "value": {"type": "integer", "value": 9007199254740993},
        })
        self.assertTrue(num["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 9007199254740993)
        state = self.request(session, "get_state")["result"]
        text = self.request(session, "input", {
            "revision": state["revision"],
            "value": {"type": "integer", "value": "-9223372036854775808"},
        })
        self.assertTrue(text["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("B"), -9223372036854775808)

    def test_stdout_is_only_json(self):
        source = "@MAIN" + chr(10) + "PRINTL visible" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session.serve()
        for line in session.stdout.getvalue().splitlines():
            self.assertTrue(line.startswith("{"))
            json.loads(line)
        pass  # JSON-only stdout is the core assertion

    def test_reads_do_not_change_session(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        before = self._observation(session)
        for _ in range(3):
            self.request(session, "get_state")
            self.request(session, "get_choices")
            self.request(session, "get_variable", {"name": "A:0"})
            self.request(session, "resume")
        self.assertEqual(before, self._observation(session))
        self.assertEqual(session.phase, "input")
        before_rng = session.vm.rng.getstate()
        rejected = self.request(session, "get_variable", {"name": "A:(RAND:100)"}, ok=False)
        self.assertEqual(rejected["error"]["code"], "invalid_variable")
        self.assertEqual(session.vm.rng.getstate(), before_rng)

    def test_choice_id_uses_the_current_revision(self):
        source = "@MAIN" + chr(10) + "PRINTBUTTON " + chr(34) + "Go" + chr(34) + ", 7" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        choice = state["choices"][0]
        self.assertEqual(choice["id"], "choice-1")
        self.assertEqual(choice["revision"], state["revision"])
        stale = self.request(session, "input", {"revision": state["revision"] - 1, "choice": choice["id"]}, ok=False)
        self.assertEqual(stale["error"]["code"], "stale_revision")
        self.assertEqual(session.vm.get("A"), 0)
        accepted = self.request(session, "input", {"revision": choice["revision"], "choice": choice["id"]})
        self.assertTrue(accepted["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 7)

    def test_range_requires_an_explicit_window(self):
        source = "@MAIN" + chr(10) + "A:2 = 9" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        missing = self.request(session, "get_range", {"name": "A", "offset": 0}, ok=False)
        self.assertEqual(missing["error"]["code"], "invalid_variable")
        bounded = self.request(session, "get_range", {"name": "A", "offset": 1, "count": 3})["result"]["range"]
        self.assertEqual(bounded["offset"], 1)
        self.assertEqual(bounded["count"], 3)
        self.assertEqual(bounded["values"], ["0", "9", "0"])
        too_wide = self.request(session, "get_range", {"name": "A", "offset": 0, "count": 101}, ok=False)
        self.assertEqual(too_wide["error"]["code"], "invalid_variable")
        null_offset = self.request(session, "get_range", {"name": "A", "offset": None, "count": 1}, ok=False)
        self.assertEqual(null_offset["error"]["code"], "invalid_variable")
        missing_offset = self.request(session, "get_range", {"name": "A", "count": 1}, ok=False)
        self.assertEqual(missing_offset["error"]["code"], "invalid_variable")
        clipped = self.request(session, "get_range", {"name": "a", "offset": 999, "count": 2})
        self.assertEqual(clipped["result"]["range"], {
            "name": "a", "type": "integer", "dimensions": [1000],
            "offset": 999, "count": 1, "values": ["0"],
        })

    def test_range_rejects_ambiguous_arrays(self):
        source = "@MAIN" + chr(10) + "ADDCHARA 0" + chr(10) + "TARGET = 0" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source, chara=True)
        session._start()
        self.assertTrue(session.ready.wait(2))
        from pyemuera.data import Ref
        session.vm.frames[-1].scope["LINK"] = Ref(session.vm.lookup("A"), (0,))
        for name in ("ABL", "TARGET", "target", "AsSi", "RAND", "CHARANUM", "LINK", "link"):
            with self.subTest(name=name):
                failed = self.request(session, "get_range", {"name": name, "offset": 0, "count": 1}, ok=False)
                self.assertEqual(failed["error"]["code"], "invalid_variable")

    def test_expired_submit_does_not_reach_the_next_wait(self):
        first = self._wait_for_deadline()
        initial = first.revision
        rejected = self.request(first, "input", {"revision": first.revision, "value": {"type": "integer", "value": 4}}, ok=False)
        self.assertEqual(rejected["error"]["code"], "not_waiting")
        # The expired wait resolves silently (the dedicated timed-expiry
        # test observes the running window); here the next published wait
        # must be fresh, and the rejected value must never reach it.
        first.ready.clear()
        self.assertTrue(first.ready.wait(2))
        self.assertEqual(first.phase, "input")
        self.assertEqual(first.revision, initial + 1)
        self.assertNotEqual(first.vm.get("A"), 4)
        accepted = self.request(first, "input", {"revision": first.revision, "value": {"type": "integer", "value": 6}})
        self.assertTrue(accepted["ok"])
        first.ready.clear()
        self.assertTrue(first.ready.wait(2))
        self.assertEqual(first.vm.get("A"), 0)
        self.assertEqual(first.vm.get("B"), 6)

    def test_timed_input_expiry_reports_running_until_the_next_state(self):
        source = ("@MAIN" + chr(10) + "TINPUT 40, 7, 0" + chr(10)
                  + "A = RESULT" + chr(10) + "AWAIT 800" + chr(10)
                  + "QUIT" + chr(10))
        session = self.session_with_await(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        wait = self.request(session, "get_state")["result"]
        self.assertEqual(wait["input"]["kind"], "timed_integer")
        deadline = time.monotonic() + 2
        while session.phase != "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(session.phase, "running")
        during = self.request(session, "get_state")["result"]
        self.assertEqual(during["phase"], "running")
        self.assertEqual(during["revision"], wait["revision"])
        self.assertNotIn("input", during)
        session.ready.clear()
        self.assertTrue(session.ready.wait(3))
        final = self.request(session, "get_state")["result"]
        self.assertEqual(final["phase"], "exited")
        self.assertTrue(session.vm.console.last_timeout)
        result = self.request(session, "get_variable", {"name": "A"})["result"]["variable"]
        self.assertEqual(result["value"], "7")

    def test_result_envelope_uses_the_snapshot_revision(self):
        session = self.session("@MAIN" + chr(10) + "QUIT" + chr(10))
        session.revision = 7
        session._succeed("probe", {
            "protocol": PROTOCOL_VERSION,
            "session": session.session_id,
            "revision": 3,
            "phase": "running",
        })
        message = self.messages(session)[-1]
        self.assertEqual(message["type"], "result")
        self.assertEqual(message["id"], "probe")
        self.assertEqual(message["revision"], 3)
        self.assertEqual(message["result"]["revision"], 3)
        self.assertEqual(session.revision, 7)

    def test_result_envelope_matches_the_state_snapshot_under_load(self):
        from concurrent.futures import ThreadPoolExecutor
        import sys

        waits = 40
        lines = ["@MAIN"]
        for number in range(waits):
            lines.append(f'PRINTBUTTON "Choice {number}", {number}')
            lines.append("PRINTL")
            lines.append("INPUT")
            lines.append("AWAIT 1")
        lines.append("QUIT")
        session = self.session_with_await(chr(10).join(lines) + chr(10))
        session._start()
        self.assertTrue(session.ready.wait(2))

        def drive():
            reads = 0
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                snapshot = session._snapshot()
                if snapshot["phase"] == "exited":
                    return
                if snapshot["phase"] == "input":
                    body = {
                        "protocol": PROTOCOL_VERSION,
                        "session": session.session_id,
                        "id": "d" + str(snapshot["revision"]),
                        "method": "input",
                        "params": {
                            "revision": snapshot["revision"],
                            "value": {"type": "integer", "value": 1},
                        },
                    }
                else:
                    reads += 1
                    body = {
                        "protocol": PROTOCOL_VERSION,
                        "session": session.session_id,
                        "id": "s" + str(time.monotonic_ns()),
                        "method": "get_state" if reads % 2 else "get_choices",
                        "params": {},
                    }
                session._handle_line(json.dumps(body))

            raise TimeoutError("The game did not complete all waits")

        previous = sys.getswitchinterval()
        sys.setswitchinterval(0.000001)
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(drive).result(timeout=12)
        finally:
            sys.setswitchinterval(previous)
            if session.phase != "exited":
                session._shutdown()
        self.assertEqual(session.phase, "exited")
        self.assertEqual(session.revision, waits + 1)
        checked = 0
        input_results = 0
        choice_results = 0
        for message in self.messages(session):
            self.assertNotEqual(message.get("type"), "error", message)
            result = message.get("result")
            if (
                message.get("type") == "result"
                and isinstance(result, dict)
                and type(result.get("revision")) is int
            ):
                checked += 1
                self.assertEqual(message["revision"], result["revision"], message)
                input_results += message.get("id", "").startswith("d")
            elif isinstance(result, dict) and "choices" in result:
                choice_results += 1
                self.assertTrue(all(choice["revision"] == message["revision"]
                                    for choice in result["choices"]), message)
        self.assertEqual(input_results, waits)
        self.assertGreater(choice_results, 0)
        self.assertGreater(checked, waits)

    def test_close_replaces_a_full_wait_without_blocking(self):
        session = self._wait_for_deadline()
        started = time.monotonic()
        session.inputs.close()
        self.assertLess(time.monotonic() - started, 0.5)
        deadline = time.monotonic() + 1
        while session.phase == "input" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertNotEqual(session.phase, "input")
        self.assertEqual(session.vm.get("A"), 0)

    def test_deadline_submit_and_close_race_keeps_one_wait(self):
        session = self._wait_for_deadline()
        barrier = threading.Barrier(2)
        def submit():
            barrier.wait()
            self.request(session, "input", {"revision": session.revision, "value": {"type": "integer", "value": 5}}, ok=False)
        def close():
            barrier.wait()
            session.inputs.close()
        threads = [threading.Thread(target=submit), threading.Thread(target=close)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        deadline = time.monotonic() + 1
        while session.phase == "input" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertNotEqual(session.phase, "input")
        self.assertNotEqual(session.vm.get("A"), 5)

    def _wait_for_deadline(self):
        source = "@MAIN" + chr(10) + "TINPUT 40, 0, 0" + chr(10) + "A = RESULT" + chr(10) + "INPUT" + chr(10) + "B = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        session.inputs.deadline = time.monotonic() - 0.01
        return session

    def test_array_ranges_are_exact(self):
        source = "@MAIN" + chr(10) + "ADDCHARA 0" + chr(10) + "TARGET = 0" + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source, chara=True)
        session._start()
        self.assertTrue(session.ready.wait(2))
        accepted = {"A:0": "0", "A:999": "0", "DA:99:99": "0", "ABL:0:99": "0"}
        for name, value in accepted.items():
            with self.subTest(name=name):
                got = self.request(session, "get_variable", {"name": name})["result"]["variable"]
                self.assertEqual(got["value"], value)
        rejected = ["A:1000", "A:-1", "DA:100:0", "DA:0:100", "ABL:0:100", "ABL:1:0"]
        for name in rejected:
            with self.subTest(name=name):
                failed = self.request(session, "get_variable", {"name": name}, ok=False)
                self.assertEqual(failed["error"]["code"], "invalid_variable")
        self.assertEqual(session.phase, "input")

    def test_choice_ids_cover_the_whole_list(self):
        lines = []
        for index in range(30):
            lines.append("PRINTL row" + str(index))
            lines.append("PRINTBUTTON " + chr(34) + "B" + str(index) + chr(34) + ", " + str(index))
            lines.append("PRINTL")
        source = "@MAIN" + chr(10) + chr(10).join(lines) + chr(10) + "INPUT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        choices = self.request(session, "get_choices")["result"]["choices"]
        self.assertEqual([item["id"] for item in choices], ["choice-" + str(index + 1) for index in range(30)])
        self.assertEqual([item["label"] for item in choices], ["B" + str(index) for index in range(30)])
        self.assertEqual([item["value"]["value"] for item in choices], [str(index) for index in range(30)])

    def test_timed_input_expires_without_a_client_value(self):
        source = "@MAIN" + chr(10) + "TINPUT 30, 8, 0" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.input_kind, "timed_integer")
        deadline = time.monotonic() + 1
        while session.phase == "input" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(session.phase, "exited")
        self.assertTrue(session.vm.console.last_timeout)
        self.assertEqual(session.vm.get("A"), 8)

    def test_interrupt_during_wait_is_not_a_successful_result(self):
        class Observed:
            def __init__(self):
                self.received = {"signal": "SIGINT", "number": 2}
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source, interrupts=Observed())
        session._start()
        self.assertTrue(session.ready.wait(2))
        session._check_interrupt()
        deadline = time.monotonic() + 1
        while session.phase == "input" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(session.phase, "error")
        self.assertEqual(session.vm.get("A"), 0)
        events = [item for item in self.messages(session) if item.get("event") == "interrupt"]
        self.assertEqual(len(events), 1)
        self.assertNotEqual(events[0].get("ok"), True)
        rejected = self.request(session, "input", {"revision": session.revision, "value": {"type": "integer", "value": 4}}, ok=False)
        self.assertEqual(rejected["error"]["code"], "interrupted")

        # Keep stdin open, including a partial UTF-8 frame. A client waiting
        # for the final event must not have to send another request or EOF.
        import os
        import queue
        import signal
        import subprocess
        import sys
        import pyemuera

        root = game(source)
        self.addCleanup(shutil.rmtree, root)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        archive = getattr(pyemuera.__loader__, "archive", None)
        entry = [archive] if archive else [str(Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py")]
        with subprocess.Popen(
            [sys.executable, *entry, str(root), "--entry", "MAIN", "--jsonl-api"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=flags,
        ) as child:
            messages = queue.Queue()
            def read_messages():
                for line in child.stdout:
                    messages.put(json.loads(line))
            reader = threading.Thread(target=read_messages)
            reader.start()
            try:
                self.assertEqual(messages.get(timeout=10)["type"], "hello")
                self.assertEqual(messages.get(timeout=10)["event"], "input_wait")
                child.stdin.write(b'{"id":"\xe3')
                child.stdin.flush()
                child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                final = messages.get(timeout=5)
                self.assertEqual((final["event"], final["error"]["code"]), ("interrupt", "E_INTERRUPTED"))
                self.assertEqual(child.wait(timeout=5), 130)
            finally:
                if child.poll() is None:
                    child.kill()
                reader.join(5)
            self.assertTrue(messages.empty())

    def test_concurrent_input_accepts_one_value(self):
        source = ("@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10)
                  + "AWAIT 800" + chr(10) + "QUIT" + chr(10))
        session = self.session_with_await(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        revision = session.revision
        barrier = threading.Barrier(2)
        def submit(value, request_id):
            barrier.wait()
            body = {"protocol": PROTOCOL_VERSION, "session": session.session_id, "id": request_id, "method": "input", "params": {"revision": revision, "value": {"type": "integer", "value": value}}}
            session._handle_line(json.dumps(body))
        threads = [threading.Thread(target=submit, args=(value, "i" + str(value))) for value in (11, 22)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        # The game stays in AWAIT while both replies are written, so the
        # losing request always meets the consumed wait, never an exit race.
        deadline = time.monotonic() + 3
        while session.phase != "exited" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(session.phase, "exited")
        self.assertIn(session.vm.get("A"), (11, 22))
        replies = {item["id"]: item for item in self.messages(session) if item.get("id") in {"i11", "i22"}}
        accepted = [item for item in replies.values() if item.get("ok") is True]
        rejected = [item for item in replies.values() if item.get("ok") is False]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["error"]["code"], "not_waiting")

    def test_running_phase_is_reported_while_the_game_executes(self):
        source = ("@MAIN" + chr(10) + 'PRINTBUTTON "First", 1' + chr(10)
                  + "PRINTL" + chr(10) + "INPUT" + chr(10) + "PRINTL RUNNING"
                  + chr(10) + "AWAIT 800" + chr(10) + 'PRINTBUTTON "Second", 2'
                  + chr(10) + "PRINTL" + chr(10) + "INPUT 7" + chr(10)
                  + "PRINTFORML RESULT={RESULT}" + chr(10) + "QUIT" + chr(10))
        session = self.session_with_await(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        first = self.request(session, "get_state")["result"]
        self.assertEqual(first["phase"], "input")
        accepted = self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": 1},
        })["result"]
        self.assertEqual(accepted["phase"], "running")
        self.assertEqual(accepted["revision"], first["revision"])
        self.assertNotIn("input", accepted)
        during = self.request(session, "get_state")["result"]
        self.assertEqual(during["phase"], "running")
        self.assertEqual(during["revision"], first["revision"])
        self.assertNotIn("input", during)
        rejected = self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": 9},
        }, ok=False)
        self.assertEqual(rejected["error"]["code"], "not_waiting")
        session.ready.clear()
        self.assertTrue(session.ready.wait(3))
        second = self.request(session, "get_state")["result"]
        self.assertEqual(second["phase"], "input")
        self.assertEqual(second["revision"], first["revision"] + 1)
        self.assertEqual(second["input"], {"kind": "integer", "revision": second["revision"]})
        self.assertEqual([(choice["id"], choice["label"]) for choice in second["choices"]],
                         [("choice-1", "First"), ("choice-2", "Second")])
        self.assertEqual({choice["revision"] for choice in second["choices"]},
                         {second["revision"]})
        done = self.request(session, "input", {
            "revision": second["revision"],
            "value": {"type": "integer", "value": ""},
        })
        self.assertTrue(done["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(3))
        final = self.request(session, "get_state")["result"]
        self.assertEqual(final["phase"], "exited")
        self.assertIn("RESULT=7", final["output"])
        result = self.request(session, "get_variable", {"name": "RESULT"})["result"]["variable"]
        self.assertEqual(result["value"], "7")

    def test_empty_enter_submits_the_command_default(self):
        source = ("@MAIN" + chr(10) + "INPUT 7" + chr(10) + "A = RESULT"
                  + chr(10) + "INPUTS ABC" + chr(10) + "STR '= RESULTS" + chr(10)
                  + "QUIT" + chr(10))
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        first = self.request(session, "get_state")["result"]
        empty_integer = self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": ""},
        })
        self.assertTrue(empty_integer["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 7)
        second = self.request(session, "get_state")["result"]
        empty_string = self.request(session, "input", {
            "revision": second["revision"],
            "value": {"type": "string", "value": ""},
        })
        self.assertTrue(empty_string["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("STR"), "ABC")

    def test_empty_string_input_without_default_returns_empty(self):
        source = "@MAIN" + chr(10) + "INPUTS" + chr(10) + "STR '= RESULTS" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        done = self.request(session, "input", {
            "revision": state["revision"],
            "value": {"type": "string", "value": ""},
        })
        self.assertTrue(done["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("STR"), "")

    def test_empty_integer_without_default_is_rejected_without_consuming_the_wait(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        first = self.request(session, "get_state")["result"]
        empty = self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": ""},
        }, ok=False)
        self.assertEqual(empty["error"]["code"], "invalid_input")
        unchanged = self.request(session, "get_state")["result"]
        self.assertEqual(unchanged["phase"], "input")
        self.assertEqual(unchanged["revision"], first["revision"])
        self.assertEqual(session.vm.get("A"), 0)
        still_waiting = self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": 5},
        })
        self.assertTrue(still_waiting["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 5)

    def test_empty_timed_input_keeps_its_deadline(self):
        source = "@MAIN" + chr(10) + "TINPUT 60, 8, 0" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        self.assertEqual(state["input"]["kind"], "timed_integer")
        empty = self.request(session, "input", {
            "revision": state["revision"],
            "value": {"type": "integer", "value": ""},
        })
        self.assertTrue(empty["ok"])
        deadline = time.monotonic() + 2
        while session.phase != "exited" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(session.phase, "exited")
        self.assertEqual(session.vm.get("A"), 8)
        self.assertTrue(session.vm.console.last_timeout)

    def test_empty_enter_at_one_character_input_uses_its_default(self):
        source = "@MAIN" + chr(10) + "ONEINPUT 7" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        state = self.request(session, "get_state")["result"]
        self.assertEqual(state["input"]["kind"], "one_integer")
        done = self.request(session, "input", {
            "revision": state["revision"],
            "value": {"type": "integer", "value": ""},
        })
        self.assertTrue(done["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 7)

    def test_displayed_buttons_remain_valid_choices_at_later_waits(self):
        source = ("@MAIN" + chr(10) + 'PRINTBUTTON "First", 1' + chr(10)
                  + "PRINTL" + chr(10) + "INPUT" + chr(10)
                  + 'PRINTBUTTON "Second", 2' + chr(10) + "PRINTL" + chr(10)
                  + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10))
        session = self.session(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        first = self.request(session, "get_state")["result"]
        self.assertEqual([choice["id"] for choice in first["choices"]], ["choice-1"])
        self.request(session, "input", {
            "revision": first["revision"],
            "value": {"type": "integer", "value": 3},
        })
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        second = self.request(session, "get_state")["result"]
        self.assertEqual([(choice["id"], choice["label"]) for choice in second["choices"]],
                         [("choice-1", "First"), ("choice-2", "Second")])
        self.assertEqual({choice["revision"] for choice in second["choices"]},
                         {second["revision"]})
        stale = self.request(session, "input", {
            "revision": first["revision"],
            "choice": "choice-1",
        }, ok=False)
        self.assertEqual(stale["error"]["code"], "stale_revision")
        done = self.request(session, "input", {
            "revision": second["revision"],
            "choice": "choice-1",
        })
        self.assertTrue(done["ok"])
        session.ready.clear()
        self.assertTrue(session.ready.wait(2))
        self.assertEqual(session.vm.get("A"), 1)

    def test_choice_ids_keep_display_positions_across_typed_waits(self):
        session = self.session(
            '@MAIN\nPRINTBUTTON "Number", 7\nPRINTL\n'
            'PRINTBUTTON "Text", "text"\nPRINTL\nINPUTS\nINPUT\nQUIT\n'
        )
        self.addCleanup(session._shutdown)
        session._start()
        for visible, unavailable, label in (
            ("choice-2", "choice-1", "Text"), ("choice-1", "choice-2", "Number")
        ):
            self.assertTrue(session.ready.wait(2))
            state = self.request(session, "get_state")["result"]
            choices = self.request(session, "get_choices")["result"]["choices"]
            self.assertEqual(choices, state["choices"])
            self.assertEqual([(item["id"], item["label"]) for item in choices], [(visible, label)])
            denied = self.request(session, "input", {
                "revision": state["revision"], "choice": unavailable,
            }, ok=False)
            self.assertEqual(denied["error"]["code"], "invalid_input")
            session.ready.clear()
            accepted = self.request(session, "input", {
                "revision": state["revision"], "choice": visible,
            })["result"]
            self.assertEqual((accepted["phase"], accepted["choices"]), ("running", []))
        self.assertTrue(session.ready.wait(2))
        terminal = self.request(session, "get_state")["result"]
        self.assertEqual((terminal["phase"], terminal["choices"]), ("exited", []))
        self.assertEqual(self.request(session, "get_choices")["result"]["choices"], [])

    def test_input_wait_event_body_survives_early_acceptance(self):
        source = "@MAIN" + chr(10) + "INPUT" + chr(10) + "A = RESULT" + chr(10) + "QUIT" + chr(10)
        root = game(source)
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        inner = io.StringIO()
        gate = threading.Event()
        held = {"gated": False}

        class GatedStdout:
            """Freeze the worker between the locked wait publication and
            the input_wait write, so acceptance provably happens first."""

            def write(self, data):
                if not held["gated"] and '"input_wait"' in data:
                    held["gated"] = True
                    gate.wait(5)
                return inner.write(data)

            def flush(self):
                return inner.flush()

            def getvalue(self):
                return inner.getvalue()

        stdin = io.StringIO()
        stdin.close = lambda: None
        session = JsonlSession(self.options(root), stdin=stdin, stdout=GatedStdout())
        session._start()
        deadline = time.monotonic() + 2
        while session.phase != "input" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(session.phase, "input")
        revision = session.revision
        published = self.request(session, "get_state")["result"]
        self.assertEqual(published["input"], {"kind": "integer", "revision": revision})
        accepted = self.request(session, "input", {
            "revision": revision,
            "value": {"type": "integer", "value": 5},
        })["result"]
        self.assertEqual(accepted["phase"], "running")
        self.assertEqual(accepted["revision"], revision)
        gate.set()
        session.ready.clear()
        self.assertTrue(session.ready.wait(3))
        messages = [json.loads(line) for line in inner.getvalue().splitlines() if line]
        waits = [message for message in messages if message.get("event") == "input_wait"]
        self.assertEqual(len(waits), 1)
        self.assertEqual(waits[0]["phase"], "input")
        self.assertEqual(waits[0]["revision"], revision)
        self.assertEqual(waits[0]["input"], {"kind": "integer", "revision": revision})
        self.assertEqual(session.phase, "exited")
        self.assertEqual(session.vm.get("A"), 5)

    def test_terminal_state_and_revision_move_together(self):
        from concurrent.futures import ThreadPoolExecutor

        waits = 40
        lines = ["@MAIN"]
        for _ in range(waits):
            lines.append("INPUT")
            lines.append("AWAIT 1")
        lines.append("QUIT")
        session = self.session_with_await(chr(10).join(lines) + chr(10))
        session._start()
        self.assertTrue(session.ready.wait(2))
        stop = threading.Event()
        sampling = threading.Event()

        def sample():
            snapshots = []
            while not stop.is_set():
                snapshots.append(session._snapshot())
                sampling.set()
                stop.wait(0.001)
            return snapshots

        input_ids = set()
        with ThreadPoolExecutor(max_workers=1) as executor:
            sampler = executor.submit(sample)
            try:
                self.assertTrue(sampling.wait(2))
                for revision in range(1, waits + 1):
                    self.assertTrue(session.ready.wait(2), f"missing wait {revision}")
                    snapshot = session._snapshot()
                    self.assertEqual(snapshot["phase"], "input", snapshot)
                    self.assertEqual(snapshot["revision"], revision, snapshot)
                    request_id = f"d{revision}"
                    input_ids.add(request_id)
                    body = {
                        "protocol": PROTOCOL_VERSION,
                        "session": session.session_id,
                        "id": request_id,
                        "method": "input",
                        "params": {
                            "revision": revision,
                            "value": {"type": "integer", "value": 1},
                        },
                    }
                    # Clear before delivery so a fast worker cannot lose its
                    # next wait notification between submit and clear.
                    session.ready.clear()
                    session._handle_line(json.dumps(body))
                self.assertTrue(session.ready.wait(2), "missing terminal notification")
                terminal = session._snapshot()
                self.assertEqual(terminal["phase"], "exited", terminal)
                self.assertEqual(terminal["revision"], waits + 1, terminal)
                replies = [message for message in self.messages(session)
                           if message.get("id") in input_ids]
                self.assertEqual(len(replies), waits)
                self.assertTrue(all(reply["ok"] for reply in replies), replies)
            finally:
                stop.set()
                if session.phase != "exited":
                    session._shutdown()
            samples = sampler.result(timeout=2)
        self.assertTrue(any(snapshot["phase"] == "input" for snapshot in samples))
        for snapshot in samples:
            if "input" in snapshot:
                self.assertEqual(snapshot["phase"], "input", snapshot)
                self.assertEqual(snapshot["input"]["revision"], snapshot["revision"], snapshot)
            if snapshot["phase"] == "running":
                self.assertNotIn("input", snapshot)
            if snapshot["phase"] in ("exited", "error"):
                self.assertEqual(snapshot["revision"], waits + 1, snapshot)

    def test_shutdown_during_long_await_keeps_the_acknowledgement_final(self):
        source = ("@MAIN" + chr(10) + "INPUT" + chr(10) + "PRINTL CONSUMED" + chr(10)
                  + "AWAIT 2600" + chr(10) + "QUIT" + chr(10))
        session = self.session_with_await(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        wait = self.request(session, "get_state")["result"]
        accepted = self.request(session, "input", {
            "revision": wait["revision"],
            "value": {"type": "integer", "value": 1},
        })
        self.assertEqual(accepted["result"]["phase"], "running")
        deadline = time.monotonic() + 2
        while "CONSUMED" not in "".join(session.output_chunks) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn("CONSUMED", "".join(session.output_chunks))
        reply = self.request(session, "shutdown")
        self.assertEqual(reply["result"]["phase"], "closed")
        self.assertIsNone(reply["result"]["error"])
        closed_revision = session.revision
        deadline = time.monotonic() + 6
        while session.worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(session.worker.is_alive())
        self.assertEqual(session.phase, "closed")
        self.assertEqual(session.revision, closed_revision)
        self.assertIsNone(session.error)
        messages = self.messages(session)
        self.assertEqual(messages[-1].get("id"), "shutdown")
        self.assertFalse(any(message.get("event") == "session" for message in messages))

    def test_eof_during_long_await_keeps_the_eof_event_final(self):
        source = ("@MAIN" + chr(10) + "INPUT" + chr(10) + "PRINTL CONSUMED" + chr(10)
                  + "AWAIT 2600" + chr(10) + "QUIT" + chr(10))
        session = self.session_with_await(source)
        session._start()
        self.assertTrue(session.ready.wait(2))
        wait = self.request(session, "get_state")["result"]
        accepted = self.request(session, "input", {
            "revision": wait["revision"],
            "value": {"type": "integer", "value": 1},
        })
        self.assertEqual(accepted["result"]["phase"], "running")
        deadline = time.monotonic() + 2
        while "CONSUMED" not in "".join(session.output_chunks) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn("CONSUMED", "".join(session.output_chunks))
        session._finish_eof()
        self.assertEqual(session.phase, "closed")
        closed_revision = session.revision
        deadline = time.monotonic() + 6
        while session.worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(session.worker.is_alive())
        self.assertEqual(session.phase, "closed")
        self.assertEqual(session.revision, closed_revision)
        self.assertIsNone(session.error)
        messages = self.messages(session)
        self.assertEqual(messages[-1].get("event"), "eof")
        self.assertFalse(any(
            message.get("event") == "session"
            for message in messages[messages.index(messages[-1]):]
        ))

    def test_state_transitions_over_a_real_process(self):
        import os
        import queue
        import subprocess
        import sys
        import pyemuera

        source = ("@MAIN" + chr(10) + 'PRINTBUTTON "First", 1' + chr(10)
                  + "PRINTL" + chr(10) + "INPUT" + chr(10) + "PRINTL RUNNING"
                  + chr(10) + "AWAIT 400" + chr(10) + 'PRINTBUTTON "Second", 2'
                  + chr(10) + "PRINTL" + chr(10) + "INPUT 7" + chr(10)
                  + "PRINTFORML RESULT={RESULT}" + chr(10) + "QUIT" + chr(10))
        root = game(source)
        self.addCleanup(shutil.rmtree, root)
        archive = getattr(pyemuera.__loader__, "archive", None)
        entry = [archive] if archive else [str(Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py")]
        with subprocess.Popen(
            [sys.executable, *entry, str(root), "--entry", "MAIN", "--jsonl-api"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        ) as child:
            messages = queue.Queue()

            def read_messages():
                for line in child.stdout:
                    messages.put(json.loads(line))

            reader = threading.Thread(target=read_messages)
            reader.start()

            def until(predicate, timeout=10):
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise AssertionError("process message wait exceeded")
                    message = messages.get(timeout=remaining)
                    if predicate(message):
                        return message

            def send(request_id, method, params, session_id):
                body = {
                    "protocol": PROTOCOL_VERSION,
                    "session": session_id,
                    "id": request_id,
                    "method": method,
                    "params": params,
                }
                child.stdin.write(json.dumps(body) + chr(10))
                child.stdin.flush()
                return until(lambda message: message.get("id") == request_id)

            try:
                hello = until(lambda message: message.get("type") == "hello")
                first = until(lambda message: message.get("event") == "input_wait")
                accepted = send("r1", "input", {
                    "revision": first["revision"],
                    "value": {"type": "integer", "value": 1},
                }, hello["session"])
                self.assertTrue(accepted["ok"])
                self.assertEqual(accepted["result"]["phase"], "running")
                self.assertNotIn("input", accepted["result"])
                second = until(
                    lambda message: message.get("event") == "input_wait"
                    and message["revision"] > first["revision"]
                )
                self.assertEqual(
                    [(choice["id"], choice["label"]) for choice in second["choices"]],
                    [("choice-1", "First"), ("choice-2", "Second")],
                )
                self.assertEqual(
                    {choice["revision"] for choice in second["choices"]},
                    {second["revision"]},
                )
                empty = send("r2", "input", {
                    "revision": second["revision"],
                    "value": {"type": "integer", "value": ""},
                }, hello["session"])
                self.assertTrue(empty["ok"])
                final = until(
                    lambda message: message.get("event") == "session"
                    and message.get("phase") == "exited"
                )
                self.assertIn("RESULT=7", final["output"])
                result = send("r3", "get_variable", {"name": "RESULT"}, hello["session"])
                self.assertEqual(result["result"]["variable"]["value"], "7")
            finally:
                if child.poll() is None:
                    child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)
                reader.join(5)

    def _observation(self, session):
        return {
            "revision": session.revision,
            "phase": session.phase,
            "output": "".join(session.output_chunks),
            "rng": session.vm.rng.getstate(),
            "input_count": session.vm.console.input_count,
            "line_count": session.vm.console.line_count,
            "a": session.vm.get("A"),
        }
if __name__ == "__main__":
    unittest.main()
