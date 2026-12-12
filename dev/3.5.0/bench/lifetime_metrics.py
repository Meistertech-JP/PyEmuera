"""P6 process measurements. Sample live processes only, sizes in bytes."""
import ctypes as c
import os
from pathlib import Path
import sys
import uuid


def isolate(display):
    """Call before loading Tk. Do not switch the user's input desktop."""
    if sys.platform == "linux":
        if not display or display != os.environ.get("DISPLAY"):
            raise RuntimeError("Run under Xvfb and pass --isolated-display matching DISPLAY")
        return display
    if os.name != "nt":
        raise RuntimeError("This probe requires Windows or Linux")
    user = c.WinDLL("user32", use_last_error=True)
    name = "lifetime_" + uuid.uuid4().hex
    user.CreateDesktopW.restype = c.c_void_p
    desktop = user.CreateDesktopW(name, None, None, 0, 0x1ff, None)
    if not desktop or not user.SetThreadDesktop(c.c_void_p(desktop)):
        raise c.WinError(c.get_last_error())
    # Keep the desktop for the lifetime of this dedicated process. Its handle
    # cannot be closed while a thread is using it.
    user.GetThreadDesktop.restype = c.c_void_p
    if user.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId()) != desktop:
        raise RuntimeError("Desktop assignment failed")
    return name


if os.name == "nt":
    from ctypes import wintypes as w

    class Counters(c.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
            (name, c.c_size_t) for name in (
                "peak", "rss", "peak_paged", "paged", "peak_nonpaged",
                "nonpaged", "pagefile", "peak_pagefile", "private")]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    user = c.WinDLL("user32", use_last_error=True)
    psapi = c.WinDLL("psapi", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE

    def process(pid):
        handle = w.HANDLE(kernel.OpenProcess(0x410, False, pid))
        if not handle:
            raise c.WinError(c.get_last_error())
        try:
            data = Counters()
            data.cb = c.sizeof(data)
            if not psapi.GetProcessMemoryInfo(handle, c.byref(data), data.cb):
                raise c.WinError(c.get_last_error())
            c.set_last_error(0)
            gdi = user.GetGuiResources(handle, 0)
            if not gdi and c.get_last_error():
                raise c.WinError(c.get_last_error())
            return dict(pid=pid, rss=data.rss, peak=data.peak, private=data.private, gdi=gdi)
        finally:
            kernel.CloseHandle(handle)
else:
    def process(pid):
        data = Path(f"/proc/{pid}/status").read_bytes().splitlines()
        values = {k: int(v[0]) * 1024 for k, *v in map(bytes.split, data)
                  if k in (b"VmRSS:", b"VmHWM:")}
        return dict(pid=pid, rss=values[b"VmRSS:"], peak=values[b"VmHWM:"], gdi=None)


def widgets(root):
    return 1 + sum(widgets(child) for child in root.winfo_children())


def retained(app):
    photo, raw = app.photo_cache, app.asset_cache
    return dict(owned=len(photo.owned), photo_bytes=photo.bytes, photo_items=len(photo.items),
                raw_bytes=raw.bytes, raw_items=len(raw.items), fonts=len(app.host.fonts),
                translated=len(app.translated), transcript_chars=len(app.transcript.get()),
                pending=len(app.pending), errbacks=len(app.errbacks), frames=len(app.frames),
                patches=len(app.frame_patches), assets=len(app.assets))


def live(app):
    root = app.root
    return dict(**retained(app), widgets=widgets(root), images=len(root.image_names()),
                commands=len(root.tk.call("info", "commands")),
                variables=len(root.tk.call("info", "globals")),
                timers=len(root.tk.call("after", "info")), canvas=len(app.canvas.find_all()),
                tk_fonts=len(root.tk.call("font", "names")),
                incoming=app.runtime.incoming.qsize(), outgoing=app.runtime.outgoing.qsize())


def trends(events):
    """Compare equivalent end-of-round observations, excluding cold startup.

    RSS includes allocator and JIT high-water effects. Preserve values for
    review, without inventing a portable pass threshold for process memory.
    """
    samples = [r for r in events if r["event"] == "sample"]
    result = {}
    for group in ("battle", "load", "history"):
        rows = [r for r in samples if r["stage"].startswith(group + ".")
                and not r["stage"].endswith(".start")]
        if not rows:
            continue
        series = {}
        for section in ("gui", "runtime", "translation", "tk"):
            if section not in rows[0]:
                continue
            for name in rows[0][section]:
                if name == "pid" or rows[0][section][name] is None:
                    continue
                values = [r[section][name] for r in rows]
                series[section + "." + name] = dict(
                    values=values, maximum=max(values), delta=values[-1]-values[0],
                    rising_each_round=len(values) >= 4 and all(b > a for a, b in zip(values, values[1:])))
        result[group] = series
    return result
