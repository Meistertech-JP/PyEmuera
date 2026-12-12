"""Display language, JSONL operation routing, and the two configuration owners."""
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from weakref import ref

from reference_gui_support import create_tk_root
from tools.reference_gui.i18n import MESSAGES
from tools.reference_gui.ui_settings import load_language, save_language, settings_directory
from tools.reference_gui.wire import Pipe, ROOT


def submenu(menu, label):
    return menu.nametowidget(menu.entrycget(label, "menu"))


def labels(menu):
    return [menu.entrycget(index, "label") for index in range(menu.index("end") + 1)]


class PreferencesTest(unittest.TestCase):
    def test_default_preserves_unknown_fields_and_invalid_files(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": folder}):
            path = settings_directory() / "gui.json"
            self.assertEqual(load_language(), "ja")
            self.assertFalse(path.exists())
            path.write_text('{"extra":42,"language":"invalid"}', encoding="utf-8")
            self.assertEqual(load_language(), "ja")
            save_language("en")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"extra":42, "language":"en"})
            path.write_bytes(b"{")
            self.assertEqual(load_language(), "ja")
            with self.assertRaises(ValueError):
                save_language("en")
            self.assertEqual(path.read_bytes(), b"{")
            self.assertTrue(all(set(row) == {"ja", "en"} for row in MESSAGES.values()))


class MenuLanguageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / "game"
        self.preferences = self.game.parent / "settings"
        env = patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": str(self.preferences)})
        env.start()
        self.addCleanup(env.stop)
        self.root = self.app = self.peer = None
        self.addCleanup(self.stop)
        for folder in ("ERB", "CSV", "debug"):
            (self.game / folder).mkdir(parents=True)
        (self.game / "ERB/main.ERB").write_text(
            "@MAIN\nA = 42\nPRINTL 日本語の原文\nINPUTS\nPRINTFORML value=%RESULTS%\nINPUTS\nQUIT\n",
            encoding="utf-8-sig")
        (self.game / "emuera.config").write_text("ウィンドウ幅:760\n", encoding="cp932")
        (self.game / "macro.txt").write_text("マクロキーF1:demo\n", encoding="cp932")
        (self.game / "debug/watchlist.csv").write_bytes(b"A\r\n")

    def start(self, debug=False):
        from tools.reference_gui.menus import GameClient
        self.stop()
        self.root = create_tk_root(self, cleanup=False)
        engine = Path(os.environ.get("PYEMUERA_TEST_PYZ", ROOT / "run_pyemuera.py"))
        command = [sys.executable, "-B", "-S", str(engine), str(self.game),
                   "--jsonl-api", "--jsonl-version", "2", "--entry", "MAIN"]
        if debug:
            command.append("--debug")
        self.peer = Pipe(command)
        self.app = GameClient(self.root, self.peer, game=self.game, engine=engine)
        self.until(lambda: self.app.input and self.app.menubar and self.app.state_info)

    def stop(self):
        root, app, peer = self.root, self.app, self.peer
        if root is None:
            return
        self.root = self.app = self.peer = None
        try:
            if app is None:
                root.destroy()
            else:
                app.close()
        finally:
            if peer is not None:
                peer.close()
        del root, app, peer
        # Finalize Tk-owned cycles before a later session starts a pipe thread.
        gc.collect()

    def until(self, condition):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.root.update()
            if result := condition():
                return result
            time.sleep(.005)
        self.fail("The window did not reach the expected state")

    def language_menu(self):
        product = submenu(self.app.menubar, "PyEmuera")
        return submenu(product, "表示言語" if self.app.ui_language == "ja" else "Display language")

    def runtime_menu(self):
        product = submenu(self.app.menubar, "PyEmuera")
        japanese = self.app.ui_language == "ja"
        developer = submenu(product, "開発者向け機能" if japanese else "Developer tools")
        return submenu(developer, "ランタイム（JSONL API）" if japanese else "Runtime (JSONL API)")

    def test_ui_t09_language_menu_preserves_methods_and_game(self):
        import tkinter as tk
        from tkinter import ttk
        methods = ("get_state", "display.history", "input.edit", "app.state", "app.actions",
                   "app.invoke", "config.describe", "config.get", "config.set", "debug.describe",
                   "debug.inspect", "debug.invoke", "get_variable", "get_range")
        self.start()
        self.assertEqual(self.app.ui_language, "ja")
        self.assertEqual(labels(self.app.menubar)[:3], ["ファイル", "ヘルプ", "PyEmuera"])
        jp = labels(self.runtime_menu())
        self.assertEqual(jp[0], "実行状態の取得 (get_state)")
        self.assertEqual(tuple(row.rsplit(" (", 1)[1][:-1] for row in jp), methods)
        self.runtime_menu().invoke("変数の取得 (get_variable)")
        dialog = next(w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel))
        params = next(w for w in dialog.winfo_children() if isinstance(w, ttk.Entry))
        run = next(w for w in dialog.winfo_children() if isinstance(w, ttk.Button))
        output = next(w for w in dialog.winfo_children() if isinstance(w, tk.Text))
        params.delete(0, "end")
        params.insert(0, '{"name":"A"}')
        token = (self.app.epoch, self.app.input["input_id"])
        self.root.update()
        self.language_menu().invoke("English")
        self.assertEqual(dialog.title(), "Get variable (get_variable)")
        self.assertEqual(run.cget("text"), "Run")
        en = labels(self.runtime_menu())
        self.assertEqual(en[0], "Get execution state (get_state)")
        self.assertEqual(tuple(row.rsplit(" (", 1)[1][:-1] for row in en), methods)
        self.assertTrue(all(a != b for a, b in zip(jp, en)))
        self.assertEqual(params.get(), '{"name":"A"}')
        run.invoke()
        self.until(lambda: '"42"' in output.get("1.0", "end"))
        self.assertEqual((self.app.epoch, self.app.input["input_id"]), token)
        self.assertTrue(any("日本語の原文" in n.get("text", "") for n in self.app.nodes.values()))
        self.language_menu().invoke("日本語")
        self.assertEqual(labels(self.runtime_menu()), jp)

    def test_exit_confirmation_text_cancel_and_accept(self):
        self.start()
        token = self.app.input["input_id"]
        for language, title, message, cancel in (
            ("ja", "終了", "ゲームを終了します", "キャンセル"),
            ("en", "Exit", "Exit the game.", "Cancel"),
        ):
            self.app.set_ui_language(language)
            with patch("tools.reference_gui.menus.confirm_exit", return_value=False) as confirm:
                self.app.file_menu.invoke(title)
                confirm.assert_called_once_with(self.root, title, message, cancel)
            self.root.update()
            self.assertEqual(self.app.input["input_id"], token)
            self.assertFalse(self.app.closed)
            self.assertFalse(self.app.exiting)
        with (patch("tools.reference_gui.menus.confirm_exit", return_value=True),
              patch.object(self.app, "close") as close):
            self.app.file_menu.invoke("Exit")
            self.until(lambda: self.app.exiting and close.called)
            close.assert_called_once()

    def test_version_label_and_menu_share_a_row(self):
        self.start(debug=True)
        label = self.app.version_label
        self.assertEqual(label.cget("text"), "PyEmuera 3.5.0")
        self.assertEqual(labels(self.app.menubar)[:3], ["ファイル", "デバッグ", "ヘルプ"])
        self.assertNotIn("PyEmuera 3.5.0", labels(self.app.menubar))
        self.assertEqual(label.winfo_class(), "TLabel")
        self.assertFalse(label.bind("<ButtonPress-1>"))
        for language in ("ja", "en"):
            self.app.set_ui_language(language)
            for width in (440, 900):
                self.root.geometry(f"{width}x480")
                self.root.update()
                row = self.app.menu_row
                buttons = self.app.menu_buttons.winfo_children()
                self.assertEqual(label.winfo_rootx() + label.winfo_width(), row.winfo_rootx() + row.winfo_width())
                self.assertGreaterEqual(label.winfo_rootx(), buttons[-1].winfo_rootx() + buttons[-1].winfo_width())
                expected = labels(self.app.menubar)
                if language == "ja":
                    expected[:3] = ["ファイル(F)", "デバッグ(D)", "ヘルプ(H)"]
                self.assertEqual([b.cget("text") for b in buttons], expected)
                self.assertEqual([int(b.cget("underline")) for b in buttons[:3]],
                                 [title.index(letter) for title, letter in zip(expected, "FDH")])
        self.app.state_info["menu_visible"] = False
        self.app.update_menu()
        self.root.update()
        self.assertFalse(label.winfo_ismapped())
        self.app.state_info.update(menu_visible=True, debug=False)
        self.app.update_menu()
        self.root.update()
        self.assertTrue(label.winfo_ismapped())
        self.assertNotIn("Debug", labels(self.app.menubar))

    def test_ui_t10_native_and_gui_settings_have_separate_files(self):
        from tkinter import ttk
        self.start(debug=True)
        self.assertEqual(labels(self.app.menubar)[:4], ["ファイル", "デバッグ", "ヘルプ", "PyEmuera"])
        self.assertEqual(labels(self.app.help_menu), ["設定(C)"])
        original = {p: p.read_bytes() for p in self.game.rglob("*") if p.is_file()}
        self.language_menu().invoke("English")
        self.assertEqual(original, {p: p.read_bytes() for p in self.game.rglob("*") if p.is_file()})
        path = self.preferences / "gui.json"
        gui_bytes = path.read_bytes()
        self.assertEqual(json.loads(gui_bytes), {"language": "en"})
        self.app.help_menu.invoke("Settings")
        dialog = self.until(lambda: self.app.settings_window)
        dialog.tabs.select(dialog.pages["window"])
        self.until(lambda: dialog.fields["WindowX"].winfo_ismapped())
        self.assertEqual(dialog.tabs.tab(dialog.tabs.select(), "text"), "Window")
        self.assertIsInstance(dialog.fields["WindowX"], ttk.Spinbox)
        self.assertEqual(dialog.fields["WindowX"].get(), "760")
        dialog.fields["WindowX"].set("800")
        save = dialog.buttons["save"]
        self.assertIsInstance(save, ttk.Button)
        self.assertTrue(save.winfo_ismapped())
        self.assertEqual(save.cget("text"), "Save")
        save.invoke()
        self.until(lambda: self.app.settings_window is None)
        native = self.game / "emuera.config"
        self.assertIn("ウィンドウ幅:800", native.read_text(encoding="cp932"))
        self.assertEqual(path.read_bytes(), gui_bytes)
        self.assertTrue(all(p.read_bytes() == data for p, data in original.items() if p != native))
        del dialog, save
        self.start()
        self.assertEqual(self.app.ui_language, "en")
        self.assertEqual(labels(self.app.menubar)[:3], ["File", "Help", "PyEmuera"])

    def test_settings_dialog_releases_after_cancel_save_and_reboot(self):
        from tkinter import ttk

        self.start()
        config = self.game / "emuera.config"
        original = config.read_bytes()
        epoch = self.app.epoch
        input_id = self.app.input["input_id"]
        self.until(lambda: self.root.winfo_ismapped() and self.app.canvas.winfo_width() == 760)

        def edit_and_close(width, action):
            self.app.help_menu.invoke("設定")
            dialog = self.until(lambda: self.app.settings_window)
            reference = ref(dialog)
            dialog.tabs.select(dialog.pages["window"])
            field = dialog.fields["WindowX"]
            self.until(lambda: dialog.winfo_ismapped() and field.winfo_ismapped())
            self.assertEqual(dialog.tabs.tab(dialog.tabs.select(), "text"), "ウィンドウ")
            self.assertIsInstance(field, ttk.Spinbox)
            field.delete(0, "end")
            field.insert(0, str(width))
            self.assertEqual(dialog.draft["WindowX"], str(width))
            button = next(b for b in dialog.buttons.values() if b.cget("text") == action)
            self.assertIsInstance(button, ttk.Button)
            self.assertTrue(button.winfo_ismapped())
            button.invoke()
            self.until(lambda: self.app.settings_window is None)
            return reference

        cancelled = edit_and_close(810, "キャンセル")
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual((self.app.epoch, self.app.input["input_id"]), (epoch, input_id))

        saved = edit_and_close(820, "保存")
        self.assertIn("ウィンドウ幅:820", config.read_text(encoding="cp932"))
        self.assertEqual((self.app.epoch, self.app.input["input_id"]), (epoch, input_id))
        self.assertEqual(self.app.canvas.winfo_width(), 760)

        rebooted = edit_and_close(840, "保存して再起動")
        self.until(lambda: self.app.epoch != epoch and self.app.input and self.app.canvas.winfo_width() == 840)
        self.assertNotEqual(self.app.input["input_id"], input_id)
        self.assertIn("ウィンドウ幅:840", config.read_text(encoding="cp932"))
        self.assertTrue(self.root.winfo_ismapped())

        gc.collect()
        self.assertEqual([closed() for closed in (cancelled, saved, rebooted)], [None, None, None])
