"""Bounded UTF-8 JSONL pipes for child processes owned by this client."""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

MAX_LINE = 1024 * 1024
PROTOCOL = "pyemuera.jsonl.2"
CLOUD_KEYS = {"DEEPL_AUTH_KEY", "OPENAI_API_KEY"}
_ARCHIVE = getattr(__spec__.loader, "archive", None)
ROOT = Path(_ARCHIVE).resolve().parent if _ARCHIVE else Path(__file__).resolve().parents[2]
BUNDLED_PROFILES = files(__package__).parent.parent / "examples" / "translation"

# A profile can name an arbitrary credential variable. Do not forward the
# GUI's entire environment to either child, even before selecting a profile.
_CHILD_VARS = {
    "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PATH",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "TEMP", "TMP", "TMPDIR", "LANG", "LANGUAGE", "TZ", "TZDIR",
    "PYTHONHOME", "PYTHONHASHSEED", "PYTHONSAFEPATH", "PYTHONNOUSERSITE",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "PYEMUERA_CONFIG_HOME",
    "TERM", "COLORTERM", "NO_COLOR", "COLUMNS", "LINES", "PYTHONUTF8", "PYTHONIOENCODING",
}


def child_environment(*exclude):
    private = CLOUD_KEYS.union(name.upper() for name in exclude)
    return {name: os.environ[name] for name in os.environ
            if name.upper() not in private and (name.upper() in _CHILD_VARS or name.upper().startswith("LC_"))}


def default_engine(root):
    if _ARCHIVE:
        return Path(_ARCHIVE).resolve()
    source = root / "run_pyemuera.py"
    return source if source.is_file() else root / "PyEmuera.pyz"


def engine_command(engine):
    return [sys.executable, "-B", *(["-S"] if sys.flags.no_site else []), "-u", str(engine.resolve())]


def translation_settings(parent, path, previous_credentials=()):
    """Return the checked profile snapshot and a private child environment."""
    from .translation_profiles import read_profile
    profile = read_profile(path)
    official = credential_provider(profile)
    env_name = profile.get("api_key_env")
    scoped = (env_name or "").upper().startswith("PYEMUERA_TRANSLATION_")
    if scoped:
        from .translation_profiles import key_name
        key_name(profile)
    if not official:
        unused = set(previous_credentials) - {(env_name or "").upper()}
        environment = child_environment(*unused)
        if scoped:
            from .credentials import choose_key
            selected = choose_key(parent, profile["base_url"], env_name)
            if selected is None:
                return None
            environment[env_name] = selected
        elif env_name and env_name in os.environ:
            environment[env_name] = os.environ[env_name]
        return profile, environment
    label, key_name = official
    from .credentials import choose_key
    key_name = env_name or key_name
    key = choose_key(parent, label, key_name)
    if key is None:
        return None
    profile["api_key_env"] = key_name
    environment = child_environment(key_name, *previous_credentials)
    environment[key_name] = key
    return profile, environment


def credential_provider(profile):
    """Validate endpoint and reserved names before choosing any credentials."""
    if not isinstance(profile, dict) or not isinstance(profile.get("base_url"), str):
        raise ValueError("Translation profile requires a base_url")
    env_name = profile.get("api_key_env")
    if env_name is not None and (not isinstance(env_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name)):
        raise ValueError("Invalid api_key_env")
    url = urlsplit(profile["base_url"])
    if (not url.hostname or url.scheme not in ("https", "http") or url.username is not None
            or url.password is not None or "?" in profile["base_url"] or "#" in profile["base_url"]
            or not profile["base_url"].isascii() or re.search(r"[\s\\\x00-\x1f\x7f]", profile["base_url"])
            or url.port == 0):
        raise ValueError("Invalid translation endpoint")
    providers = {
        "api-free.deepl.com": ("DeepL Free", "DEEPL_AUTH_KEY", ("deepl",)),
        "api.deepl.com": ("DeepL Pro", "DEEPL_AUTH_KEY", ("deepl",)),
        "api.openai.com": ("OpenAI", "OPENAI_API_KEY", ("openai_chat", "openai_completions")),
    }
    provider = providers.get(url.hostname)
    reserved = (env_name or "").upper() in CLOUD_KEYS
    if provider is None:
        if reserved:
            raise ValueError("This credential requires its official HTTPS provider")
        return None
    label, key_name, transports = provider
    if (url.scheme != "https" or url.port not in (None, 443) or url.username is not None
            or url.password is not None or url.query or url.fragment
            or profile.get("transport") not in transports or (reserved and env_name.upper() != key_name)):
        raise ValueError("Invalid official translation endpoint or credential")
    return label, key_name


