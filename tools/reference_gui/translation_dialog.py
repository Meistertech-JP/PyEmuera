"""Translation configuration for the reference client, using the public JSONL service."""
from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import credentials
from .translation_labels import error_text, label
from .translation_profiles import (ENGINES, FORMATS, engine_for, form_for, key_name, read_profile,
                                   template, write_profile)
from .wire import Pipe, child_environment, credential_provider, engine_command


def open_translation_settings(client, language="ja", engine=None):
    current = getattr(client, "translation_dialog_window", None)
    if current and current.winfo_exists():
        if current.language == language:
            if engine:
                current.select_engine(engine)
            current.lift()
            return current
        current.destroy()
    window = TranslationDialog(client, language, engine)
    client.translation_dialog_window = window
    return window


class TranslationDialog(tk.Toplevel):
    def __init__(self, client, language, engine):
        super().__init__(client.root)
        from .ui_settings import settings_directory

        self.client = client
        self.language = language
        self.path = settings_directory() / "translation.json"
        self.title(self.t("title"))
        self.transient(client.root)
        self.resizable(True, False)
        self.peer = self.timer = None
        self.revision = 0
        self.loading = False
        self.bind("<Destroy>", self.destroyed, add=True)
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        self.fields = {}
        self.rows = {}
        self.buttons = {}
        for row, name in enumerate(("engine", "variant", "source", "target", "url", "model", "prompt", "auth")):
            caption = ttk.Label(outer, text=self.t(name))
            caption.grid(row=row, column=0, sticky="w", padx=(0, 12), pady=3)
            var = tk.StringVar(self)
            widget_type = ttk.Entry if name in ("url", "prompt") else ttk.Combobox
            widget = widget_type(outer, textvariable=var, width=34)
            if name in ("engine", "variant", "auth"):
                widget.configure(state="readonly")
            widget.grid(row=row, column=1, sticky="ew", pady=3)
            self.fields[name] = var
            self.rows[name] = (caption, widget)
        self.rows["engine"][1].configure(values=[self.t(k) for k in ENGINES])
        self.rows["engine"][1].bind("<<ComboboxSelected>>", lambda _: self.select_engine(
            ENGINES[self.rows["engine"][1].current()]))
        self.rows["variant"][1].bind("<<ComboboxSelected>>", self.change_format)
        self.secret = tk.StringVar(self)
        self.password = ttk.Entry(outer, show="*", width=30, textvariable=self.secret)
        self.password.grid(row=8, column=1, sticky="ew", pady=2)
        self.credential_name = tk.StringVar(self)
        ttk.Label(outer, textvariable=self.credential_name).grid(row=9, column=1, sticky="w")
        self.lms = tk.BooleanVar(self)
        self.lms_check = ttk.Checkbutton(outer, text=self.t("start"), variable=self.lms)
        self.lms_check.grid(row=10, columnspan=2, sticky="w", pady=3)
        self.status = tk.StringVar(self)
        ttk.Label(outer, textvariable=self.status, wraplength=530).grid(row=11, columnspan=2, sticky="w", pady=5)
        for row, actions in enumerate((("probe", "enable", "disable"), ("import", "export", "save", "close")), 12):
            frame = ttk.Frame(outer)
            frame.grid(row=row, columnspan=2, sticky="w", pady=2)
            for action in actions:
                button = ttk.Button(frame, text=self.t(action), command=lambda a=action: self.action(a))
                button.pack(side="left", padx=(0, 4))
                self.buttons[action] = button
        for name in ("url", "model", "source", "target", "prompt", "auth"):
            self.fields[name].trace_add("write", lambda *_, field=name: self.changed(field))
        self.lms.trace_add("write", lambda *_: self.changed("lms"))
        self.secret.trace_add("write", lambda *_: self.changed("secret"))
        self.bind("<<PyEmueraLanguageChanged>>", self.localize)
        self.select_engine(engine or "deepl_free")
        if not engine:
            draft = getattr(client, "translation_draft", None)
            if draft:
                self.set_profile(*draft)
            elif self.path.is_file():
                try:
                    saved = read_profile(self.path)
                    profile = saved["profile"]
                    if saved["engine"] == "plamo" and isinstance(profile, dict):
                        preset = template("plamo", "raw3")
                        fields = ("id", "transport", "prompt_profile", "model", "base_url")
                        if profile.get("max_tokens") == 192 and all(profile.get(key) == preset[key] for key in fields):
                            profile = dict(profile, max_tokens=preset["max_tokens"])
                    self.validate_import(profile, saved["engine"])
                except (OSError, ValueError, TypeError, KeyError):
                    self.status.set(self.t("restore_error"))

    def t(self, key):
        return label(self.language, key)

    def value(self, name):
        return self.fields[name].get()

    def select_engine(self, engine):
        self.set_profile(engine, template(engine))

    def localize(self, _):
        mode = self.mode()
        self.loading = True
        try:
            self.language = self.client.ui_language
            self.title(self.t("title"))
            for field, (caption, widget) in self.rows.items():
                key = "format" if field == "variant" and self.engine != "plamo" else field
                caption.configure(text=self.t(key))
            for field, keys, selected in (("engine", ENGINES, self.engine), ("variant", self.formats, self.form),
                                          ("auth", self.modes, mode)):
                self.rows[field][1].configure(values=[self.t(k) for k in keys])
                self.fields[field].set(self.t(selected))
            for action, button in self.buttons.items():
                button.configure(text=self.t(action))
            self.lms_check.configure(text=self.t("start"))
        finally:
            self.loading = False
        self.changed("language")

    def set_profile(self, engine, data):
        self.loading = True
        try:
            self.engine = engine
            self.base = dict(data)
            self.form = form_for(data)
            self.fields["engine"].set(self.t(engine))
            self.formats = ("raw2", "raw3") if engine == "plamo" else tuple(FORMATS)
            self.rows["variant"][1].configure(values=[self.t(k) for k in self.formats])
            self.fields["variant"].set(self.t(self.form))
            for key, field, default in (("source_lang", "source", "ja"), ("target_lang", "target", "en"),
                                        ("base_url", "url", ""), ("model", "model", ""),
                                        ("system_prompt", "prompt", "")):
                self.fields[field].set(data.get(key, default))
            self.lms.set(data.get("lms_start", False))
            deepl = data["transport"] == "deepl"
            self.rows["variant"][0].configure(text=self.t("variant" if engine == "plamo" else "format"))
            self.rows["model"][1].configure(values=())
            langs = tuple(dict.fromkeys(("ja", "en", *dict(data.get("language_names", ())), self.value("source"),
                                        self.value("target"))))
            for field in ("source", "target"):
                self.rows[field][1].configure(values=langs, state="readonly" if self.form == "raw2" else "normal")
            self.rows["url"][1].configure(state="readonly" if engine in ("deepl_free", "deepl_pro", "openai") else "normal")
            for field, show in (("variant", engine in ("plamo", "compatible")), ("model", not deepl),
                                ("prompt", data["transport"] == "openai_chat")):
                for widget in self.rows[field]:
                    widget.grid() if show else widget.grid_remove()
            if data["transport"] == "openai_completions":
                self.lms_check.grid()
            else:
                self.lms_check.grid_remove()
            self.reset_auth()
        finally:
            self.loading = False
        self.changed("engine")

    def change_format(self, _):
        form = self.formats[self.rows["variant"][1].current()]
        if form == self.form:
            return
        data = template(self.engine, form)
        data.update(base_url=self.value("url"), source_lang=self.value("source"), target_lang=self.value("target"))
        self.set_profile(self.engine, data)

    def reset_auth(self):
        profile = dict(self.base, base_url=self.value("url"))
        if self.value("url") != self.base["base_url"]:
            profile.pop("api_key_env", None)
        self.password.configure(state="normal")
        self.password.delete(0, "end")
        try:
            official = credential_provider(profile)
            self.key_var = key_name(profile)
        except ValueError:
            official = None
            self.key_var = None
        required = bool(official or profile["transport"] == "deepl")
        modes = ([] if required else ["none"]) + ["keep", "once"]
        if self.key_var and credentials.can_persist(self.key_var) and credentials.credential_store() is not None:
            modes.append("store")
        self.modes = modes
        self.rows["auth"][1].configure(values=[self.t(k) for k in modes])
        mode = "keep" if required or profile.get("api_key_env") else "none"
        self.fields["auth"].set(self.t(mode))
        self.credential_name.set((self.key_var or "") if mode != "none" else "")
        self.password.configure(state="disabled")

    def mode(self):
        return self.modes[self.rows["auth"][1].current()]

    def changed(self, field):
        if self.loading:
            return
        self.revision += 1
        self.status.set("")
        if field == "url":
            self.reset_auth()
            self.rows["model"][1].configure(values=())
        if field == "auth":
            self.password.configure(state="normal" if self.mode() in ("once", "store") else "disabled")
            self.credential_name.set((self.key_var or "") if self.mode() != "none" else "")
        self.buttons["disable"].configure(state="normal" if self.client.translation else "disabled")

    def profile(self, action):
        data = dict(self.base, base_url=self.value("url"), source_lang=self.value("source"),
                    target_lang=self.value("target"))
        data.pop("api_key_env", None)
        if data["transport"] != "deepl":
            # The probe can list models before the user has chosen one.
            data["model"] = self.value("model") or ("__list_models__" if action == "probe" else "")
        if data["transport"] == "openai_chat":
            if self.value("prompt"):
                data["system_prompt"] = self.value("prompt")
            else:
                data.pop("system_prompt", None)
        if data["transport"] == "openai_completions" and ("lms_start" in data or self.lms.get()):
            data["lms_start"] = self.lms.get()
        if self.mode() != "none":
            data["api_key_env"] = self.key_var
        key_name(data)
        return data

    def choose_secret(self, profile, *, save):
        mode = self.mode()
        if mode == "none":
            return None
        keys = credentials._Keys(key_name(profile), os.environ.get, credentials.credential_store())
        if mode == "store" and save and keys.current()[1] is None:
            message = "first_store_windows" if os.name == "nt" else "first_store_file"
            if not messagebox.askyesno(self.t("auth"), self.t(message), parent=self, default=messagebox.NO):
                return None
        if mode == "store":
            mode = "save" if save else "once"
        return keys.select(mode, self.password.get(),
                           lambda: messagebox.askyesno(self.t("auth"), self.t("replace"),
                                                      parent=self, default=messagebox.NO))

    def action(self, action):
        if action == "close":
            self.destroy()
            return
        if action == "disable":
            self.changed("engine")
            self.client.stop_translation()
            self.buttons["disable"].configure(state="disabled")
            self.status.set(self.t("disabled"))
            return
        if self.peer:
            return
        try:
            if action == "import":
                path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json")])
                if path:
                    self.validate_import(read_profile(path))
                return
            profile = self.profile(action)
            path = self.path
            if action == "export":
                path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", filetypes=[("JSON", "*.json")])
                if not path:
                    return
            self.request(profile, lambda *_: self.apply(action, profile, path))
        except (KeyError, TypeError, ValueError, RecursionError):
            self.status.set(error_text(self.language, "invalid_profile"))
        except OSError:
            self.status.set(self.t("file_error"))

    def validate_import(self, profile, engine=None):
        key_name(profile)
        def loaded(*_):
            self.set_profile(engine if engine in ENGINES else engine_for(profile), profile)
            self.status.set(self.t("imported"))
        self.request(profile, loaded)

    def apply(self, action, profile, path):
        secret = None
        if action in ("probe", "enable") or (action == "save" and self.mode() == "store"):
            try:
                secret = self.choose_secret(profile, save=action == "save")
            except (ValueError, OSError):
                self.status.set(error_text(self.language, "auth"))
                return
            if secret is None and self.mode() != "none":
                self.status.set("")
                return
        if action in ("export", "save"):
            data = profile if action == "export" else {"engine": self.engine, "profile": profile}
            try:
                write_profile(path, data)
            except OSError:
                self.status.set(self.t("file_error"))
                return
            if action == "save":
                self.client.translation_draft = self.engine, profile
            self.status.set(self.t("saved" if action == "save" else "exported"))
            return
        env = child_environment(*self.client.translation_credential_names, *([self.key_var] if self.key_var else []))
        if secret is not None:
            env[profile["api_key_env"]] = secret
        if action == "probe":
            self.request(profile, self.probed, env=env, probe=True)
        elif action == "enable":
            def enabled(peer, result):
                self.peer = None  # Ownership passes to the game client after configure succeeds.
                self.client.stop_translation()
                self.client.translation = peer
                self.client.translation_generation = result["profile_generation"]
                self.client.translation_enabled = True
                if name := profile.get("api_key_env"):
                    self.client.translation_credential_names.add(name.upper())
                self.client.translation_draft = self.engine, profile
                self.client.update_translation_pane()
                self.client.observe_translation()
                self.buttons["disable"].configure(state="normal")
                self.status.set(self.t("enabled"))
            self.request(profile, enabled, env=env, adopt=True)

    def probed(self, peer, result):
        if "models" in result:
            self.rows["model"][1].configure(values=result["models"])
        if result.get("error"):
            message = error_text(self.language, result["error"])
        elif "source_languages" in result:
            valid = True
            for field, key in (("source", "source_languages"), ("target", "target_languages")):
                languages = result[key]
                self.rows[field][1].configure(values=languages)
                valid &= self.value(field).lower() in {v.lower() for v in languages}
            message = self.t("languages" if valid else "lang_unavailable")
        else:
            message = self.t("connected" if result.get("model_available") else "missing")
        running = result.get("lms_server_running")
        if isinstance(running, bool):
            message += " " + self.t("server_on" if running else "server_off")
        self.status.set(message)

    def request(self, profile, callback, *, env=None, probe=False, adopt=False):
        revision = self.revision
        self.status.set(self.t("checking"))
        try:
            peer = self.peer = Pipe(engine_command(self.client.engine) + ["--translation-jsonl"],
                                    env=child_environment() if env is None else env)
            peer.send({"id": "configure", "method": "configure", "params": {"profile": profile}})
        except (ValueError, BufferError, OSError):
            self.release()
            self.status.set(error_text(self.language, "connection"))
            return
        deadline = time.monotonic() + (profile.get("max_job_seconds", 90) if probe else 0) + 10

        def poll():
            self.timer = None
            if revision != self.revision or self.peer is not peer:
                if self.peer is peer:
                    self.release()
                return
            try:
                while True:
                    msg = peer.incoming.get_nowait()
                    if msg.get("type") == "hello":
                        continue
                    if not msg.get("ok"):
                        self.release()
                        self.status.set(error_text(self.language, msg.get("error", {}).get("code")))
                        return
                    if probe and msg["id"] == "configure":
                        peer.send({"id": "probe", "method": "probe", "params": {"include_models": True}})
                        continue
                    if not adopt:
                        self.release()
                    callback(peer, msg["result"])
                    return
            except queue.Empty:
                pass
            except (ValueError, BufferError, KeyError, TypeError, OSError):
                self.release()
                self.status.set(error_text(self.language, "invalid_profile"))
                return
            if time.monotonic() > deadline or peer.error:
                self.release()
                self.status.set(error_text(self.language, "timeout" if not peer.error else "connection"))
                return
            self.timer = self.after(16, poll)
        self.timer = self.after(1, poll)

    def release(self):
        peer, self.peer = self.peer, None
        if peer:
            try:
                peer.send({"id": "shutdown", "method": "shutdown", "params": {}})
            except (ValueError, BufferError, OSError):
                pass
            threading.Thread(target=peer.close, daemon=True).start()

    def destroyed(self, event):
        if event.widget is self:
            if self.timer:
                self.after_cancel(self.timer)
            self.release()
            self.client.translation_dialog_window = None
