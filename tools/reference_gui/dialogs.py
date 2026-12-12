"""Tk editors for the public configuration and debug services."""
import tkinter as tk
from tkinter import colorchooser, filedialog, font, ttk


def show_copyable_text(root, title, content, copy_label):
    window = tk.Toplevel(root)
    window.title(title)
    box = tk.Text(window, width=72, height=17, wrap="char")
    scroll = ttk.Scrollbar(window, command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    def copy():
        selected = box.tag_ranges("sel")
        if selected:
            root.clipboard_clear()
            root.clipboard_append(box.get(*selected))
        window.destroy()
    ttk.Button(window, text=copy_label, command=copy).pack(side="bottom")
    scroll.pack(side="right", fill="y")
    box.pack(fill="both", expand=True)
    box.insert("end", content)
    box.tag_add("sel", "1.0", "end-1c")


def show_exit_confirmation(parent, title, message, cancel_label):
    dialog = tk.Toplevel(parent, name="exit_confirmation")
    dialog.title(title)
    dialog.transient(parent)
    dialog.resizable(False, False)
    accepted = False

    def finish(answer=False):
        nonlocal accepted
        accepted = answer
        dialog.destroy()

    ttk.Label(dialog, text=message, padding=(16, 14)).pack(anchor="w")
    actions = ttk.Frame(dialog, padding=(12, 0, 12, 12))
    actions.pack(anchor="e")
    ok = ttk.Button(actions, name="ok", text="OK", default="active", command=lambda: finish(True))
    cancel = ttk.Button(actions, name="cancel", text=cancel_label, command=finish)
    ok.pack(side="left", padx=(0, 6))
    cancel.pack(side="left")
    dialog.protocol("WM_DELETE_WINDOW", finish)
    dialog.bind("<Escape>", lambda event: finish())
    dialog.bind("<Return>", lambda event: finish(dialog.focus_get() is not cancel))
    dialog.wait_visibility()
    dialog.grab_set()
    ok.focus_set()
    parent.wait_window(dialog)
    return accepted


def display(value):
    if isinstance(value, bool):
        return "YES" if value else "NO"
    if isinstance(value, list):
        return ",".join(map(str, value))
    return str(value)


from . import settings_labels as labels
from .settings_values import ERAMAKER, LEGACY, convert, preset_values


class SettingsDialog(tk.Toplevel):
    """Edit the persisted snapshot. Only config.set may change the game files."""

    def __init__(self, app, parent, scope, items, on_close):
        super().__init__(parent)
        self.app, self.scope, self.on_close = app, scope, on_close
        self.transient(parent)
        self.resizable(False, False)
        self.items = {row["key"]: row for row in items}
        self.draft = {}
        self.saving = False
        self.save_check = None
        self.selected = None
        self.language = getattr(app, "ui_language", "ja")
        self.hint = tk.StringVar(self)
        self.notice = None
        self.pages, self.page_for = {}, {}
        self.fields, self.variables, self.captions = {}, {}, {}
        self.buttons, self.notes, self.swatches = {}, {}, {}
        self.traces = []
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(expand=True, fill="both", padx=10, pady=(10, 4))
        for tab, keys in labels.TABS.items():
            if (tab == "debug") == (scope == "debug"):
                self._page(tab, keys)

        self.file_note = ttk.Label(self, anchor="center", justify="center", wraplength=450)
        self.file_note.pack(fill="x", padx=10)
        self.status = ttk.Label(self, textvariable=self.hint, wraplength=450, anchor="center", justify="center")
        self.status.pack(fill="x", padx=10, pady=(2, 4))
        bar = ttk.Frame(self)
        bar.pack(anchor="e", padx=10, pady=(0, 10))
        self._button(bar, "save", self.save).pack(side="left")
        if scope == "main":
            self._button(bar, "reboot", lambda: self.save(True)).pack(side="left", padx=6)
        self._button(bar, "cancel", self.dismiss).pack(side="left", padx=(6 if scope == "debug" else 0, 0))

        self.set_language(self.language)
        self._enable_fields()
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.bind("<Escape>", lambda event: self.dismiss())
        self.protocol("WM_DELETE_WINDOW", self.dismiss)
        self.grab_set()
        self.buttons["reboot" if scope == "main" else "save"].focus_set()

    def _button(self, parent, key, command):
        button = self.buttons[key] = ttk.Button(parent, command=command)
        return button

    def _page(self, tab, keys):
        page = self.pages[tab] = ttk.Frame(self.tabs, padding=(12, 10))
        self.tabs.add(page)
        page.columnconfigure(1, weight=1)
        if tab in ("system", "system2", "compatibility", "debug"):
            note = self.notes[tab] = ttk.Label(page, wraplength=395)
            note.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        for index, key in enumerate(keys):
            if key not in self.items:
                continue
            self.page_for[key] = page
            # The first six environment switches are paired in two columns.
            paired = tab == "environment" and index < 6
            row = 1 + (index // 2 if paired else index) * 2
            column = index % 2 if paired else 0
            gap = 8 if key in ("UseSaveFolder", "MaxLog", "TextEditor", "FontName",
                               "CompatiLinefeedAs1739", "ScrollHeight", "useLanguage") else 2
            if self.items[key]["type"] == "bool":
                field = self._field(page, key)
                indent = 14 if key in ("SystemSaveInUTF8", "WarnFunctionOverloading") else 0
                field.grid(row=row, column=column, columnspan=1 if paired else 2, sticky="w",
                           padx=(indent, 8), pady=(gap, 2))
            else:
                line = ttk.Frame(page)
                line.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(gap, 2))
                field = self._field(line, key)
                self._place_field(line, key, field)

            if key in ("WindowY", "DebugWindowHeight"):
                self._button(page, "size", self.capture_size).grid(row=row+1, columnspan=2, pady=5)
            elif key in ("WindowPosY", "DebugWindowPosY"):
                self._button(page, "position", self.capture_position).grid(row=row+1, columnspan=2, pady=5)
            elif key == "FontName":
                self._button(page, "fonts", self.fonts).grid(row=row+1, columnspan=2, pady=5)

        if tab in ("compatibility", "analysis"):
            bar = ttk.Frame(page)
            bar.grid(row=2*len(keys)+1, columnspan=2, pady=(12, 0))
            names = ("eramaker互換", "Emuera標準") if tab == "compatibility" else ("ユーザー向け", "開発者向け")
            for name in names:
                self._button(bar, name, lambda n=name: self.preset(n)).pack(side="left", padx=3)

    def _field(self, parent, key):
        row = self.items[key]
        var = self.variables[key] = tk.StringVar(self, display(row["persisted"]))
        if row["type"] == "bool":
            field = ttk.Checkbutton(parent, variable=var, onvalue="YES", offvalue="NO")
            self.captions[key] = field
        elif key in labels.CHOICES:
            field = ttk.Combobox(parent, state="readonly", width=26)
            field.bind("<<ComboboxSelected>>", lambda e: self._choose(key))
        elif row["type"] == "int":
            field = ttk.Spinbox(parent, textvariable=var, from_=row["min"], to=row["max"], width=14)
        elif key == "FontName":
            field = ttk.Combobox(parent, textvariable=var, width=25)
        else:
            field = ttk.Entry(parent, textvariable=var, width=15)
        self.fields[key] = field
        field.bind("<FocusIn>", lambda e: self._focus(key))
        self.traces.append((var, var.trace_add("write", lambda *_: self.edit(key))))
        return field

    def _place_field(self, line, key, field):
        kind = self.items[key]["type"]
        if kind == "Color":
            swatch = self.swatches[key] = tk.Label(line, relief="sunken", borderwidth=1, width=6)
            swatch.pack(side="left", fill="y")
            field.pack(side="left", padx=8)
            self._paint(key)
            caption = self._button(line, key, lambda: self.pick_color(key))
            caption.pack(side="left")
        else:
            caption = ttk.Label(line)
            if key == "TextEditor":
                caption.pack(anchor="w", pady=(0, 2))
                self._button(line, "browse", self.pick_editor).pack(side="right", padx=(6, 0))
                field.pack(side="left", expand=True, fill="x")
            elif (kind == "int" and key not in labels.CHOICES) or key == "FontName":
                field.pack(side="left", padx=(0, 10))
                caption.pack(side="left")
            else:
                if key in ("EditorType", "EditorArgument"):
                    caption.configure(width=21)
                elif key in ("ReduceArgumentOnLoad", "DisplayWarningLevel",
                             "FunctionNotFoundWarning", "FunctionNotCalledWarning"):
                    caption.configure(width=32)
                caption.pack(side="left", padx=(0, 8))
                field.pack(side="right", expand=True, fill="x")
        self.captions[key] = caption

    def _text(self, key, **params):
        return labels.TEXT[key][self.language == "en"].format(**params)

    def _field_name(self, key):
        return labels.EN[key] if self.language == "en" else labels.JA.get(key, self.items[key]["label"])

    def _choice_keys(self, key):
        options = self.items[key].get("choices", labels.CHOICES[key])
        return [k for k in labels.CHOICES[key] if k in options]

    def _choose(self, key):
        index = self.fields[key].current()
        if index >= 0:
            self.stage(key, self._choice_keys(key)[index])

    def _show_choice(self, key):
        value = self.variables[key].get()
        if key == "DisplayWarningLevel" and key not in self.draft:
            # ConfigDialog displays the nearest endpoint for legacy values.
            value = str(max(0, min(3, self.items[key]["persisted"])))
        pair = labels.CHOICES[key].get(value)
        self.fields[key].set(pair[self.language == "en"] if pair else value)

    def set_language(self, language):
        """Relabel in place so partial input, focus, tab and selected font survive."""
        self.language = "en" if language == "en" else "ja"
        self.title(self._text(self.scope + "_title"))
        for tab, page in self.pages.items():
            self.tabs.tab(page, text=self._text(tab))
        for tab, note in self.notes.items():
            note.configure(text=self._text(("system" if tab == "system2" else tab) + "_note"))
        for key, caption in self.captions.items():
            name = self._field_name(key)
            if self.items[key]["fixed"]:
                name += " (" + self._text("fixed") + ")"
            caption.configure(text=name)
            if key in labels.CHOICES:
                choices = [labels.CHOICES[key][v][self.language == "en"] for v in self._choice_keys(key)]
                self.fields[key].configure(values=choices)
                self._show_choice(key)
        for key, button in self.buttons.items():
            if key not in self.captions:
                button.configure(text=self._text(key))
        path = next(iter(self.items.values()))["file"]
        self.file_note.configure(text=self._text(self.scope + "_file", file=path))
        self._show_notice()

    def _locked(self, key):
        return self.saving or self.items[key]["fixed"] or (
            key == "EditorArgument" and self.variables["EditorType"].get() != "USER_SETTING"
        )

    def _enable_fields(self):
        for key, widget in self.fields.items():
            widget.state(["disabled" if self._locked(key) else "!disabled"])
        for key, button in self.buttons.items():
            target = {"fonts": "FontName", "browse": "TextEditor"}.get(key, key)
            locked = target in self.items and self.items[target]["fixed"]
            button.state(["disabled" if locked or self.saving else "!disabled"])

    def _tab_changed(self, event):
        if self.selected and str(self.page_for[self.selected]) != self.tabs.select():
            self.selected = None
            if not self.saving:
                self.notice = None
            self._show_notice()

    def _focus(self, key):
        self.selected = key
        self._show_notice()

    def _select_field(self, key):
        self.tabs.select(self.page_for[key])
        self._focus(key)
        field = self.fields[key]
        if not field.instate(["disabled"]):
            field.focus_set()
        return field

    def _show_notice(self):
        if self.saving:
            message = self._text("saving")
        elif self.notice:
            code, detail = self.notice
            if code == "blocked":
                names = (", " if self.language == "en" else "、").join(map(self._field_name, detail))
                message = self._text(code, names=names)
            elif code == "failed":
                message = self._text(code, reason=detail)
            elif code in ("invalid", "out_of_range"):
                message = self._text(code, name=self._field_name(detail))
                row = self.items[detail]
                if "min" in row:
                    message += " " + self._text("range", low=row["min"], high=row["max"])
                if row["type"] == "Color":
                    message += " " + self._text("rgb")
            elif code == "mismatch":
                message = self._text(code, name=self._field_name(detail))
            else:
                message = self._text(code)
        elif self.selected:
            key = self.selected
            row = self.items[key]
            active = display(row["active"])
            message = self._text("active", value=active if len(active) <= 64 else active[:63] + "…")
            if "min" in row:
                message += "    " + self._text("range", low=row["min"], high=row["max"])
            if key in ERAMAKER or key in LEGACY:
                message += "    " + self._text("legacy_hint" if key in LEGACY else "eramaker_hint")
        else:
            message = ""
        self.status.configure(foreground="#b03020" if self.notice and not self.saving else "")
        self.hint.set(message)

    def edit(self, key):
        row = self.items[key]
        text = self.variables[key].get()
        initial = display(row["persisted"])
        if self._locked(key):
            self.variables[key].set(self.draft.get(key, initial))
            return
        if text == initial:
            self.draft.pop(key, None)
        else:
            self.draft[key] = text
        if key in labels.CHOICES:
            self._show_choice(key)
        if key == "EditorType":
            self._enable_fields()
        elif row["type"] == "Color":
            self._paint(key)
        self.notice = None
        self._show_notice()

    def stage(self, key, value):
        if self._locked(key):
            return False
        self.variables[key].set(display(value))
        return True

    def capture_size(self):
        if self.scope == "debug":
            self.stage("DebugWindowWidth", self.master.winfo_width())
            self.stage("DebugWindowHeight", self.master.winfo_height())
        else:
            self.stage("WindowX", self.app.canvas.winfo_width())
            self.stage("WindowY", self.app.canvas.winfo_height() + self.items["LineHeight"]["active"])

    def capture_position(self):
        keys = ("DebugWindowPosX", "DebugWindowPosY") if self.scope == "debug" else ("WindowPosX", "WindowPosY")
        outside = []
        for key, pos in zip(keys, (self.master.winfo_x(), self.master.winfo_y())):
            if not self.stage(key, pos):
                continue
            row = self.items[key]
            if not row["min"] <= pos <= row["max"]:
                # ConfigDialog expands the spinner when capturing a second monitor.
                # Older v2 servers still restrict writes to their advertised range.
                self.fields[key].configure(from_=min(row["min"], pos), to=max(row["max"], pos))
                outside.append(key)
        if outside:
            self._problem("out_of_range", outside[0], outside[0])

    def fonts(self):
        if self._locked("FontName"):
            return
        self.font_choices = sorted(set(font.families(self)), key=str.casefold)
        self.fields["FontName"].configure(values=self.font_choices)
        self._select_field("FontName")

    def _paint(self, key):
        try:
            rgb = convert(self.items[key], self.variables[key].get())
        except ValueError:
            self.swatches[key].configure(background=self.cget("background"), text="?")
            return None
        color = "#%02x%02x%02x" % tuple(rgb)
        self.swatches[key].configure(background=color, text="")
        return color

    def pick_color(self, key=None):
        key = key or self.selected
        if key not in self.swatches or self._locked(key):
            return
        color = self._paint(key) or "#%02x%02x%02x" % tuple(self.items[key]["persisted"])
        rgb, _ = colorchooser.askcolor(parent=self, title=self._field_name(key), initialcolor=color)
        if rgb:
            self.stage(key, [round(c) for c in rgb])

    def pick_editor(self):
        if self._locked("TextEditor"):
            return
        path = filedialog.askopenfilename(parent=self, title=self._text("editor"))
        if path:
            if self.tk.call("tk", "windowingsystem") == "win32":
                path = path.replace("/", "\\")
            self.stage("TextEditor", path)

    def preset(self, name):
        if self.saving:
            return
        blocked = []
        for key, value in preset_values(name).items():
            if self.variables[key].get() != display(value) and not self.stage(key, value):
                blocked.append(key)
        self.notice = ("blocked", blocked) if blocked else None
        self._show_notice()

    def _problem(self, code, detail, key=None):
        if key:
            if key == "EditorArgument" and self._locked(key):
                key = "EditorType"
            field = self._select_field(key)
            if isinstance(field, ttk.Entry) and not field.instate(["disabled"]):
                field.selection_range(0, "end")
        self.notice = (code, detail)
        self._show_notice()

    def save(self, reboot=False):
        if self.saving:
            return
        reboot = reboot and self.scope == "main"
        changes = {}
        for key, text in self.draft.items():
            try:
                changes[key] = convert(self.items[key], text)
            except ValueError:
                self._problem("invalid", key, key)
                return
        if changes:
            method = "config.set"
            params = {"scope": self.scope, "values": changes, "save_mode": "save_reboot" if reboot else "save"}
        elif reboot:
            method, params = "app.invoke", {"action": "reboot"}
        else:
            self.dismiss()
            return
        if getattr(self.app, "runtime_failed", False):
            self._problem("offline", None)
            return
        self.saving = True
        self._enable_fields()
        self._show_notice()
        try:
            self.app.rpc(method, params, self._saved, self.show_save_error)
        except (OSError, ValueError, BufferError) as exc:
            self.show_save_error(str(exc))
        if self.saving:
            self._check_connection()

    def _check_connection(self):
        # A pipe failure stops the client poller without a JSONL error response.
        self.save_check = None
        runtime = getattr(self.app, "runtime", None)
        if getattr(self.app, "runtime_failed", False) or getattr(runtime, "error", None):
            self._end_save()
            self._enable_fields()
            self._problem("offline", None)
        else:
            self.save_check = self.after(250, self._check_connection)

    def _end_save(self):
        self.saving = False
        if self.save_check is not None:
            self.after_cancel(self.save_check)
            self.save_check = None

    def _saved(self, result):
        if not self.saving:
            return
        self._end_save()
        for row in result.get("items", ()):
            if "saved" in row and row["saved"] != row["persisted"]:
                self._enable_fields()
                self._problem("mismatch", row["key"], row["key"])
                return
        self.dismiss()

    def show_save_error(self, message):
        if self.hint is None:
            return
        self._end_save()
        self._enable_fields()
        key = next((k for k in self.draft if k in message), None)
        if not key:
            key = self.selected if self.selected in self.draft else next(iter(self.draft), None)
        self._problem("failed", message, key)

    def dismiss(self):
        if not self.saving and self.winfo_exists():
            self.destroy()
            self.on_close()

    def destroy(self):
        self._end_save()
        for var, trace in self.traces:
            var.trace_remove("write", trace)
        self.traces.clear()
        super().destroy()
        self.variables.clear()
        self.hint = None


from .debug_dialog import DebugDialog
