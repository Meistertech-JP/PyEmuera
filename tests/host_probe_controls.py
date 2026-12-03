"""A08 inventory-to-effect tests on a real ERB VM and real game directories."""
import codecs
import io
import os
import subprocess
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from host_probe_inventory import rows, work_dir
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.jsonl_api import ProtocolError
from pyemuera.program import Program
from pyemuera.runtime import VM
from pyemuera.v2_controls import Controls
from pyemuera.v2_debug import DebugVMMixin


class DiagnosticVM(DebugVMMixin, VM):
    pass


class Effects(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=work_dir())
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name)
        for folder in ("CSV", "ERB"):
            (self.game / folder).mkdir()
        self.main = self.game / "ERB/MAIN.ERB"
        self.main.write_text("@MAIN\nINPUT\nQUIT\n", "utf-8-sig")
        self.inventory = {r["id"]: r for r in rows() if "id" in r}

    def boot(self, debug=False):
        self.events = []
        self.owner = SimpleNamespace(phase="input", wait={"input_id": "1"}, rendering=False,
                                     host_pending=None, event=lambda n, **p: self.events.append((n, p)))
        vm = DiagnosticVM(Program(self.game, debug=debug), GameData(self.game), Console(output=io.StringIO()))
        vm.gui_session = self.owner
        self.owner.vm = vm
        self.owner.controls = Controls(self.owner)
        self.call = self.owner.controls.dispatch
        return vm

    def fails(self, code, method, **p):
        with self.assertRaises(ProtocolError) as caught:
            self.call(method, p)
        self.assertEqual(caught.exception.code, code)

    def test_every_native_setting_persists_with_native_apply_timing(self):
        file = self.game / "emuera.config"
        file.write_bytes(codecs.BOM_UTF8 + b"; retain\r\n")
        vm = self.boot(True)
        covered = set()
        for scope in ("main", "debug"):
            items = self.call("config.describe", {"scope": scope})["items"]
            for item in items:
                with self.subTest(key=item["key"]):
                    native = self.inventory[item["inventory_id"]]
                    self.assertEqual((native["type"], native["label"]), (item["type"], item["label"]))
                    if item["type"] == "bool":
                        value = not item["active"]
                    elif item["type"] == "int":
                        value = item["min"] if item["min"] != item["active"] else item["max"]
                    elif item["type"] == "Color":
                        value = [4, 5, 6]
                    elif "choices" in item:
                        value = next(v for v in item["choices"] if v != item["active"])
                    else:
                        value = "日本語"
                    key = {"key": item["key"], "scope": scope}
                    result = self.call("config.set", {**key, "value": value})
                    self.assertEqual(result["persisted"], value)
                    self.assertEqual(self.call("config.get", key)["active"], item["active"])
                    file = self.game / item["file"]
                    text = file.read_text("utf-8-sig" if scope == "main" else "cp932")
                    self.assertIn(item["label"] + ":", text)
                    covered.add(native["id"])
        self.assertEqual(covered, {k for k, v in self.inventory.items() if v["kind"] == "setting"})
        self.assertTrue((self.game/"emuera.config").read_bytes().startswith(codecs.BOM_UTF8))
        self.assertIn(b"; retain\r\n", (self.game/"emuera.config").read_bytes())
        self.boot(True)
        for scope in ("main", "debug"):
            for item in self.call("config.describe", {"scope": scope})["items"]:
                self.assertEqual(item["active"], item["persisted"], item["key"])

    def test_fixed_overlay_typed_errors_and_cancel(self):
        case = self.inventory["A08.config.save"]
        (self.game/"CSV/_fixed.config").write_text("FontSize:18\n","cp932")
        self.boot()
        self.assertEqual(self.call("config.get", {"key":"WindowX"})["active"], case["given"]["active"]["WindowX"])
        self.fails("config_fixed", "config.set", key="FontSize", value=20)
        self.fails("invalid_config_value", "config.set", key="WindowX", value=True)
        self.fails("invalid_config_value", "config.set", key="WindowX", value=999999)
        self.fails("unknown_config_key", "config.get", key="bad")
        self.fails("debug_disabled", "config.get", scope="debug", key="DebugWindowWidth")
        self.assertFalse((self.game/"emuera.config").exists())
        result = self.call("config.set", {"key":"WindowX", "value":800})
        self.assertEqual((result["persisted"],result["active"]), (800,760))
        self.boot()
        self.assertEqual(self.call("config.get", {"key":"WindowX"})["active"],800)
        self.assertEqual(self.call("app.invoke", {"action":"reboot","confirmed":False}), {"cancelled":True})

    def test_cli_static_dynamic_trycall_and_goto(self):
        # Same source exercises the normal VM (including missing optional labels)
        # while A08's wire test adds the GUI-only retired-caller lifetime.
        source = ("@MAIN\nA = 40\nCALL V\nLOCALS = V\nCALLFORM %LOCALS%\n"
                  "TRYCALL MISSING\nGOTO END\nA = 0\n$END\nPRINTFORML CLI={A}\nQUIT\n"
                  "@V\nA += 1\nRETURN\n")
        self.main.write_text(source,"utf-8-sig")
        engine = os.environ.get("PYEMUERA_TEST_PYZ") or Path(__file__).resolve().parents[1]/"run_pyemuera.py"
        child = subprocess.run([sys.executable,"-B","-S",str(engine),str(self.game),"--entry","MAIN"],
                               capture_output=True,timeout=8,check=True)
        self.assertIn(b"CLI=42",child.stdout)

    def test_batch_config_validation_precedes_writing(self):
        self.boot()
        self.fails("invalid_config_value","config.set",values={"WindowX":800,"WindowY":False})
        self.assertFalse((self.game/"emuera.config").exists())
        actual = self.call("config.set",{"values":{"WindowX":800,"WindowY":600}})
        self.assertEqual([(i["active"],i["persisted"]) for i in actual["items"]],[(760,800),(480,600)])

    def test_debug_execution_and_restore(self):
        self.main.write_text("@MAIN\nA = 7\nCALL SUB\nQUIT\n@SUB\nDEBUGPRINTL discarded\n"
                             "DEBUGCLEAR\nDEBUGPRINT raw\nDEBUGPRINTFORML ={A}\nINPUT\nRETURN\n","utf-8-sig")
        vm = self.boot(True)
        def inspect(*args):
            case = self.inventory["A08.debug-command"]
            command = lambda text: self.call("debug.invoke", {"action":"command","erb_text":text})
            trace = self.call("debug.inspect", {"kind":"trace"})
            self.assertEqual([f["function"] for f in trace["frames"]], ["MAIN","SUB"])
            self.assertEqual(trace["frames"][-1]["line"],10)
            self.assertEqual(self.call("debug.inspect", {"kind":"console"})["lines"], ["raw=7"])
            self.assertEqual(command(case["steps"][0][1])["value"],"8")
            self.assertEqual(command(case["steps"][1][1])["value"],"9")
            with self.assertRaises(ProtocolError):
                command(case["steps"][2][1])
            initial = vm.rng.getstate() if hasattr(vm.rng,"getstate") else None
            exprs = ["A", '"表示"', "RAND:100", "0 && A++", "A++", "A / 0"]
            self.call("debug.invoke", {"action":"watch_set","expressions":exprs})
            watch = self.call("debug.inspect", {"kind":"watch"})["rows"]
            self.assertEqual([r.get("value") for r in watch[:2]], ["9","表示"])
            self.assertIn(int(watch[2]["value"]), range(100))
            self.assertEqual([w["value"] for w in watch[3:5]], ["0","9"])
            self.assertEqual(watch[5]["error"]["code"], "E_ARITH")
            self.assertEqual(vm.get("A"),10)
            if initial is not None:
                self.assertNotEqual(vm.rng.getstate(), initial)
            self.assertEqual(self.call("debug.inspect", {"kind":"trace"}),trace)
            self.assertEqual(self.owner.wait, {"input_id":"1"})
            self.call("debug.invoke", {"action":"topmost","value":False})
            self.assertFalse(self.call("debug.inspect", {"kind":"state"})["topmost"])
            self.assertFalse((self.game/"debug/debug.config").exists())
            self.call("debug.invoke", {"action":"close"})
            self.assertEqual((self.game/"debug/watchlist.csv").read_bytes(), ("\r\n".join(exprs)+"\r\n").encode("cp932"))
            self.assertIn("raw=7", (self.game/"debug/console.log").read_text("cp932"))
            self.assertFalse((self.game/"debug/trace.log").exists())
            (self.game/"debug/watchlist.csv").write_text("A+1\n", "cp932")
            self.call("debug.invoke", {"action":"open"})
            self.assertEqual(self.call("debug.inspect", {"kind":"watch"})["rows"][0]["value"],"11")
            return "0", False
        vm.console._read_input_entry = inspect
        vm.run("MAIN")

    def test_title_log_paths_and_reload_selection(self):
        vm = self.boot()
        vm.set("WINDOW_TITLE","原文")
        self.assertEqual(self.call("app.state", {})["caption"], vm.get("WINDOW_TITLE"))
        vm.console.write("原文", True)
        vm.console.write("2", True)
        vm.console.write("未確定", False)
        self.call("app.invoke", {"action":"output_log","path":"result.log"})
        self.assertEqual((self.game/"result.log").read_bytes(), codecs.BOM_UTF16_LE+"原文\r\n2\r\n".encode("utf-16-le"))
        self.fails("invalid_path", "app.invoke", action="output_log", path="../escape.log")
        self.fails("invalid_path", "app.invoke", action="output_log", path="ERB/MAIN.ERB")
        self.fails("invalid_path", "app.invoke", action="reload_files", paths=["ERB/MAIN.ERB","ERB/missing.ERB"])
        vm.program.analysis_mode = True
        self.fails("action_unavailable", "app.invoke", action="title")
        self.assertEqual(self.owner.wait["input_id"],"1")
        self.assertEqual(self.inventory["A08.title-analysis"]["contract"], "app.title")
        self.assertEqual(self.inventory["A08.log"]["contract"], "app.log")
