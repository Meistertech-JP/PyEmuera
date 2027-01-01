"""Focused coverage for GUI save-format preferences and launch propagation."""
import json
import os
from pathlib import Path
import shutil
import unittest
import tempfile
from unittest.mock import patch

from tools.reference_gui import save_options


def scratch_directory():
    return Path(tempfile.mkdtemp(prefix="save-options-"))


def remove_scratch(path):
    resolved = path.resolve()
    if resolved.parent != Path(tempfile.gettempdir()).resolve() or not resolved.name.startswith("save-options-"):
        raise AssertionError("Unexpected save test directory")
    shutil.rmtree(resolved)


class SavePreferenceTest(unittest.TestCase):
    def setUp(self):
        self.root = scratch_directory()
        self.addCleanup(remove_scratch, self.root)
        self.game_a = self.root / "Private Game Name A"
        self.game_b = self.root / "Private Game Name B"
        self.game_a.mkdir()
        self.game_b.mkdir()
        self.config = self.root / "gui-preferences"
        self.env = patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": str(self.config)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_per_game_format_is_private_and_survives_reload(self):
        self.assertEqual(save_options.load_save_format(self.game_a), "json")
        for value in save_options.FORMATS:
            save_options.save_save_format(self.game_a, value)
            self.assertEqual(save_options.load_save_format(self.game_a), value)
        save_options.save_save_format(self.game_b, "emuera-text")
        self.assertEqual(save_options.load_save_format(self.game_a), "emuera-binary")
        self.assertEqual(save_options.load_save_format(self.game_b), "emuera-text")

        files = list((self.config / "save-options").glob("*.json"))
        self.assertEqual(len(files), 2)
        for path in files:
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn(str(self.game_a), raw)
            self.assertNotIn(str(self.game_b), raw)
            self.assertNotIn(self.game_a.name, path.name)
            self.assertNotIn(self.game_b.name, path.name)
            self.assertEqual(set(json.loads(raw)), {"version", "save_format"})

    def test_invalid_preferences_fall_back_and_invalid_write_is_rejected(self):
        path = save_options._preference_path(self.game_a)
        path.parent.mkdir(parents=True)
        path.write_text('{"version":1,"save_format":"unsupported"}', encoding="utf-8")
        self.assertEqual(save_options.load_save_format(self.game_a), "json")
        with self.assertRaises(ValueError):
            save_options.save_save_format(self.game_a, "../../game")

    def test_failed_write_keeps_previous_value_and_removes_temporary_file(self):
        save_options.save_save_format(self.game_a, "emuera-text")
        path = save_options._preference_path(self.game_a)
        original = path.read_bytes()
        with patch.object(save_options.json, "dump", side_effect=OSError("simulated write failure")):
            with self.assertRaises(OSError):
                save_options.save_save_format(self.game_a, "emuera-binary")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_unavailable_settings_use_implicit_json_default(self):
        self.config.write_text("configuration location is unavailable", encoding="utf-8")
        self.assertEqual(save_options.load_save_format(self.game_a), "json")
        self.assertIsNone(save_options.load_save_format(self.game_a, default=None))

        from tools.reference_gui import __main__ as gui_main
        captured = {}

        class FakeProcess:
            def wait(self, timeout=None):
                return 0

        class FakePipe:
            def __init__(self, command, trace, *, tk_runtime):
                captured["tk_runtime"] = tk_runtime
                captured["command"] = command
                self.proc = FakeProcess()

            def close(self):
                pass

        with patch.object(gui_main, "engine_command", return_value=["python", "engine.py"]), \
                patch.object(gui_main, "Pipe", FakePipe), \
                patch.object(gui_main, "relay", lambda runtime: None):
            gui_main.main([str(self.game_a), "--stdio"])
        self.assertIs(captured["tk_runtime"], False)
        self.assertNotIn("--save-format", captured["command"])
        with self.assertRaises(OSError):
            save_options.save_save_format(self.game_a, "emuera-text")

    def test_gui_startup_passes_saved_format_to_jsonl_v2_runtime(self):
        from tools.reference_gui import __main__ as gui_main

        save_options.save_save_format(self.game_a, "emuera-binary")
        captured = {}

        class FakeProcess:
            def wait(self, timeout=None):
                return 0

        class FakePipe:
            def __init__(self, command, trace, *, tk_runtime):
                captured["tk_runtime"] = tk_runtime
                captured["command"] = command
                self.proc = FakeProcess()

            def close(self):
                pass

        with patch.object(gui_main, "engine_command", return_value=["python", "engine.py"]), \
                patch.object(gui_main, "Pipe", FakePipe), \
                patch.object(gui_main, "relay", lambda runtime: None):
            gui_main.main([str(self.game_a), "--stdio"])
        self.assertIs(captured["tk_runtime"], False)

        command = captured["command"]
        self.assertIn("--jsonl-version", command)
        self.assertEqual(command[command.index("--jsonl-version") + 1], "2")
        self.assertEqual(command[command.index("--save-format") + 1], "emuera-binary")

    def test_explicit_startup_argument_overrides_stored_choice(self):
        from tools.reference_gui import __main__ as gui_main

        save_options.save_save_format(self.game_a, "emuera-binary")
        captured = {}

        class FakeProcess:
            def wait(self, timeout=None):
                return 0

        class FakePipe:
            def __init__(self, command, trace, *, tk_runtime):
                captured["tk_runtime"] = tk_runtime
                captured["command"] = command
                self.proc = FakeProcess()

            def close(self):
                pass

        with patch.object(gui_main, "engine_command", return_value=["python", "engine.py"]), \
                patch.object(gui_main, "Pipe", FakePipe), \
                patch.object(gui_main, "relay", lambda runtime: None):
            gui_main.main([str(self.game_a), "--stdio", "--save-format", "emuera-text"])
        self.assertIs(captured["tk_runtime"], False)
        command = captured["command"]
        self.assertEqual(command[command.index("--save-format") + 1], "emuera-text")

    def test_unselected_default_keeps_legacy_jsonl_argument_shape(self):
        from tools.reference_gui import __main__ as gui_main

        captured = {}

        class FakeProcess:
            def wait(self, timeout=None):
                return 0

        class FakePipe:
            def __init__(self, command, trace, *, tk_runtime):
                captured["tk_runtime"] = tk_runtime
                captured["command"] = command
                self.proc = FakeProcess()

            def close(self):
                pass

        with patch.object(gui_main, "engine_command", return_value=["python", "engine.py"]), \
                patch.object(gui_main, "Pipe", FakePipe), \
                patch.object(gui_main, "relay", lambda runtime: None):
            gui_main.main([str(self.game_a), "--stdio"])
        self.assertIs(captured["tk_runtime"], False)
        self.assertNotIn("--save-format", captured["command"])

    def test_gui_menu_is_callable_and_stores_the_next_launch_choice(self):
        from tkinter import messagebox
        from reference_gui_support import create_tk_root

        root = create_tk_root(self)
        bar = __import__("tkinter").Menu(root, tearoff=False)
        with patch.object(messagebox, "showinfo"):
            menu = save_options.add_save_options_menu(bar, self.game_a, "en")
            self.assertEqual(menu.entrycget(0, "label"), "PyEmuera JSON")
            menu.invoke(2)
        self.assertEqual(save_options.load_save_format(self.game_a), "emuera-binary")


class CliSwitchSaveFormatTest(unittest.TestCase):
    def test_existing_jsonl_format_option_is_preserved_for_cli_restart(self):
        from types import SimpleNamespace
        from tools.reference_gui import cli_switch

        folder_path = scratch_directory()
        try:
            folder = str(folder_path)
            engine = Path(folder) / "engine.py"
            engine.write_text("", encoding="utf-8")
            game = Path(folder) / "game"
            game.mkdir()
            argv = ["python", str(engine), str(game), "--jsonl-api", "--jsonl-version", "2",
                    "--save-format", "emuera-text"]
            client = SimpleNamespace(
                engine=engine,
                game=game,
                runtime=SimpleNamespace(proc=SimpleNamespace(args=argv)),
            )
            with patch.object(cli_switch, "engine_command", return_value=["python", str(engine)]), \
                    patch.object(cli_switch, "_console", return_value=("python", True)):
                command, _ = cli_switch._command(client)
            self.assertIn("--save-format=emuera-text", command)
        finally:
            remove_scratch(folder_path)


if __name__ == "__main__":
    unittest.main()
