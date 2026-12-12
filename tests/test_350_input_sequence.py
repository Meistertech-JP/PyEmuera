"""v24 EmueraConsole.PressEnterKey, parseInput and MainWindow.Escape."""
import time
import unittest

from test_jsonl_v2_process import Peer
from tools.reference_gui.macros import input_parts


class InputGrammar(unittest.TestCase):
    def test_literal_separator_crlf_and_trailing_empty(self):
        self.assertEqual(input_parts("a\\nb\r\nc\n\rd\\n"), ["a", "b", "c", "", "d", ""])
        self.assertEqual(input_parts(r"x\ry\eZ"), [r"x\ry\eZ"])

    def test_parentheses_enable_expansion_and_escape_rules(self):
        self.assertEqual(input_parts(r"(a\n(b\n)*2)*2z"), ["a","b","b","a","b","b","z"])
        self.assertEqual(input_parts(r"(a\e\nb\rc)"), [r"a\e","b","c"])
        self.assertEqual(input_parts(r"(\(x\))*(q)*0(r"), ["r"])
        self.assertEqual(input_parts(r"(A)*2147483648z"), ["z"])

    def test_limits_before_multiplication(self):
        for text in ("(xy)*2147483647", "(" * 65, "((x)*1024)*1025"):
            with self.assertRaises(ValueError):
                input_parts(text)


class Wire(unittest.TestCase):
    def test_literal_api_and_skip_stopping_at_forcewait(self):
        p = Peer(self, "INPUTS\nA=MESSKIP()\nWAIT\nB=MESSKIP()\nFORCEWAIT\nINPUTS\nQUIT")
        self.assertTrue(p.attach()["ok"])
        token = p.event("input.requested")["input_id"]
        args = dict(input_id=token, value={"type":"string","value":r"raw\ntext"})
        self.assertFalse(p.call("input.submit", dict(args, message_skip=1))["ok"])
        self.assertTrue(p.call("input.submit", dict(args, message_skip=True))["result"]["accepted"])
        forced = p.event("input.requested")
        for key in ("A", "B"):
            self.assertEqual(p.call("get_variable", {"name":key})["result"]["variable"]["value"], "1")
        self.assertEqual(p.call("get_variable", {"name":"RESULTS"})["result"]["variable"]["value"], r"raw\ntext")
        self.assertTrue(p.call("input.submit", dict(args, input_id=forced["input_id"],
                                                  value={"type":"string","value":""}))["ok"])
        self.assertEqual(p.event("input.requested")["kind"], "string")


