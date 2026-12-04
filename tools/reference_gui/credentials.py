"""Choose the API key for one official provider launch in the reference GUI."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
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


class _PosixCredentialFiles:
    """Store each GUI key in a private file owned by the current user."""

    MAX_BYTES = 64 * 1024

    def __init__(self, directory):
        self.directory = directory

    @staticmethod
    def _check_owner(info):
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Translation key storage must be private to the current user")

    def _directory(self, create=False):
        if create:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise OSError("Translation key storage is not a directory")
        self._check_owner(info)

    @contextmanager
    def _open(self, path, flags):
        descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise OSError("A translation key entry is not a regular file")
            self._check_owner(info)
            yield descriptor
        finally:
            os.close(descriptor)

    def read(self, name):
        if not can_persist(name):
            return None
        try:
            self._directory()
            with self._open(self.directory / name, os.O_RDONLY) as descriptor:
                raw = os.read(descriptor, self.MAX_BYTES + 1)
        except FileNotFoundError:
            return None
        if len(raw) > self.MAX_BYTES:
            raise OSError("Stored translation key is too large")
        try:
            return _key(raw.decode("ascii"))
        except ValueError as exc:
            raise OSError("Stored translation key has an invalid format") from exc

    def replace(self, name, expected, new):
        import fcntl

        if not can_persist(name):
            raise ValueError("この名前ではキーを保存できません。")
        raw = _key(new).encode("ascii")
        if len(raw) > self.MAX_BYTES:
            raise ValueError("APIキーが長すぎます。")
        self._directory(create=True)
        with self._open(self.directory / ".lock", os.O_WRONLY | os.O_CREAT) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.read(name) != expected:
                raise ValueError(_CHANGED)
            staged = None
            try:
                with NamedTemporaryFile(dir=self.directory, delete=False) as temporary:
                    staged = Path(temporary.name)
                    temporary.write(raw)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                staged.replace(self.directory / name)
            finally:
                if staged is not None:
                    staged.unlink(missing_ok=True)


def credential_store():
    if os.name == "nt":
        return _WindowsEnvironment()
    if os.name == "posix":
        from .ui_settings import settings_directory
        return _PosixCredentialFiles(settings_directory() / "translation-keys")
    return None


_CHANGED = "保存済みのキーまたは環境変数が変更されました。設定を確認してからもう一度選択してください。"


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
            raise ValueError("このAPIキーは保存できません。")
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
            where = "Windowsのユーザー環境変数" if os.name == "nt" else "PyEmueraのユーザー専用ファイル"
            option("save", f"入力したキーを{where}に保存して使用する")
        self.entry = ttk.Entry(frame, show="*", width=42)
        self.entry.pack(fill="x", pady=4)
        self.enable_entry()
        return keep if keep is not None else self.entry

    def enable_entry(self):
        self.entry.configure(state="disabled" if self.mode.get() == "keep" else "normal")

    def confirm(self):
        return messagebox.askyesno("APIキーの上書き",
                                   f"{self.keys.name} として使用するキーを置き換えますか？",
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
    keys = _Keys(env_name, os.environ.get, credential_store())
    return _KeyDialog(parent, provider_label, keys).result
