"""Run the reference Tk frontend with python -m tools.reference_gui GAME."""
from __future__ import annotations

import json
import queue
import time
from collections import deque
from dataclasses import dataclass
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .tk_host import TkHost
from .diagnostics import DiagnosticPanel
from .dialogs import show_copyable_text
from .chunks import fetch, restore_delta
from .pictures import FrameAssets, ByteCache, PhotoCache, Pictures, file_cache_key, key
from .tooltip import Tooltip
from .translation_layout import TranslationLayout
from .translation_labels import error_text, label as translation_label
from .i18n import text
from .ui_settings import load_gui_settings, save_language
from .wire import BUNDLED_PROFILES, PROTOCOL, ROOT, Pipe, default_engine, engine_command, translation_settings


RUNTIME_METHODS = (
    "get_state", "display.history", "input.edit", "app.state", "app.actions", "app.invoke",
    "config.describe", "config.get", "config.set", "debug.describe", "debug.inspect",
    "debug.invoke", "get_variable", "get_range",
)
KEY_WAITS = ("wait", "timed_wait", "key_wait", "key")
SHIFT_MASK = 0x0001


@dataclass(eq=False)
class TranslatedUnit:
    source_refs: frozenset[tuple[str, str]]
    fields: dict[tuple[str, str], str]

    def is_current(self, nodes):
        return all(node_id in nodes and nodes[node_id]["node_revision"] == revision
                   for node_id, revision in self.source_refs)