class GameEntry(unittest.TestCase):
    def setUp(self):
        import test_350_menu
        fixture = test_350_menu.MainMenuTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.app, self.root, self.sent = fixture.app, fixture.root, fixture.sent
        self.key = fixture.key
        self.event = lambda name, **kw: fixture.event(name, epoch=kw.pop("epoch", self.app.epoch), **kw)

    def values(self):
        return [m["params"]["value"]["value"] for m in self.sent if m["method"]=="input.submit"]

    def advance(self, number, kind="string"):
        self.event("input.accepted", input_id=str(number-1))
        self.event("input.requested", input_id=str(number), kind=kind)

    def pump(self):
        end = time.monotonic()+1
        while self.app.sequence.job is not None and time.monotonic() < end:
            self.root.update()
        self.assertIsNone(self.app.sequence.job)
        self.root.update()

    def test_restore_then_submit_and_esc_during_sequence(self):
        self.app.macros.slots[0][2] = r"(a\n)*3z"
        self.key("F3", code=114)
        self.assertFalse(self.values())
        self.app.enter(None)
        self.advance(2)
        self.pump()
        self.assertEqual(self.values(), ["a","a"])
        self.advance(3,"wait")
        self.assertEqual(self.key("Escape", code=27), "break")
        self.pump()
        self.assertEqual(self.sent[-1]["method"], "input.key")
        self.assertEqual(self.sent[-1]["params"]["keycode"], 27)
        self.assertTrue(self.sent[-1]["params"]["down"])
        self.assertEqual(self.values(), ["a","a"])
        self.assertEqual(self.app.input["input_id"], "3")
        self.assertEqual(self.app.input_history[-1],r"(a\n)*3z")
        self.assertFalse(any(m["method"]=="input.key" and "input_id" in m["params"] for m in self.sent))

    def test_one_input_expands_before_truncation_and_uses_next_wait_type(self):
        self.event("input.requested",input_id="2",kind="one_string")
        self.app.entry_text.set(r"abc\n78\nlast")
        self.advance(3,"one_integer")
        self.pump()
        self.advance(4)
        self.pump()
        self.assertEqual(self.values(),["a","7","last"])

    def test_explicit_escape_and_idle_esc_are_distinct(self):
        self.app.allow_macros = False
        self.app.entry_text.set(r"first\e\nlast")
        self.app.enter(None)
        self.assertTrue(self.sent[-1]["params"]["message_skip"])
        self.advance(2)
        self.pump()
        self.assertEqual(self.values(),["first","last"])
        self.advance(3)
        self.app.entry_text.set("typed")
        self.key("Escape",code=27)
        self.assertTrue(self.sent[-1]["params"]["message_skip"])
        self.assertEqual(self.sent[-2]["method"],"input.key")
        self.assertNotIn("input_id",self.sent[-2]["params"])
        self.assertEqual(self.values()[-1],"typed")

    def test_no_tail_on_new_epoch_expiry_or_primitive(self):
        self.app.entry_text.set(r"a\nb")
        self.app.enter(None)
        self.advance(2)
        self.event("input.expired",input_id="2")
        self.event("input.requested",input_id="3",kind="string")
        self.pump()
        self.app.entry_text.set(r"c\nd")
        self.app.enter(None)
        self.advance(4)
        self.event("state.changed",epoch="2",phase="starting",reason="reboot")
        self.event("input.requested",input_id="5",kind="string")
        self.pump()
        self.app.entry_text.set(r"e\nf")
        self.app.enter(None)
        self.advance(6,"mousekey")
        self.key("Escape",code=27)
        self.pump()
        self.assertEqual(self.values(),["a","c","e"])
        self.assertTrue(any(m["method"]=="input.key" and m["params"].get("input_id")=="6"
                            for m in self.sent))

    def test_invalid_integer_retries_same_wait_and_error_cancels_tail(self):
        self.event("input.requested",input_id="2",kind="integer")
        self.app.entry_text.set(r"bad\n12\n13")
        self.app.enter(None)
        self.pump()
        self.assertEqual(self.values(),["12"])
        msg = self.sent[-1]
        self.app.handle(dict(protocol=msg["protocol"],session="main",epoch="1",id=msg["id"],
                             type="error",ok=False,error={"message":"stale"}))
        self.assertIsNone(self.app.sequence.parts)
        self.event("input.requested",input_id="3",kind="integer")
        self.pump()
        self.assertEqual(self.values(),["12"])

    def test_idle_escape_preserves_wait_and_state_messages(self):
        from types import SimpleNamespace
        for i,kind in enumerate(("string", "integer", "wait", "key_wait", "timed_wait", "mousekey"), 2):
            self.event("input.requested",input_id=str(i),kind=kind)
            self.sent.clear()
            ev=SimpleNamespace(widget=self.app.entry,keysym="Escape",keycode=27,state=0)
            for down in (True,False):
                self.app.key(ev,down)
            self.assertEqual([q["method"] for q in self.sent], ["input.key","input.key"])
            press,release=[q["params"] for q in self.sent]
            self.assertEqual((press["keycode"],press["down"],release["down"]),(27,True,False))
            self.assertNotIn("input_id",release)
            self.assertEqual(press.get("input_id"), None if kind in ("string","integer") else str(i))

    def test_system_command_and_explicit_value_bypass(self):
        self.app.entry_text.set(r"@PRINT x\ny")
        self.app.enter(None)
        self.assertEqual(self.sent[-1]["params"]["command"],r"@PRINT x\ny")
        self.app.submit(value={"type":"string","value":r"X\nY"})
        self.assertEqual(self.values(),[r"X\nY"])