def encode(message):
    return (json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def read_record(stream, limit):
    line = stream.readline(limit + 1)
    if not line:
        raise EOFError("JSONL stream closed")
    if len(line) > limit or not line.endswith(b"\n"):
        raise ValueError("Oversize or unterminated JSON line")
    value = json.loads(line.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


# Optional wake-up for the message queue of the Tk owner. WM_NULL carries
# no data. The bounded Python queue is the only source of protocol records.
_user = None
if sys.platform == "win32":
    try:
        import ctypes
        _user = ctypes.WinDLL("user32")
        _user.PostThreadMessageW.argtypes = (ctypes.c_uint, ctypes.c_uint,
                                             ctypes.c_size_t, ctypes.c_ssize_t)
        _user.MsgWaitForMultipleObjectsEx.argtypes = (ctypes.c_uint, ctypes.c_void_p,
                                                       ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)
    except (ImportError, AttributeError, OSError):
        _user = None


class Pipe:
    _waiter = None
    receive_notifications = _user is not None

    def wait_for_activity(self):
        """Give the VM a turn, interruptible by either a record or Windows input.

        None means use the portable scheduler. Never dispatch a window procedure
        here. A failed or late post is harmless because the timeout is 1 ms.
        """
        if _user is None:
            return None
        self._waiter = threading.get_native_id()
        try:
            # Publish the waiter first so enqueue cannot fall between checks.
            if not self.incoming.empty() or self.error is not None:
                return True
            # Zero kernel handles, QS_ALLINPUT, MWMO_INPUTAVAILABLE.
            result = _user.MsgWaitForMultipleObjectsEx(0, None, 1, 0x04FF, 4)
            return {0: True, 258: False}.get(result)
        finally:
            self._waiter = None

    def __init__(self, command, trace=None, *, env=None, tk_runtime=False):
        self.incoming = queue.Queue(8)
        self.outgoing = queue.Queue(8)
        self.stopped = threading.Event()
        self.error = None
        self.trace = trace
        self.trace_lock = threading.Lock()
        environment = child_environment() if env is None else env
        if tk_runtime and sys.platform == "linux" and sys.implementation.name == "pypy":
            # Opt in only this Tk client's VM. Never export the hint to the parent.
            environment = dict(environment, PYEMUERA_TK_PARENT=str(os.getpid()))
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=dict(environment, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
        self.threads = [threading.Thread(target=fn, daemon=True) for fn in (self._read, self._write)]
        for thread in self.threads:
            thread.start()

    def _log(self, direction, message):
        if self.trace is not None:
            with self.trace_lock:
                self.trace.write(encode({"direction": direction, "message": message}))
                self.trace.flush()

    def _read(self):
        try:
            while not self.stopped.is_set():
                message = read_record(self.proc.stdout, MAX_LINE)
                self._log("received", message)
                while not self.stopped.is_set():
                    try:
                        self.incoming.put(message, timeout=0.05)
                        waiter = self._waiter
                        if waiter is not None:
                            _user.PostThreadMessageW(waiter, 0, 0, 0)
                        break
                    except queue.Full:
                        pass
        except (ValueError, OSError, EOFError) as exc:
            self.error = exc

    def _write(self):
        try:
            while not self.stopped.is_set():
                try:
                    item = self.outgoing.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    self._log("eof", {})
                    self.proc.stdin.close()
                    return
                message, data = item
                self._log("sent", message)
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            self.error = exc

    def send(self, message):
        data = encode(message)
        if len(data) > MAX_LINE:
            raise ValueError("Outgoing JSON line exceeds 1 MiB")
        if self.stopped.is_set() or self.error is not None:
            raise ConnectionError(str(self.error or "Session closed"))
        try:
            self.outgoing.put_nowait((message, data))
        except queue.Full as exc:
            raise BufferError("Outbound JSONL queue full") from exc

    def receive(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            try:
                return self.incoming.get(timeout=min(0.05, max(0, deadline - time.monotonic())))
            except queue.Empty:
                if self.error is not None:
                    raise self.error
                if time.monotonic() >= deadline:
                    raise TimeoutError("No JSONL message before deadline")

    def finish_input(self):
        while not self.stopped.is_set() and self.error is None:
            try:
                self.outgoing.put(None, timeout=0.05)
                return
            except queue.Full:
                pass

    def close(self, grace=1):
        """Drain stdout while allowing a previously queued shutdown to finish."""
        until = time.monotonic() + grace
        while self.proc.poll() is None and time.monotonic() < until:
            try:
                self.incoming.get(timeout=0.02)
            except queue.Empty:
                pass
        self.stopped.set()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=2)
        for thread in self.threads:
            thread.join(timeout=0.3)
        self.proc.stdout.close()
        self.proc.stdin.close()


def bind_session(value, old, new):
    if isinstance(value, list):
        return [bind_session(item, old, new) for item in value]
    if isinstance(value, dict):
        return {k: new if k == "session" and v == old else bind_session(v, old, new)
                for k, v in value.items()}
    return value


def replay(command, path: Path, timeout=5):
    """Replay requests including recorded host replies; verify each runtime message."""
    peer = Pipe(command)
    old_session = new_session = None
    counts = {"sent": 0, "received": 0, "eof": 0}
    try:
        with path.open("rb") as f:
            while f.peek(1):
                entry = read_record(f, MAX_LINE + 128)
                direction, expected = entry["direction"], entry["message"].copy()
                if direction == "received":
                    actual = peer.receive(timeout).copy()
                    if actual.get("type") == "hello":
                        if new_session is not None or not actual.get("session"):
                            raise ValueError("Invalid replay hello")
                        old_session, new_session = expected["session"], actual["session"]
                    expected = bind_session(expected, old_session, new_session)
                    if expected != actual:
                        raise ValueError(f"Replay diverged at received message {counts['received'] + 1}: "
                                         f"expected {expected!r}, received {actual!r}")
                elif direction == "sent":
                    if new_session is None or expected.get("session") != old_session:
                        raise ValueError("Outgoing request does not belong to this trace")
                    peer.send(bind_session(expected, old_session, new_session))
                elif direction == "eof":
                    peer.finish_input()
                else:
                    raise ValueError(f"Invalid trace direction {direction!r}")
                counts[direction] += 1
        if new_session is None or not counts["sent"]:
            raise ValueError("Incomplete replay")
        # A prefix matching a live session is not a complete recording.
        try:
            unexpected = peer.receive(timeout)
        except EOFError:
            pass
        else:
            raise ValueError(f"Unexpected trailing runtime message: {unexpected!r}")
        if peer.proc.wait(timeout=timeout) != 0:
            raise ValueError("Replayed runtime exited with an error")
        return counts
    finally:
        peer.close(grace=0)
