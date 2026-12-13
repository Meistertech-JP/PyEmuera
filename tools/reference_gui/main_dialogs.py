"""Small native-style dialogs owned by the main game window."""
import tkinter as tk
from tkinter import ttk

from .i18n import text


def ask_explicit_yes_no(parent, title, message, *, yes_label, no_label):
    """Ask for an explicit choice, defaulting to No on Return, Escape, or close."""
    dialog = tk.Toplevel(parent, name="explicit_confirmation")
    dialog.title(title)
    dialog.transient(parent)
    dialog.resizable(False, False)
    accepted = False

    def finish(answer=False):
        nonlocal accepted
        accepted = answer
        if dialog.winfo_exists():
            dialog.destroy()

    ttk.Label(dialog, text=message, padding=(16, 14), justify="left", wraplength=480).pack(anchor="w")
    actions = ttk.Frame(dialog, padding=(12, 0, 12, 12))
    actions.pack(anchor="e")
    no = ttk.Button(actions, text=no_label, default="active", command=finish)
    yes = ttk.Button(actions, text=yes_label, command=lambda: finish(True))
    no.pack(side="left", padx=(0, 6))
    yes.pack(side="left")
    dialog.protocol("WM_DELETE_WINDOW", finish)
    dialog.bind("<Escape>", lambda event: finish())
    dialog.bind("<Return>", lambda event: finish())
    dialog.wait_visibility()
    dialog.grab_set()
    no.focus_set()
    parent.wait_window(dialog)
    return accepted


class TextPreview(tk.Toplevel):
    """A snapshot of the original log or diagnostic, never the translated text."""

    def __init__(self, client, title_key, content):
        super().__init__(client.root)
        self.client, self.title_key = client, title_key
        self.box = tk.Text(self, width=72, height=17, wrap="char", exportselection=False)
        scroll = ttk.Scrollbar(self, command=self.box.yview)
        self.box.configure(yscrollcommand=scroll.set)
        self.copy_button = ttk.Button(self, command=self.copy_selection)
        self.copy_button.pack(side="bottom")
        scroll.pack(side="right", fill="y")
        self.box.pack(fill="both", expand=True)
        self.box.insert("end", content)
        self.box.tag_add("sel", "1.0", "end-1c")
        self.box.configure(state="disabled")
        self.set_language(client.ui_language)
        self.bind("<Escape>", lambda _: self.destroy())

    def set_language(self, language):
        self.title(text(language, self.title_key))
        self.copy_button.configure(text=text(language, "native.copy"))

    def copy_selection(self):
        selected = self.box.tag_ranges("sel")
        if selected:
            try:
                self.client.root.clipboard_clear()
                self.client.root.clipboard_append(self.box.get(*selected))
            except tk.TclError:
                self.client.status.set(self.client.ui_text("native.clipboard_error"))
                return
        self.destroy()
