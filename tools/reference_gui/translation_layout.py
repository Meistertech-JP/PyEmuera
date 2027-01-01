"""Manage a single read-only view of the translator's current transcript."""
from __future__ import annotations

import re
import sys
import tkinter as tk
from tkinter import colorchooser, font, ttk

from .translation_labels import label
from .ui_settings import DEFAULTS, save_gui_settings


def work_areas(root):
    """Return visible rectangles, including Windows monitors left of (0,0)."""
    if sys.platform == "win32":
        import ctypes as c
        from ctypes import wintypes as w

        hits = []
        callback = c.WINFUNCTYPE(w.BOOL, w.HANDLE, w.HDC, c.POINTER(w.RECT), w.LPARAM)

        class MonitorInfo(c.Structure):
            _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

        @callback
        def add(handle, dc, rect, data):
            info = MonitorInfo(c.sizeof(MonitorInfo))
            if c.windll.user32.GetMonitorInfoW(w.HANDLE(handle), c.byref(info)):
                r = info.work
                hits.append((r.left, r.top, r.right, r.bottom))
            return True

        if c.windll.user32.EnumDisplayMonitors(None, None, add, 0) and hits:
            return hits
    x, y = root.winfo_vrootx(), root.winfo_vrooty()
    return [(x, y, x + root.winfo_vrootwidth(), y + root.winfo_vrootheight())]


def placement(raw, areas, parent, scale):
    """Keep the title and close button reachable. Tk's '+-x' is absolute."""
    m = re.fullmatch(r"(\d+)x(\d+)([+-]\d+|\+-\d+)([+-]\d+|\+-\d+)", raw)
    if m:
        w, h, x, y = (int(v.removeprefix("+")) for v in m.groups())
    else:
        w, h, x, y = 520, 180, *parent
    area = next((r for r in areas if r[0] <= x < r[2] - 64 and r[1] <= y < r[3] - 48), None)
    if area is None:
        x, y = parent
        area = next((r for r in areas if r[0] <= x < r[2] and r[1] <= y < r[3]), areas[0])
    l, t, r, b = area
    w = max(1, min(max(240, round(w * scale)), r - l - 24))
    h = max(1, min(max(96, round(h * scale)), b - t - 56))
    x = max(l, min(r - w - 20, x))
    y = max(t, min(b - h - 48, y))
    return f"{w}x{h}+{x}+{y}"


