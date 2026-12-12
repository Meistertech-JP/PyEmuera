"""Exercise Win32 modal dialogs using messages scoped to the fixture's process."""
import ctypes
from ctypes import wintypes as wt
import threading
import time

from host_probe_a08_native import OwnedWindows, wait_for


class Modal:
    def __init__(self, process, title=None, *, value=None, accept=True):
        self.w = OwnedWindows(process)
        self.title, self.value, self.accept = title, value, accept
        self.error = None
        self.task = threading.Thread(target=self.run, daemon=True)

    def __enter__(self):
        self.task.start()
        return self

    def __exit__(self, kind, error, tb):
        self.task.join(9)
        if self.task.is_alive():
            raise RuntimeError("Owned modal worker did not finish")
        if self.error:
            raise self.error

    def run(self):
        try:
            w = self.w
            def dialog():
                for h in w.windows():
                    if w.cls(h) == "#32770" and (self.title is None or w.text(h) == self.title):
                        return h
            hwnd = wait_for(dialog, f"owned dialog {self.title!r}", 7)
            if self.value is not None:
                def input_field():
                    edits = [h for h in w.windows(hwnd) if w.cls(h) == "EDIT"]
                    return edits[-1] if edits else None
                edit = wait_for(input_field,"file name")
                b = ctypes.create_unicode_buffer(str(self.value))
                w.message(edit,0xC,0,ctypes.addressof(b))
            get_id = w.user.GetDlgCtrlID
            get_id.argtypes = [wt.HWND]
            get_id.restype = ctypes.c_int
            button = w.find(hwnd,lambda h:w.cls(h)=="BUTTON" and get_id(h) == (1 if self.accept else 2),
                            "OK/Cancel button")
            w.post_owned(button,0xF5)
            wait_for(lambda:not w.owned(hwnd) or not w.visible(hwnd), "modal dismissal")
        except BaseException as exc:
            self.error = exc
            # A failed verifier must release its own modal loop.
            for h in self.w.windows():
                if self.w.cls(h) == "#32770":
                    self.w.post_owned(h,0x10)
