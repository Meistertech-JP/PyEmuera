"""P4 GUI preference persistence and pane lifecycle checks."""
import json
import os
from pathlib import Path
import queue
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from reference_gui_support import create_tk_root


class TranslationSettingsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": self.temp.name})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_gui_preferences_validate_fields_and_preserve_other_settings(self):
        from tools.reference_gui.ui_settings import load_gui_settings, save_gui_settings

        path = Path(self.temp.name) / "gui.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"language": "en", "other_owner": {"kept": True},
                                    "translation_sash": 9, "translation_font_size": 99}), encoding="utf-8")
        settings = load_gui_settings()
        self.assertEqual(settings["language"], "en")
        self.assertEqual(settings["translation_sash"], .72)
        self.assertEqual(settings["translation_font_size"], 11)
        save_gui_settings(translation_visible=False, translation_foreground="#112233")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["other_owner"], {"kept": True})
        self.assertFalse(saved["translation_visible"])
        self.assertEqual(saved["translation_foreground"], "#112233")

    def test_detach_hide_reattach_preserves_transcript_and_game_input(self):
        root = create_tk_root(self)
        root.withdraw()
        from tools.reference_gui.client import Client

        peer = SimpleNamespace(send=lambda message: None, incoming=queue.Queue(), error=None,
                               close=lambda: None)
        app = Client(root, peer)
        root.update_idletasks()
        app.entry_text.set("unfinished command")
        app.transcript.set("first translation\nsecond translation")
        original_widget = app.translation_text_widget
        app.detach_translation()
        root.update()
        self.assertNotEqual(app.translation_text_widget, original_widget)
        self.assertTrue(app.translation_detached)
        self.assertEqual(app.translation_text_widget.get("1.0", "end-1c"),
                         "first translation\nsecond translation")
        app.toggle_translation_visibility()
        root.update()
        self.assertFalse(app.translation_visible)
        self.assertEqual(app.entry_text.get(), "unfinished command")
        app.toggle_translation_visibility()
        app.reattach_translation()
        root.update()
        self.assertFalse(app.translation_detached)
        self.assertEqual(app.translation_text_widget.get("1.0", "end-1c"),
                         "first translation\nsecond translation")
        self.assertEqual(app.entry_text.get(), "unfinished command")
        self.assertIsNone(app.input)

    def test_configured_canvas_and_pane_heights_survive_repeated_reattachment(self):
        from tools.reference_gui.client import Client

        root = create_tk_root(self)
        peer = SimpleNamespace(send=lambda message: None, incoming=queue.Queue(), error=None,
                               close=lambda: None)
        app = Client(root, peer)
        root.update()
        # A config.describe reply arrives after the placeholder size was mapped.
        app.set_display_size(780, 536)
        root.resizable(False, False)
        root.geometry("")
        root.update()
        self.assertEqual((app.canvas.winfo_width(), app.canvas.winfo_height()), (780, 536))
        app.toggle_translation_visibility()
        root.update()
        app.translation_split.sashpos(0, 412)
        app._save_translation_sash()
        root.update()
        original = (app.translation_split.winfo_height(), app.canvas.winfo_height())
        self.assertEqual(original[1], 412)
        for _ in range(6):
            app.detach_translation()
            root.update()
            self.assertEqual(app.canvas.winfo_height(), 536)
            app.reattach_translation()
            root.update()
            self.assertEqual((app.translation_split.winfo_height(), app.canvas.winfo_height()), original)
        app.toggle_translation_visibility()
        root.update()
        self.assertEqual(app.canvas.winfo_height(), 536)

    def test_offscreen_translation_geometry_returns_to_virtual_screen(self):
        root = create_tk_root(self)
        root.withdraw()
        from tools.reference_gui.client import Client

        peer = SimpleNamespace(send=lambda message: None, incoming=queue.Queue(), error=None,
                               close=lambda: None)
        app = Client(root, peer)
        root.update_idletasks()
        safe = app._safe_translation_geometry("480x160-9000-9000")
        self.assertNotIn("-9000", safe)
        self.assertTrue(safe.startswith("480x160"))

    def test_service_errors_do_not_expose_untrusted_content(self):
        from tools.reference_gui.translation_labels import error_text
        for lang in ("ja", "en"):
            self.assertNotIn("unexpectedsecret", error_text(lang, "unexpectedsecret"))
            self.assertNotIn("unexpectedsecret", error_text(lang, {"detail": "unexpectedsecret"}))
            self.assertIn("truncated", error_text(lang, "truncated"))

    def test_unavailable_monitor_and_negative_coordinates(self):
        from tools.reference_gui.translation_layout import placement

        areas = [(-1600, 0, 0, 900), (0, 0, 1600, 900)]
        self.assertEqual(placement("480x160+-1350+140", areas, (30, 40), 1),
                         "480x160+-1350+140")
        self.assertEqual(placement("480x160+-1350+140", areas[1:], (30, 40), 1.25),
                         "600x200+30+40")
        self.assertEqual(placement("broken", areas, (30, 40), 1), "520x180+30+40")

    def test_selection_visibility_and_language_survive_menu_round_trip(self):
        root = create_tk_root(self)
        from tools.reference_gui.client import Client

        peer = SimpleNamespace(send=lambda message: None, incoming=queue.Queue(), error=None,
                               close=lambda: None)
        app = Client(root, peer)
        root.update()
        self.assertEqual(len(app.translation_split.panes()), 1)
        self.assertFalse((Path(self.temp.name) / "gui.json").exists())
        app.input = {"input_id": "7", "kind": "string"}
        app.entry_text.set("入力中")
        app.transcript.set("\n".join(f"line {n:02}" for n in range(100)))
        app.translation_menu.invoke(3)
        root.update()
        self.assertEqual(len(app.translation_split.panes()), 2)
        app.translation_split.sashpos(0, 200)
        app._save_translation_sash()
        root.update()
        widget = app.translation_text_widget
        widget.tag_add("sel", "37.1", "37.4")
        widget.yview("35.0")
        root.update()
        for detached in (True, False, True):
            app.translation_menu.invoke(4)
            root.update()
            self.assertEqual(app.translation_detached, detached)
            view = app.translation_text_widget
            self.assertEqual(view.get("sel.first", "sel.last"), "ine")
            self.assertEqual(view.index("@0,0").split(".")[0], "35")
            self.assertEqual(app.input["input_id"], "7")
            self.assertEqual(app.entry_text.get(), "入力中")
        app.translation_menu.invoke(5)
        root.update()
        dialog = app._appearance
        dialog.size.set("bad")
        dialog.apply()
        self.assertTrue(dialog.winfo_exists())
        app.set_ui_language("en")
        root.update()
        self.assertEqual(dialog.size.get(), "bad")
        self.assertIn("Translation", dialog.title())
        self.assertEqual(app.translation_window.title(), "Translation")
        dialog.size.set("16")
        dialog.apply()
        app.translation_menu.invoke(6)
        root.update()
        self.assertEqual(json.loads((Path(self.temp.name) / "gui.json").read_bytes())["translation_font_size"], 16)
        window = app.translation_window
        window.tk.call(window.protocol("WM_DELETE_WINDOW"))
        self.assertFalse(app.translation_detached)
        self.assertEqual(len(app.translation_split.panes()), 2)
        self.assertIsNone(app.translation)
        self.assertFalse(app.translation_enabled)


if __name__ == "__main__":
    unittest.main()
