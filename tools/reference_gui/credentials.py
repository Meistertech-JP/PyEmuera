"""Choose the API key for one official provider launch in the reference GUI."""
import os
import re
from tkinter import StringVar, messagebox, simpledialog, ttk


_PERSISTED_NAMES = {"DEEPL_AUTH_KEY", "OPENAI_API_KEY"}


def can_persist(name):
    return name.upper() in _PERSISTED_NAMES or re.fullmatch(r"PYEMUERA_TRANSLATION_[0-9A-F]{32}", name) is not None


def _usable_key(value):
    # Official providers accept a single printable ASCII HTTP credential.
    return isinstance(value, str) and re.fullmatch(r"[!-~]+", value) is not None


def _key(value):
    if not _usable_key(value):
        raise ValueError("空白や制御文字を含まない半角のAPIキーを指定してください。")
    return value


class _WindowsEnvironment:
    """Access one named value in the current user's environment."""
    @staticmethod
    def _value(handle, name):
        import winreg

        try:
            value, kind = winreg.QueryValueEx(handle, name)
        except FileNotFoundError:
            return None
        if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
            raise OSError("ユーザー環境変数が文字列ではありません。")
        return value

    def read(self, name):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as handle:
                return self._value(handle, name)
        except FileNotFoundError:
            return None

    def replace(self, name, expected, new):
        import winreg

        if not can_persist(name):
            raise ValueError("この環境変数には保存できません。")
        access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, access) as handle:
            if self._value(handle, name) != expected:
                raise ValueError(_CHANGED)
            winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, new)


_CHANGED = "環境変数が変更されました。設定を確認してからもう一度選択してください。"


class _Keys:
    def __init__(self, name, get_process, store):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("環境変数名が無効です。")
        self.name = name
        self.get_process = get_process
        self.store = store
        self.unreadable = False
        try:
            _, existing = self.current()
        except OSError:
            self.store = None
            self.unreadable = True
            existing = get_process(name)
        self.has_usable_key = _usable_key(existing)
        self.can_save = self.store is not None and can_persist(name)

    def current(self):
        user = self.store.read(self.name) if self.store is not None else None
        return user, user if user is not None else self.get_process(self.name)

    def select(self, mode, entered, confirm):
        if mode == "keep":
            return _key(self.current()[1])
        new = _key(entered)
        if mode == "once":
            return new
        if mode != "save" or not self.can_save:
            raise ValueError("ユーザー環境変数に保存できません。")
        user, effective = self.current()
        if user == new:
            return new
        if effective is not None and effective != new and not confirm():
            return None
        if self.current() != (user, effective):
            raise ValueError(_CHANGED)
        self.store.replace(self.name, user, new)
        return new


class _KeyDialog(simpledialog.Dialog):
    def __init__(self, parent, provider, keys):
        self.keys = keys
        super().__init__(parent, title=f"{provider} APIキー")

    def body(self, frame):
        self.mode = StringVar(frame, value="keep" if self.keys.has_usable_key else "once")
        ttk.Label(frame, text=f"環境変数 {self.keys.name}").pack(anchor="w")
        if self.keys.unreadable:
            ttk.Label(frame, text="ユーザー環境変数を読み取れないため、起動時の環境を使用します。").pack(anchor="w")
        def option(value, text):
            radio = ttk.Radiobutton(frame, text=text, value=value, variable=self.mode, command=self.enable_entry)
            radio.pack(anchor="w")
            return radio
        keep = option("keep", "既存のキーを使用する") if self.keys.has_usable_key else None
        option("once", "入力したキーを今回だけ使用する")
        if self.keys.can_save:
            option("save", "入力したキーをWindowsのユーザー環境変数に保存して使用する")
        self.entry = ttk.Entry(frame, show="*", width=42)
        self.entry.pack(fill="x", pady=4)
        self.enable_entry()
        return keep if keep is not None else self.entry

    def enable_entry(self):
        self.entry.configure(state="disabled" if self.mode.get() == "keep" else "normal")

    def confirm(self):
        return messagebox.askyesno("APIキーの上書き",
                                   f"環境変数 {self.keys.name} の現在の値を上書きしますか？",
                                   default=messagebox.NO, parent=self)

    def validate(self):
        try:
            self.result = self.keys.select(self.mode.get(), self.entry.get(), self.confirm)
        except ValueError as exc:
            messagebox.showerror("APIキー", str(exc), parent=self)
            return False
        except OSError:
            messagebox.showerror("APIキー", "ユーザー環境変数にアクセスできません。", parent=self)
            return False
        return self.result is not None


def choose_key(parent, provider_label, env_name) -> str | None:
    """Return the selected key for the caller's child process, or None on cancel."""
    store = _WindowsEnvironment() if os.name == "nt" else None
    keys = _Keys(env_name, os.environ.get, store)
    return _KeyDialog(parent, provider_label, keys).result
