"""Headless credential selection and storage tests with synthetic values."""
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tools.reference_gui import credentials as ui


NAME = "OPENAI_API_KEY"


class KeyChoiceTest(unittest.TestCase):
    def setUp(self):
        self.env = {}
        self.user = None
        self.store = Mock()
        self.store.read.side_effect = lambda name: self.user
        self.confirm = Mock(return_value=True)

    def keys(self):
        return ui._Keys(NAME, self.env.get, self.store)

    def test_keep_prefers_current_user_and_refreshes_on_submit(self):
        self.env[NAME] = "example-old"
        self.user = "example-user"
        keys = self.keys()
        self.assertTrue(keys.has_usable_key)
        self.assertEqual(keys.select("keep", "", self.confirm), self.user)
        self.user = "example-newer"
        self.assertEqual(keys.select("keep", "", self.confirm), self.user)
        self.user = None
        self.assertEqual(keys.select("keep", "", self.confirm), "example-old")
        self.store.replace.assert_not_called()
        self.confirm.assert_not_called()

    def test_once_and_invalid_values_never_write(self):
        self.env[NAME] = "example-process"
        keys = self.keys()
        self.assertEqual(keys.select("once", "example-new:fx", self.confirm), "example-new:fx")
        for value in ("", " ", " leading", "trailing ", "line\nbreak", "x\x00y", "x\x7f", "日本語"):
            for mode in ("once", "save"):
                with self.subTest(mode=mode, value=value), self.assertRaises(ValueError):
                    keys.select(mode, value, self.confirm)
        self.env[NAME] = "invalid inherited"
        with self.assertRaises(ValueError):
            keys.select("keep", "", self.confirm)
        self.assertEqual(self.env, {NAME: "invalid inherited"})
        self.store.replace.assert_not_called()
        self.confirm.assert_not_called()

    def test_explicit_save_and_identical_value(self):
        keys = self.keys()
        self.assertFalse(keys.has_usable_key)
        self.assertEqual(keys.select("save", "example-new", self.confirm), "example-new")
        self.store.replace.assert_called_once_with(NAME, None, "example-new")
        self.user = "example-new"
        self.env[NAME] = "example-stale"
        keys.select("save", "example-new", self.confirm)
        self.store.replace.assert_called_once()
        self.confirm.assert_not_called()
        self.assertEqual(self.env, {NAME: "example-stale"})

    def test_overwrite_user_or_process_key_requires_confirmation(self):
        for user in (None, "example-user"):
            with self.subTest(user=user):
                self.env[NAME] = "example-process"
                self.user = user
                keys = self.keys()
                self.confirm.return_value = False
                self.assertIsNone(keys.select("save", "example-new", self.confirm))
                self.store.replace.assert_not_called()
                self.confirm.return_value = True
                self.assertEqual(keys.select("save", "example-new", self.confirm), "example-new")
                self.store.replace.assert_called_once_with(NAME, user, "example-new")
                self.assertEqual(self.confirm.call_count, 2)
                self.assertEqual(self.env[NAME], "example-process")
                self.store.replace.reset_mock()
                self.confirm.reset_mock()

    def test_defined_empty_requires_confirmation_to_save(self):
        for user, inherited in (("", None), (None, ""), ("", "example-new")):
            with self.subTest(user=user, inherited=inherited):
                self.user = user
                self.env = {} if inherited is None else {NAME: inherited}
                keys = self.keys()
                self.assertEqual(keys.current(), (user, ""))
                self.assertFalse(keys.has_usable_key)
                with self.assertRaises(ValueError):
                    keys.select("keep", "", self.confirm)
                self.assertEqual(keys.select("once", "example-new", self.confirm), "example-new")
                self.confirm.assert_not_called()
                self.store.replace.assert_not_called()

                dialog = object.__new__(ui._KeyDialog)
                dialog.keys = keys
                with patch.object(ui.messagebox, "askyesno", side_effect=[False, True]) as prompt:
                    self.assertIsNone(keys.select("save", "example-new", dialog.confirm))
                    self.assertEqual(prompt.call_args.kwargs["default"], "no")
                    self.store.replace.assert_not_called()
                    self.assertEqual(keys.select("save", "example-new", dialog.confirm), "example-new")
                self.store.replace.assert_called_once_with(NAME, user, "example-new")
                self.assertEqual(self.env, {} if inherited is None else {NAME: inherited})
                self.store.replace.reset_mock()

    def test_empty_removed_during_confirmation_aborts_save(self):
        self.env[NAME] = ""
        def approve_after_removal():
            del self.env[NAME]
            return True
        with self.assertRaisesRegex(ValueError, "変更"):
            self.keys().select("save", "example-new", approve_after_removal)
        self.store.replace.assert_not_called()

    def test_windows_save_allows_only_designated_names_case_insensitively(self):
        for name in ("DEEPL_AUTH_KEY", "deepl_Auth_Key", "OPENAI_API_KEY", "openai_api_key"):
            with self.subTest(name=name):
                keys = ui._Keys(name, self.env.get, self.store)
                self.assertTrue(keys.can_save)
                self.assertEqual(keys.select("save", "example-new", self.confirm), "example-new")
                self.store.replace.assert_called_once_with(name, None, "example-new")
                self.store.replace.reset_mock()

    def test_custom_name_keeps_or_uses_once_and_rejects_save(self):
        for name in ("PATH", "MY_TRANSLATOR_KEY", "OPENAI_API_KEY_EXTRA", "MY_DEEPL_AUTH_KEY"):
            with self.subTest(name=name):
                self.env[name] = "example-process"
                self.user = "example-user"
                keys = ui._Keys(name, self.env.get, self.store)
                self.assertFalse(keys.can_save)
                self.assertEqual(keys.select("keep", "", self.confirm), "example-user")
                self.assertEqual(keys.select("once", "example-override", self.confirm), "example-override")
                with self.assertRaises(ValueError):
                    keys.select("save", "example-new", self.confirm)
                self.store.replace.assert_not_called()
                self.confirm.assert_not_called()
                self.assertEqual(self.env[name], "example-process")

    def test_change_during_confirmation_requires_retry(self):
        for scope in ("user", "process"):
            with self.subTest(scope=scope):
                self.user = None
                self.env[NAME] = "example-before"
                def changed():
                    if scope == "user":
                        self.user = "example-concurrent"
                    else:
                        self.env[NAME] = "example-concurrent"
                    return True
                self.confirm.side_effect = changed
                with self.assertRaisesRegex(ValueError, "変更"):
                    self.keys().select("save", "example-new", self.confirm)
                self.store.replace.assert_not_called()

    def test_registry_rechecks_named_user_value_on_write_handle(self):
        registry = MagicMock()
        handle = registry.CreateKeyEx.return_value.__enter__.return_value
        registry.QueryValueEx.return_value = ("example-concurrent", registry.REG_SZ)
        with patch.dict(sys.modules, winreg=registry):
            store = ui._WindowsEnvironment()
            with self.assertRaises(ValueError):
                store.replace("PATH", None, "example-new")
            registry.CreateKeyEx.assert_not_called()
            with self.assertRaisesRegex(ValueError, "変更"):
                store.replace(NAME, "example-before", "example-new")
            registry.SetValueEx.assert_not_called()
            registry.QueryValueEx.assert_called_once_with(handle, NAME)
            store.replace(NAME, "example-concurrent", "example-new")
            registry.SetValueEx.assert_called_once_with(handle, NAME, 0, registry.REG_SZ, "example-new")
            registry.QueryValueEx.side_effect = FileNotFoundError
            self.assertIsNone(store.read(NAME))
            registry.OpenKey.assert_called_once_with(registry.HKEY_CURRENT_USER, "Environment")
            registry.QueryValueEx.assert_called_with(registry.OpenKey.return_value.__enter__.return_value, NAME)
            registry.EnumValue.assert_not_called()

    def test_masked_entry_defaults_and_windows_save_option(self):
        for existing, windows, name in ((False, False, NAME), (False, True, NAME), (True, True, NAME),
                                        (True, False, NAME), (False, True, "PATH"), (True, True, "PATH")):
            with self.subTest(existing=existing, windows=windows, name=name):
                dialog = object.__new__(ui._KeyDialog)
                self.env[name] = "example-process" if existing else ""
                dialog.keys = ui._Keys(name, self.env.get, self.store if windows else None)
                frame = object()
                with patch.object(ui, "StringVar") as var, patch.object(ui, "ttk") as widgets:
                    default = "keep" if existing else "once"
                    var.return_value.get.return_value = default
                    dialog.body(frame)
                    var.assert_called_once_with(frame, value=default)
                    modes = [call.kwargs["value"] for call in widgets.Radiobutton.call_args_list]
                    self.assertEqual(modes, (["keep"] if existing else []) + ["once"] + (["save"] if windows and name == NAME else []))
                    self.assertEqual(widgets.Entry.call_args.kwargs["show"], "*")
                    widgets.Entry.return_value.insert.assert_not_called()
                    widgets.Entry.return_value.configure.assert_called_with(state="disabled" if existing else "normal")

    def test_confirmation_defaults_to_no_and_contains_no_key(self):
        dialog = object.__new__(ui._KeyDialog)
        self.user = "example-user"
        dialog.keys = self.keys()
        dialog.mode = Mock(get=Mock(return_value="save"))
        dialog.entry = Mock(get=Mock(return_value="example-new"))
        with patch.object(ui.messagebox, "askyesno", return_value=False) as prompt:
            self.assertFalse(dialog.validate())
            title, message = prompt.call_args.args
            self.assertIn(NAME, message)
            self.assertNotIn(self.user, title + message)
            self.assertNotIn("example-new", title + message)
            self.assertEqual(prompt.call_args.kwargs, {"default": "no", "parent": dialog})
            self.store.replace.assert_not_called()

    def test_public_cancel_is_read_only_and_process_only_mode_is_available(self):
        env = {NAME: "example-process"}
        for platform in ("nt", "other"):
            with self.subTest(platform=platform):
                with patch.object(ui, "os", SimpleNamespace(name=platform, environ=env)), \
                     patch.object(ui, "_WindowsEnvironment", return_value=self.store) as windows, \
                     patch.object(ui, "_KeyDialog", return_value=SimpleNamespace(result=None)) as view:
                    self.assertIsNone(ui.choose_key(None, "OpenAI", NAME))
                    keys = view.call_args.args[2]
                    self.assertTrue(keys.has_usable_key)
                    self.assertEqual(keys.store is self.store, platform == "nt")
                    self.assertEqual(windows.called, platform == "nt")
                self.store.replace.assert_not_called()
                self.assertEqual(env, {NAME: "example-process"})

    def test_cancel_after_typing_does_not_submit(self):
        for user, inherited in ((None, None), ("", None), (None, "")):
            with self.subTest(user=user, inherited=inherited):
                self.user = user
                self.env = {} if inherited is None else {NAME: inherited}
                dialog = object.__new__(ui._KeyDialog)
                dialog.parent = None
                dialog.destroy = Mock()
                dialog.result = None
                dialog.keys = self.keys()
                dialog.mode = Mock(get=Mock(return_value="save"))
                dialog.entry = Mock(get=Mock(return_value="example-new"))
                dialog.cancel()
                dialog.destroy.assert_called_once()
                self.assertIsNone(dialog.result)
                self.store.replace.assert_not_called()
                self.assertEqual(self.env, {} if inherited is None else {NAME: inherited})

    def test_unreadable_user_store_allows_session_only(self):
        self.store.read.side_effect = PermissionError
        self.env[NAME] = "example-process"
        keys = self.keys()
        self.assertTrue(keys.unreadable)
        self.assertIsNone(keys.store)
        self.assertEqual(keys.select("keep", "", self.confirm), "example-process")
        self.assertEqual(keys.select("once", "example-new", self.confirm), "example-new")
        with self.assertRaises(ValueError):
            keys.select("save", "example-new", self.confirm)
        self.store.replace.assert_not_called()


