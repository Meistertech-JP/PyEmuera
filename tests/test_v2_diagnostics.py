"""Public diagnostic decisions, source selection and Tk-side editor arguments."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from reference_gui_support import create_tk_root
from tools.reference_gui.wire import Pipe, PROTOCOL


ROOT = Path(__file__).resolve().parents[1]
ENGINE = os.environ.get("PYEMUERA_TEST_PYZ") or str(ROOT / "run_pyemuera.py")


class DiagnosticGame(unittest.TestCase):
    def test_optional_windows_sound_module_never_blocks_the_diagnostic(self):
        import ctypes
        from unittest.mock import Mock
        from tools.reference_gui import diagnostics

        root = Mock()
        with patch.object(diagnostics.os, "name", "nt"), patch.dict(sys.modules, winsound=None), \
                patch.object(ctypes, "WinDLL", create=True) as dll:
            for name, value in (("hand", 0x10), ("asterisk", 0x40)):
                diagnostics.sound(root, name)
                dll.return_value.MessageBeep.assert_called_with(value)
            root.bell.assert_not_called()
            dll.side_effect = OSError("no MessageBeep")
            diagnostics.sound(root, "hand")
            root.bell.assert_called_once_with()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.game = Path(directory.name)
        (self.game / "ERB").mkdir()
        (self.game / "CSV").mkdir()
        self.source = self.game / "ERB" / "日本 語.ERB"

    def child(self, script, *flags):
        self.source.write_text("@MAIN\n" + script + "\n", encoding="utf-8-sig")
        cmd = [sys.executable, "-B", "-S", "-u", ENGINE, str(self.game), "--jsonl-api", "--jsonl-version", "2"]
        peer = Pipe(cmd + (list(flags) if flags else ["--entry", "MAIN"]))
        self.addCleanup(peer.close)
        return peer

    def connect(self, script, *flags, confirm=True):
        self.peer = self.child(script, *flags)
        hello = self.peer.receive(8)
        self.assertIn("diagnostic.editor", hello["capabilities"])
        self.session, self.epoch = hello["session"], hello["epoch"]
        self.number = 0
        self.rpc("client.attach", {"host_capabilities": ["viewport", "font.measure"] + (["confirm"] if confirm else [])})

    def send(self, method, params):
        self.number += 1
        rid = str(self.number)
        self.peer.send(dict(protocol=PROTOCOL, session=self.session, epoch=self.epoch, id=rid, method=method, params=params))
        return rid

    def until(self, **match):
        deadline = time.monotonic() + 12
        while True:
            msg = self.peer.receive(max(0, deadline - time.monotonic()))
            if all(msg.get(k) == v for k, v in match.items()):
                return msg
            if msg.get("event") == "host.request":
                if msg["operation"] == "font.measure":
                    value = dict(width=len(msg["params"]["text"]) * 9, height=18, ascent=15, descent=3)
                elif msg["operation"] == "viewport":
                    value = dict(width=640, height=400, dpi=96, focused=True)
                else:
                    self.fail(msg)
                self.send("host.reply", dict(request_id=msg["request_id"], result=value))
            elif msg.get("event") == "frame.present":
                self.send("frame.ack", {"frame_id": msg["frame_id"]})
            elif msg.get("event") in ("diagnostic", "session.ended"):
                self.fail(msg)

    def rpc(self, method, params):
        return self.until(id=self.send(method, params))

    def confirm(self, kind):
        msg = self.until(operation="confirm")
        self.assertEqual(msg["params"]["kind"], kind)
        self.assertEqual(msg["params"]["choices"], ["yes", "no"])
        return msg

    def answer(self, msg, answer):
        return self.rpc("host.reply", {"request_id": msg["request_id"], "result": {"answer": answer}})

    def startup_files(self):
        (self.game / "emuera.config").write_text("FPS:bad\n", encoding="utf-8-sig")
        (self.game / "CSV/_Replace.csv").write_text("MoneyLabel,Y\nMaxShopItem,invalid\n", encoding="utf-8-sig")

    def test_config_yes_stops_before_replace_and_vm_creation(self):
        self.startup_files()
        self.connect("QUIT")
        msg = self.confirm("config")
        self.assertIn("emuera.config:1", msg["params"]["details"][0])
        self.assertEqual(self.rpc("get_state", {})["result"]["phase"], "starting")
        self.assertEqual(self.answer(msg, True)["error"]["code"], "invalid_params")
        self.assertTrue(self.answer(msg, "yes")["ok"])
        err = self.until(event="diagnostic")
        self.assertEqual((err["code"], err["sound"]), ("E_INITIALIZATION_STOPPED", None))
        self.assertEqual(self.until(event="session.ended")["reason"], "game_error")
        self.assertEqual(self.rpc("diagnostic.editor", {})["result"]["file"], str(self.game / "emuera.config"))
        self.assertEqual(self.answer(msg, "no")["error"]["code"], "stale_host_request")

    def test_replace_yes_and_selected_csv_line(self):
        self.startup_files()
        self.connect("QUIT")
        self.answer(self.confirm("config"), "no")
        self.answer(self.confirm("replace"), "yes")
        err = self.until(event="diagnostic")
        self.assertEqual((err["file"], err["line"]), ("CSV/_Replace.csv", 2))
        self.assertEqual(self.until(event="session.ended")["reason"], "game_error")

    def test_both_no_continue_with_pre_error_settings(self):
        self.startup_files()
        self.connect("INPUTS\nQUIT")
        self.answer(self.confirm("config"), "no")
        self.answer(self.confirm("replace"), "no")
        self.until(event="input.requested")
        self.assertEqual(self.rpc("get_variable", {"name": "MONEYLABEL"})["result"]["variable"]["value"], "Y")

    def test_legacy_host_skips_prompt_and_source_query_without_error(self):
        self.startup_files()
        self.connect("QUIT", confirm=False)
        self.assertEqual(self.until(event="session.ended")["reason"], "normal")
        self.assertEqual(self.rpc("diagnostic.editor", {})["error"]["code"], "no_source")

    def test_request_awaits_human_beyond_normal_timeout_and_shutdown_interrupts(self):
        self.startup_files()
        self.connect("QUIT")
        self.confirm("config")
        time.sleep(5.15)
        self.assertEqual(self.rpc("get_state", {})["result"]["phase"], "starting")
        self.assertEqual(self.rpc("shutdown", {})["result"]["phase"], "closed")
        self.assertEqual(self.peer.proc.wait(timeout=3), 0)

    def test_loop_no_resets_budget_then_yes_reports_current_source_and_hand(self):
        (self.game / "emuera.config").write_text("InfiniteLoopAlertTime:1\nEditorType:SAKURA\n", encoding="utf-8")
        self.connect("WHILE 1\nA += 1\nWEND")
        for answer in ("no", "yes"):
            msg = self.confirm("infinite_loop")
            self.assertEqual(msg["params"]["lines"], 10000)
            self.assertGreaterEqual(msg["params"]["elapsed_ms"], 1)
            self.answer(msg, answer)
        err = self.until(event="diagnostic")
        self.assertEqual((err["code"], err["sound"], err["line"]), ("E_INFINITE_LOOP", "hand", msg["params"]["line"]))
        self.assertEqual(self.until(event="session.ended")["reason"], "game_error")
        source = self.rpc("diagnostic.editor", {})["result"]
        self.assertEqual((source["file"], source["line"], source["EditorType"]), (str(self.source), err["line"], "SAKURA"))

    def test_disabled_loop_alert_preserves_explicit_step_budget(self):
        (self.game / "emuera.config").write_text("InfiniteLoopAlertTime:0\n", encoding="utf-8")
        self.connect("WHILE 1\nA += 1\nWEND", "--entry", "MAIN", "--max-steps", "12000")
        self.assertEqual(self.until(event="diagnostic")["code"], "E_LIMIT")

    def test_analysis_writes_native_log_and_asterisk_without_gameplay(self):
        self.connect("THROW unreachable", "--analysis", str(self.source))
        msg = self.until(event="diagnostic")
        while msg.get("severity") == "warning":
            msg = self.until(event="diagnostic")
        self.assertEqual((msg["code"], msg["sound"], msg["severity"]), ("I_ANALYSIS_COMPLETE", "asterisk", "info"))
        self.assertIn(msg["message"], (self.game / "Analysis.log").read_text(encoding="utf-16"))
        self.assertEqual(self.until(event="session.ended")["reason"], "analysis_complete")

    def test_selected_caller_and_unreported_file_are_distinguished(self):
        self.connect("CALL INNER\nQUIT\n@INNER\nTHROW diagnostic probe")
        err = self.until(event="diagnostic")
        call = next(row for row in err["stack"] if row["function"] == "MAIN")
        self.until(event="session.ended")
        selected = {"file": call["file"], "line": call["line"]}
        got = self.rpc("diagnostic.editor", selected)["result"]
        self.assertEqual((got["file"], got["line"]), (str(self.source), 2))
        self.assertEqual(self.rpc("diagnostic.editor", dict(selected, line=99))["error"]["code"], "no_source")

    def test_analysis_opens_position_in_explicit_external_erb(self):
        with tempfile.TemporaryDirectory() as other:
            external = Path(other) / "outside.ERB"
            external.write_text('@MAIN\nPRINTFORML {\n', encoding="utf-8-sig")
            self.connect("QUIT", "--analysis", str(external))
            positions = []
            while True:
                row = self.until(event="diagnostic")
                if row["severity"] == "info":
                    break
                if row["file"] == str(external):
                    positions.append(dict(file=row["file"], line=row["line"]))
            self.until(event="session.ended")
            self.assertIn(dict(file=str(external), line=2), positions)
            result = self.rpc("diagnostic.editor", dict(file=str(external), line=2))["result"]
            self.assertEqual((result["file"], result["line"]), (str(external), 2))

    def test_editor_modes_child_observes_argument_boundaries(self):
        from tools.reference_gui.diagnostics import editor_command
        filename = str(self.source)
        for mode, prefix, expected in [
            ("SAKURA", "", ["-Y=73"]), ("TERAPAD", "", ["/jl=73"]), ("EMEDITOR", "", ["/l", "73"]),
            ("USER_SETTING", "", []), ("USER_SETTING", "--line=", ["--line=73"]),
            ("USER_SETTING", '--profile "profile one" --line ', ["--profile", "profile one", "--line", "73"])
        ]:
            with self.subTest(mode=mode, prefix=prefix):
                cmd = editor_command(dict(TextEditor=sys.executable, EditorType=mode, EditorArgument=prefix,
                                          file=filename, line=73))
                probe = [cmd[0], "-c", "import sys,json;print(json.dumps(sys.argv[1:]))", *cmd[1:]]
                self.assertEqual(json.loads(subprocess.check_output(probe)), [*expected, filename])

    def wait_tk(self, root, app, predicate):
        deadline = time.monotonic() + 10
        while not predicate() and time.monotonic() < deadline:
            root.update()
            time.sleep(.005)
        self.assertTrue(predicate(), app.status.get())

    def test_tk_analysis_completion_and_abrupt_disconnect(self):
        from tools.reference_gui.client import Client
        from tools.reference_gui.diagnostics import sound

        for analysis in (True, False):
            with self.subTest(analysis=analysis), patch("tools.reference_gui.diagnostics.sound", wraps=sound) as play:
                root = create_tk_root(self)
                peer = self.child("INPUTS", "--analysis", str(self.source)) if analysis else self.child("INPUTS")
                app = Client(root, peer)
                if analysis:
                    self.wait_tk(root, app, lambda: app.diagnostics.ended)
                    expected, message = "asterisk", "ファイル解析終了"
                else:
                    self.wait_tk(root, app, lambda: app.input is not None)
                    peer.proc.kill()
                    expected, message = "hand", app.diagnostics.label("disconnect")
                self.wait_tk(root, app, lambda: app.diagnostics.notice.winfo_ismapped()
                             and message in app.diagnostics.notice.cget("text"))
                play.assert_called_once_with(root, expected)

    def test_tk_decision_fatal_source_editor_success_and_failure(self):
        from tools.reference_gui.menus import GameClient

        root = create_tk_root(self)
        result = self.game / "observed.json"
        code = ("import sys,json,pathlib;pathlib.Path(sys.argv[2]).parents[1].joinpath('observed.json')"
                ".write_text(json.dumps([sys.argv[1],sys.argv[2]]))")
        config = f'TextEditor:{sys.executable}\nEditorType:USER_SETTING\nEditorArgument: -c "{code}" \nFPS:bad\n'
        (self.game / "emuera.config").write_text(config, encoding="utf-8-sig")
        peer = self.child("THROW diagnostic probe")
        app = GameClient(root, peer, game=self.game)
        def wait(predicate):
            self.wait_tk(root, app, predicate)
        wait(lambda: app.diagnostics.no.winfo_ismapped())
        self.assertIn("コンフィグファイルに異常", app.diagnostics.notice.cget("text"))
        app.diagnostics.no.invoke()
        wait(lambda: app.diagnostics.open_button.winfo_ismapped() and app.diagnostics.ended)
        self.assertIn("日本 語.ERB:2", app.diagnostics.notice.cget("text"))
        # The Linux GUI supplies its own localized confirmation dialog.
        ask = ("tools.reference_gui.diagnostics.messagebox.askyesno" if os.name == "nt"
               else "tools.reference_gui.diagnostics.ask_explicit_yes_no")
        with patch(ask, return_value=True) as confirm:
            app.diagnostics.open_button.invoke()
            wait(lambda: result.is_file() and result.stat().st_size > 0)
        confirm.assert_called_once()
        self.assertEqual(json.loads(result.read_text()), ["2", str(self.source)])
        with patch("tools.reference_gui.diagnostics.subprocess.Popen", side_effect=OSError), \
             patch(ask, return_value=True) as confirm:
            app.diagnostics.open_button.invoke()
            wait(lambda: app.status.get() == "エディタを開くことができませんでした")
        confirm.assert_called_once()
        app.status.set("")
        self.source.unlink()
        app.diagnostics.open_button.invoke()
        wait(lambda: app.status.get() == "エディタを開くことができませんでした")

        # Status changes, a diagnostic and its details window must respect both
        # the configured size and a size chosen later by the user.
        import tkinter as tk
        from tkinter import ttk
        message = "長い診断" * 1024 + "\nEnd of message"
        for geometry in ("", "480x360"):
            with self.subTest(geometry=geometry):
                app.diagnostics.clear()
                app.status.set("ready")
                root.geometry(geometry)
                root.update()
                def size():
                    return root.winfo_geometry(), root.winfo_reqwidth(), root.winfo_reqheight()
                before = size()
                app.handle(dict(protocol=PROTOCOL, type="result", id="probe", ok=False,
                                session=app.session, epoch=app.epoch, error={"message": message}))
                root.update()
                self.assertEqual(size(), before)
                self.assertEqual(app.status.get(), str({"message": message}))
                app.diagnostics.diagnostic({"message": message})
                root.update()
                self.assertEqual(size(), before)
                for button, expected in ((app.status_details, app.status.get()), (app.diagnostics.details, message)):
                    button.invoke()
                    window, = [child for child in root.winfo_children() if isinstance(child, tk.Toplevel)]
                    box, = [child for child in window.winfo_children() if isinstance(child, tk.Text)]
                    self.assertEqual(box.get("1.0", "end-1c"), expected)
                    copy, = [child for child in window.winfo_children() if isinstance(child, ttk.Button)]
                    with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as append:
                        copy.invoke()
                        append.assert_called_once_with(expected)
                    root.update()
                    self.assertEqual(size(), before)
                app.diagnostics.clear()
                app.status.set("ready")
                root.update()
                self.assertEqual(size(), before)
                self.assertEqual(app.status_label.cget("text"), "ready")
