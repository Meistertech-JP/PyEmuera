"""A08 public process tests. Acceptance requires the native inventory's observable effect."""
import codecs
import json
import tempfile
import time
import unittest
from unittest.mock import patch

import test_jsonl_v2_process as wire
from host_probe_inventory import rows, work_dir


class PublicControls(unittest.TestCase):
    def setUp(self):
        temp = patch.object(tempfile, "tempdir", str(work_dir()))
        temp.start()
        self.addCleanup(temp.stop)
        evidence = wire.ROOT / "dev/3.2.0/gui-inventory-a08.json"
        self.original = json.loads(evidence.read_text("utf-8"))["native_observation"]["first_start"]
        self.cases = {r["id"]: r for r in rows() if r["kind"] == "case"}

    def test_debug_console_watch_trace_files_and_window_title(self):
        with patch.object(wire, "CLI", [*wire.CLI, "--debug"]):
            p = wire.Peer(self, "WINDOW_TITLE = 窓\nA = 7\nDEBUGPRINTL 古い\nDEBUGCLEAR\n"
                          "DEBUGPRINT 素\nDEBUGPRINTFORML 材{A}\nCALL INNER\nQUIT\n@INNER\nINPUT\nRETURN")
        self.assertTrue(p.attach()["ok"])
        wait = p.event("input.requested")
        self.assertEqual(p.call("app.state")["result"]["caption"],"窓 (Debug Mode)")
        self.assertTrue(any(e.get("event") == "app.state" and e.get("title") == "窓" for e in p.seen))
        trace = p.call("debug.inspect", {"kind":"trace"})["result"]["frames"]
        self.assertEqual([f["function"] for f in trace],["MAIN","INNER"])
        self.assertEqual(trace[-1]["line"],11)
        self.assertEqual(p.call("debug.inspect", {"kind":"console"})["result"]["lines"], ["素材7"])
        op = lambda action, **kw: p.call("debug.invoke", {"action":action, **kw})
        a, b, c, watch = self.cases["A08.debug-command"]["steps"]
        self.assertEqual(op("command", erb_text=a[1])["result"]["value"], "8")
        self.assertEqual(op("command", erb_text=b[1])["result"]["value"], "9")
        refused = op("command", erb_text=c[1])["error"]
        self.assertEqual(refused["code"], "debug_command_forbidden")
        self.assertIn(refused["message"], self.original["console"])
        self.assertTrue(op("watch_set", expressions=[watch[1], "A++", '"日本"'])["ok"])
        found = p.call("debug.inspect", {"kind":"watch"})["result"]["rows"]
        self.assertEqual([r.get("value") for r in found],["9","9","日本"])
        self.assertEqual(p.call("get_variable",{"name":"A"})["result"]["variable"]["value"], "10")
        self.assertEqual(p.call("get_state")["result"]["input"]["input_id"], wait["input_id"])
        self.assertFalse(op("topmost", value=False)["result"]["topmost"])
        self.assertFalse((p.game/"debug/debug.config").exists())
        self.assertFalse(op("close")["result"]["open"])
        self.assertEqual((p.game/"debug/watchlist.csv").read_bytes(), 'A\r\nA++\r\n"日本"\r\n'.encode("cp932"))
        console = (p.game/"debug/console.log").read_text("cp932").splitlines()
        self.assertIn("素材7", console)
        self.assertEqual(console[1:], self.original["console"][1:])
        self.assertTrue(op("open")["result"]["open"])
        self.assertTrue(any(e.get("event")=="debug.output" and e.get("value")=="8" for e in p.seen))

    def test_config_reboot_then_title_and_exit(self):
        p = wire.Peer(self, "PRINTL 原文\nINPUT\nQUIT\n@SYSTEM_TITLE\nPRINTL TITLE_ENTERED\nINPUT\nQUIT")
        (p.game/"CSV/_fixed.config").write_text("FontSize:18\n","cp932")
        p.attach()
        first = p.event("input.requested")
        getter = lambda key: p.call("config.get", {"key":key})["result"]
        self.assertEqual(getter("WindowX")["active"],self.cases["A08.config.save"]["given"]["active"]["WindowX"])
        self.assertEqual(p.call("config.set", {"key":"FontSize","value":22})["error"]["code"],"config_fixed")
        self.assertEqual(p.call("debug.inspect", {"kind":"watch"})["error"]["code"],"debug_disabled")
        self.assertTrue(p.call("app.invoke",{"action":"output_log","path":"run.log"})["ok"])
        self.assertIn("原文", (p.game/"run.log").read_bytes().decode("utf-16"))
        self.assertTrue((p.game/"run.log").read_bytes().startswith(codecs.BOM_UTF16_LE))
        changed = p.call("config.set", {"key":"WindowX","value":800})["result"]
        self.assertEqual((changed["active"],changed["persisted"]), (760,800))
        self.assertIn("ウィンドウ幅:800", (p.game/"emuera.config").read_text("cp932"))
        self.assertEqual(getter("WindowX")["active"],760)
        invoke = lambda action, **kw: p.call("app.invoke", {"action":action, **kw})
        self.assertTrue(invoke("title", confirmed=False)["result"]["cancelled"])
        self.assertEqual(p.call("get_state")["result"]["input"]["input_id"],first["input_id"])
        prior = p.epoch
        p.epoch = invoke("reboot")["result"]["next_epoch"]
        p.event("input.requested")
        self.assertEqual(p.call("get_state", epoch=prior)["error"]["code"],"stale_epoch")
        self.assertEqual(getter("WindowX")["active"],800)
        self.assertEqual(getter("FontSize")["active"],18)
        p.epoch = invoke("title")["result"]["next_epoch"]
        p.event("input.requested")
        lines = p.call("display.history")["result"]
        self.assertIn("TITLE_ENTERED", str(lines))
        self.assertNotIn("原文", str(lines))
        self.assertTrue(invoke("exit")["ok"])
        self.assertEqual(p.event("session.ended")["reason"],"app_exit")

    def test_reload_files_folder_and_all_read_new_erb_at_preserved_wait(self):
        for action in ("reload_files", "reload_folder", "reload_all"):
            with self.subTest(action=action):
                initial = 'TINPUTS 30000, "default", 0' if action == "reload_files" else "INPUT"
                p = wire.Peer(self, f"A = 41\nREDRAW 0\n{initial}\nCALL STATICVALUE\nLOCALS = VALUE\nCALLFORM %LOCALS%\nINPUT\nQUIT")
                target = p.game/"ERB/VALUE.ERB"
                target.write_text("@VALUE\nA += 1\nRETURN\n@STATICVALUE\nB = 1\nRETURN\n", "utf-8-sig")
                p.attach()
                first = p.event("input.requested")
                target.write_text("@VALUE\nA += 7\nRETURN\n@STATICVALUE\nB = 7\nRETURN\n", "utf-8-sig")
                error = p.call("app.invoke", {"action":"reload_files","paths":["ERB/VALUE.ERB","ERB/missing.ERB"]})
                self.assertEqual(error["error"]["code"],"invalid_path")
                self.assertEqual(p.call("get_state")["result"]["input"]["input_id"],first["input_id"])
                params = {"reload_files":{"paths":["ERB/VALUE.ERB"]},
                          "reload_folder":{"directory":"ERB"},"reload_all":{}}[action]
                result = p.call("app.invoke", {"action":action, **params})
                self.assertTrue(result["ok"], result)
                p.epoch = result["result"]["next_epoch"]
                modal = p.event("input.requested")
                self.assertEqual(modal["kind"], "key_wait")
                submit = lambda token, val: p.call("input.submit", {"input_id":token, "value":val})
                self.assertTrue(submit(modal["input_id"],{"type":"string","value":""})["ok"])
                again = p.event("input.requested")
                self.assertEqual((again["kind"], again["default"]), (first["kind"], first["default"]))
                if action == "reload_files":
                    self.assertEqual((again["kind"], again["default"]), ("timed_string", "default"))
                self.assertNotEqual(again["input_id"], first["input_id"])
                numeric = {"type":"string" if again["kind"] == "timed_string" else "integer","value":"0"}
                self.assertEqual(submit(first["input_id"], numeric)["error"]["code"],"stale_input")
                self.assertTrue(submit(again["input_id"], numeric)["ok"])
                p.event("input.requested")
                self.assertEqual(p.call("get_variable",{"name":"A"})["result"]["variable"]["value"], "48")
                bound = "7" if action == "reload_files" else "1"
                self.assertEqual(p.call("get_variable",{"name":"B"})["result"]["variable"]["value"], bound)
                self.assertTrue(p.call("shutdown")["ok"])


    def test_system_commands_preserve_wait_and_respect_debug_config(self):
        p = wire.Peer(self, "A = 4\nINPUT\nQUIT")
        p.attach()
        first = p.event("input.requested")
        def send(text, token):
            return p.call("app.invoke", {"action":"system_command","command":text,"input_id":token})
        self.assertEqual(send("@A", first["input_id"])["error"]["code"], "debug_command_disabled")
        self.assertEqual(send("@OUTPUT", "old")["error"]["code"], "stale_input")
        self.assertEqual(send("@CONFIG", first["input_id"])["result"], {"open":"config","scope":"main"})
        self.assertTrue(send("@OUTPUT", first["input_id"])["ok"])
        self.assertIn("@OUTPUT", (p.game/"emuera.log").read_text("utf-16"))
        reply = p.call("config.set", {"key":"UseDebugCommand","value":True,"save_mode":"save_reboot"})
        p.epoch = reply["result"]["transition"]["next_epoch"]
        current = p.event("input.requested")["input_id"]
        self.assertEqual(send("@A += 2", current)["result"]["value"], "6")
        self.assertEqual(send("@A+1", current)["result"]["value"], "7")
        self.assertEqual(p.call("get_variable", {"name":"A"})["result"]["variable"]["value"], "6")
        self.assertEqual(p.call("get_state")["result"]["input"]["input_id"], current)

    def test_folder_recursion_and_timed_default_after_modal(self):
        for recursive in (False, True):
            with self.subTest(recursive=recursive):
                p = wire.Peer(self,'TINPUTS 1200, "expired", 0\nSTR = %RESULTS%\n'
                              'LOCALS = NESTED\nTRYCALLFORM %LOCALS%\nINPUT\nQUIT')
                (p.game/"emuera.config").write_text("SearchSubdirectory:"+("YES" if recursive else "NO")+"\n","cp932")
                p.attach()
                p.event("input.requested")
                folder = p.game/"ERB/Inner"
                folder.mkdir()
                (folder/"NEW.ERB").write_text("@NESTED\nB = 17\nRETURN\n","utf-8-sig")
                changed = p.call("app.invoke",{"action":"reload_folder","directory":"ERB"})
                p.epoch = changed["result"]["next_epoch"]
                modal = p.event("input.requested")
                self.assertEqual(modal["kind"],"key_wait")
                time.sleep(1.35)
                self.assertEqual(p.call("get_state")["result"]["input"]["input_id"], modal["input_id"])
                p.call("input.key",{"input_id":modal["input_id"],"keycode":13,"down":True})
                p.event("input.expired")
                self.assertEqual(p.event("input.requested")["kind"],"integer")
                self.assertEqual(p.call("get_variable",{"name":"STR"})["result"]["variable"]["value"],"expired")
                self.assertEqual(p.call("get_variable",{"name":"B"})["result"]["variable"]["value"],"17" if recursive else "0")
