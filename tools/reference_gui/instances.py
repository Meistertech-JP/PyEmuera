"""Lifetime of a GUI launch, independent of the runtime's game epochs."""
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
import os
from pathlib import Path
import sys

from .wire import PROTOCOL


def _identity(entry):
    # Sys.PrevInstance compares executable names even across game folders.
    # Use the GUI entry name, since Python itself is shared by unrelated apps.
    stem = Path(entry).stem.casefold()
    if stem in ("reference_gui", "run_pyemuera"):
        stem = "pyemuera"
    return stem.encode("utf-8", "surrogatepass")


@contextmanager
def _windows(identity):
    import ctypes as ct
    from ctypes import wintypes as wt

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    security = ct.WinDLL("advapi32", use_last_error=True)
    info = security.GetTokenInformation
    info.argtypes = (wt.HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD, ct.POINTER(wt.DWORD))
    info.restype = wt.BOOL
    length = security.GetLengthSid
    length.argtypes, length.restype = (wt.LPVOID,), wt.DWORD
    create = kernel.CreateMutexW
    create.argtypes, create.restype = (wt.LPVOID, wt.BOOL, wt.LPCWSTR), wt.HANDLE
    close = kernel.CloseHandle
    close.argtypes, close.restype = (wt.HANDLE,), wt.BOOL

    # GetCurrentProcessToken() is the -4 pseudo-handle on Windows 10+.
    size = wt.DWORD()
    info(-4, 1, None, 0, ct.byref(size))  # TokenUser
    if not size.value:
        raise ct.WinError(ct.get_last_error())
    buf = ct.create_string_buffer(size.value)
    if not info(-4, 1, buf, size.value, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    sid = ct.c_void_p.from_buffer(buf).value
    key = hashlib.sha256(ct.string_at(sid, length(sid)) + identity).hexdigest()

    # No ownership or waits. Every GUI holds a non-inheritable reference,
    # even if it allows other instances. The last close removes the name.
    ct.set_last_error(0)
    handle = create(None, False, "Global\\PyEmuera.GUI." + key)
    error = ct.get_last_error()
    if not handle:
        raise ct.WinError(error)
    try:
        yield error == 183  # ERROR_ALREADY_EXISTS
    finally:
        close(handle)


@contextmanager
def _linux(identity):
    import fcntl
    import stat
    import time

    uid = os.geteuid()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

    def private_dir(stack, parent, name):
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
        fd = os.open(name, flags, dir_fd=parent)
        stack.callback(os.close, fd)
        item = os.fstat(fd)
        if item.st_uid != uid or item.st_mode & 0o077:
            raise PermissionError("Unsafe GUI lock directory")
        return fd

    def check_name(parent, name, fd):
        item = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not os.path.samestat(item, os.fstat(fd)):
            raise PermissionError("GUI lock directory changed")

    # Never unlink a lock path. Serialize the non-atomic EX -> SH
    # conversion, then keep only a shared directory descriptor per GUI.
    with ExitStack() as lifetime:
        with ExitStack() as startup:
            tmp = os.open("/tmp", flags)
            startup.callback(os.close, tmp)
            st = os.fstat(tmp)
            if st.st_uid != 0 or not st.st_mode & stat.S_ISVTX:
                raise PermissionError("Untrusted temporary directory")
            user = "pyemuera-gui-" + str(uid)
            gate = private_dir(startup, tmp, user)
            deadline = time.monotonic() + 2
            while True:
                try:
                    fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
            name = hashlib.sha256(identity).hexdigest()
            slot = private_dir(lifetime, gate, name)
            try:
                fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
                previous = False
            except BlockingIOError:
                previous = True
            fcntl.flock(slot, fcntl.LOCK_SH | fcntl.LOCK_NB)
            check_name(gate, name, slot)
            check_name(tmp, user, gate)
        yield previous


def register(entry):
    identity = _identity(entry)
    if sys.platform == "win32":
        return _windows(identity)
    if sys.platform.startswith("linux"):
        return _linux(identity)
    return nullcontext(False)  # Preserve startup on other platforms.


def startup_policy(peer):
    """Consume hello once. Only the successful GUI will attach."""
    hello = peer.receive(10)
    if (not isinstance(hello, dict) or hello.get("protocol") != PROTOCOL
            or hello.get("type") != "hello" or not isinstance(hello.get("capabilities"), list)
            or "config.get" not in hello["capabilities"] or not hello.get("session") or not hello.get("epoch")):
        raise ValueError("Cannot query startup settings")
    envelope = {k: hello[k] for k in ("protocol", "session", "epoch")}
    key = "AllowMultipleInstances"
    peer.send(dict(envelope, id="startup", method="config.get", params={"scope": "main", "key": key}))
    reply = peer.receive(10)
    if (not isinstance(reply, dict) or any(reply.get(k) != v for k, v in envelope.items())
            or reply.get("id") != "startup" or reply.get("type") != "result" or reply.get("ok") is not True):
        raise ValueError("Runtime lacks startup settings")
    row = reply.get("result")
    if (not isinstance(row, dict) or row.get("key") != key or row.get("scope") != "main"
            or type(row.get("active")) is not bool):
        raise ValueError("Invalid startup settings")
    if not row["active"]:
        peer.send(dict(envelope, id="stop", method="shutdown", params={}))
        return None
    return hello