class Client(TranslationLayout):
    _traffic_until = _reply_until = _yield_at = float("-inf")

    def __init__(self, root, runtime, translation=None, *, engine=None):
        self.root, self.runtime, self.translation = root, runtime, translation
        self.gui_settings = load_gui_settings()
        self.ui_language = self.gui_settings["language"]
        self.translation_language = "en"
        self.engine = Path(engine) if engine is not None else default_engine(ROOT)
        self.translation_credential_names = set()
        self.session = self.epoch = self.input = None
        self.next_id = 0
        self.frame = {}
        self.viewport_size = None
        self.frames = deque()
        self.frame_patches = {}
        self.snapshot = None
        self.assets = {}
        self.asset_cache = ByteCache(128 * 1024 * 1024)
        self.photo_cache = PhotoCache(64 * 1024 * 1024)
        self.pictures = None
        self.pending = {}
        self.nodes = {}
        self.translated: dict[tuple[str, str], TranslatedUnit] = {}
        self.translation_generation = None
        self.translation_enabled = translation is not None
        self.change_profile_id = None
        self.visible = []
        self.hit_nodes = {}
        self.display_fragments = {}
        self.history_palette = None
        self._history_active = False
        self.display_order = []
        self.closed = False
        self.runtime_failed = False
        root.title("PyEmuera")
        split = self.translation_split = ttk.Panedwindow(root, orient="vertical")
        split.grid(row=1, column=0, sticky="nsew")
        panel = self.display_area = ttk.Frame(split)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        split.add(panel, weight=4)
        self.canvas = tk.Canvas(panel, background="white", highlightthickness=0,
                                borderwidth=0, yscrollincrement=1)
        scroll = self.canvas_scroll = ttk.Scrollbar(panel, orient="vertical", command=self.scroll)
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        panel.grid_propagate(False)
        scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Motion>", self.hover)
        self.tooltip = Tooltip(self.canvas)
        self.hover_point = None
        self.hover_regions = []
        self.hover_layers = []
        self.tooltip_settings = {}
        self.canvas.bind("<Leave>", self.leave)
        self.transcript = tk.StringVar(root)
        self._was_enabled = self.translation_enabled
        self.translation_visible = self.translation_enabled and self.gui_settings["translation_visible"]
        self.translation_detached = self._restore_sash = False
        self.translation_window = self._geometry_save_job = None
        slot = self.translation_slot = ttk.Frame(split)
        slot.columnconfigure(0, weight=1)
        slot.rowconfigure(0, weight=1)
        self.translation_pane = ttk.Frame(slot)
        self.translation_pane.grid(row=0, column=0, sticky="nsew")
        self._build_translation_view(self.translation_pane)
        split.bind("<ButtonRelease-1>", self._save_translation_sash, add=True)
        split.bind("<Configure>", self._apply_sash, add=True)
        self.transcript_trace = self.transcript.trace_add("write", lambda *_: self._fill_translation_widget())
        self.add_translation_menu()
        self.update_translation_pane()
        self.input_history = [None] * 100
        self.history_index = self.last_history_index = len(self.input_history)
        self.one_prefix = ""
        self.single_submitted = None
        self.entry_text = tk.StringVar(root)
        self.entry = ttk.Entry(root, textvariable=self.entry_text)
        self.entry_trace = self.entry_text.trace_add("write", self.entry_changed)
        self.entry.grid(row=3, column=0, sticky="ew")
        self.status = tk.StringVar(root, "Connecting")
        # Use one normal label line as the row's size request, even for multiline errors.
        status_slot = ttk.Label(root, text=" ")
        status_slot.grid(row=4, column=0, sticky="ew")
        status_bar = ttk.Frame(status_slot)
        status_bar.place(relwidth=1, relheight=1)
        self.status_details = ttk.Button(status_bar, width=-1, padding=(5, 0),
                                         command=lambda: self.show_details(self.status.get()))
        self.status_details.pack(side="right", fill="y")
        self.status_label = ttk.Label(status_bar, textvariable=self.status, anchor="nw", justify="left")
        self.status_label.pack(side="left", expand=True, fill="both")
        self.host = TkHost(root, self.canvas, self.entry)
        self.host.selection.interface(self.ui_language)
        self._apply_translation_style()
        self.set_display_size(720, 400)
        self.diagnostics = DiagnosticPanel(self)
        self.entry.bind("<Return>", self.enter)
        self.canvas.bind("<ButtonPress-1>", self.pointer)
        self.canvas.bind("<ButtonPress-2>", lambda e:self.pointer(e, 2))
        self.canvas.bind("<ButtonPress-3>", self.right_click)
        windowing = root.tk.call("tk", "windowingsystem")
        if windowing == "win32":
            for button in (4, 5):
                self.canvas.bind(f"<ButtonPress-{button}>", lambda e, b=button:self.pointer(e, b))
            self.host.bind_windows_extra_buttons()
        elif windowing == "x11":
            for button, delta in ((4, 120), (5, -120)):
                self.canvas.bind(f"<ButtonPress-{button}>", lambda e, d=delta: self.wheel(e, d))
        # Entry and other class bindings may consume events. Observe each key first.
        key_tag = f"GameKeys{id(self)}"
        root.bind_class(key_tag, "<KeyPress>", lambda e: self.key(e, True))
        root.bind_class(key_tag, "<KeyRelease>", lambda e: self.key(e, False))
        widgets = [root]
        while widgets:
            widget = widgets.pop()
            if widget not in (self.status_details, self.diagnostics.details):
                widget.bindtags((key_tag, *widget.bindtags()))
            widgets.extend(widget.winfo_children())
        for widget, event in ((self.canvas, "<Configure>"), (root, "<FocusIn>"), (root, "<FocusOut>"),
                              (self.canvas, "<Map>"), (self.canvas, "<Unmap>")):
            widget.bind(event, self.viewport_changed, add=True)
        self.viewport_job = None
        self.scroll_job = None
        self.attached = False
        self.capabilities = set()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Destroy>", self.destroyed, add=True)
        self.poll_job = root.after(1, self.poll)

    def set_display_size(self, width, height):
        # Visible diagnostics use part of the viewport, within the configured window size.
        self.host.display_size = width, height
        self.display_area.configure(width=width + self.canvas_scroll.winfo_reqwidth(), height=height)
        self._request_split_height()

    def show_details(self, content):
        show_copyable_text(self.root, self.ui_text("message.details"), content, self.ui_text("native.copy"))

    def destroyed(self, event):
        if event.widget != self.root:
            return
        self.closed = True
        self.stop_translation()
        self.entry_text.trace_remove("write", self.entry_trace)
        self.tooltip.clear()
        self.release_pictures()
        self.asset_cache.clear()
        self.photo_cache.clear()
        for job in (self.viewport_job, self.poll_job, self.scroll_job, self._geometry_save_job):
            if job is not None:
                self.root.after_cancel(job)
        if self.transcript_trace is not None:
            self.transcript.trace_remove("write", self.transcript_trace)
        self.host.fonts.clear()

    def request(self, method, params=None, callback=None, on_error=None):
        if self.runtime_failed:
            return
        self.next_id += 1
        rid = str(self.next_id)
        self.runtime.send({"protocol": PROTOCOL, "id": rid, "session": self.session,
                           "epoch": self.epoch, "method": method, "params": params or {}})
        if callback:
            self.pending[rid] = (self.epoch, callback, on_error)

    def viewport_changed(self, event=None):
        if self.attached and self.viewport_job is None:
            self.viewport_job = self.root.after_idle(self.send_viewport)

    def hover(self, event):
        self.hover_point = (event.x, event.y)
        self.update_hover()

    def leave(self, event=None):
        self.hover_point = None
        if self.pictures:
            self.pictures.hover(-1, -1, 0)
        self.tooltip.clear()

    def update_hover(self):
        if self.hover_point is None:
            return
        x, y = self.hover_point
        if self.pictures:
            self.pictures.hover(x, y, self.canvas.winfo_height())
            selected = self.pictures.hovered
            if selected is not None:
                # MoveMouse consumes every opaque map pixel, including value zero.
                title = None
                if selected > 0:
                    title = next((layer["tooltip"] for layer in self.hover_layers
                                  if layer.get("button") == selected and layer.get("tooltip")), None)
                self.tooltip.update((self.epoch, selected), title, self.tooltip_settings, x, y)
                return
        doc_y = self.canvas.canvasy(y)
        for hit in reversed(self.hover_regions):
            if hit["x"] <= x < hit["x"] + hit["width"] and hit["y"] <= doc_y < hit["y"] + hit["height"]:
                node = self.nodes[hit["node_id"]]
                title = self.translation_text(node["node_id"], "title", node.get("title"))
                identity = (self.epoch, node.get("button_id") or node["node_id"])
                self.tooltip.update(identity, title, self.tooltip_settings, x, y)
                return
        self.tooltip.clear()

    def right_click(self, event):
        if self.input and self.input["kind"] == "mousekey":
            self.pointer(event, 3)
        elif (self.input and self.input["kind"] in KEY_WAITS
              and not (self.translation_enabled and event.state & SHIFT_MASK)):
            if self.canvas.yview()[1] < 1:
                self.scroll("moveto", 1)
            else:
                self.pointer(event, 3)
        elif self.translation:
            self.manual_translation(event)
        return "break"

    def wheel(self, event, delta=None):
        if delta is None:
            delta = event.delta
        if self.input and self.input["kind"] == "mousekey" and self.frame:
            self.pointer(event, action="wheel", delta=delta)
        else:
            self.scroll("scroll", -int(delta / 120) * 48, "units")

    def _set_history_palette(self, fg, log):
        if self._history_active:
            self.canvas.itemconfigure("history_default", fill=self.history_palette[0])
        self._history_active = False
        self.history_palette = (fg, log) if fg != log else None
        # A frame can arrive before config.describe completes.
        if self.display_fragments:
            self.canvas.dtag("history_default", "history_default")
            if self.history_palette:
                for node, _, item in self.display_fragments.values():
                    if (node["type"] in ("text", "button", "line") and node.get("text")
                            and self._uses_history_color(node)):
                        self.canvas.addtag_withtag("history_default", item)
                self._sync_history_color(staged=True)

    def _uses_history_color(self, node):
        return (self.history_palette and not node.get("explicit_color")
                and node["style"]["color"].lower() == self.history_palette[0])

    def _text_tags(self, tag, node):
        if self.history_palette and self._uses_history_color(node):
            return tag, "history_default"
        return (tag,)

    def _sync_history_color(self, *, staged=False):
        # v24 EmueraConsole uses ScrollBar.Value != Maximum. The color
        # belongs to the viewport, never to the stored ERB text or log.
        if self.history_palette:
            active = self.canvas.yview()[1] < 1
            if active != self._history_active or (active and staged):
                self.canvas.itemconfigure("history_default", fill=self.history_palette[int(active)])
            self._history_active = active

    def scroll(self, *args):
        self.canvas.yview(*args)
        self._sync_history_color()
        self.update_hover()
        if self.attached and self.frame:
            self.scroll_target = None if self.canvas.yview()[1] >= 1 else max(0, round(self.canvas.canvasy(0)))
            if self.scroll_job is None:
                self.scroll_job = self.root.after_idle(self.send_scroll)
        if self.pictures:
            self.pictures.reposition(self.canvas.canvasy(0))
        if self.translation and self.frame:
            y = self.canvas.canvasy(0)
            self.visible = list(dict.fromkeys(f["node_id"] for r in self.frame_rows for f in r["fragments"]
                                  if f["y"] + f["height"] > y and f["y"] < y + self.canvas.winfo_height()))
            self.show_translations()
            self.observe_translation()

    def send_scroll(self):
        self.scroll_job = None
        if self.frame and self.runtime.error is None:
            self.request("display.subscribe", {"enabled": True, "scroll_y": self.scroll_target})

    def send_viewport(self):
        self.viewport_job = None
        if not self.closed and self.runtime.error is None:
            viewport = self.host.viewport()
            if viewport != getattr(self, "last_viewport", None):
                self.request("host.update", viewport)
                self.last_viewport = viewport

    def release_pictures(self):
        if self.pictures is not None:
            self.pictures.release()
            self.pictures = None

    def attach_done(self, result):
        self.attached = True
        self.add_runtime_menu()
        self.root.update_idletasks()
        self.send_viewport()
        self.entry.focus_set()

    def ui_text(self, key, **values):
        return text(self.ui_language, key, **values)

    def runtime_label(self, method):
        return f"{self.ui_text('runtime.' + method)} ({method})"

    def set_ui_language(self, language):
        if language == self.ui_language:
            return
        try:
            save_language(language)
        except (OSError, ValueError):
            self.language_choice.set(self.ui_language)
            messagebox.showerror(self.ui_text("language"), self.ui_text("language.save_error"), parent=self.root)
            return
        self.ui_language = language
        self.host.selection.interface(language)
        self.add_runtime_menu()
        self.root.event_generate("<<PyEmueraLanguageChanged>>")
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.event_generate("<<PyEmueraLanguageChanged>>")

    def add_runtime_menu(self):
        previous = self.translation_menu.master
        self.menubar = bar = tk.Menu(self.root, tearoff=False)
        self.add_compatible_menus(bar)
        product = tk.Menu(bar, tearoff=False)
        languages = tk.Menu(product, tearoff=False)
        self.language_choice = tk.StringVar(self.root, self.ui_language)
        for code, name in (("ja", "日本語"), ("en", "English")):
            languages.add_radiobutton(label=name, value=code, variable=self.language_choice,
                                      command=lambda lang=code: self.set_ui_language(lang))
        product.add_cascade(label=self.ui_text("language"), menu=languages)
        methods = [method for method in RUNTIME_METHODS if method in self.capabilities]
        if methods:
            developer = tk.Menu(product, tearoff=False)
            runtime = tk.Menu(developer, tearoff=False)
            for method in methods:
                runtime.add_command(label=self.runtime_label(method), command=lambda m=method: self.operation_window(m))
            developer.add_cascade(label=self.ui_text("runtime"), menu=runtime)
            product.add_cascade(label=self.ui_text("developer"), menu=developer)
        if getattr(self, "cli_switch", None) is not None:
            self.cli_switch.install(product)
        if getattr(self, "game", None) is not None:
            from .save_options import add_save_options_menu
            add_save_options_menu(product, self.game, self.ui_language)
        from .environment_report import show_report
        product.add_command(label="Environment report" if self.ui_language == "en" else "実行環境レポート",
                            command=lambda: show_report(self))
        bar.add_cascade(label="PyEmuera", menu=product)
        self.add_translation_menu(bar)
        self.install_menubar(bar)
        previous.destroy()

    def install_menubar(self, bar):
        self.root.configure(menu=bar)

    def add_compatible_menus(self, bar):
        """GameClient supplies the native File, Debug and Help menus."""

    def operation_window(self, method):
        window = tk.Toplevel(self.root)
        heading = ttk.Label(window)
        heading.pack(anchor="w")
        params = ttk.Entry(window, width=60)
        params.insert(0, "{}")
        params.pack(fill="x")
        output = tk.Text(window, width=72, height=14)
        def show(value):
            if window.winfo_exists():
                output.delete("1.0", "end")
                output.insert("end", json.dumps(value, ensure_ascii=False, indent=2))
        def invoke():
            try:
                values = json.loads(params.get())
                if not isinstance(values, dict):
                    show(self.ui_text("runtime.expected_object"))
                    return
                self.request(method, values, show)
            except json.JSONDecodeError as exc:
                show(self.ui_text("runtime.invalid_json", line=exc.lineno, column=exc.colno))
            except (ValueError, OSError) as exc:
                show(str(exc))
        run = ttk.Button(window, command=invoke)
        run.pack(anchor="w")
        output.pack(fill="both", expand=True)
        def localize(event=None):
            window.title(self.runtime_label(method))
            heading.configure(text=self.ui_text("runtime.params"))
            run.configure(text=self.ui_text("runtime.invoke"))
        localize()
        window.bind("<<PyEmueraLanguageChanged>>", localize)

    def enter(self, event):
        if self.input and self.input["kind"] not in ("mousekey", "key", "key_wait", "wait", "timed_wait"):
            self.submit()
        return "break"

    def remember_input(self, text):
        if not text:
            return
        history = self.input_history
        end = len(history)
        index = self.history_index
        if index == end or text != history[-1]:
            history.pop(0)
            history.append(text)
            self.last_history_index = index - 1 if 0 < index < end and history[index - 1] == text else end
        else:
            self.last_history_index = index
        self.history_index = end

    def recall_input(self, direction):
        end = len(self.input_history)
        if self.history_index == end and self.last_history_index != end:
            index = self.last_history_index + (1 if direction > 0 else 0)
            self.last_history_index = end
        else:
            index = self.history_index + direction
        if not 0 <= index <= end or (index < end and self.input_history[index] is None):
            return
        self.history_index = index
        self.entry_text.set("" if index == end else self.input_history[index])
        self.entry.selection_range(0, "end")

    def entry_changed(self, *_):
        if not self.input or self.single_submitted is self.input:
            return
        kind = self.input["kind"]
        text = self.entry_text.get()
        if not text:
            return
        if kind == "key_wait":
            self.single_submitted = self.input
            self.submit(value={"type": "string", "value": ""})
        elif "one_" in kind:
            # MainWindow.TextChanged ignores deletions and the text already
            # in the box when a timed one-character wait began.
            if len(text) <= len(self.one_prefix):
                self.one_prefix = text
            else:
                self.submit()

    def submit(self, event=None, value=None):
        if self.input is None:
            return
        if value is None:
            kind = self.input["kind"]
            text = self.entry_text.get()
            if "one_" in kind:
                if self.single_submitted is self.input:
                    return "break"
                text = text[len(self.one_prefix):]
                self.one_prefix = ""
            self.remember_input(text)
            if "one_" in kind and text:
                text = text[:1]
                if "integer" in kind and text not in "0123456789":
                    self.entry_text.set("")
                    return "break"
                self.single_submitted = self.input
            value = {"type": "integer" if "integer" in kind else "string", "value": text}
        self.request("input.submit", {"input_id": self.input["input_id"], "value": value})
        return "break"

    def pointer(self, event, button=1, action="down", **extra):
        if not self.input or not self.frame:
            return
        if action == "down" and button == 1 and self.input["kind"] in KEY_WAITS:
            if self.canvas.yview()[1] < 1:
                self.scroll("moveto", 1)
            else:
                self.remember_input(self.entry_text.get())
                self.submit(value={"type": "string", "value": ""})
            return "break"
        remember = None
        if action == "down" and button == 1 and self.input["kind"] != "mousekey":
            y = self.canvas.canvasy(event.y)
            for hit in reversed(self.hover_regions):
                if (hit["x"] <= event.x < hit["x"] + hit["width"]
                        and hit["y"] <= y < hit["y"] + hit["height"] and hit.get("value") is not None):
                    value = str(hit["value"])
                    def remember(result):
                        if result["accepted"]:
                            self.remember_input(value)
                    break
        self.request("input.pointer", {"input_id": self.input["input_id"], "frame_id": self.frame["frame_id"],
                     "layout_revision": self.frame["layout_revision"], "x": event.x, "y": event.y,
                     "scroll_y": max(0,round(self.canvas.canvasy(0))), "action": action, "button": button, **extra},
                     remember)

    def entry_key_action(self, symbol, kind):
        return None

    def key(self, event, down):
        if not self.attached or self.runtime.error is not None:
            return
        keys = self.host.virtual_keys
        code = keys.event(event, down) if keys is not None else event.keycode
        if code is None or not 0 <= code <= 255:
            return
        keydata = code
        params = {"keycode": code, "down": down}
        if self.host.get_key_state is not None:
            params["state"] = self.host.get_key_state(code)
            for vk, flag in ((0x10, 0x10000), (0x11, 0x20000), (0x12, 0x40000)):
                if self.host.get_key_state(vk) < 0:
                    keydata |= flag
        else:
            keydata |= ((0x10000 if event.state & 1 else 0) | (0x20000 if event.state & 4 else 0)
                        | (0x40000 if event.state & 8 else 0))
        params["keydata"] = keydata
        snapshot = self.host.keyboard_state() if self.host.focused() else None
        if snapshot is not None:
            params["keyboard_state"] = snapshot
        kind = self.input["kind"] if self.input else None
        return_key = event.keysym in ("Return", "KP_Enter")
        enter_key = return_key or event.keysym == "Escape"
        typed_wait = (down and return_key and kind in ("wait", "timed_wait")
                      and bool(self.entry_text.get()))
        action = (self.entry_key_action(event.keysym, kind)
                  if down and enter_key and kind != "mousekey" else None)
        if down and (kind == "mousekey" or (enter_key and kind in KEY_WAITS and not typed_wait and not action)):
            params["input_id"] = self.input["input_id"]
        self.request("input.key", params)
        if action:
            action()
            return "break"
        if not down:
            return
        if kind == "mousekey":
            return "break"
        if event.keysym in ("Prior", "Next") and keydata == code:
            if self.frame and self.frame_rows:
                lines = -10 if event.keysym == "Prior" else 10
                self.scroll("scroll", lines * self.frame_rows[0]["height"], "units")
            return "break"
        if self.frame and self.canvas.yview()[1] < 1:
            self.scroll("moveto", 1)
        if kind and event.keysym in ("Up", "Down"):
            self.recall_input(-1 if event.keysym == "Up" else 1)
            return "break"
        if typed_wait:
            return self.submit()
        if enter_key and "input_id" in params:
            self.remember_input(self.entry_text.get())
            return "break"

    def translate(self, method, params):
        if method == "configure":
            raise ValueError("Select a translation profile to start a new worker")
        if not self.translation:
            return None
        self.next_id += 1
        try:
            self.translation.send({"id": str(self.next_id), "method": method, "params": params})
        except (ValueError, BufferError, OSError) as exc:
            self.translation_failed(exc)
            return None
        return str(self.next_id)

    def add_translation_menu(self, bar=None):
        from .translation_dialog import open_translation_settings

        lang = getattr(self, "ui_language", "ja")
        menu = bar if bar is not None else tk.Menu(self.root, tearoff=False)
        self.translation_menu = tk.Menu(menu, tearoff=False)
        def settings():
            return open_translation_settings(self, lang)
        self.translation_menu.add_command(label=translation_label(lang, "settings"), command=settings)
        self.translation_menu.add_command(label=translation_label(lang, "disable" if self.translation_enabled else "enable"),
                                          command=lambda: self.toggle_translation() if self.translation else settings())
        self.add_layout_actions()
        menu.add_cascade(label=translation_label(lang, "menu"), menu=self.translation_menu)
        if bar is None:
            self.install_menubar(menu)

    def update_translation_pane(self):
        lang = getattr(self, "ui_language", "ja")
        self.translation_menu.entryconfigure(1, label=translation_label(lang, "disable" if self.translation_enabled else "enable"))
        self._service_visibility()

    def _build_translation_view(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        view = self.translation_text_widget = tk.Text(
            frame, height=3, width=1, wrap="word", state="disabled", borderwidth=0, exportselection=False)
        scroll = ttk.Scrollbar(frame, command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        view.pack(side="left", fill="both", expand=True)
        self._apply_translation_style()
        return view

    def stop_translation(self):
        peer, self.translation = self.translation, None
        self.change_profile_id = self.translation_generation = None
        self.translation_enabled = False
        if peer is not None and peer is not self.runtime:
            try:
                peer.send({"id":"shutdown", "method":"shutdown", "params":{}})
            except (ValueError, BufferError, OSError):
                pass
            finally:
                peer.close()
        if not self.closed:
            self.translated.clear()
            self.transcript.set("")
            self.update_hover()
            self.update_translation_pane()

    def translation_failed(self, error):
        self.stop_translation()
        code = error.get("code") if isinstance(error, dict) else "connection"
        self.status.set(error_text(getattr(self, "ui_language", "ja"), code))

    def switch_profile(self, path=None):
        if path is None:
            path = filedialog.askopenfilename(parent=self.root, filetypes=[("JSON profile", "*.json")])
        if not path:
            return False
        try:
            settings = translation_settings(self.root, path, self.translation_credential_names)
        except (ValueError, OSError) as exc:
            key = "file_error" if isinstance(exc, OSError) else "invalid_profile"
            self.status.set(translation_label(getattr(self, "ui_language", "ja"), key))
            return False
        if settings is None or self.closed:
            return False
        profile, environment = settings
        if profile.get("api_key_env"):
            self.translation_credential_names.add(profile["api_key_env"].upper())
        self.stop_translation()
        try:
            self.translation = Pipe(engine_command(self.engine) + ["--translation-jsonl"], env=environment)
            # Configure once, using the validated snapshot (the file can change while the dialog is open).
            self.change_profile_id = "setup"
            self._pending_language = profile.get("target_lang", "en")
            self.translation.send({"id":"setup", "method":"configure", "params":{"profile":profile}})
        except (ValueError, BufferError, OSError) as exc:
            self.translation_failed(exc)
            return False
        self.translation_enabled = True
        self.update_translation_pane()
        return True

    def toggle_translation(self):
        if self.translation is None:
            return
        self.translation_enabled = not self.translation_enabled
        self.update_translation_pane()
        if self.translation_enabled:
            self.observe_translation()
        else:
            if self.session and self.change_profile_id is None:
                self.translate("observe", {"session": self.session, "epoch": self.epoch,
                                          "deleted": list(self.nodes), "visible": [], "stable": False})
            self.translated.clear()
            self.transcript.set("")
            self.update_hover()

    def manual_translation(self, event):
        hit = self.canvas.find_withtag("current")
        node = self.hit_nodes.get(hit[0]) if hit else None
        if node and self.translation_enabled:
            self.translate("submit", {"target": {"session": self.session, "epoch": self.epoch,
                           "node_id": node["node_id"], "node_revision": node["node_revision"]}})

    def observe_translation(self, deleted=()):
        if self.translation and self.translation_enabled and self.change_profile_id is None and self.session and self.frame:
            self.translate("observe", {"session": self.session, "epoch": self.epoch, "nodes": list(self.nodes.values()),
                           "visible": self.visible, "stable": bool(self.input), "deleted": list(deleted)})

    def translation_text(self, node_id, field, default=None):
        key = (node_id, field)
        unit = self.translated.get(key)
        return unit.fields[key] if unit is not None else default

    def discard_translation_units(self, units):
        for unit in units:
            for key in unit.fields:
                del self.translated[key]

    def show_translations(self):
        self.transcript.set("\n".join(self.translation_text(node, field) for node in self.visible
                                     for field in ("text", "title") if (node, field) in self.translated))
        self.update_hover()

    def on_translation(self, msg):
        if msg.get("type") == "hello" and self.change_profile_id is None:
            self.translation_generation = msg["profile_generation"]
        if self.change_profile_id is not None and msg.get("id") == self.change_profile_id:
            self.change_profile_id = None
            if msg.get("ok"):
                self.translation_generation = msg["result"]["profile_generation"]
                if hasattr(self, "_pending_language"):
                    self.translation_language = self._pending_language
                    self._apply_translation_style()
                self.observe_translation()
            else:
                self.translation_failed(msg.get("error", "Invalid translation profile"))
            return
        if msg.get("ok") is False or msg.get("event") == "translation.failed":
            error = msg.get("error", {})
            code = error.get("code") if isinstance(error, dict) else error
            self.status.set(error_text(getattr(self, "ui_language", "ja"), code))
        if msg.get("event") != "translation.result" or not self.translation_enabled:
            return
        if self.translation_generation is None:
            return
        target = msg["target"]
        if (target["session"] != self.session or target["epoch"] != self.epoch
                or msg["profile_generation"] != self.translation_generation):
            return
        parts = msg["overlays"]
        refs = frozenset((r["node_id"], r["node_revision"]) for r in msg.get("source_refs", ()))
        if not parts or any((p["node_id"], p["node_revision"]) not in refs for p in parts):
            return
        fields = {(p["node_id"], p["field"]): p["text"] for p in parts}
        unit = TranslatedUnit(refs, fields)
        if unit.is_current(self.nodes):
            self.discard_translation_units({self.translated[k] for k in fields if k in self.translated})
            self.translated.update(dict.fromkeys(fields, unit))
            self.show_translations()

    def render(self, frame, snapshot, raw=None):
        # Stage the next frame under a new tag. Tk only paints on returning to its event loop.
        tag = "staged"
        nodes = snapshot["nodes"]
        by_id = {n["node_id"]: n for n in nodes}
        hit_nodes = {}
        visible = set()
        scroll_y = snapshot.get("scroll_y", self.canvas.canvasy(0))
        scene = snapshot.get("scene", {})
        previous_images = self.pictures.images if self.pictures is not None else None
        pictures = Pictures(self.canvas, raw or {}, self.photo_cache, previous_images)
        pictures.map = scene.get("button_map")
        fragments = {}
        order = []
        try:
            for layer in scene.get("layers", []):
                if layer["depth"] > 0:
                    if (item := pictures.layer(layer, snapshot["height"], scroll_y)) is not None:
                        order.append(item)
            for row in snapshot["rows"]:
                for index, fragment in enumerate(row["fragments"]):
                    node = by_id[fragment["node_id"]]
                    kind = node["type"]
                    x, y = fragment["x"], fragment["y"]
                    w, h = fragment["width"], fragment["height"]
                    style = node.get("style", {})
                    if y + h > scroll_y and y < scroll_y + self.canvas.winfo_height():
                        visible.add(node["node_id"])
                    address = row["row_id"], index
                    old = self.display_fragments.get(address)
                    if old is not None and old[:2] == (node, fragment):
                        item = old[2]
                        if kind in ("text", "button", "image"):
                            hit_nodes[item] = node
                        if kind == "image":
                            pictures.photo(node, w, h)
                            pictures.photo(node.get("selected"), w, h)
                        fragments[address] = old
                        order.append(item)
                        continue
                    if kind in ("text", "button"):
                        text = node["text"][fragment["start"]:fragment["end"]]
                        item = self.canvas.create_text(x, y, anchor="nw", font=self.host.font(style), text=text,
                                     fill=style["color"], activefill=style.get("focus_color", "") if kind == "button" else "",
                                     tags=self._text_tags(tag, node))
                        hit_nodes[item] = node
                    elif kind == "image":
                        item = pictures.inline(node, x, y, w, h)
                        hit_nodes[item] = node
                    elif kind == "line" and node.get("text"):
                        item = self.canvas.create_text(x,y,anchor="nw",font=self.host.font(style),
                            text=node["text"][fragment["start"]:fragment["end"]],fill=style["color"],tags=self._text_tags(tag, node))
                    elif kind == "line":
                        item = self.canvas.create_line(x, y, x + w, y, fill=style["color"], tags=(tag,))
                    elif kind == "shape" and node.get("shape") in ("rect", "rectangle", "space"):
                        if node["shape"] == "space":
                            continue
                        item = self.canvas.create_rectangle(x, y, x+w, y+h, fill=node.get("color", style["color"]),
                                       activefill=node.get("focus_color", "") if "value" in node else "",
                                       outline="", tags=(tag,))
                    else:
                        raise ValueError(f"Unsupported display node {kind!r}")
                    fragments[address] = node, fragment, item
                    order.append(item)
            for layer in scene.get("layers", []):
                if layer["depth"] <= 0:
                    if (item := pictures.layer(layer, snapshot["height"], scroll_y)) is not None:
                        order.append(item)
        except Exception:
            self.canvas.delete(tag)
            pictures.release()
            self.photo_cache.release_unused(previous_images.values() if previous_images else ())
            raise
        if order != self.display_order:
            obsolete = set(self.display_order) - set(order)
            if obsolete:
                self.canvas.delete(*obsolete)
            for item in order:
                self.canvas.tag_raise(item)
        self.canvas.addtag_withtag("displayed", tag)
        self.canvas.dtag(tag, tag)
        self.display_fragments, self.display_order = fragments, order
        self.canvas.configure(background=snapshot["background"],
                              scrollregion=(0, 0, snapshot["width"], snapshot["content_height"]))
        if snapshot["content_height"] > 0:
            self.canvas.yview_moveto(scroll_y / snapshot["content_height"])
        self._sync_history_color(staged=True)
        pictures.reposition(self.canvas.canvasy(0))
        self.canvas.update_idletasks()
        removed = list(self.nodes.keys() - by_id.keys())
        self.discard_translation_units(unit for unit in set(self.translated.values())
                                      if not unit.is_current(by_id))
        self.visible = [key for key in by_id if key in visible]
        self.hit_nodes = hit_nodes
        self.release_pictures()
        pictures.previous_images = None
        self.pictures = pictures
        self.photo_cache.release_unused(pictures.images.values())
        self.assets = pictures.raw
        self.frame_rows = snapshot["rows"]
        self.nodes = by_id
        self.frame = frame
        self.hover_regions = snapshot.get("hit_regions", [])
        self.hover_layers = scene.get("layers", [])
        self.tooltip_settings = snapshot.get("tooltip", {})
        self.update_hover()
        self.viewport_size = (snapshot["width"], snapshot.get("height"))
        self.request("frame.ack", {"frame_id": frame["frame_id"]})
        if self.translation:
            self.show_translations()
            self.observe_translation(removed)

    def next_frame(self):
        frame = self.frames[0]
        def asset_failed(_error):
            # An incomplete frame is never rendered or acknowledged. Stop this session
            # so queued frames cannot leave the previous display looking current.
            self.frames.clear()
            self.frame_patches.clear()
            self.pending.clear()
            self.canvas.delete("all")
            self.release_pictures()
            self.asset_cache.clear()
            self.photo_cache.clear()
            self.assets.clear()
            self.nodes.clear()
            self.display_fragments.clear()
            self.display_order.clear()
            self.frame = {}
            self.input = None
            self.snapshot = None
            self.hit_nodes.clear()
            self.hover_regions = []
            self.hover_layers = []
            self.visible = []
            self.translated.clear()
            self.transcript.set("")
            self.tooltip.clear()
            self.stop_translation()
            self.status.set(self.ui_text("runtime.asset_transfer_failed"))
            try:
                if self.runtime.error is None:
                    self.request("shutdown")
            except (ValueError, BufferError, OSError):
                pass
            finally:
                self.runtime_failed = True
                self.attached = False
                self.runtime.close()
        def complete(view, raw):
            self.render(frame, view, raw)
            self.snapshot = view
            self.frames.popleft()
            if self.frames:
                self.next_frame()
        def received(view, deltas=None):
            if any(view[k] != frame[k] for k in ("document_revision", "layout_revision", "frame_id")):
                raise ValueError("Snapshot generation differs from frame")
            scene = view.get("scene", {})
            descriptors = {key(m): m for m in scene.get("assets", [])}
            refs = set()
            def collect(obj):
                if isinstance(obj, dict):
                    if "asset_id" in obj:
                        refs.add(key(obj))
                    for item in obj.values():
                        collect(item)
                elif isinstance(obj, list):
                    for item in obj:
                        collect(item)
            collect([view["nodes"], scene.get("layers", []), scene.get("button_map")])
            if sum(descriptors[k]["total_bytes"] for k in refs) > 128 * 1024 * 1024:
                raise ValueError("Frame asset budget exceeded")
            raw = FrameAssets()
            identities = {}
            for k in refs:
                meta = descriptors[k]
                size = meta["width"] * meta["height"] * 4
                if (meta["format"], meta["alpha"], meta["stride"], meta["total_bytes"]) != (
                        "RGBA8", "straight", meta["width"] * 4, size):
                    raise ValueError("Invalid RGBA8 descriptor")
                identity = identities[k] = file_cache_key(meta)
                cached = self.assets.get(k)
                if cached is not None:
                    raw[k] = cached
                elif identity is not None and (pixels := self.asset_cache.get(identity)) is not None:
                    raw[k] = (meta, pixels)
                elif isinstance(deltas, dict) and k[0] in deltas:
                    pixels = restore_delta(meta, deltas[k[0]], self.assets)
                    if pixels is not None:
                        raw[k] = (meta, pixels)
                        raw.updates[k] = deltas[k[0]]
            missing = deque(k for k in sorted(refs) if k not in raw)
            def load():
                if not missing:
                    complete(view, raw)
                    return
                k = missing.popleft()
                meta = descriptors[k]
                size = meta["total_bytes"]
                def store(data):
                    if len(data) != size:
                        raise ValueError("Asset bytes differ from descriptor")
                    raw[k] = (meta, data)
                    # Keep distant frames' file-backed assets across intervening screens.
                    # Dynamic bitmaps still reuse the currently presented revision.
                    if identities[k] is not None:
                        self.asset_cache.put(identities[k], data, size)
                    load()
                fetch(self.request, "asset.read", {"asset_id":k[0], "asset_revision":k[1]},
                      size, store, size=size, failed=asset_failed)
            load()
        patch = self.frame_patches.pop(frame["frame_id"], None)
        if "nodes" in frame and "rows" in frame:
            received(frame)
        elif (view := self.apply_patch(frame, patch)) is not None:
            received(view, patch.get("asset_deltas"))
        else:
            fetch(self.request, "display.snapshot", {"snapshot_id": frame["snapshot_id"]},
                  8 * 1024 * 1024, lambda data: received(json.loads(data.decode("utf-8"))))

    def apply_patch(self, frame, patch):
        """Restore a complete viewport or request its immutable snapshot instead."""
        base = self.snapshot
        if not base or not patch or patch.get("operation") != "patch":
            return None
        identity = ("frame_id", "snapshot_id", "document_revision", "layout_revision")
        if (patch.get("base_frame_id") != base["frame_id"]
                or any(patch.get(k) != frame[k] for k in identity)):
            return None
        try:
            view = dict(patch["view"])
            if (any(view[k] != frame[k] for k in identity)
                    or view["scroll_y"] != frame.get("scroll_y")):
                return None
            if "scene" not in view:
                view["scene"] = base["scene"]
            for required in ("width", "height", "content_height", "background", "hit_regions", "tooltip"):
                view[required]
            for collection, field in (("nodes", "node_id"), ("rows", "row_id")):
                added = patch[collection]["upsert"]
                removed = patch[collection]["remove"]
                items = {item[field]: item for item in base[collection]}
                for id_ in removed:
                    del items[id_]
                updates = {item[field]: item for item in added}
                if len(updates) != len(added) or updates.keys() & set(removed):
                    return None
                order = patch[collection]["order"]
                if order is None and (removed or updates.keys() - items.keys()):
                    return None
                items.update(updates)
                if order is not None and (len(order) != len(items) or set(order) != items.keys()):
                    return None
                view[collection] = list(items.values()) if order is None else [items[id_] for id_ in order]
            return view
        except (KeyError, TypeError, ValueError):
            return None

    def handle(self, msg):
        if msg.get("protocol") != PROTOCOL:
            raise ValueError("Expected a pyemuera.jsonl.2 message")
        if msg["type"] == "hello":
            self.session, self.epoch = msg["session"], msg["epoch"]
            self.capabilities = set(msg.get("capabilities", []))
            self.image_backend = msg.get("image_backend")
            self.request("client.attach", {"host_capabilities": [*self.host.capabilities, "confirm", "asset.delta", "asset.zlib"],
                                           "asset_scope": "viewport", "display_patch_view": True},
                         self.attach_done)
            return
        if msg.get("session") != self.session:
            raise ValueError("Message from a different runtime session")
        if msg.get("epoch") != self.epoch:
            if int(msg["epoch"]) < int(self.epoch):
                return
            self.epoch, self.frame, self.input = msg["epoch"], {}, None
            self.diagnostics.clear()
            self.tooltip.clear()
            self.hover_regions = []
            self.hover_layers = []
            self.nodes.clear()
            self.translated.clear()
            self.transcript.set("")
            self.pending.clear()
            self.frames.clear()
            self.frame_patches.clear()
            self.snapshot = None
            self.display_fragments.clear()
            self.display_order.clear()
            self.assets.clear()
            self.asset_cache.clear()
            self.photo_cache.clear()
            self.release_pictures()
            self.canvas.delete("all")
        if "ok" in msg:
            entry = self.pending.pop(str(msg["id"]), None)
            if not msg["ok"]:
                if str(msg["id"]) == self.diagnostics.editor_request:
                    self.diagnostics.launch_failed()
                elif entry and entry[0] == self.epoch and entry[2]:
                    entry[2](RuntimeError(str(msg["error"])))
                else:
                    self.status.set(str(msg["error"]))
            elif entry and entry[0] == self.epoch:
                    entry[1](msg["result"])
            return
        event = msg.get("event")
        if event == "host.request":
            self.reply_host_request(msg)
        elif event == "display.patch" and "view" in msg:
            if len(self.frame_patches) >= 2:
                self.frame_patches.clear()
            self.frame_patches[msg["frame_id"]] = msg
        elif event == "frame.present":
            self.frames.append(msg)
            if len(self.frames) > 2:
                raise ValueError("Unacknowledged frame window exceeded")
            if len(self.frames) == 1:
                self.next_frame()
        elif event == "input.requested":
            self.input = msg
            self.single_submitted = None
            self.one_prefix = self.entry_text.get() if msg["kind"].startswith("timed_one_") else ""
            self.status.set(msg["kind"])
            self.observe_translation()
        elif event in ("input.accepted", "input.expired"):
            if self.input and self.input["input_id"] == msg["input_id"]:
                self.input = None
                self.entry.delete(0, tk.END)
        elif event == "diagnostic":
            self.diagnostics.diagnostic(msg)
        elif event in ("state.changed", "session.ended"):
            self.diagnostics.ended = event == "session.ended"
            self.status.set(str(msg["phase"]))

    def reply_host_request(self, msg):
        if msg["operation"] == "confirm":
            self.diagnostics.confirm(msg)
            return
        try:
            value = self.host.perform(msg["operation"], msg.get("params", {}))
            reply = {"result": value}
        except (KeyError, ValueError, tk.TclError) as exc:
            reply = {"error": {"code": "host_error", "message": str(exc)}}
        self.request("host.reply", dict(request_id=msg["request_id"], **reply))

    def _poll_delay(self):
        """Yield to idle tasks even under a continuous stream of measurements."""
        now = time.perf_counter()
        if now < self._traffic_until and now < self._yield_at and isinstance(self.runtime, Pipe):
            if self.translation is None or self.translation.incoming.empty():
                ready = self.runtime.wait_for_activity()
                if ready is not None:
                    now = time.perf_counter()
                    if now < self._yield_at:
                        return 0
        if now < self._reply_until and now < self._yield_at:
            return 0
        self._yield_at = now + 0.004
        return 1 if self.frames or now < self._traffic_until else 8

    def poll(self):
        self.poll_job = None
        if self.closed:
            return
        for peer, callback in ((self.runtime, self.handle), (self.translation, self.on_translation)):
            if peer is None:
                continue
            try:
                for _ in range(16):
                    if peer is not self.runtime and peer is not self.translation:
                        break
                    try:
                        msg = peer.incoming.get_nowait()
                    except queue.Empty:
                        break
                    callback(msg)
                    if self.closed or self.runtime_failed:
                        return
                    if peer is self.runtime and msg.get("event") in ("host.request", "frame.present"):
                        now = time.perf_counter()
                        self._traffic_until = now + 0.060
                        # A synchronous width reply often immediately unblocks another.
                        # On the portable path use short Tk turns, without waiting for I/O.
                        if msg.get("operation") == "font.measure":
                            self._reply_until = now + 0.0006
                if (peer is self.runtime or peer is self.translation) and peer.error is not None and peer.incoming.empty():
                    raise peer.error
            except (KeyError, ValueError, BufferError, OSError, EOFError, tk.TclError) as exc:
                if peer is self.runtime:
                    self.stop_translation()
                    if not self.diagnostics.ended:
                        self.diagnostics.diagnostic(dict(message=self.diagnostics.label("disconnect"), sound="hand"))
                    if not isinstance(exc, EOFError):
                        self.status.set(f"Runtime error: {exc}")
                    return
                self.translation_failed(exc)
        self.poll_job = self.root.after(self._poll_delay(), self.poll)

    def close(self):
        if self.closed:
            return
        self._flush_translation_geometry()
        self.closed = True
        try:
            if self.session and self.runtime.error is None:
                self.request("shutdown")
        finally:
            self.root.destroy()


