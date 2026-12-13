"""Main window controls using public JSONL messages and a private clipboard stub."""
import os
from pathlib import Path
import queue
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from reference_gui_support import create_tk_root
from tools.reference_gui.wire import PROTOCOL


class MainMenuTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name)
        env = patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": str(self.game / "preferences")})
        env.start()
        self.addCleanup(env.stop)
        self.root = create_tk_root(self)
        self.root.withdraw()
        from tools.reference_gui.menus import GameClient
        self.sent = []
        peer = SimpleNamespace(send=self.sent.append, incoming=queue.Queue(), error=None,
                               proc=SimpleNamespace(poll=lambda: 0))
        self.app = GameClient(self.root, peer, game=self.game)
        self.app.session, self.app.epoch = "main", "1"
        self.app.capabilities = {"diagnostic.editor"}
        self.app.attach_done({})
        self.event("app.state", caption="原文 (Debug Mode)", engine="PyEmuera", version="3.5.0", debug=True)
        self.event("input.requested", input_id="1", kind="string")
        self.sent.clear()

    def event(self, name, **fields):
        self.app.handle(dict(protocol=PROTOCOL, type="event", event=name, session="main",
                             epoch=fields.pop("epoch", "1"), **fields))

    def key(self, symbol, state=0, code=65):
        return self.app.key(SimpleNamespace(keysym=symbol, keycode=code, state=state, widget=self.app.entry), True)

    def popup(self, contents):
        from tkinter import Menu
        with patch.object(Menu, "tk_popup"), patch.object(self.root, "clipboard_get", return_value=contents):
            self.app.edit_menu(SimpleNamespace(x_root=0, y_root=0))
        return self.app.context

    def test_native_log_color_only_for_ordinary_backlog_text(self):
        from test_v2_display import PixelDisplay

        display = PixelDisplay()
        display.setUp()
        display.html("base<font color='#CCCCCC'>explicit</font><font color='#FF0000'>red</font>")
        display.console.button_context = (3, "select", None)
        display.console.write("button", True)
        display.console.button_context = None
        for _ in range(140):
            display.console.write("tail", True)
        view = display.screen(260)
        app = self.app
        app.translation = None
        app.render({"frame_id": "1"}, view)
        canvas = app.canvas
        nodes = {node["text"]: item for node, fragment, item in app.display_fragments.values()}
        self.assertTrue({"base", "explicit", "red", "button"} <= nodes.keys())
        app._set_history_palette("#cccccc", "#56789a")
        app.scroll("moveto", 0)
        self.assertLess(canvas.yview()[1], 1)

        def ink(name):
            return canvas.itemcget(nodes[name], "fill").lower()

        self.assertEqual(ink("base"), "#56789a")
        self.assertEqual(ink("explicit"), "#cccccc")
        self.assertEqual(ink("red"), "#ff0000")
        self.assertEqual(ink("button"), "#56789a")
        self.assertEqual(canvas.itemcget(nodes["button"], "activefill").lower(), "#ffff00")
        app.scroll("moveto", 1)
        self.assertEqual(ink("base"), "#cccccc")
        self.assertEqual(ink("button"), "#cccccc")
        self.assertEqual(ink("red"), "#ff0000")
        self.assertEqual(view["nodes"][0]["style"]["color"], "#cccccc")

    def test_menu_order_mnemonics_debug_and_availability(self):
        app = self.app
        menu = app.file_menu
        self.assertEqual([menu.entrycget(i, "label") for i in range(8)], [
            "再起動(R)", "ログを保存する...(S)", "ログをクリップボードにコピー(C)", "タイトル画面へ戻る(T)",
            "全コードを読み直す(C)", "フォルダを読み直す(F)", "ファイルを読み直す(A)", "終了(X)"])
        for language in ("ja", "en"):
            app.set_ui_language(language)
            menu = app.file_menu
            keys = [menu.entrycget(i, "label")[int(menu.entrycget(i, "underline"))].upper() for i in range(8)]
            self.assertEqual("".join(keys), "RSCTCFAX")
            self.assertEqual([app.debug_menu.entrycget(i, "accelerator") for i in range(2)], ["Ctrl+D", "Ctrl+R"])
            self.assertEqual(set(app.access_buttons), {"d", "f", "h"})
            with patch.object(app.menu_row, "winfo_ismapped", return_value=True), \
                    patch.object(app.access_buttons["f"], "event_generate") as post:
                self.assertEqual(self.key("f", 8), "break")
                post.assert_called_once_with("<<Invoke>>")
        self.event("input.accepted", input_id="1")
        for i in (3, 4, 5, 6):
            self.assertEqual(menu.entrycget(i, "state"), "disabled")
            self.assertIn("script", menu.entrycget(i, "accelerator"))
        self.event("session.ended", phase="exited", reason="analysis_complete")
        self.assertIn("analysis", menu.entrycget(3, "accelerator"))
        self.event("app.state", caption="原題", debug=False, menu_visible=False)
        self.assertNotIn("d", app.access_buttons)
        self.assertEqual(self.root.title(), "原題")
        self.assertFalse(app.menu_row.grid_info())
        with patch.object(app, "open_debug") as show:
            self.key("d", 4)
            show.assert_not_called()

    def test_confirmations_cancellation_and_wait_replacement(self):
        app = self.app
        wait = app.input
        app.entry_text.set("入力途中")
        for action, title, body in (
            ("reboot", "再起動", "ゲームを再起動します"),
            ("title", "タイトル画面に戻る", "タイトル画面へ戻ります"),
            ("reload_all", "ERBファイル読み直し", "ERBファイルを読み直します"),
            ("exit", "終了", "ゲームを終了します"),
        ):
            with patch("tools.reference_gui.menus.confirm_exit", return_value=False) as confirm:
                app.action(action)
                confirm.assert_called_once_with(self.root, title, body, "キャンセル")
        self.assertIs(app.input, wait)
        self.assertEqual(app.entry.get(), "入力途中")
        self.assertFalse(self.sent)

        def change_wait(*_):
            self.event("input.expired", input_id="1")
            self.event("input.requested", input_id="2", kind="integer")
            return True

        with patch("tools.reference_gui.menus.confirm_exit", side_effect=change_wait):
            app.action("title")
        self.assertNotIn("app.invoke", [m["method"] for m in self.sent])
        with patch("tools.reference_gui.menus.confirm_exit", return_value=True):
            app.action("reload_all")
        self.assertEqual(self.sent[-1]["params"], {"action": "reload_all"})

    def test_file_selection_and_log_save_errors(self):
        app = self.app
        bad = self.game / "例.txt"
        bad.touch()
        good = self.game / "例.ERB"
        good.touch()
        with patch("tools.reference_gui.menus.filedialog") as choose, \
                patch("tools.reference_gui.menus.messagebox.showerror") as error:
            choose.askdirectory.return_value = ""
            choose.asksaveasfilename.return_value = ""
            choose.askopenfilenames.side_effect = [(), (str(good), str(bad)), (str(bad) + "x",), (str(good),)]
            for action in ("reload_folder", "output_log", "reload_files", "reload_files", "reload_files"):
                app.action(action)
            self.assertEqual(error.call_count, 2)
            self.assertFalse(self.sent)
            app.action("reload_files")
            self.assertEqual(self.sent[-1]["params"], {"action": "reload_files", "paths": [str(good)]})
            choose.asksaveasfilename.return_value = str(self.game / "output.log")
            app.action("output_log")
            self.assertRegex(choose.asksaveasfilename.call_args.kwargs["initialfile"], r"^\d{8}-\d{6}\.log$")
        app.handle(dict(protocol=PROTOCOL, type="error", ok=False, session="main", epoch="1",
                        id=self.sent[-1]["id"], error={"message": "access denied", "code": "control_io"}))
        self.assertIn("ゲームフォルダー", app.status.get())
        self.assertIn("access denied", app.status.get())

    def test_popup_rechecks_selection_clipboard_empty_slots_and_expiration(self):
        import tkinter as tk
        app = self.app
        app.entry_text.set("入力")
        app.macros.set(0, "X")
        menu = self.popup("")
        self.assertEqual([menu.type(i) for i in (2, 7)], ["separator", "separator"])
        keys, groups = [menu.nametowidget(menu.entrycget(i, "menu")) for i in (0, 1)]
        self.assertEqual((keys.index("end"), groups.index("end")), (11, 9))
        self.assertEqual(keys.entrycget(0, "state"), "normal")
        self.assertEqual(keys.entrycget(1, "state"), "disabled")
        self.assertTrue(all(menu.entrycget(i, "state") == "disabled" for i in range(3, 7)))
        app.entry.selection_range(0, 1)
        menu = self.popup("virtual")
        self.assertTrue(all(menu.entrycget(i, "state") == "normal" for i in range(3, 7)))
        menu.invoke("削除")
        self.assertEqual(app.entry.get(), "力")
        with patch.object(self.root, "clipboard_get", side_effect=tk.TclError):
            self.assertFalse(app.has_clipboard_text())
        self.event("input.expired", input_id="1")
        menu = self.popup("virtual")
        self.assertTrue(all(menu.entrycget(i, "state") == "disabled" for i in (0, 1, 3, 4, 5, 6, 8)))
        self.event("input.requested", input_id="2", kind="wait")
        menu = self.popup("")
        menu.invoke("実行")
        self.assertEqual(self.sent[-1]["params"], {"input_id": "2", "value": {"type": "string", "value": ""}})
        self.event("input.requested", input_id="3", kind="string")
        self.sent.clear()
        menu.invoke("実行")
        self.assertFalse(self.sent)

    def test_macro_groups_f10_and_reboot_reset(self):
        app = self.app
        self.key("KP_8", 4)
        self.assertEqual(app.macros.group, 8)
        self.key("2", 4)
        app.entry_text.set("原文")
        self.key("F10", 1)
        app.entry_text.set("")
        self.key("F10", 1)
        self.key("F10")
        self.assertEqual((app.macros.group, app.entry.get(), app.entry.index("insert")), (2, "原文", 2))
        self.key("F3")
        self.assertEqual(app.entry.get(), "")
        app.entry_text.set("残さない")
        app.remember_input("直前")
        self.event("state.changed", phase="starting", reason="reboot", epoch="2")
        self.assertEqual(app.entry.get(), "")
        self.assertFalse(any(app.input_history))
        self.assertEqual(app.macros.slots[2][9], "原文")
        self.assertEqual(app.macros.group, 0)
        app.allow_macros = False
        with patch.object(app, "focus_menu") as focus:
            self.key("F10")
            focus.assert_called_once()

    def test_shortcuts_and_primitive_priority(self):
        app = self.app
        with patch.object(app, "open_debug") as show, patch.object(app, "refresh_debug") as refresh, \
                patch.object(self.root, "iconify") as minimize, patch.object(app, "copy_log") as log, \
                patch.object(app.entry, "event_generate") as edit, patch.object(app, "has_clipboard_text", return_value=True):
            for symbol in ("b", "d", "r", "c", "Insert"):
                self.assertEqual(self.key(symbol, 4), "break")
            show.assert_called_once()
            refresh.assert_called_once()
            minimize.assert_called_once()
            self.assertEqual(log.call_count, 2)
            app.entry_text.set("選択")
            app.entry.selection_range(0, 1)
            for symbol, state in (("c", 4), ("Insert", 4), ("v", 4), ("Insert", 1)):
                self.key(symbol, state)
            self.assertEqual([c.args[0] for c in edit.call_args_list], ["<<Copy>>"] * 2 + ["<<Paste>>"] * 2)
            app.input = {"input_id": "9", "kind": "mousekey"}
            for symbol in ("b", "c", "v", "r", "d", "Insert", "F10", "KP_8"):
                self.assertEqual(self.key(symbol, 4), "break")
                self.assertEqual(self.sent[-1]["params"]["input_id"], "9")
            self.assertEqual([f.call_count for f in (show, refresh, minimize, log, edit)], [1, 1, 1, 2, 4])

    def test_language_relabels_open_dialogs_without_rewriting_diagnostics(self):
        app = self.app
        panel = app.diagnostics
        app.settings_window, app.debug_window = Mock(), Mock()
        panel.confirm(dict(request_id="one", params=dict(kind="config", caption="原題", message="終了しますか",
                                                        details=["原文の警告"])))
        raw = panel.notice.cget("text")
        app.entry_text.set("入力中")
        app.entry.selection_range(0, 1)
        token = app.input
        app.set_ui_language("en")
        for window in (app.settings_window, app.debug_window):
            window.set_language.assert_called_once_with("en")
        self.assertEqual(panel.notice.cget("text"), raw)
        self.assertIn("Exit", panel.hint.cget("text"))
        self.assertEqual(panel.yes.cget("text"), "Yes")
        self.assertEqual(panel.details.cget("text"), "Details")
        self.assertIs(app.input, token)
        self.assertEqual(app.entry.get(), "入力中")
        self.assertTrue(app.entry.selection_present())
        panel.no.invoke()
        panel.yes.invoke()
        self.assertEqual([r["params"] for r in self.sent if r["method"] == "host.reply"],
                         [{"request_id": "one", "result": {"answer": "no"}}])

    def test_editor_requires_explicit_confirmation_and_valid_source(self):
        panel = self.app.diagnostics
        panel.diagnostic(dict(message="原文", file="例.ERB", line=20, severity="error"))
        spec = dict(TextEditor="mock.exe", EditorType="SAKURA", file="例.ERB", line=20)
        with patch("tools.reference_gui.diagnostics.sound"), \
                patch("tools.reference_gui.diagnostics.shutil.which", return_value="mock.exe"), \
                patch("tools.reference_gui.diagnostics.subprocess.Popen") as launch, \
                patch("tools.reference_gui.diagnostics.ask_explicit_yes_no", return_value=False), \
                patch("tools.reference_gui.diagnostics.messagebox.askyesno", return_value=False):
            panel.open_source()
            panel.launch(spec)
            launch.assert_not_called()
            panel.open_source()
            panel.launch(dict(spec, TextEditor=""))
            self.assertIn("設定されていません", self.app.status.get())
            self.app.set_ui_language("en")
            self.assertIn("No editor", self.app.status.get())
            self.assertIn("例.ERB:20", panel.notice.cget("text"))
            self.assertEqual(panel.hint.cget("text"), "Error details")
            self.assertEqual(panel.open_button.cget("text"), "Open diagnostic source")
            launch.assert_not_called()
