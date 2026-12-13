"""Standalone mode precedence. These tests never create a real Tk window."""
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pyemuera import launch
from tools.reference_gui import __main__ as gui, wire


class LaunchSelection(unittest.TestCase):
    def test_redirected_wait_distinguishes_crlf_from_data(self):
        from pyemuera.console import Console
        from pyemuera.errors import EraError

        stream = io.TextIOWrapper(io.BytesIO(b'\r\n\nx\r\n \r\nx\ry\r\nx\r\r\nx\r'),
                                  encoding='utf-8', newline='\n')
        with stream, patch('sys.stdin', stream), patch('sys.stdout', new=io.StringIO()) as out:
            console = Console(output=out)
            for expected in ('', '', 'x', ' ', 'x\ry', 'x\r', 'x\r'):
                self.assertEqual(console.input(string=True, kind='wait'), expected)
            with self.assertRaises(EraError) as error:
                console.wait()
            self.assertEqual(error.exception.code, 'E_INPUT_EOF')
            self.assertFalse(console.input_backend_status['active'])
            self.assertEqual(out.getvalue().count('> '), 8)
            with patch('builtins.input', return_value='y\r'):
                self.assertEqual(console.input(string=True), 'y\r')
            replay = Console(inputs=['\r'], output=out)
            self.assertEqual(replay.input(string=True, kind='wait'), '\r')
        with patch('sys.stdin', io.StringIO('\r\n')), patch('sys.stdout', new=io.StringIO()) as out:
            console = Console(output=out)
            with patch.object(console, '_input_echo') as echo:
                console.wait()
                echo.assert_not_called()

    def test_implicit_is_zipapp_only_and_positional_is_cli(self):
        with patch.object(launch, "interactive", return_value=True), \
                patch.object(gui, "launch_gui", return_value=0) as start:
            self.assertEqual(launch.prepare([], zipapp=True), 0)
            start.assert_called_once_with(None, debug=False)
            start.reset_mock()
            self.assertIsNone(launch.prepare([]).game)
            self.assertEqual(launch.prepare(["game --gui"], zipapp=True).game, "game --gui")
            self.assertEqual(launch.prepare(["--", "--gui"], zipapp=True).game, "--gui")
            self.assertTrue(launch.prepare(["--cli"], zipapp=True).cli)
            start.assert_not_called()
            self.assertEqual(launch.prepare(["--gui", "--", "--jsonl-api"], zipapp=True), 0)
            start.assert_called_once_with("--jsonl-api", debug=False)
            self.assertEqual(launch.prepare(["--gui", "--debug", "game"], zipapp=True), 0)
            start.assert_called_with("game", debug=True)

    def test_automated_options_never_launch_gui_even_at_a_terminal(self):
        with patch.object(launch, "interactive", return_value=True), \
                patch.object(gui, "launch_gui", side_effect=AssertionError):
            for args in (["--jsonl-api"], ["--jsonl-version=2", "--jsonl-api", "--analysis", "ERB"],
                         ["--translation-jsonl", "--profile", "p.json"], ["--check"], ["--analysis", "ERB"],
                         ["--inputs", "tape"], ["--record-inputs", "rec.json"], ["--no-wait"],
                         ["--session-report", "s.json"], ["--error-report", "e.json"],
                         ["--trace-vars", "A", "--trace-report", "t.json"], ["--profile-vm", "p.json"],
                         ["--entry=MAIN"], ["--debug"], ["--color=auto"], ["--seed", "0"]):
                with self.subTest(args=args):
                    self.assertFalse(launch.prepare(args, zipapp=True).gui)

    def test_conflicts_are_usage_errors_before_gui_import(self):
        with patch.object(launch, "interactive", return_value=True), \
                patch.object(gui, "launch_gui", side_effect=AssertionError):
            for args in (["--cli", "--gui"], ["--gui", "--jsonl-api"], ["--translation-jsonl", "--gui"],
                         ["--jsonl-api", "--translation-jsonl"], ["--gui", "--check"],
                         ["--gui", "--inputs", "in.txt"], ["--color", "auto", "--gui"],
                         ["--jsonl-version", "2"], ["--profile=p.json"], ["--gu"]):
                with self.subTest(args=args), patch("sys.stderr", new_callable=io.StringIO) as error:
                    with self.assertRaises(SystemExit) as caught:
                        launch.prepare(args, zipapp=True)
                    self.assertEqual(caught.exception.code, 2)
                    self.assertIn("usage:", error.getvalue())

    def test_redirection_and_absent_windows_streams(self):
        terminal = Mock()
        terminal.isatty.return_value = True
        unknown = Mock()
        unknown.isatty.side_effect = OSError("closed")
        with patch.object(sys, "platform", "win32"), patch.object(sys, "executable", "PythonW.exe"), \
                patch.object(launch, "_terminal", side_effect=lambda stream: stream.isatty()):
            for stdin, stdout, expected in ((None, None, True), (terminal, terminal, True),
                                            (None, io.StringIO(), False), (io.StringIO(), None, False),
                                            (unknown, terminal, False)):
                with self.subTest(stdin=stdin, stdout=stdout), patch("sys.stdin", stdin), patch("sys.stdout", stdout):
                    self.assertEqual(launch.interactive(), expected)
        with patch.object(sys, "executable", "python"), patch("sys.stdin", None), patch("sys.stdout", None):
            self.assertFalse(launch.interactive())

    def test_null_device_is_redirection_even_when_isatty_is_true(self):
        with open(os.devnull) as source, open(os.devnull, "w") as target, \
                patch("sys.stdin", source), patch("sys.stdout", target):
            self.assertFalse(launch.interactive())
            self.assertIsNone(launch.prepare([], zipapp=True).game)

    def test_tk_failure_before_start_is_the_only_fallback(self):
        with patch.object(launch, "interactive", return_value=True), patch.dict(sys.modules, {"tkinter": None}):
            self.assertIsNone(launch.prepare([], zipapp=True).game)
            with patch("sys.stderr", new_callable=io.StringIO) as error:
                self.assertEqual(launch.prepare(["--gui", "example"], zipapp=True), 1)
                self.assertIn("--cli", error.getvalue())
        with patch.object(launch, "interactive", return_value=True), \
                patch.object(gui, "launch_gui", side_effect=OSError("already started")):
            with self.assertRaisesRegex(OSError, "already started"):
                launch.prepare([], zipapp=True)

    def test_folder_order_and_cancel_without_child_or_preferences(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            home, cwd = base / "日本語 folder", base / "cwd"
            home.mkdir()
            cwd.mkdir()
            engine = home / "renamed.pyz"
            root, picker = Mock(), Mock(return_value="")
            tk = SimpleNamespace(Tk=lambda: root, filedialog=SimpleNamespace(askdirectory=picker))
            with patch.object(Path, "cwd", return_value=cwd), patch.dict(sys.modules, {"tkinter": tk}), \
                    patch.object(gui, "default_engine", return_value=engine), patch.object(gui, "Pipe") as child, \
                    patch.dict(os.environ, {"PYEMUERA_CONFIG_HOME": str(base / "prefs")}):
                self.assertEqual(gui.launch_gui(), 0)
                picker.assert_called_once()
                root.destroy.assert_called_once()
                child.assert_not_called()
                self.assertFalse((base / "prefs").exists())
                (cwd / "ERB").mkdir()
                self.assertEqual(gui._game_folder(engine), cwd)
                (home / "eRb").mkdir()
                self.assertEqual(gui._game_folder(engine), home)

    def test_only_selected_profile_key_reaches_translation_child(self):
        fake = {"OPENAI_API_KEY": "fake-1", "PYEMUERA_TRANSLATION_TEST": "fake-2",
                "LOCAL_KEY": "fake-3", "OTHER_KEY": "fake-4"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(os, "environ", fake):
            self.assertEqual(wire.child_environment(), {})
            path = Path(tmp) / "local.json"
            path.write_text('{"base_url":"http://127.0.0.1:1","api_key_env":"LOCAL_KEY"}', encoding="utf-8")
            _, env = wire.translation_settings(None, path)
            self.assertEqual(env, {"LOCAL_KEY": "fake-3"})