class TranslationLayout:
    """Layout changes never start, stop or send requests to a service."""

    def _label(self, key):
        return label(self.ui_language, key)

    def _remember_layout(self, **values):
        self.gui_settings.update(values)
        try:
            save_gui_settings(**values)
        except (ValueError, OSError):
            self.status.set(self._label("layout_error"))

    def add_layout_actions(self):
        menu = self.translation_menu
        menu.add_separator()
        menu.add_command(command=self.toggle_translation_visibility)
        menu.add_command(command=self.toggle_detached)
        menu.add_command(command=self.translation_appearance)
        menu.add_command(command=self.reset_translation_position)
        self._layout_labels()

    def _layout_labels(self):
        attached = not self.translation_detached
        menu = self.translation_menu
        menu.entryconfigure(3, label=self._label("hide" if self.translation_visible else "show"))
        menu.entryconfigure(4, label=self._label("detach" if attached else "reattach"))
        menu.entryconfigure(5, label=self._label("appearance"))
        menu.entryconfigure(6, label=self._label("position_reset"), state="disabled" if attached else "normal")
        if self.translation_window:
            self.translation_window.title(self._label("menu"))

    def _request_split_height(self):
        # A vertical ttk.Panedwindow remembers the previous allocation of
        # its panes. Never use that allocation to size the game on reload
        # or after removing the translation pane.
        split = self.translation_split
        # Before the first configure, PyPy returns a Tcl_Obj for the default 0.
        height = int(str(self.display_area.cget("height")))
        if len(split.panes()) == 2:
            height += self.translation_text_widget.winfo_reqheight() + 5
        split.configure(height=height)

    def _show_layout(self):
        self._layout_labels()
        split, slot = self.translation_split, self.translation_slot
        if self.translation_visible and not self.translation_detached:
            self.translation_pane.grid()
            if str(slot) not in split.panes():
                split.add(slot, weight=1)
                self._restore_sash = True
                split.after_idle(self._apply_sash)
        else:
            self.translation_pane.grid_remove()
            if str(slot) in split.panes():
                split.forget(slot)
        self._request_split_height()
        if self.translation_window:
            if self.translation_visible:
                self.translation_window.deiconify()
            else:
                self.translation_window.withdraw()

    def _service_visibility(self):
        if self.translation_enabled != self._was_enabled:
            self._was_enabled = self.translation_enabled
            self.translation_visible = self.translation_enabled and self.gui_settings["translation_visible"]
        if self.translation_visible and self.gui_settings["translation_detached"] and not self.translation_detached:
            self.detach_translation(restore=True)
        else:
            self._show_layout()

    def _apply_sash(self, event=None):
        if (self.closed or not self._restore_sash or self.translation_detached or
                not self.translation_visible or self.translation_split.winfo_height() < 100):
            return
        split = self.translation_split
        if len(split.panes()) == 2:
            self._restore_sash = False
            # Let the newly added pane finish requesting its natural height.
            # The previous allocation belongs to the game alone.
            split.update_idletasks()
            if not self.closed and len(split.panes()) == 2:
                split.sashpos(0, round(split.winfo_height() * self.gui_settings["translation_sash"]))

    def _save_translation_sash(self, event=None):
        split = self.translation_split
        if len(split.panes()) == 2 and split.winfo_height() >= 100:
            height = split.winfo_height()
            position = min(height - 32, max(48, split.sashpos(0)))
            split.sashpos(0, position)
            self._remember_layout(translation_sash=min(.9, max(.2, position / height)))

    def _fill_translation_widget(self):
        widget = self.translation_text_widget
        if widget.winfo_exists():
            old = widget.get("1.0", "end-1c")
            value = self.transcript.get()
            if old != value:
                anchor = widget.index("@0,0")
                widget.configure(state="normal")
                if value.startswith(old):
                    widget.insert("end-1c", value[len(old):])
                else:
                    widget.delete("1.0", "end")
                    widget.insert("1.0", value)
                widget.configure(state="disabled")
                widget.yview(anchor)

    def _apply_translation_style(self):
        widget, prefs = self.translation_text_widget, self.gui_settings
        family = prefs["translation_font"]
        if hasattr(self, "host"):
            family, _ = self.host.selection.resolve(
                "" if family == "TkDefaultFont" else family, self.translation_language)
        elif family == "TkDefaultFont":
            family = self.root.tk.call("font", "actual", family, "-family")
        widget.configure(font=(family, prefs["translation_font_size"]),
                         foreground=prefs["translation_foreground"], background=prefs["translation_background"])

    def _move_view(self, parent):
        old = self.translation_text_widget
        view, selection = old.index("@0,0"), old.tag_ranges("sel")
        old.master.destroy()
        widget = self._build_translation_view(parent)
        self._fill_translation_widget()
        if selection:
            widget.tag_add("sel", *selection)
        widget.after_idle(lambda: widget.yview(view) if widget.winfo_exists() else None)

    def toggle_translation_visibility(self):
        self.translation_visible = not self.translation_visible
        self._remember_layout(translation_visible=self.translation_visible)
        self._service_visibility()

    def toggle_detached(self):
        if self.translation_detached:
            self.reattach_translation()
        else:
            self.detach_translation()

    def detach_translation(self, *, restore=False):
        if self.translation_detached:
            return
        window = self.translation_window = tk.Toplevel(self.root)
        window.withdraw()
        window.title(self._label("menu"))
        window.geometry(self._safe_translation_geometry(self.gui_settings["translation_geometry"]))
        window.protocol("WM_DELETE_WINDOW", self.reattach_translation)
        self._move_view(window)
        self.translation_detached = True
        if not restore:
            self.translation_visible = True
            self._remember_layout(translation_detached=True, translation_visible=True)
        window.bind("<Configure>", self._save_translation_geometry, add=True)
        self._show_layout()

    def reattach_translation(self):
        if not self.translation_detached:
            return
        self._flush_translation_geometry()
        self._move_view(self.translation_pane)
        self.translation_window.destroy()
        self.translation_window = None
        self.translation_detached = False
        self._remember_layout(translation_detached=False)
        self._show_layout()

    def _save_translation_geometry(self, event):
        if event.widget is self.translation_window:
            if self._geometry_save_job:
                self.root.after_cancel(self._geometry_save_job)
            self._geometry_save_job = self.root.after(400, self._flush_translation_geometry)

    def _flush_translation_geometry(self):
        if self._geometry_save_job:
            self.root.after_cancel(self._geometry_save_job)
            self._geometry_save_job = None
        win = self.translation_window
        if win and win.winfo_ismapped() and win.state() == "normal" and win.winfo_width() > 1:
            geometry = f"{win.winfo_width()}x{win.winfo_height()}+{win.winfo_x()}+{win.winfo_y()}"
            dpi = round(win.winfo_fpixels("1i"))
            if (geometry, dpi) != (self.gui_settings["translation_geometry"], self.gui_settings["translation_dpi"]):
                self._remember_layout(translation_geometry=geometry, translation_dpi=dpi)

    def _safe_translation_geometry(self, geometry):
        origin = (self.root.winfo_rootx() + 24, self.root.winfo_rooty() + 24)
        dpi = self.gui_settings["translation_dpi"]
        scale = self.root.winfo_fpixels("1i") / dpi if dpi else 1
        return placement(geometry, work_areas(self.root), origin, scale)

    def reset_translation_position(self):
        if self.translation_window:
            self.translation_window.geometry(self._safe_translation_geometry(""))
            if not self.translation_visible:
                self.toggle_translation_visibility()
            self.translation_window.lift()

    def translation_appearance(self):
        current = getattr(self, "_appearance", None)
        if current and current.winfo_exists():
            current.lift()
            return
        self._appearance = Appearance(self)


