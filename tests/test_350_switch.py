"""P5 GUI -> CLI restart. No Tk windows, user settings or game execution."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.reference_gui import cli_switch as switch
from tools.reference_gui.wire import PROTOCOL, engine_command


class SwitchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.game = folder / "日本語 & space"
        (self.game / "ERB").mkdir(parents=True)
        (self.game / "CSV").mkdir()
        self.source = self.game / "ERB" / "test.ERB"
        self.source.touch()
        self.engine = folder / "テスト PyEmuera.pyz"
        self.engine.touch()
        self.proc = Mock()
        self.proc.poll.return_value = None
        self.proc.wait.return_value = 0
        self.set_args()
        self.client = SimpleNamespace(
            root=Mock(), next_id=10, session="session", epoch="1", attached=True, exiting=False,
            closed=False, runtime_failed=False, ui_language="ja", available_actions={"exit": True},
            runtime=SimpleNamespace(proc=self.proc, error=None), game=self.game, engine=self.engine,
            input={"kind": "integer", "input_id": "7"}, close=Mock(), request=Mock(),
            translation_credential_names={"CUSTOM_TRANSLATOR_TEST"},
        )
        self.client.root.after_idle.side_effect = lambda callback: callback()
        self.dialog = Mock(CANCEL="cancel")
        self.dialog.askokcancel.return_value = True
        self.enterContext(patch.dict(sys.modules, {"tkinter": SimpleNamespace(messagebox=self.dialog)}))
        # Default to a foreground POSIX terminal. Windows tests select win32.
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.terminal = self.enterContext(patch.object(switch, "_has_terminal", return_value=True))
        self.run = self.enterContext(patch.object(subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout=b"PyEmuera --cli")))
        self.switch = switch.CliSwitch(self.client)

    def set_args(self, *args):
        self.proc.args = [*engine_command(self.engine), str(self.game), "--jsonl-api", "--jsonl-version", "2", *args]

    def event(self, event, **fields):
        msg = dict(protocol=PROTOCOL, type="event", session=self.client.session,
                   epoch=self.client.epoch, event=event)
        self.switch.observe({**msg, **fields})

    def check_pending(self):
        self.assertEqual(self.client.request.call_args.args, ("get_state",))
        self.proc.wait.assert_not_called()
        return self.client.request.call_args.kwargs["callback"]

    def approve_state(self):
        self.check_pending()({"phase": "input", "input": self.client.input})

    def assert_kept(self):
        self.assertEqual(self.client.session, "session")
        self.client.close.assert_not_called()
        self.proc.wait.assert_not_called()
        self.proc.kill.assert_not_called()
        self.assertNotIn("shutdown", [call.args[0] for call in self.client.request.call_args_list])
        for call in self.run.call_args_list:
            self.assertNotIn(str(self.game), call.args[0])

    def test_cancel_default_and_unknown_despite_graphics(self):
        self.switch.observe(dict(protocol=PROTOCOL, type="hello", session="session", epoch="1",
                                 required_host_capabilities=["font.measure", "viewport"]))
        self.event("host.request", operation="viewport")
        self.event("host.request", operation="image.draw")
        self.event("frame.present", frame_id="3")
        self.client.assets = {"1": b"image"}
        self.client.frame = {"scene": {"layers": [{"button": 1}]}}
        self.assertFalse(self.switch.reason())
        self.dialog.askokcancel.return_value = False
        self.switch.request()
        message = self.dialog.askokcancel.call_args
        self.assertEqual(message.kwargs["default"], "cancel")
        self.assertIn("保存していない進行は失われます", message.args[1])
        self.assertIn("確認できません", message.args[1])
        self.client.ui_language = "en"
        self.switch.request()
        self.assertIn("Unsaved progress will be lost", self.dialog.askokcancel.call_args.args[1])
        self.assertIn("unknown", self.dialog.askokcancel.call_args.args[1])
        self.assertEqual(self.client.input, {"input_id": "7", "kind": "integer"})
        self.client.request.assert_not_called()
        self.run.assert_not_called()
        self.assert_kept()

    def test_disabled_menu_explains_current_mousekey_and_tracks_expiry(self):
        menu = Mock()
        self.switch.install(menu)
        refresh = menu.configure.call_args.kwargs["postcommand"]
        self.client.input["kind"] = "mousekey"
        self.event("input.requested", **self.client.input)
        refresh()
        self.assertEqual(menu.entryconfigure.call_args.kwargs["state"], "disabled")
        self.assertIn("INPUTMOUSEKEY", menu.entryconfigure.call_args.kwargs["label"])
        self.switch.request()
        self.dialog.askokcancel.assert_not_called()
        self.assert_kept()
        self.event("input.expired", input_id="7")
        self.client.input = {"input_id": "8", "kind": "key_wait"}
        refresh()
        self.assertEqual(menu.entryconfigure.call_args.kwargs["state"], "normal")

    def test_observed_primitive_or_pointer_is_scoped_to_generation(self):
        self.event("input.requested", kind="mousekey", input_id="3")
        self.event("input.accepted", input_id="3")
        self.assertIn("INPUTMOUSEKEY", self.switch.reason())
        self.client.epoch = "2"
        self.event("host.request", operation="pointer.position", epoch="1")
        self.event("host.request", operation="pointer.position", session="old")
        self.assertFalse(self.switch.reason())
        self.event("host.request", operation="pointer.position")
        self.assertIn("MOUSEX", self.switch.reason())
        self.client.session = "new"
        self.assertFalse(self.switch.reason())

    def test_linux_key_state_and_no_tty(self):
        with patch.object(sys, "platform", "linux"):
            self.terminal.return_value = False
            self.assertIn("端末", self.switch.reason())
            self.switch.request()
            self.run.assert_not_called()
            self.assert_kept()
            self.terminal.return_value = True
            self.event("host.request", operation="key.state")
            self.assertIn("キー", self.switch.reason())

    def test_no_switch_during_execution_disconnection_or_analysis(self):
        for key, value in (("exiting", True), ("closed", True), ("attached", False),
                           ("input", None), ("runtime_failed", True), ("available_actions", {"exit": False})):
            with self.subTest(key=key), patch.object(self.client, key, value):
                self.assertTrue(self.switch.reason())
        self.proc.poll.return_value = 0
        self.assertTrue(self.switch.reason())
        self.proc.poll.return_value = None
        for args in (("--analysis", "file.ERB"), ("--inputs", "input"), ("--profile", "x"),
                     ("--debug", "--gui"), ("--entry", "--jsonl-api"), ("--encoding",)):
            self.set_args(*args)
            self.assertIn("オプション", self.switch.reason())
        self.run.assert_not_called()

    def test_paths_and_runtime_options_are_passed_as_data(self):
        self.set_args("--entry", "START & @", "--encoding", "cp932", "--debug",
                      "--native-rng=restore", "--save-format", "emuera-binary", "--seed", "-1")
        self.enterContext(patch.dict(os.environ, dict(PYEMUERA_TRANSLATION_TEST="dummy",
                                                     CUSTOM_TRANSLATOR_TEST="dummy")))
        self.switch.request()
        self.assertEqual(self.run.call_args.args[0][-2:], ["--cli", "--help"])
        self.assert_kept()
        self.approve_state()
        self.assertEqual([call.args for call in self.client.request.call_args_list],
                         [("get_state",), ("shutdown",)])
        self.proc.wait.assert_called_once_with(timeout=3)
        self.client.close.assert_called_once()
        launch = self.run.call_args
        self.assertEqual(launch.args[0], [*engine_command(self.engine), "--cli", str(self.game),
                                         "--entry=START & @", "--encoding=cp932", "--debug",
                                         "--native-rng=restore", "--save-format=emuera-binary", "--seed=-1"])
        self.assertFalse(launch.kwargs["shell"])
        for call in self.run.call_args_list:
            self.assertNotIn("CUSTOM_TRANSLATOR_TEST", call.kwargs["env"])
            self.assertNotIn("PYEMUERA_TRANSLATION_TEST", call.kwargs["env"])

    def test_reentrant_confirmation_and_duplicate_replies_cannot_start_twice(self):
        def nested(*args, **kwargs):
            self.switch.request()
            return True
        self.dialog.askokcancel.side_effect = nested
        self.switch.request()
        self.switch.request()
        self.dialog.askokcancel.assert_called_once()
        checked = self.check_pending()
        state = {"phase": "input", "input": self.client.input}
        checked(state)
        checked(state)
        self.proc.wait.assert_called_once()
        self.assertEqual(self.run.call_count, 2)

    def test_changed_during_confirmation(self):
        def next_prompt(*args, **kwargs):
            self.client.input["input_id"] = "8"
            return True
        self.dialog.askokcancel.side_effect = next_prompt
        self.switch.request()
        self.run.assert_not_called()
        self.assert_kept()

    def test_changed_wait_stale_epoch_and_host_requirement_at_get_state(self):
        for change in ("epoch", "id", "request", "running", "error", "timeout"):
            with self.subTest(change=change):
                self.switch.request()
                checked = self.check_pending()
                state = {"phase": "input", "input": self.client.input}
                if change == "epoch":
                    self.client.epoch = "2"
                elif change == "id":
                    state["input"] = {"input_id": "8", "kind": "integer"}
                elif change == "request":
                    self.event("host.request", operation="pointer.position")
                elif change == "running":
                    state = {"phase": "running", "input": None}
                elif change == "error":
                    self.client.request.call_args.kwargs["on_error"](RuntimeError("stale"))
                else:
                    self.client.root.after.call_args.args[1]()
                checked(state)
                self.assert_kept()
                self.client.epoch = "1"
                self.switch = switch.CliSwitch(self.client)

    def test_broken_engine_or_no_cli_support_keeps_game(self):
        for result in (OSError("denied"), subprocess.TimeoutExpired("help", 5),
                       SimpleNamespace(returncode=0, stdout=b"--jsonl-api"), SimpleNamespace(returncode=1)):
            self.run.side_effect = [result]
            self.switch.request()
            self.assert_kept()
            self.client.request.assert_not_called()
        self.engine.unlink()
        self.assertIn("PyEmuera", self.switch.reason())

    def test_missing_erb_and_csv_keep_game(self):
        switch._check_game(self.source)
        switch._check_game(self.source.parent)
        self.source.unlink()
        self.switch.request()
        self.source.touch()
        (self.game / "CSV").rmdir()
        self.switch.request()
        self.run.assert_not_called()
        self.assert_kept()

    def test_bad_exit_or_timeout_never_kills_or_launches(self):
        for outcome in (subprocess.TimeoutExpired("old", 3), 1):
            self.proc.wait.reset_mock()
            self.proc.wait.side_effect = [outcome]
            self.switch.request()
            self.approve_state()
            self.assertIn("正常終了", self.dialog.showerror.call_args.args[1])
            self.client.close.assert_not_called()
            self.proc.kill.assert_not_called()
        self.assertEqual(self.run.call_count, 2)  # --help only
        self.assertTrue(all("--help" in call.args[0] for call in self.run.call_args_list))

    def test_shutdown_enqueue_failure(self):
        self.switch.request()
        self.client.request.side_effect = BufferError("queue full")
        self.approve_state()
        self.proc.wait.assert_not_called()
        self.client.close.assert_not_called()
        self.assertEqual(self.run.call_count, 1)

    def test_post_shutdown_failure_explains_recovery(self):
        self.switch.request()
        self.run.side_effect = OSError("do not display raw child information")
        self.approve_state()
        message = self.dialog.showerror.call_args.args[1]
        self.assertIn("--gui", message)
        self.assertNotIn("raw child", message)
        self.assertIsNone(self.client.session)

    def test_dont_close_inside_v2_dispatch_or_after_later_client_action(self):
        idle = []
        self.client.root.after_idle.side_effect = idle.append
        self.switch.request()
        self.client.next_id += 1  # focus update while dismissing the dialog
        idle.pop()()
        self.approve_state()
        self.assert_kept()
        self.client.next_id += 1
        idle.pop()()
        self.assert_kept()

    def test_windows_pythonw_requires_same_installation_and_real_console(self):
        exe = self.engine.with_name("pythonw.exe")
        console = exe.with_name("python.exe")
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch.object(sys, "executable", str(exe)))
        self.enterContext(patch.object(os, "access", return_value=True))
        self.set_args()
        self.assertIn("Python", self.switch.reason())
        console.touch()
        self.terminal.return_value = False
        self.mock_windows_flags()
        for code, reason in ((1, "Python"), (2, "端末")):
            self.run.return_value = SimpleNamespace(returncode=code)
            self.switch.request()
            self.assertIn(reason, self.dialog.showerror.call_args.args[1])
            self.assert_kept()
        self.run.return_value = SimpleNamespace(returncode=0, stdout=b"--cli")
        self.switch.request()
        self.approve_state()
        probe, help_call, launch = self.run.call_args_list[-3:]
        self.assertEqual(probe.args[0][0], str(console))
        self.assertEqual(probe.args[0][-4:], [sys.implementation.name, sys.version, sys.prefix, sys.base_prefix])
        self.assertEqual(probe.kwargs["creationflags"], subprocess.CREATE_NEW_CONSOLE)
        self.assertEqual(probe.kwargs["startupinfo"].wShowWindow, subprocess.SW_HIDE)
        self.assertEqual(help_call.kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
        self.assertEqual(launch.kwargs["creationflags"], subprocess.CREATE_NEW_CONSOLE)
        self.assertEqual(launch.args[0][0], str(console))
        self.assertEqual(launch.args[0][-3:], [str(self.engine), "--cli", str(self.game)])
        self.assertFalse(launch.kwargs["shell"])

    def mock_windows_flags(self):
        for name, value in dict(STARTUPINFO=lambda: SimpleNamespace(dwFlags=0), SW_HIDE=0,
                                STARTF_USESHOWWINDOW=1, CREATE_NEW_CONSOLE=16, CREATE_NO_WINDOW=0x08000000).items():
            self.enterContext(patch.object(subprocess, name, value, create=True))

    def test_windows_hidden_tty_must_also_pass_console_probe(self):
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.mock_windows_flags()
        self.terminal.return_value = True
        self.run.side_effect = subprocess.TimeoutExpired("console", 5)
        self.switch.request()
        self.assertEqual(self.run.call_args.args[0][0], sys.executable)
        self.assert_kept()


class TerminalTest(unittest.TestCase):
    def test_absent_redirected_and_background_streams(self):
        with patch.object(sys, "stdin", None):
            self.assertFalse(switch._has_terminal())
        tty = Mock()
        tty.isatty.return_value = True
        with (patch.multiple(sys, stdin=tty, stdout=tty, stderr=tty),
              patch.object(os, "isatty", return_value=True) as isatty,
              patch.object(os, "tcgetpgrp", return_value=3, create=True) as group,
              patch.object(os, "getpgrp", return_value=3, create=True)):
            self.assertTrue(switch._has_terminal())
            group.return_value = 4
            self.assertFalse(switch._has_terminal())
            group.return_value = 3
            isatty.side_effect = [True, False]
            self.assertFalse(switch._has_terminal())
            isatty.side_effect = OSError()
            self.assertFalse(switch._has_terminal())


if __name__ == "__main__":
    unittest.main()
