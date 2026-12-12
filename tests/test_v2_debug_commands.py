"""Exercise the v24 DebugCommand/DebugWindow contract through a real JSONL child."""
import unittest
from unittest.mock import patch

import test_jsonl_v2_process as wire


class DebugCommands(unittest.TestCase):
    def start(self, source="INPUT\nQUIT", *, main_commands=False):
        with patch.object(wire, "CLI", [*wire.CLI, "--debug"]):
            self.peer = wire.Peer(self, source)
        if main_commands:
            (self.peer.game / "emuera.config").write_text("UseDebugCommand:YES\n", "cp932")
        self.assertTrue(self.peer.attach()["ok"])
        self.token = self.peer.event("input.requested")["input_id"]

    def invoke(self, text, *, main=False):
        if main:
            return self.peer.call("app.invoke", {
                "action": "system_command", "command": "@" + text, "input_id": self.token,
            })
        return self.peer.call("debug.invoke", {"action": "command", "erb_text": text})

    def command(self, text, **kw):
        reply = self.invoke(text, **kw)
        self.assertTrue(reply["ok"], reply)
        return reply["result"]

    def inspect(self, kind, **kw):
        return self.peer.call("debug.inspect", {"kind": kind, **kw})["result"]

    def variable(self, name):
        return self.peer.call("get_variable", {"name": name})["result"]["variable"]["value"]

    def finish_wait(self):
        state = self.peer.call("get_state")["result"]
        self.assertEqual((state["phase"], state["input"]["input_id"]), ("input", self.token))
        reply = self.peer.call("input.submit", {"input_id": self.token,
                                                "value": {"type": "integer", "value": "37"}})
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(self.peer.event("session.ended")["reason"], "normal")
        self.assertEqual(self.variable("RESULT"), "37")

    def test_normal_statements_assignments_and_debug_output(self):
        self.start()
        self.assertEqual(self.command("VARSET A, 6, 0, 2"), {"executed": "VARSET"})
        self.assertEqual([self.variable(n) for n in ("A", "A:1", "A:2")], ["6", "6", "0"])
        self.assertEqual(self.command("A:(I++) = 32")["value"], "32")
        self.assertEqual((self.variable("I"), self.variable("A")), ("1", "32"))
        self.assertEqual(self.command("STR = total={A}")["value"], "total=32")
        self.assertEqual(self.command("MAX 10, 43"), {"executed": "MAX"})
        self.assertEqual(self.variable("RESULT"), "43")
        self.assertEqual(self.command('TOUPPER("mixed")'), {"type": "string", "value": "MIXED"})
        self.command("PRINTFORML game-only-{A}")
        self.command("DEBUGPRINTFORML debug-only-{A}")
        debug = self.inspect("console")["lines"]
        self.assertIn("debug-only-32", debug)
        self.assertIn("MIXED", debug)
        self.assertNotIn("game-only-32", debug)
        self.assertEqual(self.command('"raw={A}"')["value"], "raw={A}")
        self.assertEqual(self.inspect("console")["lines"][-1], "raw={A}")
        history = str(self.peer.call("display.history")["result"])
        self.assertIn("game-only-32", history)
        self.assertNotIn("debug-only-32", history)
        self.assertNotIn("MIXED", history)
        self.command("DEBUGCLEAR")
        self.assertEqual(self.inspect("console"), {"lines": [], "current": ""})
        self.finish_wait()

    def test_native_rejections_precede_arguments_and_preserve_wait(self):
        self.start()
        for op in ("IF", "GOTO", "CALL", "RETURNF", "BEGIN", "ENDFUNC",
                   "INPUT", "TWAIT", "PRINTW", "QUIT", "DATA", "PRINTDATAL", "NOSKIP",
                   "PUTFORM", "UPCHECK", "CUPCHECK", "SAVEDATA"):
            with self.subTest(op=op):
                error = self.invoke(op + " A++")["error"]
                msg = ("フロー制御命令は使用できません" if op in
                       ("IF", "GOTO", "CALL", "RETURNF", "BEGIN", "ENDFUNC")
                       else op + "命令は使用できません")
                self.assertEqual(error, {"code": "debug_command_forbidden", "message": msg})
        self.assertFalse(self.invoke("A = len([1])")["ok"])
        self.assertEqual(self.variable("A"), "0")
        self.finish_wait()

    def test_watch_uses_live_erb_methods_and_recovers_per_row(self):
        self.start("CALL INNER\nQUIT\n@INNER\nINPUT\nRETURN RESULT\n"
                   "@BUMP\n#FUNCTION\nA += 2\nRETURNF A\n"
                   "@FAILMETHOD\n#FUNCTION\nB += 1\nTHROW method-failure\n"
                   "@BADWAIT\n#FUNCTION\nINPUT\nRETURNF 1")
        trace = self.inspect("trace")
        self.command("CALLF BUMP")
        exprs = ["A++", "BUMP()", "FAILMETHOD()", "B", 'TOUPPER("ok")', "1 / 0", "A"]
        rows = self.inspect("watch", expressions=exprs)["rows"]
        self.assertEqual([r.get("value") for r in rows], ["2", "5", None, "1", "OK", None, "5"])
        self.assertEqual(rows[2]["error"], {"code": "E_SCRIPT", "message": "method-failure"})
        self.assertEqual(rows[5]["error"]["code"], "E_ARITH")
        self.assertEqual(self.inspect("trace"), trace)
        self.assertEqual(self.invoke("FAILMETHOD()")["error"]["code"], "E_SCRIPT")
        self.assertEqual(self.variable("B"), "2")
        bad = self.inspect("watch", expressions=["BADWAIT()", "A"])["rows"]
        self.assertEqual(bad[0]["error"]["code"], "E_METHOD_CONTEXT")
        self.assertEqual(bad[1]["value"], "5")
        self.assertEqual(self.inspect("trace"), trace)
        self.finish_wait()
        rejected = self.peer.call("debug.inspect", {"kind": "watch", "expressions": ["A++"]})
        self.assertEqual(rejected["error"]["code"], "action_unavailable")
        self.assertEqual(self.variable("A"), "5")

    def test_main_input_echo_and_error_destinations(self):
        self.start(main_commands=True)
        self.command("A = 18", main=True)
        self.command("A + 5", main=True)
        self.command('"formatted={A}"', main=True)
        self.command("PRINT game-output", main=True)
        self.command("DEBUGPRINTL debug-output", main=True)
        self.assertEqual(self.invoke("INPUT", main=True)["error"]["code"], "debug_command_forbidden")
        self.assertEqual(self.inspect("console")["lines"], ["debug-output", "INPUT命令は使用できません"])
        log = self.peer.call("app.invoke", {"action": "output_log", "path": "debug-test.log"})
        self.assertTrue(log["ok"], log)
        lines = (self.peer.game / "debug-test.log").read_text("utf-16").splitlines()
        start = lines.index("@A = 18")
        self.assertEqual(lines[start:], [
            "@A = 18", "A = 18", "@A + 5", "23", '@"formatted={A}"', "formatted=18",
            "@PRINT game-output", "game-output",
            "@DEBUGPRINTL debug-output", "@INPUT", "INPUT命令は使用できません",
        ])
        self.finish_wait()
