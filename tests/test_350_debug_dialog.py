"""P3 debug window on a disposable game and the real public JSONL v2 child."""
import gc
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from reference_gui_support import create_tk_root
from tools.reference_gui.wire import Pipe, ROOT


class DebugWindowTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / "game"
        self.folder = self.game / "debug"
        self.watch = self.folder / "watchlist.csv"
        for name in ("ERB", "CSV", "debug"):
            (self.game / name).mkdir(parents=True)
        (self.game / "ERB/main.ERB").write_text(
            "@MAIN\nA = 41\nDEBUGPRINTL 起動\nCALL INNER\nQUIT\n@INNER\nINPUT\nINPUT\nRETURN\n",
            encoding="utf-8-sig")
        env = patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": str(self.game.parent / "prefs")})
        env.start()
        self.addCleanup(env.stop)
        self.root = create_tk_root(self, cleanup=False)
        self.errors = []
        self.root.report_callback_exception = lambda kind, error, tb: self.errors.append(error)
        self.app = self.peer = None
        self.addCleanup(self.stop)

    def start(self, content=b"A\r\n"):
        from tools.reference_gui.menus import GameClient

        self.watch.write_bytes(content)
        engine = Path(os.environ.get("PYEMUERA_TEST_PYZ", ROOT / "run_pyemuera.py"))
        self.peer = Pipe([sys.executable, "-B", "-S", "-u", str(engine), str(self.game),
                          "--jsonl-api", "--jsonl-version", "2", "--entry", "MAIN", "--debug"])
        self.app = GameClient(self.root, self.peer, game=self.game, engine=engine)
        self.until(lambda: self.app.input and self.app.debug_window and self.app.debug_window.watch_loaded)
        self.wait = self.app.input["input_id"]
        return self.app.debug_window

    def stop(self):
        try:
            if self.app:
                self.app.close()
            else:
                self.root.destroy()
        finally:
            if self.peer:
                self.peer.close()
        self.assertEqual(self.errors, [])
        self.root = self.app = self.peer = None

    def until(self, condition):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if condition():
                return
            time.sleep(.005)
        self.fail(f"Timed out, client status {self.app.status.get()}")

    def key(self, widget, sequence):
        widget.focus_force()
        self.root.update()
        widget.event_generate(sequence)
        self.root.update()

    def test_watch_row_edit_language_save_and_reopen(self):
        dialog = self.start(b"A++\r\nA\r\n")
        self.assertEqual([dialog.menubar.entrycget(i, "label") for i in range(2)],
                         ["ファイル(F)", "設定(C)"])
        self.assertEqual([dialog.file_menu.entrycget(i, "label") for i in range(3)],
                         ["ウォッチリストの保存", "ウォッチリストの読込", "閉じる"])
        self.assertEqual([dialog.tabs.tab(i, "text") for i in range(3)],
                         ["変数ウォッチ", "スタックトレース", "コンソール"])
        tree = dialog.tree
        self.assertEqual(tree.set("1", "value"), "42")
        self.assertEqual(len(tree.get_children()), 3)
        tree.focus("1")
        self.key(tree, "<F2>")
        self.assertTrue(dialog.editor.winfo_ismapped())
        dialog.editor.insert("end", "+")
        dialog.command.insert(0, "途中")
        self.app.set_ui_language("en")
        self.root.update()
        self.assertEqual(dialog.editor.get(), "A+")
        self.assertEqual(dialog.command.get(), "途中")
        self.assertEqual(dialog.tabs.index("current"), 0)
        self.assertEqual(dialog.file_menu.entrycget(0, "label"), "Save watch list")
        self.assertEqual(tree.heading("value", "text"), "Value")
        self.assertEqual(dialog.tabs.tab(1, "text"), "Stack trace")
        dialog.editor.insert("end", "1")
        self.key(dialog.editor, "<Return>")
        self.until(lambda: tree.set("1", "value") == "43")
        x, y, width, height = tree.bbox("2", "expression")
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            tree.event_generate(event, x=x+width//2, y=y+height//2)
        self.root.update()
        self.assertTrue(dialog.editor.winfo_ismapped())
        dialog.editor.insert(0, '"日本"')
        self.key(dialog.editor, "<Return>")
        self.until(lambda: tree.set("2", "value") == "日本")
        self.assertEqual(len(tree.get_children()), 4)
        self.key(tree, "<F2>")
        dialog.editor.delete(0, "end")
        self.key(dialog.editor, "<Escape>")
        self.assertEqual(dialog.expressions(), ["A++", "A+1", '"日本"'])
        dialog.file_menu.invoke(0)
        self.until(lambda: not dialog.busy)
        self.assertEqual(self.watch.read_bytes(), 'A++\r\nA+1\r\n"日本"\r\n'.encode("cp932"))
        self.assertFalse((self.folder / "console.log").exists())
        dialog.file_menu.invoke(2)
        self.until(lambda: self.app.debug_window is None)
        self.assertEqual(self.app.input["input_id"], self.wait)
        self.assertFalse(self.app.closed)
        self.assertTrue((self.folder / "console.log").is_file())
        self.assertFalse((self.folder / "trace.log").exists())
        self.key(self.app.entry, "<Control-d>")
        self.until(lambda: self.app.debug_window and self.app.debug_window.watch_loaded)
        reopened = self.app.debug_window
        self.assertEqual(reopened.language, "en")
        # Neither editing other rows, switching language, saving nor closing ran A++.
        self.assertEqual(reopened.tree.set("0", "value"), "42")
        self.assertIn("A+1 = 44", reopened.values.get("1.0", "end"))
        self.key(self.app.entry, "<Control-r>")
        self.until(lambda: reopened.tree.set("0", "value") == "43")
        self.key(reopened.tree, "<Delete>")
        self.assertEqual(reopened.expressions(), ["A+1", '"日本"'])
        reopened.close()
        self.until(lambda: not reopened.winfo_exists())
        self.assertEqual(self.watch.read_bytes(), 'A+1\r\n"日本"\r\n'.encode("cp932"))
        self.app.entry.insert(0, "37")
        self.app.enter(None)
        self.until(lambda: self.app.input and self.app.input["input_id"] != self.wait)

    def test_console_keys_trace_and_config(self):
        dialog = self.start()
        dialog.settings_menu.invoke(0)
        self.until(lambda: self.app.settings_window and self.app.settings_window.winfo_ismapped())
        config = self.app.settings_window
        self.assertIs(config.master, dialog)
        self.assertEqual(config.scope, "debug")
        self.assertFalse(dialog.attributes("-topmost"))
        config.buttons["size"].invoke()
        self.assertEqual(config.variables["DebugWindowWidth"].get(), str(dialog.winfo_width()))
        self.app.set_ui_language("en")
        config.buttons["cancel"].invoke()
        self.until(lambda: bool(dialog.attributes("-topmost")))
        dialog.buttons["top"].invoke()
        self.until(lambda: not dialog.attributes("-topmost"))
        self.assertFalse((self.folder / "debug.config").exists())
        dialog.tabs.select(1)
        self.until(lambda: "INNER" in dialog.trace.get("1.0", "end"))
        self.assertIn("MAIN", dialog.trace.get("1.0", "end"))
        dialog.tabs.select(2)
        self.until(lambda: "起動" in dialog.console.get("1.0", "end"))
        for text in ("A = 7", "A + 1", "INPUT"):
            dialog.command.insert(0, text)
            self.key(dialog.command, "<Return>")
            self.until(lambda: text in dialog.console.get("1.0", "end"))
        self.assertIn("\n8\n", dialog.console.get("1.0", "end"))
        self.assertIn("INPUT命令は使用できません", dialog.console.get("1.0", "end"))
        for key, text in (("<Up>", "INPUT"), ("<Up>", "A + 1"), ("<Down>", "INPUT"), ("<Down>", "")):
            self.key(dialog.command, key)
            self.assertEqual(dialog.command.get(), text)
        dialog.command.insert(0, "A + ")
        self.app.set_ui_language("ja")
        self.assertEqual(dialog.command.get(), "A + ")
        self.assertEqual(dialog.tabs.index("current"), 2)
        self.assertEqual(dialog.history, ["A = 7", "A + 1", "INPUT"])
        self.assertEqual(self.app.input["input_id"], self.wait)
        dialog.tabs.select(0)
        self.until(lambda: dialog.tree.set("0", "value") == "7")
        dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
        self.until(lambda: self.app.debug_window is None)
        self.assertIn("INPUT命令は使用できません", (self.folder / "console.log").read_text("cp932"))
        self.assertEqual(self.app.input["input_id"], self.wait)

    def test_multiline_evaluate_load_and_failed_close(self):
        dialog = self.start()
        dialog.pane.buttons["bulk"].invoke()
        dialog.watch.delete("1.0", "end")
        dialog.watch.insert("1.0", "A\n\n1/0\nA+2")
        self.app.set_ui_language("en")
        self.assertEqual(dialog.watch.get("1.0", "end-1c"), "A\n\n1/0\nA+2")
        self.key(dialog.watch, "<Control-Return>")
        self.until(lambda: "A+2 = 43" in dialog.values.get("1.0", "end"))
        self.assertTrue(dialog.tree.set("1", "value"))
        dialog.pane.buttons["save"].invoke()
        self.until(lambda: not dialog.busy)
        self.assertEqual(self.watch.read_bytes(), b"A\r\n1/0\r\nA+2\r\n")
        self.watch.write_bytes(b"A+5\r\n")
        dialog.file_menu.invoke(1)
        self.until(lambda: dialog.tree.set("0", "value") == "46")
        self.assertEqual(dialog.expressions(), ["A+5"])
        dialog.watch.insert("end", "\n" + "Z"*1025)
        dialog.close()
        self.until(lambda: not dialog.busy)
        self.assertIs(self.app.debug_window, dialog)
        self.assertIn("1024", dialog.status.get("1.0", "end"))
        self.assertTrue(dialog.watch.get("1.0", "end-1c").endswith("Z"*1025))
        self.assertEqual(self.watch.read_bytes(), b"A+5\r\n")
        dialog.watch.delete("2.0", "end")
        dialog.buttons["close"].invoke()
        self.until(lambda: self.app.debug_window is None)

    def test_io_errors_keep_drafts_and_allow_retry(self):
        dialog = self.start()
        dialog.tree.focus("0")
        self.key(dialog.tree, "<F2>")
        dialog.editor.insert("end", "+9")
        self.watch.write_bytes(b"A\r\n" * 65)
        dialog.reload_watch()
        self.until(lambda: not dialog.busy)
        self.assertEqual(dialog.editor.get(), "A+9")
        self.assertEqual(dialog.notice[0], "read_error")
        self.assertEqual(self.watch.read_bytes(), b"A\r\n" * 65)
        self.watch.write_bytes(b"A\r\n")
        self.watch.rename(self.folder / "backup.csv")
        self.watch.mkdir()
        dialog.save_watch()
        self.until(lambda: not dialog.busy)
        self.assertEqual(dialog.notice[0], "save_error")
        self.assertEqual(dialog.expressions(), ["A+9"])
        self.watch.rmdir()
        dialog.save_watch()
        self.until(lambda: not dialog.busy)
        self.assertEqual(self.watch.read_bytes(), b"A+9\r\n")
        log = self.folder / "console.log"
        log.mkdir()
        dialog.close()
        self.until(lambda: not dialog.busy)
        self.assertEqual(dialog.notice[0], "close_error")
        self.assertTrue(dialog.winfo_exists())
        self.assertEqual(self.app.input["input_id"], self.wait)
        log.rmdir()
        dialog.close()
        self.until(lambda: self.app.debug_window is None)
        self.assertIn("起動", log.read_text(encoding="cp932"))

    def test_configured_geometry_and_independent_save(self):
        config = self.folder / "debug.config"
        config.write_text("DebugWindowWidth:515\nDebugWindowHeight:390\nDebugWindowTopMost:NO\n"
                          "DebugSetWindowPos:YES\nDebugWindowPosX:40\nDebugWindowPosY:52\n", encoding="cp932")
        dialog = self.start()
        self.until(lambda: dialog.winfo_width() == 515 and dialog.winfo_height() == 390)
        self.assertFalse(dialog.top.get())
        dialog.buttons["settings"].invoke()
        self.until(lambda: self.app.settings_window and self.app.settings_window.winfo_ismapped())
        settings = self.app.settings_window
        settings.fields["DebugWindowWidth"].set("620")
        settings.buttons["save"].invoke()
        self.until(lambda: self.app.settings_window is None)
        self.assertIn("デバッグウィンドウ幅:620", config.read_text(encoding="cp932"))
        self.assertEqual(dialog.winfo_width(), 515)
        self.assertEqual(self.watch.read_bytes(), b"A\r\n")
        self.assertFalse((self.folder / "console.log").exists())
        self.assertFalse(dialog.top.get())

    def test_unreadable_watch_file_is_not_truncated_on_close(self):
        data = b"A\r\n" * 65
        dialog = self.start(data)
        self.assertIn("64", dialog.status.get("1.0", "end"))
        dialog.close()
        self.until(lambda: self.app.debug_window is None)
        self.assertEqual(self.watch.read_bytes(), data)
        self.assertTrue((self.folder / "console.log").is_file())
