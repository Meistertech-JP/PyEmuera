"""Run the reference Tk frontend with python -m tools.reference_gui GAME."""
from __future__ import annotations

import json
import queue
from collections import deque
from dataclasses import dataclass
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .tk_host import TkHost
from .chunks import fetch
from .pictures import Pictures, key
from .tooltip import Tooltip
from .wire import BUNDLED_PROFILES, PROTOCOL, ROOT, Pipe, default_engine, engine_command, translation_settings


@dataclass(eq=False)
class TranslatedUnit:
    source_refs: frozenset[tuple[str, str]]
    fields: dict[tuple[str, str], str]

    def is_current(self, nodes):
        return all(node_id in nodes and nodes[node_id]["node_revision"] == revision
                   for node_id, revision in self.source_refs)


class Client:
    def __init__(self, root, runtime, translation=None, *, engine=None):
        self.root, self.runtime, self.translation = root, runtime, translation
        self.engine = Path(engine) if engine is not None else default_engine(ROOT)
        self.translation_credential_names = set()
        self.session = self.epoch = self.input = None
        self.next_id = 0
        self.frame = {}
        self.viewport_size = None
        self.frames = deque()
        self.assets = {}
        self.pictures = None
        self.pending = {}
        self.nodes = {}
        self.translated: dict[tuple[str, str], TranslatedUnit] = {}
        self.translation_generation = None
        self.translation_enabled = translation is not None
        self.change_profile_id = None
        self.visible = []
        self.hit_nodes = {}
        self.closed = False
        root.title("PyEmuera")
        panel = ttk.Frame(root)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        panel.grid(row=0, column=0, sticky="nsew")
        self.canvas = tk.Canvas(panel, width=720, height=400, background="white", highlightthickness=0,
                                borderwidth=0, yscrollincrement=1)
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.scroll)
        scroll.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.canvas.pack(side="left", expand=True, fill="both")
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Motion>", self.hover)
        self.tooltip = Tooltip(self.canvas)
        self.hover_point = None
        self.hover_regions = []
        self.hover_layers = []
        self.tooltip_settings = {}
        self.canvas.bind("<Leave>", self.leave)
        self.transcript = tk.StringVar(root)
        self.translation_pane = ttk.Frame(root)
        self.translation_pane.grid(row=1, column=0, sticky="ew")
        translated_text = tk.Text(self.translation_pane, height=3, width=1, wrap="word", state="disabled",
                                  font="TkDefaultFont", borderwidth=0)
        overlay_scroll = ttk.Scrollbar(self.translation_pane, command=translated_text.yview)
        translated_text.configure(yscrollcommand=overlay_scroll.set)
        overlay_scroll.pack(side="right", fill="y")
        translated_text.pack(side="left", fill="both", expand=True)
        def update_text(*args):
            translated_text.configure(state="normal")
            translated_text.delete("1.0", "end")
            translated_text.insert("1.0", self.transcript.get())
            translated_text.configure(state="disabled")
        self.transcript_trace = self.transcript.trace_add("write", update_text)
        self.add_translation_menu()
        self.update_translation_pane()
        self.input_history = [None] * 100
        self.history_index = self.last_history_index = len(self.input_history)
        self.one_prefix = ""
        self.single_submitted = None
        self.entry_text = tk.StringVar(root)
        self.entry = ttk.Entry(root, textvariable=self.entry_text)
        self.entry_trace = self.entry_text.trace_add("write", self.entry_changed)
        self.entry.grid(row=2, column=0, sticky="ew")
        self.status = tk.StringVar(root, "Connecting")
        ttk.Label(root, textvariable=self.status).grid(row=3, column=0, sticky="w")
        self.host = TkHost(root, self.canvas, self.entry)
        self.entry.bind("<Return>", self.enter)
        self.canvas.bind("<ButtonPress-1>", self.pointer)
        self.canvas.bind("<ButtonPress-2>", lambda e:self.pointer(e, 2))
        self.canvas.bind("<ButtonPress-3>", self.right_click)
        if root.tk.call("tk", "windowingsystem") == "win32":
            for button in (4, 5):
                self.canvas.bind(f"<ButtonPress-{button}>", lambda e, b=button:self.pointer(e, b))
            self.host.bind_windows_extra_buttons()
        # Entry and other class bindings may consume events. Observe each key first.
        key_tag = f"GameKeys{id(self)}"
        root.bind_class(key_tag, "<KeyPress>", lambda e: self.key(e, True))
        root.bind_class(key_tag, "<KeyRelease>", lambda e: self.key(e, False))
        widgets = [root]
        while widgets:
            widget = widgets.pop()
            widget.bindtags((key_tag, *widget.bindtags()))
            widgets.extend(widget.winfo_children())
        for widget, event in ((self.canvas, "<Configure>"), (root, "<FocusIn>"), (root, "<FocusOut>")):
            widget.bind(event, self.viewport_changed, add=True)
        self.viewport_job = None
        self.scroll_job = None
        self.attached = False
        self.capabilities = set()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Destroy>", self.destroyed, add=True)
        self.poll_job = root.after(1, self.poll)

    def destroyed(self, event):
        if event.widget != self.root:
            return
        self.closed = True
        self.stop_translation()
        self.entry_text.trace_remove("write", self.entry_trace)
        self.tooltip.clear()
        self.release_pictures()
        for job in (self.viewport_job, self.poll_job, self.scroll_job):
            if job is not None:
                self.root.after_cancel(job)
        if self.transcript_trace is not None:
            self.transcript.trace_remove("write", self.transcript_trace)
        self.host.fonts.clear()

    def request(self, method, params=None, callback=None):
        self.next_id += 1
        rid = str(self.next_id)
        self.runtime.send({"protocol": PROTOCOL, "id": rid, "session": self.session,
                           "epoch": self.epoch, "method": method, "params": params or {}})
        if callback:
            self.pending[rid] = (self.epoch, callback)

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
        doc_y = self.canvas.canvasy(y)
        for hit in reversed(self.hover_regions):
            if hit["x"] <= x < hit["x"] + hit["width"] and hit["y"] <= doc_y < hit["y"] + hit["height"]:
                node = self.nodes[hit["node_id"]]
                title = self.translation_text(node["node_id"], "title", node.get("title"))
                identity = (self.epoch, node.get("button_id") or node["node_id"])
                self.tooltip.update(identity, title, self.tooltip_settings, x, y)
                return
        selected = self.pictures.hovered if self.pictures else None
        if selected is not None and selected > 0:
            for layer in self.hover_layers:
                if layer.get("button") == selected and layer.get("tooltip"):
                    self.tooltip.update((self.epoch, selected), layer["tooltip"], self.tooltip_settings, x, y)
                    return
        self.tooltip.clear()

    def right_click(self, event):
        if self.input and self.input["kind"] == "mousekey":
            self.pointer(event, 3)
        elif self.translation:
            self.manual_translation(event)

    def wheel(self, event):
        if self.input and self.input["kind"] == "mousekey" and self.frame:
            self.pointer(event, action="wheel", delta=event.delta)
        else:
            self.scroll("scroll", -int(event.delta / 120) * 48, "units")

    def scroll(self, *args):
        self.canvas.yview(*args)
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

    def add_runtime_menu(self):
        menuname = self.root.cget("menu")
        menu = self.root.nametowidget(menuname) if menuname else tk.Menu(self.root)
        options = tk.Menu(menu, tearoff=False)
        for method in ("get_state", "display.history", "input.edit", "app.state", "app.actions", "app.invoke", "config.describe", "config.get",
                       "config.set", "debug.describe", "debug.inspect", "debug.invoke", "get_variable", "get_range"):
            if method in self.capabilities:
                options.add_command(label=method, command=lambda m=method:self.operation_window(m))
        if options.index("end") is not None:
            menu.add_cascade(label="Runtime", menu=options)
            self.root.configure(menu=menu)

    def operation_window(self, method):
        window = tk.Toplevel(self.root)
        window.title(method)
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
                    raise ValueError("Expected a parameter object")
                self.request(method, values, show)
            except (ValueError, OSError) as exc:
                show(str(exc))
        ttk.Button(window, text=method, command=invoke).pack(anchor="w")
        output.pack(fill="both", expand=True)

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
        if action == "down" and button == 1 and self.input["kind"] in ("wait", "timed_wait", "key_wait", "key"):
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

    def key(self, event, down):
        if not self.attached or self.runtime.error is not None or not 0 <= event.keycode <= 255:
            return
        keydata = event.keycode
        params = {"keycode": event.keycode, "down": down}
        if self.host.get_key_state is not None:
            params["state"] = self.host.get_key_state(event.keycode)
            for vk, flag in ((0x10, 0x10000), (0x11, 0x20000), (0x12, 0x40000)):
                if self.host.get_key_state(vk) < 0:
                    keydata |= flag
        else:
            keydata |= ((0x10000 if event.state & 1 else 0) | (0x20000 if event.state & 4 else 0)
                        | (0x40000 if event.state & 8 else 0))
        params["keydata"] = keydata
        kind = self.input["kind"] if self.input else None
        enter_key = event.keysym in ("Return", "KP_Enter", "Escape")
        if down and (kind == "mousekey" or (enter_key and kind in ("key", "key_wait", "wait", "timed_wait"))):
            params["input_id"] = self.input["input_id"]
        self.request("input.key", params)
        if not down:
            return
        if kind == "mousekey":
            return "break"
        if event.keysym in ("Prior", "Next") and keydata == event.keycode:
            if self.frame and self.frame_rows:
                lines = -10 if event.keysym == "Prior" else 10
                self.scroll("scroll", lines * self.frame_rows[0]["height"], "units")
            return "break"
        if self.frame and self.canvas.yview()[1] < 1:
            self.scroll("moveto", 1)
        if kind and event.keysym in ("Up", "Down"):
            self.recall_input(-1 if event.keysym == "Up" else 1)
            return "break"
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

    def add_translation_menu(self):
        menu = tk.Menu(self.root)
        self.translation_menu = tk.Menu(menu, tearoff=False)
        for label, filename in (("DeepL Free", "deepl-free.json"), ("OpenAI", "openai.json")):
            self.translation_menu.add_command(label=label,
                                              command=lambda f=filename: self.switch_profile(BUNDLED_PROFILES / f))
        self.translation_menu.add_command(label="Choose translation profile…", command=self.switch_profile)
        self.translation_menu.add_command(label="Toggle translation", command=self.toggle_translation)
        menu.add_cascade(label="Translation", menu=self.translation_menu)
        self.root.configure(menu=menu)

    def update_translation_pane(self):
        self.translation_menu.entryconfigure("Toggle translation", state="normal" if self.translation else "disabled")
        if self.translation_enabled:
            self.translation_pane.grid()
        else:
            self.translation_pane.grid_remove()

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
        self.status.set(f"Translation disconnected: {error}")

    def switch_profile(self, path=None):
        if path is None:
            path = filedialog.askopenfilename(parent=self.root, filetypes=[("JSON profile", "*.json")])
        if not path:
            return False
        try:
            settings = translation_settings(self.root, path, self.translation_credential_names)
        except (ValueError, OSError) as exc:
            self.status.set(str(exc))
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
                self.observe_translation()
            else:
                self.translation_failed(msg.get("error", "Invalid translation profile"))
            return
        if msg.get("ok") is False or msg.get("event") == "translation.failed":
            self.status.set(str(msg.get("error", "Translation failed")))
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
        pictures = Pictures(self.canvas, raw or {})
        pictures.map = scene.get("button_map")
        try:
            for layer in scene.get("layers", []):
                if layer["depth"] > 0:
                    pictures.layer(layer, snapshot["height"], scroll_y)
            for row in snapshot["rows"]:
                for fragment in row["fragments"]:
                    node = by_id[fragment["node_id"]]
                    kind = node["type"]
                    x, y = fragment["x"], fragment["y"]
                    w, h = fragment["width"], fragment["height"]
                    style = node.get("style", {})
                    if y + h > scroll_y and y < scroll_y + self.canvas.winfo_height():
                        visible.add(node["node_id"])
                    if kind in ("text", "button"):
                        text = node["text"][fragment["start"]:fragment["end"]]
                        ident = self.canvas.create_text(x, y, anchor="nw", font=self.host.font(style), text=text,
                                     fill=style["color"], activefill=style.get("focus_color", "") if kind == "button" else "",
                                     tags=(tag,))
                        hit_nodes[ident] = node
                    elif kind == "image":
                        item = pictures.inline(node, x, y, w, h)
                        hit_nodes[item] = node
                    elif kind == "line" and node.get("text"):
                        self.canvas.create_text(x,y,anchor="nw",font=self.host.font(style),
                            text=node["text"][fragment["start"]:fragment["end"]],fill=style["color"],tags=(tag,))
                    elif kind == "line":
                        self.canvas.create_line(x, y, x + w, y, fill=style["color"], tags=(tag,))
                    elif kind == "shape" and node.get("shape") in ("rect", "rectangle", "space"):
                        if node["shape"] != "space":
                            self.canvas.create_rectangle(x, y, x+w, y+h, fill=node.get("color", style["color"]),
                                       activefill=node.get("focus_color", "") if "value" in node else "",
                                       outline="", tags=(tag,))
                    else:
                        raise ValueError(f"Unsupported display node {kind!r}")
            for layer in scene.get("layers", []):
                if layer["depth"] <= 0:
                    pictures.layer(layer, snapshot["height"], scroll_y)
        except Exception:
            self.canvas.delete(tag)
            pictures.release()
            raise
        self.canvas.delete("displayed")
        self.canvas.addtag_withtag("displayed", tag)
        self.canvas.dtag(tag, tag)
        self.canvas.configure(background=snapshot["background"],
                              scrollregion=(0, 0, snapshot["width"], snapshot["content_height"]))
        if snapshot["content_height"] > 0:
            self.canvas.yview_moveto(scroll_y / snapshot["content_height"])
        pictures.reposition(self.canvas.canvasy(0))
        self.canvas.update_idletasks()
        removed = list(self.nodes.keys() - by_id.keys())
        self.discard_translation_units(unit for unit in set(self.translated.values())
                                      if not unit.is_current(by_id))
        self.visible = [key for key in by_id if key in visible]
        self.hit_nodes = hit_nodes
        self.release_pictures()
        self.pictures = pictures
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
        def complete(view, raw):
            self.render(frame, view, raw)
            self.frames.popleft()
            if self.frames:
                self.next_frame()
        def received(view):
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
            raw = {k:self.assets[k] for k in refs if k in self.assets}
            missing = deque(k for k in sorted(refs) if k not in raw)
            def load():
                if not missing:
                    complete(view, raw)
                    return
                k = missing.popleft()
                meta = descriptors[k]
                size = meta["width"] * meta["height"] * 4
                if (meta["format"], meta["alpha"], meta["stride"], meta["total_bytes"]) != (
                        "RGBA8", "straight", meta["width"] * 4, size):
                    raise ValueError("Invalid RGBA8 descriptor")
                def store(data):
                    if len(data) != size:
                        raise ValueError("Asset bytes differ from descriptor")
                    raw[k] = (meta, data)
                    load()
                fetch(self.request, "asset.read", {"asset_id":k[0], "asset_revision":k[1]}, size, store)
            load()
        if "nodes" in frame and "rows" in frame:
            received(frame)
        else:
            fetch(self.request, "display.snapshot", {"snapshot_id": frame["snapshot_id"]},
                  8 * 1024 * 1024, lambda data: received(json.loads(data.decode("utf-8"))))

    def handle(self, msg):
        if msg.get("protocol") != PROTOCOL:
            raise ValueError("Expected a pyemuera.jsonl.2 message")
        if msg["type"] == "hello":
            self.session, self.epoch = msg["session"], msg["epoch"]
            self.capabilities = set(msg.get("capabilities", []))
            self.request("client.attach", {"host_capabilities": self.host.capabilities},
                         self.attach_done)
            return
        if msg.get("session") != self.session:
            raise ValueError("Message from a different runtime session")
        if msg.get("epoch") != self.epoch:
            if int(msg["epoch"]) < int(self.epoch):
                return
            self.epoch, self.frame, self.input = msg["epoch"], {}, None
            self.tooltip.clear()
            self.hover_regions = []
            self.hover_layers = []
            self.nodes.clear()
            self.translated.clear()
            self.transcript.set("")
            self.pending.clear()
            self.frames.clear()
            self.assets.clear()
            self.release_pictures()
            self.canvas.delete("all")
        if "ok" in msg:
            entry = self.pending.pop(str(msg["id"]), None)
            if not msg["ok"]:
                self.status.set(str(msg["error"]))
            elif entry and entry[0] == self.epoch:
                entry[1](msg["result"])
            return
        event = msg.get("event")
        if event == "host.request":
            try:
                value = self.host.perform(msg["operation"], msg.get("params", {}))
                reply = {"result": value}
            except (KeyError, ValueError, tk.TclError) as exc:
                reply = {"error": {"code": "host_error", "message": str(exc)}}
            self.request("host.reply", dict(request_id=msg["request_id"], **reply))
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
        elif event in ("state.changed", "session.ended", "diagnostic"):
            if event == "session.ended" and msg.get("error"):
                self.status.set(f"Runtime error: {msg['error']}")
            else:
                self.status.set(str(msg.get("phase", msg.get("message", event))))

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
                    if self.closed:
                        return
                if (peer is self.runtime or peer is self.translation) and peer.error is not None and peer.incoming.empty():
                    raise peer.error
            except (KeyError, ValueError, BufferError, OSError, EOFError, tk.TclError) as exc:
                if peer is self.runtime:
                    self.stop_translation()
                    if not isinstance(exc, EOFError):
                        self.status.set(f"Runtime error: {exc}")
                    return
                self.translation_failed(exc)
        self.poll_job = self.root.after(8, self.poll)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.session and self.runtime.error is None:
                self.request("shutdown")
        finally:
            self.root.destroy()