@unittest.skipUnless(os.name == "posix", "POSIX user credential storage")
class PosixKeyStoreTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "translation-keys"
        self.store = ui._PosixCredentialFiles(self.path)

    def test_store_permissions_and_stale_confirmation(self):
        self.assertIsNone(self.store.read(NAME))
        self.assertFalse(self.path.exists())
        self.store.replace(NAME, None, "example-first")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.path / NAME).stat().st_mode), 0o600)
        second_store = ui._PosixCredentialFiles(self.path)
        second_store.replace(NAME, "example-first", "example-second")
        with self.assertRaises(ValueError):
            self.store.replace(NAME, "example-first", "example-stale")
        self.assertEqual(self.store.read(NAME), "example-second")

    def test_rejects_readable_file_and_symlink(self):
        self.store.replace(NAME, None, "example-key")
        key_path = self.path / NAME
        key_path.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.store.read(NAME)
        key_path.chmod(0o600)
        second_path = self.path / "other"
        key_path.replace(second_path)
        key_path.symlink_to(second_path)
        with self.assertRaises(OSError):
            self.store.read(NAME)
        with self.assertRaises(OSError):
            self.store.replace(NAME, None, "example-other")
        self.assertEqual(second_path.read_text(), "example-key")


if __name__ == "__main__":
    unittest.main()
