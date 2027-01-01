"""Entry, game-window shortcuts and edit commands for the Tk game client."""
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk

from .client import KEY_WAITS
from .i18n import text


EDIT_ACTIONS = (
    ("cut", "<<Cut>>", "Ctrl+X"),
    ("copy", "<<Copy>>", "Ctrl+C"),
    ("paste", "<<Paste>>", "Ctrl+V"),
    ("delete", "<<Clear>>", "Delete"),
)


class MainInput:
    def install_input(self):
        # Keep Client's traced Entry, key bindtag, and TkHost.input.edit target.
        self.entry_row = ttk.Frame(self.root, height=self.entry.winfo_reqheight())
        self.entry_row.grid(row=3, column=0, sticky="ew")
        self.entry.grid_forget()
        self.entry.place(in_=self.entry_row, relwidth=1, relheight=1)
        self.entry.lift()
        self.entry.bind("<Button-3>", self.edit_menu)
        self.entry.bind("<KP_Enter>", self.enter)
        self.composing = False
        self.entry.bind("<<TkStartIMEMarkedText>>", lambda _: setattr(self, "composing", True))
        self.entry.bind("<<TkClearIMEMarkedText>>", lambda _: setattr(self, "composing", False))
        self.entry.bind("<FocusOut>", lambda _: setattr(self, "composing", False))
        self.scroll_step = 48
        for widget in (self.entry, self.canvas_scroll):
            widget.bind("<MouseWheel>", self.wheel)
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                widget.bind("<Button-4>", lambda e: self.wheel(e, 120))
                widget.bind("<Button-5>", lambda e: self.wheel(e, -120))

        # Client owns the single-line message and its Details button. Float it
        # above the entry only when needed, without changing the viewport size.
        self.status_slot = self.status_label.master.master
        self.status_slot.grid_remove()
        self.status_trace = self.status.trace_add("write", self.show_status)
        self.feedback_job = None

    def configure_input(self, cfg):
        self.host.game_language = cfg.get("useLanguage", "JAPANESE")
        self.host.game_face = cfg["FontName"]
        fg, bg = ("#%02x%02x%02x" % tuple(cfg[key]) for key in ("ForeColor", "BackColor"))
        log = "#%02x%02x%02x" % tuple(cfg.get("LogColor", cfg["ForeColor"]))
        self._set_history_palette(fg, log)
        font = self.host.font({"family": cfg["FontName"], "size_px": cfg["FontSize"]})
        # The system Entry field in the Windows themes ignores fieldbackground.
        # Use the portable field element for this entry alone.
        style = ttk.Style(self.root)
        if "Game.field" not in style.element_names():
            style.element_create("Game.field", "from", "default", "Entry.field")
        style.layout("Game.TEntry", [("Game.field", {"sticky": "nswe", "children": [
            ("Entry.textarea", {"sticky": "nswe"})]})])
        style.configure("Game.TEntry", foreground=fg, fieldbackground=bg, insertcolor=fg, borderwidth=0)
        self.entry.configure(style="Game.TEntry", font=font, width=1)
        self.entry_row.configure(height=cfg["LineHeight"])
        self.entry.place_configure(width=-self.canvas_scroll.winfo_reqwidth())
        self.scroll_step = cfg["LineHeight"] * cfg["ScrollHeight"]

    def show_status(self, *_):
        if self.feedback_job is not None:
            self.root.after_cancel(self.feedback_job)
            self.feedback_job = None
        if self.status.get():
            self.status_slot.place(in_=self.entry_row, anchor="sw", relwidth=1)
            self.status_slot.lift()
        else:
            self.status_slot.place_forget()

    def feedback(self, message):
        self.status.set(message)
        self.feedback_job = self.root.after(2200, self.status_slot.place_forget)

    def wheel(self, event, delta=None):
        delta = event.delta if delta is None else delta
        if self.input and self.input["kind"] == "mousekey":
            if event.widget != self.canvas:
                event = SimpleNamespace(x=event.x_root - self.canvas.winfo_rootx(),
                                        y=event.y_root - self.canvas.winfo_rooty())
            super().wheel(event, delta)
        elif delta:
            self.scroll("scroll", -self.scroll_step if delta > 0 else self.scroll_step, "units")
        return "break"

    def entry_changed(self, *_):
        if not getattr(self, "composing", False):
            super().entry_changed()

    def key(self, event, down):
        # Client's first bindtag publishes key state and owns INPUTMOUSEKEY.
        # Do not let Tk's TEntry bindings (notably Ctrl+D) run first.
        primitive = self.input and self.input["kind"] == "mousekey"
        if down and self.composing and not primitive:
            return "break" if event.keysym in ("Return", "KP_Enter") else None
        result = super().key(event, down)
        if result or not down or not self.attached or self.runtime.error is not None:
            return result
        symbol = event.keysym.lower()
        shift, ctrl, alt = bool(event.state & 1), bool(event.state & 4), bool(event.state & (8 | 0x20000))
        if alt:
            if not ctrl and not shift and self.menu_row.winfo_ismapped() and symbol in self.access_buttons:
                self.access_buttons[symbol].event_generate("<<Invoke>>")
                return "break"
            return
        if ctrl and not shift and symbol in ("d", "r") and self.debug_visible:
            (self.open_debug if symbol == "d" else self.refresh_debug)()
            return "break"
        if ctrl and symbol == "b":
            self.root.iconify()
            return "break"
        if getattr(event, "widget", self.entry) not in (self.entry, self.canvas, self.root):
            return
        insert = symbol in ("insert", "kp_insert")
        if ctrl and (symbol == "c" or insert):
            if self.entry.selection_present():
                self.entry.event_generate("<<Copy>>")
            else:
                self.copy_log()
            return "break"
        if (ctrl and symbol == "v") or (shift and insert):
            if self.has_clipboard_text():
                self.entry.event_generate("<<Paste>>")
            return "break"
        if insert:
            return "break"
        if ctrl and not shift:
            digit = symbol.removeprefix("kp_")
            if len(digit) == 1 and digit in "0123456789":
                return self.macro_group(int(digit))
        if not ctrl and symbol.startswith("f") and symbol[1:].isdigit():
            number = int(symbol[1:])
            if 1 <= number <= 12:
                if self.allow_macros:
                    self.macro(number - 1, shift)
                    return "break"
                if number == 10 and not shift:
                    return self.focus_menu(event)

    def has_clipboard_text(self):
        try:
            return bool(self.root.clipboard_get())
        except (tk.TclError, UnicodeError):
            return False

    def can_edit(self):
        return bool(self.input and self.input["kind"] != "mousekey" and not self.composing)

    def edit_menu(self, event):
        if self.context:
            self.context.destroy()
        menu = self.context = tk.Menu(self.entry, tearoff=False)
        keys = tk.Menu(menu, tearoff=False)
        groups = tk.Menu(menu, tearoff=False)
        wait = self.input

        def current(command):
            # A timer can expire while a popup is still posted.
            if self.input is wait and self.can_edit():
                command()

        def state(enabled):
            return "normal" if enabled else "disabled"

        editing = self.can_edit()
        macros = editing and self.allow_macros
        for i, value in enumerate(self.macros.slots[self.macros.group]):
            keys.add_command(label=self.ui_text("input.macro", number=i + 1), accelerator=f"F{i + 1}",
                             command=lambda n=i: current(lambda: self.macro(n, False)),
                             state=state(macros and value))
        for i in range(len(self.macros.names)):
            groups.add_command(label=self.ui_text("input.group", number=i), accelerator=f"Ctrl+{i}",
                               command=lambda n=i: current(lambda: self.macro_group(n)), state=state(macros))
        menu.add_cascade(label=self.ui_text("input.macros"), menu=keys, state=state(macros))
        menu.add_cascade(label=self.ui_text("input.macro_groups"), menu=groups, state=state(macros))
        menu.add_separator()
        for key, cmd, shortcut in EDIT_ACTIONS:
            enabled = editing and (self.has_clipboard_text() if key == "paste" else self.entry.selection_present())
            menu.add_command(label=self.ui_text("input." + key), accelerator=shortcut, state=state(enabled),
                             command=lambda c=cmd: current(lambda: self.entry.event_generate(c)))
        menu.add_separator()
        menu.add_command(label=self.ui_text("input.execute"), state=state(editing),
                         command=lambda: current(self.enter_from_menu))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def enter_from_menu(self):
        if not self.can_edit():
            return
        kind = self.input["kind"]
        if kind in KEY_WAITS and not (kind in ("wait", "timed_wait") and self.entry.get()):
            self.remember_input(self.entry.get())
            self.submit(value={"type": "string", "value": ""})
        else:
            self.submit()

    def macro_group(self, index):
        if self.allow_macros and self.can_edit():
            self.macros.group = index
            name = self.macros.names[index]
            if name == text("ja", "input.group_changed", number=index):
                name = self.ui_text("input.group_changed", number=index)
            self.feedback(name)
            return "break"

    def macro(self, index, store):
        if self.allow_macros and self.can_edit():
            if store:
                if self.entry.get():
                    self.macros.set(index, self.entry.get())
                    self.feedback(self.ui_text("input.macro_saved", number=index + 1))
            else:
                self.entry_text.set(self.macros.slots[self.macros.group][index])
                self.entry.selection_clear()
                self.entry.icursor("end")
                self.entry.xview("end")
            return "break"
