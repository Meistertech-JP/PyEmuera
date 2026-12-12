"""P3 native settings forms, exercised against a disposable public JSONL v2 game."""
import gc
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import weakref

from reference_gui_support import create_tk_root
import test_jsonl_v2_process as wire


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.root = create_tk_root(self)
        self.root.withdraw()
        self.closed = Mock()
        self.app = SimpleNamespace(ui_language="ja", canvas=Mock(), rpc=self.rpc)
        self.calls = []
        self.addCleanup(gc.collect)

    def start(self, *, main="", default="", fixed=""):
        with patch.object(wire, "CLI", [*wire.CLI, "--debug"]):
            self.peer = wire.Peer(self, "INPUT\nQUIT")
        self.main = self.peer.game / "emuera.config"
        self.debug = self.peer.game / "debug" / "debug.config"
        for path, text in ((self.main, main), (self.peer.game/"CSV/_default.config", default),
                           (self.peer.game/"CSV/_fixed.config", fixed)):
            if text:
                path.write_text(text, encoding="cp932")
        self.assertTrue(self.peer.attach()["ok"])
        self.first_input = self.peer.event("input.requested")["input_id"]

    def rpc(self, method, params, done, failed):
        self.calls.append((method, params))
        reply = self.peer.call(method, params)
        if reply["ok"]:
            done(reply["result"])
        else:
            failed(reply["error"]["message"])

    def rows(self, scope):
        return self.peer.call("config.describe", {"scope": scope})["result"]["items"]

    def dialog(self, scope="main"):
        from tools.reference_gui.dialogs import SettingsDialog

        dialog = SettingsDialog(self.app, self.root, scope, self.rows(scope), self.closed)
        dialog.withdraw()
        self.root.update_idletasks()
        return dialog

    def choose(self, dialog, key, index):
        widget = dialog.fields[key]
        widget.current(index)
        widget.event_generate("<<ComboboxSelected>>")
        self.root.update()

    def test_native_pages_widgets_and_all_71_values_round_trip(self):
        from tkinter import ttk

        self.start()
        for scope in ("main", "debug"):
            d = self.dialog(scope)
            names = [d.tabs.tab(t, "text") for t in d.tabs.tabs()]
            if scope == "main":
                self.assertEqual(names, ["環境", "表示", "ウィンドウ", "フォント", "システム", "システム2", "互換性", "解析"])
                self.assertEqual(len(d.fields), 64)
                self.assertEqual([sum(p is page for p in d.page_for.values()) for page in d.pages.values()],
                                 [13, 5, 8, 7, 10, 4, 10, 7])
                self.assertIn("emuera.config", d.file_note.cget("text"))
            else:
                self.assertEqual(names, ["デバッグ"])
                self.assertEqual(len(d.fields), 7)
                self.assertNotIn("reboot", d.buttons)
                self.assertIn("debug/debug.config", d.file_note.cget("text"))
            self.assertEqual(d.fields.keys(), d.items.keys())
            expected = {}
            # Enter the argument while the custom editor is still selected.
            for key in sorted(d.fields, key=lambda k: k != "EditorArgument"):
                field = d.fields[key]
                row = d.items[key]
                original = row["persisted"]
                if row["type"] == "bool":
                    self.assertIsInstance(field, ttk.Checkbutton)
                    field.invoke()
                    expected[key] = not original
                elif "choices" in row or key == "DisplayWarningLevel":
                    self.assertIsInstance(field, ttk.Combobox)
                    self.assertTrue(field.instate(["readonly"]))
                    self.assertGreaterEqual(field.current(), 0)
                    self.choose(d, key, (field.current()+1) % len(field.cget("values")))
                    expected[key] = int(d.draft[key]) if row["type"] == "int" else d.draft[key]
                elif row["type"] == "int":
                    self.assertIsInstance(field, ttk.Spinbox)
                    expected[key] = original+1
                    field.set(str(expected[key]))
                elif row["type"] == "Color":
                    self.assertIn(key, d.swatches)
                    d.stage(key, [1, 2, 3])
                    expected[key] = [1, 2, 3]
                else:
                    self.assertIsInstance(field, ttk.Combobox if key == "FontName" else ttk.Entry)
                    expected[key] = {"FontName":"Test Font", "EditorArgument":" -l ",
                                     "TextEditor":"editor"}[key]
                    d.stage(key, expected[key])
            self.assertEqual(d.draft.keys(), d.items.keys())
            d.set_language("en")
            self.assertEqual(d.buttons["save"].cget("text"), "Save")
            self.assertTrue(all(c.cget("text").isascii() for c in d.captions.values()))
            d.buttons["save"].invoke()
            self.assertEqual(self.calls[-1], ("config.set", {"scope":scope, "save_mode":"save", "values":expected}))
            self.assertFalse(d.winfo_exists())
            rows = self.rows(scope)
            self.assertEqual({r["key"]:r["persisted"] for r in rows}, expected)
            self.assertTrue(all(r["active"] != r["persisted"] for r in rows))
        self.assertEqual(self.closed.call_count, 2)
        self.assertNotIn("Debug", self.main.read_text("cp932"))
        self.assertIn("デバッグウィンドウ幅:401", self.debug.read_text("cp932"))

    def test_language_preserves_incomplete_fields_and_native_choice_order(self):
        self.start()
        d = self.dialog()
        d.tabs.select(d.pages["environment"])
        d.fields["EditorArgument"].insert(0, " /n")
        self.choose(d, "EditorType", 0)
        self.assertTrue(d.fields["EditorArgument"].instate(["disabled"]))
        self.assertFalse(d.stage("EditorArgument", "ignored"))
        self.assertEqual(d.draft["EditorType"], "SAKURA")
        self.choose(d, "useLanguage", 3)
        self.choose(d, "TextDrawingMode", 0)
        self.choose(d, "ReduceArgumentOnLoad", 2)
        self.choose(d, "FunctionNotFoundWarning", 2)
        d.fields["LineHeight"].set("-")
        d.stage("BackColor", "1,")
        d.tabs.select(d.pages["font"])
        before = dict(d.draft)
        self.assertEqual(before, {"EditorArgument":" /n", "EditorType":"SAKURA", "useLanguage":"CHINESE_HANT",
                                  "TextDrawingMode":"WINAPI", "ReduceArgumentOnLoad":"YES",
                                  "FunctionNotFoundWarning":"ONCE", "LineHeight":"-", "BackColor":"1,"})
        d.set_language("en")
        self.assertEqual(d.title(), "Settings")
        self.assertEqual(d.tabs.tab(d.tabs.select(), "text"), "Font")
        self.assertEqual(d.fields["ReduceArgumentOnLoad"].get(), "Always")
        self.assertEqual(d.fields["EditorType"].get(), "Sakura Editor")
        self.assertEqual(d.fields["LineHeight"].get(), "-")
        self.assertEqual(d.fields["BackColor"].get(), "1,")
        d.set_language("ja")
        self.assertEqual(d.draft, before)
        self.choose(d, "EditorType", 3)
        self.assertNotIn("EditorType", d.draft)
        self.assertTrue(d.fields["EditorArgument"].instate(["!disabled"]))
        self.assertEqual(d.fields["EditorArgument"].get(), " /n")
        self.root.tk.call(d.protocol("WM_DELETE_WINDOW"))
        self.assertFalse(self.main.exists())
        self.assertFalse(self.calls)
        self.closed.assert_called_once_with()

    def test_presets_respect_fixed_values_and_leave_other_fields_alone(self):
        self.start(fixed="CompatiRAND:NO\nCompatiCALLNAME:YES\nFontSize:18\nForeColor:1,2,3\n"
                         "TextEditor:editor\nuseLanguage:KOREAN\n")
        d = self.dialog()
        for key in ("CompatiRAND", "CompatiCALLNAME", "FontSize", "ForeColor", "TextEditor", "useLanguage"):
            self.assertTrue(d.fields[key].instate(["disabled"]))
            self.assertFalse(d.stage(key, "changed"))
            old = d.variables[key].get()
            d.variables[key].set("changed")
            self.assertEqual(d.variables[key].get(), old)
        for name in ("browse", "ForeColor"):
            self.assertTrue(d.buttons[name].instate(["disabled"]))
        d.stage("CompatiFuncArgOptional", True)
        d.buttons["eramaker互換"].invoke()
        self.assertEqual(d.draft, dict.fromkeys(("CompatiErrorLine", "TimesNotRigorousCalculation",
                                                 "CompatiFunctionNoignoreCase", "CompatiCallEvent",
                                                 "CompatiSPChara"), "YES"))
        self.assertIn("RAND", d.hint.get())
        self.assertNotIn("CALLNAME", d.hint.get())
        d.set_language("en")
        self.assertIn("Fixed", d.hint.get())
        d.buttons["Emuera標準"].invoke()
        self.assertFalse(d.draft)
        self.assertIn("CALLNAME", d.hint.get())
        d.stage("WarnBackCompatibility", False)
        for key in ("FunctionNotCalledWarning", "FunctionNotFoundWarning"):
            d.stage(key, "DISPLAY")
        d.buttons["開発者向け"].invoke()
        self.assertEqual(d.draft, {"WarnBackCompatibility":"NO", "DisplayReport":"YES",
                                   "ReduceArgumentOnLoad":"YES", "DisplayWarningLevel":"0"})
        d.buttons["ユーザー向け"].invoke()
        self.assertEqual(d.draft, {"WarnBackCompatibility":"NO"})
        d.buttons["cancel"].invoke()
        self.assertFalse(self.calls)

    def test_capture_color_font_and_editor_are_draft_only(self):
        self.start(fixed="WindowPosX:50\n")
        d = self.dialog()
        self.app.canvas.winfo_width.return_value = 888
        self.app.canvas.winfo_height.return_value = 500
        d.stage("LineHeight", 22)
        d.buttons["size"].invoke()
        self.assertEqual((d.draft["WindowX"], d.draft["WindowY"]), ("888", "519"))
        with patch.object(self.root, "winfo_y", return_value=98):
            d.buttons["position"].invoke()
        self.assertNotIn("WindowPosX", d.draft)
        self.assertEqual(d.draft["WindowPosY"], "98")
        d.stage("FontName", "New font")
        with patch("tkinter.font.families", return_value=("Zed", "abc", "abc")):
            d.buttons["fonts"].invoke()
        self.assertEqual(d.fields["FontName"].get(), "New font")
        self.assertEqual(d.font_choices, ["abc", "Zed"])
        d.stage("BackColor", [20, 30, 40])
        with patch("tkinter.colorchooser.askcolor", side_effect=[(None, None), ((9, 8, 7), "#090807")]) as ask:
            d.buttons["BackColor"].invoke()
            self.assertEqual(d.draft["BackColor"], "20,30,40")
            d.buttons["BackColor"].invoke()
            self.assertEqual(ask.call_args.kwargs["initialcolor"], "#141e28")
        self.assertEqual(d.swatches["BackColor"].cget("background"), "#090807")
        with patch("tkinter.filedialog.askopenfilename", side_effect=["bin/test editor", ""]):
            d.buttons["browse"].invoke()
            d.buttons["browse"].invoke()
        self.assertEqual(d.draft["TextEditor"].replace("\\", "/"), "bin/test editor")
        d.dismiss()
        self.assertFalse(self.calls)
        self.assertFalse(self.main.exists())

    def test_invalid_rows_focus_the_correct_page_and_preserve_all_edits(self):
        self.start(main="MaxLog:300\nWindowX:5200\nDisplayWarningLevel:8\n")
        d = self.dialog()
        self.assertEqual(d.fields["DisplayWarningLevel"].current(), 3)
        self.assertEqual(int(d.fields["WindowX"].cget("to")), 5200)
        self.assertEqual(int(d.fields["MaxLog"].cget("from")), 300)
        d.stage("MaxLog", 320)
        for key, bad in (("WindowX", "5201"), ("WindowY", "127"), ("FontSize", "1_2"), ("UseMouse", "1"),
                         ("LineHeight", ""), ("ForeColor", "255,256,0"), ("LogColor", "1,2"),
                         ("FocusColor", "1,2,3,4"), ("FontName", "broken\nname"), ("EditorArgument", "x:y"),
                         ("TextEditor", "c:/program"), ("useLanguage", "ja"), ("DisplayWarningLevel", "4")):
            with self.subTest(key=key):
                d.stage(key, bad)
                d.save(True)
                self.assertEqual(d.selected, key)
                self.assertEqual(d.tabs.select(), str(d.page_for[key]))
                self.assertEqual(d.draft[key], bad)
                self.assertEqual(d.draft["MaxLog"], "320")
                self.assertFalse(self.calls)
                self.assertIn("確認", d.hint.get())
                d.stage(key, d.items[key]["persisted"])
        d.save()
        self.assertEqual(self.calls[-1][1]["values"], {"MaxLog":320})
        self.assertIn("DisplayWarningLevel:8", self.main.read_text("cp932"))

    def test_new_fixed_rule_refuses_the_whole_batch_and_does_not_restart(self):
        self.start(main="WindowX:760\n")
        d = self.dialog()
        d.fields["MaxLog"].set("6500")
        d.fields["WindowX"].set("812")
        original = self.main.read_bytes()
        fixed = self.peer.game / "CSV/_fixed.config"
        fixed.write_text("WindowX:760\n", encoding="cp932")
        d.buttons["reboot"].invoke()
        self.assertEqual(d.tabs.select(), str(d.pages["window"]))
        self.assertEqual(d.selected, "WindowX")
        self.assertIn("WindowX", d.hint.get())
        self.assertEqual(d.draft, {"MaxLog":"6500", "WindowX":"812"})
        self.assertEqual(self.main.read_bytes(), original)
        self.assertEqual(self.peer.call("get_state")["result"]["input"]["input_id"], self.first_input)
        d.fields["WindowX"].set("760")
        d.buttons["save"].invoke()
        self.closed.assert_called_once_with()
        self.assertIn("履歴ログの行数:6500", self.main.read_text("cp932"))

    def test_disconnect_keeps_unsent_edits_and_allows_cancel(self):
        self.start()
        self.app.runtime = SimpleNamespace(error=None)
        d = self.dialog()
        d.stage("WindowX", 800)
        self.app.rpc = Mock(side_effect=lambda *_: setattr(self.app.runtime, "error", EOFError()))
        d.save()
        self.assertFalse(d.saving)
        self.assertIn("通信", d.hint.get())
        self.assertEqual(d.draft, {"WindowX":"800"})
        self.assertTrue(d.buttons["cancel"].instate(["!disabled"]))
        d.buttons["cancel"].invoke()
        self.closed.assert_called_once_with()

    def test_capture_outside_advertised_bounds_keeps_coordinates_visible(self):
        self.start(main="WindowPosX:-400\n")
        d = self.dialog()
        with patch.object(self.root, "winfo_x", return_value=-200), patch.object(self.root, "winfo_y", return_value=-80):
            d.capture_position()
        self.assertEqual(d.fields["WindowPosX"].get(), "-200")
        self.assertEqual(d.fields["WindowPosY"].get(), "-80")
        self.assertLessEqual(int(d.fields["WindowPosY"].cget("from")), -80)
        if d.items["WindowPosY"]["min"] > -80:
            self.assertIn("範囲", d.hint.get())
            d.save()
            self.assertFalse(self.calls)
            d.stage("WindowPosY", 0)
        d.save()
        self.assertIn("ウィンドウ位置X:-200", self.main.read_text("cp932"))

    def test_error_recovery_and_single_pending_request(self):
        self.start()
        self.app.rpc = Mock()
        d = self.dialog()
        d.stage("UseMenu", False)
        d.stage("LineHeight", 22)
        d.save(True)
        d.save()
        d.dismiss()
        self.app.rpc.assert_called_once()
        self.assertTrue(d.fields["LineHeight"].instate(["disabled"]))
        self.assertTrue(d.winfo_exists())
        done, failed = self.app.rpc.call_args.args[-2:]
        failed("Invalid int value for LineHeight")
        self.assertTrue(d.fields["LineHeight"].instate(["!disabled"]))
        self.assertTrue(d.fields["useLanguage"].instate(["readonly", "!disabled"]))
        self.assertEqual(d.selected, "LineHeight")
        self.assertIn("LineHeight", d.hint.get())
        self.assertEqual(d.draft, {"UseMenu":"NO", "LineHeight":"22"})
        self.closed.assert_not_called()
        d.save()
        self.app.rpc.call_args.args[-2]({"items":[{"key":"LineHeight", "saved":22, "persisted":19}]})
        self.assertIn("一致", d.hint.get())
        self.assertEqual(d.draft["LineHeight"], "22")
        d.dismiss()
        done({})
        self.closed.assert_called_once_with()

    def test_save_and_reboot_read_back_fixed_and_effective_values(self):
        self.start(default="WindowX:700\nFontSize:20\n", main="WindowX:760\nFontSize:22\nSkipFrame:4\n",
                   fixed="FontSize:18\n")
        original = self.main.read_bytes()
        d = self.dialog()
        d.stage("WindowX", 780)
        d.dismiss()
        self.assertEqual(self.main.read_bytes(), original)
        reference = weakref.ref(d)
        del d
        gc.collect()
        self.assertIsNone(reference())
        d = self.dialog()
        d.tabs.select(d.pages["window"])
        d.fields["WindowX"].set("800")
        d.buttons["save"].invoke()
        self.assertIn("SkipFrame:4", self.main.read_text("cp932"))
        self.assertIn("ウィンドウ幅:800", self.main.read_text("cp932"))
        d = self.dialog()
        self.assertEqual((d.items["WindowX"]["active"], d.items["WindowX"]["persisted"]), (760, 800))
        self.assertEqual(d.items["FontSize"]["active"], 18)
        self.assertTrue(d.fields["FontSize"].instate(["disabled"]))
        self.assertEqual(self.peer.call("get_state")["result"]["input"]["input_id"], self.first_input)
        d.buttons["reboot"].invoke()
        self.assertEqual(self.calls[-1], ("app.invoke", {"action":"reboot"}))
        self.assertNotEqual(self.peer.event("input.requested")["input_id"], self.first_input)
        d = self.dialog()
        self.assertEqual(d.items["WindowX"]["active"], 800)
        d.stage("WindowX", 840)
        d.buttons["reboot"].invoke()
        self.assertEqual(self.calls[-1][1]["save_mode"], "save_reboot")
        self.peer.event("input.requested")
        active = {r["key"]:r["active"] for r in self.rows("main")}
        self.assertEqual((active["WindowX"], active["FontSize"]), (840, 18))

    def test_debug_capture_and_cancel(self):
        self.start()
        self.app.ui_language = "en"
        d = self.dialog("debug")
        self.assertEqual(d.title(), "Debug settings")
        with patch.object(self.root, "winfo_width", return_value=520), patch.object(self.root, "winfo_height", return_value=650):
            d.buttons["size"].invoke()
        with patch.object(self.root, "winfo_x", return_value=65), patch.object(self.root, "winfo_y", return_value=92):
            d.buttons["position"].invoke()
        self.assertEqual(d.draft, {"DebugWindowWidth":"520", "DebugWindowHeight":"650",
                                   "DebugWindowPosX":"65", "DebugWindowPosY":"92"})
        d.set_language("ja")
        self.assertEqual(d.title(), "デバッグ設定")
        d.dismiss()
        self.assertFalse(self.debug.exists())
        self.assertFalse(self.main.exists())


if __name__ == "__main__":
    unittest.main()