class Appearance(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.transient(app.root)
        self.resizable(False, False)
        self.family = tk.StringVar(self, app.gui_settings["translation_font"])
        self.size = tk.StringVar(self, str(app.gui_settings["translation_font_size"]))
        self.colors = {}
        self.labels = {}
        box = ttk.Frame(self, padding=12)
        box.pack(fill="both", expand=True)
        for row, key in enumerate(("font", "font_size", "foreground", "background")):
            self.labels[key] = ttk.Label(box)
            self.labels[key].grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        families = ("TkDefaultFont", *sorted(set(font.families(self))))
        ttk.Combobox(box, values=families, textvariable=self.family, width=27).grid(row=0, column=1, sticky="ew")
        self.spin = ttk.Spinbox(box, from_=6, to=48, textvariable=self.size, width=6)
        self.spin.grid(row=1, column=1, sticky="w")
        for row, key in enumerate(("translation_foreground", "translation_background"), 2):
            color = app.gui_settings[key]
            swatch = tk.Button(box, text=color, bg=color, command=lambda k=key: self.choose(k))
            swatch.grid(row=row, column=1, sticky="ew", pady=2)
            self.colors[key] = swatch
            self.show_color(swatch, color)
        self.error = ttk.Label(box, foreground="#a12026")
        self.error.grid(row=4, columnspan=2)
        buttons = ttk.Frame(box)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=(10, 0))
        for key, action in (("apply", self.apply), ("cancel", self.destroy)):
            self.labels[key] = ttk.Button(buttons, command=action)
            self.labels[key].pack(side="left", padx=2)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.apply())
        self.bind("<<PyEmueraLanguageChanged>>", self.refresh)
        self.refresh()

    def refresh(self, event=None):
        self.title(self.app._label("appearance"))
        for key, widget in self.labels.items():
            widget.configure(text=self.app._label(key))
        if self.error["text"]:
            self.error.configure(text=self.app._label("appearance_error"))

    def show_color(self, button, value):
        r, g, b = self.winfo_rgb(value)
        ink = "black" if 299*r + 587*g + 114*b > 32767000 else "white"
        button.configure(text=value, bg=value, fg=ink)

    def choose(self, key):
        button = self.colors[key]
        chosen = colorchooser.askcolor(button["text"], parent=self)[1]
        if chosen:
            self.show_color(button, chosen)

    def apply(self):
        try:
            size = int(self.size.get())
            family = self.family.get().strip() or DEFAULTS["translation_font"]
            if not 6 <= size <= 48 or len(family) > 100 or "\x00" in family:
                raise ValueError
        except ValueError:
            self.error.configure(text=self.app._label("appearance_error"))
            self.spin.focus_set()
            return
        self.app._remember_layout(translation_font=family, translation_font_size=size,
                                  **{k: button["text"] for k, button in self.colors.items()})
        self.app._apply_translation_style()
        self.destroy()
