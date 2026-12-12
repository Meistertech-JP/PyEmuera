"""Tk presentation of public v2 diagnostics and user-initiated editor launches."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .i18n import text


def custom_arguments(value):
    if os.name != "nt":
        return shlex.split(value)
    import ctypes
    from ctypes import wintypes

    # Prefix a dummy argv[0]: Windows treats the executable field specially.
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    argv = split("editor " + value, ctypes.byref(count))
    if not argv:
        raise OSError("Invalid editor arguments")
    try:
        return argv[1:count.value]
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = (wintypes.HLOCAL,)
        free.restype = wintypes.HLOCAL
        free(ctypes.cast(argv, ctypes.c_void_p))


def editor_command(spec):
    line = spec["line"]
    if type(line) is not int or line < 1:
        raise ValueError("Expected a positive source line")
    editor_type = spec["EditorType"]
    if editor_type == "USER_SETTING":
        prefix = spec["EditorArgument"]
        args = custom_arguments(prefix + str(line)) if prefix else []
    else:
        args = {"SAKURA": [f"-Y={line}"], "TERAPAD": [f"/jl={line}"],
                "EMEDITOR": ["/l", str(line)]}[editor_type]
    return [spec["TextEditor"], *args, spec["file"]]


def sound(root, name):
    if name in ("hand", "asterisk"):
        if os.name == "nt":
            import winsound
            try:
                winsound.MessageBeep(winsound.MB_ICONHAND if name == "hand" else winsound.MB_ICONASTERISK)
                return
            except RuntimeError:
                pass
        root.bell()


class DiagnosticPanel(ttk.Frame):
    def __init__(self, client):
        super().__init__(client.display_area)
        self.client = client
        self.ended = False
        self.editor_request = None
        self.positions = {}
        self.columnconfigure(0, weight=1)
        self.sources = ttk.Combobox(self, state="readonly", width=1)
        self.notice = tk.Label(self, width=1, height=3, anchor="nw", justify="left")
        self.notice.grid(row=0, column=0, sticky="ew")
        self.notice.bind("<Configure>", lambda e: self.notice.configure(wraplength=max(1, e.width-4)))
        self.details = ttk.Button(self, width=-1, command=lambda: client.show_details(self.notice.cget("text")))
        self.details.grid(row=0, column=1, sticky="ne")
        self.yes = ttk.Button(self)
        self.no = ttk.Button(self)
        self.open_button = ttk.Button(self, command=self.open_source)
        self.localize()
        self.sources.bind("<<ComboboxSelected>>", self.select)
        client.root.bind("<<PyEmueraLanguageChanged>>", self.localize, add=True)

    def label(self, key):
        return text(getattr(self.client, "ui_language", "ja"), "host." + key)

    def localize(self, event=None):
        for button in (self.client.status_details, self.details):
            button.configure(text=text(self.client.ui_language, "message.details"))
        for widget, key in ((self.yes, "yes"), (self.no, "no"), (self.open_button, "editor")):
            widget.configure(text=self.label(key))

    def clear(self):
        self.ended = False
        self.editor_request = None
        self.positions.clear()
        self.sources.grid_remove()
        self.yes.grid_remove()
        self.no.grid_remove()
        self.open_button.grid_remove()
        self.grid_remove()

    def show(self, message):
        self.notice.configure(text=message)
        self.grid(row=1, column=0, columnspan=2, sticky="ew")

    def confirm(self, msg):
        params = msg["params"]
        self.clear()
        self.show("\n".join([params["caption"], *params.get("details", ()), params["message"]]))
        def answer(choice):
            self.clear()
            self.client.request("host.reply", {"request_id": msg["request_id"], "result": {"answer": choice}})
        for col, (widget, choice) in enumerate(((self.yes, "yes"), (self.no, "no"))):
            widget.configure(command=lambda c=choice: answer(c))
            widget.grid(row=1, column=col, sticky="w")

    def diagnostic(self, msg):
        message = msg.get("diagnostic_message") or msg["message"]
        if msg.get("severity") != "warning" and msg.get("code") != "I_ANALYSIS_COMPLETE":
            self.clear()
        for row in (msg, *reversed(msg.get("stack", ()))):
            if row.get("file") and row.get("line"):
                key = f"{row['file']}:{row['line']}"
                self.positions.setdefault(key, (row["file"], row["line"], row.get("function") or message))
        if msg.get("severity") == "warning":
            return  # Bind all analysis locations once the log has been written.
        if self.positions and "diagnostic.editor" in self.client.capabilities:
            self.sources.configure(values=list(self.positions))
            self.sources.current(0)
            if len(self.positions) > 1 or msg.get("code") == "I_ANALYSIS_COMPLETE":
                self.sources.grid(row=1, column=0, columnspan=2, sticky="ew")
            self.open_button.grid(row=2, column=0, sticky="w")
        if msg.get("file") and msg.get("line"):
            message = f"{msg['file']}:{msg['line']}\n{message}"
        self.show(message)
        sound(self.client.root, msg.get("sound"))

    def select(self, event):
        self.show(self.sources.get() + "\n" + self.positions[self.sources.get()][2])

    def open_source(self):
        file, line, _ = self.positions[self.sources.get()]
        self.client.request("diagnostic.editor", dict(file=file, line=line), callback=self.launch)
        self.editor_request = str(self.client.next_id)

    def launch_failed(self):
        sound(self.client.root, "hand")
        self.client.status.set("エディタを開くことができませんでした")

    def launch(self, spec):
        try:
            argv = editor_command(spec)
            exe = shutil.which(argv[0])
            if not exe:
                raise FileNotFoundError()
            argv[0] = str(Path(exe).resolve())
            if os.name == "nt" and Path(exe).suffix.lower() != ".exe":
                raise ValueError("Expected an editor executable")
            # The game's native config supplies both the program and its arguments.
            if messagebox.askyesno(self.label("editor"), self.label("launch") + "\n" + subprocess.list2cmdline(argv),
                                   parent=self.client.root):
                process = subprocess.Popen(argv, shell=False)
                threading.Thread(target=process.wait, daemon=True).start()
        except (OSError, ValueError, KeyError):
            self.launch_failed()
