"""Native-style application menus for the reference Tk client."""
from datetime import datetime
import json
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .chunks import fetch
from .client import Client, KEY_WAITS
from .cli_switch import CliSwitch
from .macros import InputSequence, Macros
from .dialogs import DebugDialog, SettingsDialog, show_exit_confirmation
from .i18n import text
from .main_dialogs import TextPreview
from .main_input import MainInput
from .translation_layout import work_areas


def visible_origin(x, y, areas):
    """Preserve the game size and all usable origins, including left monitors."""
    if not any(left <= x < right - 64 and top <= y < bottom - 48
               for left, top, right, bottom in areas):
        # A monitor may have been disconnected since the settings were saved.
        # Move only the window, without rewriting emuera.config or the viewport.
        primary = next((a for a in areas if a[0] <= 0 < a[2] and a[1] <= 0 < a[3]), areas[0])
        x, y = primary[0] + 8, primary[1] + 8
    return f"+{x}+{y}"


ACTIONS = {key: text("ja", "native." + key) for key in (
    "reboot", "output_log", "title", "reload_all", "reload_folder", "reload_files", "exit"
)}
# MainWindow.Designer.cs intentionally assigns C to both log copy and reload.
FILE_KEYS = {"reboot": "R", "output_log": "S", "clipboard": "C", "title": "T",
             "reload_all": "C", "reload_folder": "F", "reload_files": "A", "exit": "X"}
WAIT_ACTIONS = ("title", "reload_all", "reload_folder", "reload_files")


def mnemonic(label, letter):
    index = label.upper().find(letter)
    if index < 0:
        index = len(label) + 1
        label += f"({letter})"
    return dict(label=label, underline=index)


class CommandMenu(tk.Menu):
    """Keep programmatic invocation by the original, unadorned command name."""

    def add_action(self, title, letter, command):
        self.add_command(**mnemonic(title, letter), command=command)
        self.commands[title] = self.index("end")

    def __init__(self, parent):
        super().__init__(parent, tearoff=False)
        self.commands = {}

    def invoke(self, index):
        return super().invoke(self.commands.get(index, index))


def confirm_exit(parent, title, message, cancel_label):
    if sys.platform != "win32":
        return show_exit_confirmation(parent, title, message, cancel_label)

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    ancestor = user32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    show = user32.MessageBoxW
    show.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    show.restype = ctypes.c_int

    # Match Emuera's OK/Cancel dialog with OK as the default and no icon.
    owner = ancestor(parent.winfo_id(), 2)  # GA_ROOT
    return show(owner, message, title, 0x0001) == 1  # MB_OKCANCEL, IDOK


class GameClient(MainInput, Client):
    def __init__(self, root, runtime, translation=None, *, game, engine=None):
        self.game = Path(game)
        self.errbacks = {}
        self.debug_window = self.settings_window = self.menubar = None
        self.menu_row = None
        self.boot_epoch = None
        self.geometry_pending = True
        self.viewport_request = None
        self.state_info = {}
        self.available_actions = {}
        self.exiting = False
        self.phase = "starting"
        self.end_reason = None
        self.debug_visible = False
        self.macros = Macros(self.game)
        self.sequence = InputSequence(self)
        self.allow_macros = True
        self.context = None
        super().__init__(root, runtime, translation, engine=engine)
        self.cli_switch = CliSwitch(self)
        self.install_input()

    def destroyed(self, event):
        if event.widget == self.root:
            self.sequence.stop()
            self.status.trace_remove("write", self.status_trace)
            if self.feedback_job is not None:
                self.root.after_cancel(self.feedback_job)
        super().destroyed(event)

    def show_details(self, content):
        TextPreview(self, "message.details", content)

    def rpc(self, method, params=None, callback=None, error=None):
        self.request(method, params, callback)
        if error:
            self.errbacks[str(self.next_id)] = error

    def add_runtime_menu(self):
        super().add_runtime_menu()
        self.update_menu()

    def install_menubar(self, bar):
        if self.menu_row is None:
            self.menu_row = ttk.Frame(self.root)
            self.menu_row.grid(row=0, column=0, sticky="ew")
            self.version_label = ttk.Label(self.menu_row, anchor="e", padding=(4, 0))
            self.version_label.pack(side="right", anchor="n")
            self.menu_buttons = ttk.Frame(self.menu_row)
            self.menu_buttons.pack(side="left", fill="x", expand=True)
            self.menu_buttons.bind("<Configure>", self.reflow_menu_buttons)
            # A menu strip has no drop-down arrows between neighbouring titles.
            style = ttk.Style(self.root)
            style.layout("Bar.TMenubutton", [("Menubutton.border", {"sticky": "nswe", "children": [
                ("Menubutton.padding", {"sticky": "nswe", "children": [
                    ("Menubutton.label", {"sticky": "nswe"})]})]})])
            style.configure("Bar.TMenubutton", padding=(6, 3))
        self.refresh_menu_buttons(bar)

    def refresh_menu_buttons(self, bar):
        for child in self.menu_buttons.winfo_children():
            child.destroy()
        buttons = []
        self.access_buttons = {}
        access = {self.ui_text(key): key[0].upper() for key in ("file", "debug", "help")}
        for index in range(bar.index("end") + 1):
            label = bar.entrycget(index, "label")
            letter = access.get(label)
            display = mnemonic(label, letter) if letter else dict(label=label, underline=-1)
            button = ttk.Menubutton(self.menu_buttons, text=display["label"], underline=display["underline"],
                                    menu=bar.entrycget(index, "menu"), direction="below",
                                    style="Bar.TMenubutton", takefocus=True)
            if letter:
                self.access_buttons[letter.lower()] = button
            button.bind("<Return>", lambda e: e.widget.event_generate("<<Invoke>>"))
            button.bind("<Down>", lambda e: e.widget.event_generate("<<Invoke>>"))
            button.bind("<Escape>", lambda e: self.entry.focus_set())
            buttons.append(button)
        for index, button in enumerate(buttons):
            button.bind("<Left>", lambda e, other=buttons[index - 1]: other.focus_set())
            button.bind("<Right>", lambda e, other=buttons[(index + 1) % len(buttons)]: other.focus_set())
        self.reflow_menu_buttons()

    def reflow_menu_buttons(self, _event=None):
        """Keep every menu reachable when the host theme requests wider buttons."""
        available = max(1, self.menu_buttons.winfo_width())
        row = column = used = 0
        for button in self.menu_buttons.winfo_children():
            needed = button.winfo_reqwidth()
            if used and used + needed > available:
                row += 1
                column = used = 0
            current = button.grid_info()
            if (current.get("row"), current.get("column")) != (row, column):
                button.grid(row=row, column=column, sticky="w")
            column += 1
            used += needed

    def focus_menu(self, event):
        # Preserve F10 as an in-game macro key. The menu buttons are in the Tab order.
        if not self.allow_macros and self.menu_row.winfo_ismapped():
            self.menu_buttons.winfo_children()[0].focus_set()
            return "break"

    def add_compatible_menus(self, bar):
        self.file_menu = CommandMenu(bar)
        bar.add_cascade(label=self.ui_text("file"), menu=self.file_menu)
        for action, letter in FILE_KEYS.items():
            command = self.copy_log if action == "clipboard" else lambda a=action: self.action(a)
            self.file_menu.add_action(self.ui_text("native." + action), letter, command)
        self.debug_menu = tk.Menu(bar, tearoff=False)
        self.debug_menu.add_command(label=self.ui_text("native.debug_open"),
                                    accelerator="Ctrl+D", command=self.open_debug)
        self.debug_menu.add_command(label=self.ui_text("native.debug_refresh"),
                                    accelerator="Ctrl+R", command=self.refresh_debug)
        self.debug_visible = False
        self.help_menu = CommandMenu(bar)
        self.help_menu.add_action(self.ui_text("native.settings"), "C", self.settings)
        bar.add_cascade(label=self.ui_text("help"), menu=self.help_menu)

    def set_ui_language(self, language):
        """Rebuild native menus and update already-open P3-owned dialogs."""
        if language == self.ui_language:
            return
        super().set_ui_language(language)
        if self.ui_language != language:
            return
        self.diagnostics.set_language(language)
        for window in self.root.winfo_children():
            if isinstance(window, TextPreview):
                window.set_language(language)
        for window in (self.settings_window, self.debug_window):
            if window is not None and window.winfo_exists():
                set_language = getattr(window, "set_language", None)
                if set_language is not None:
                    set_language(language)
        self.update_menu()

    def handle(self, msg):
        new_epoch = self.epoch is not None and int(msg.get("epoch", self.epoch)) > int(self.epoch)
        if new_epoch:
            self.sequence.stop()
            self.errbacks.clear()
            self.available_actions.clear()
            self.end_reason = None
            if msg.get("reason") == "reboot":
                self.geometry_pending = True
                self.viewport_request = None
                if self.save_macros():
                    self.macros = Macros(self.game)
                self.dismiss_dialogs()
        rid = str(msg.get("id"))
        handler = self.errbacks.pop(rid,None) if "ok" in msg else None
        super().handle(msg)
        self.cli_switch.observe(msg)
        if self.closed or msg.get("epoch") != self.epoch:
            return
        self.sequence.event(msg)
        if handler and msg.get("ok") is False:
            handler(msg["error"]["message"])
        event = msg.get("event")
        if new_epoch:
            if msg.get("reason") == "reboot":
                self.entry_text.set("")
                self.input_history[:] = [None] * len(self.input_history)
                self.history_index = self.last_history_index = len(self.input_history)
                self.single_submitted = None
                self.one_prefix = ""
                self.composing = False
        if event in ("input.requested", "state.changed", "session.ended"):
            # Keep the wire phase for callers, but never show internal kind names.
            self.status_slot.place_forget()
        if event == "state.changed":
            self.phase = msg["phase"]
            self.update_menu()
        elif event == "app.state":
            self.state_info = msg
            self.root.title(msg["caption"] or msg.get("engine") or "PyEmuera")
            self.update_menu()
            if self.boot_epoch != self.epoch:
                self.boot_epoch = self.epoch
                self.rpc("config.describe", {}, self.apply_geometry, self.geometry_unavailable)
                if msg["debug"]:
                    self.rpc("debug.describe", {}, lambda s:self.show_debug(s) if s["open"] else None)
        elif event in ("input.requested","input.accepted","input.expired","session.ended"):
            if event in ("input.accepted", "input.expired") and self.input:
                return  # A late event for a different wait must not disable this one.
            self.available_actions.clear()
            if event == "session.ended":
                self.end_reason = msg.get("reason")
                self.input = None
                self.phase = msg["phase"]
            else:
                self.phase = "input" if self.input else "running"
            self.update_menu()
            if event == "input.requested":
                wait = self.input
                self.rpc("app.actions", {}, lambda data: self.enable_actions(data) if self.input is wait else None)
                self.refresh_debug()
            if event == "session.ended" and self.exiting:
                self.close()
        elif event == "app.result" and msg["action"] == "exit":
            self.exiting = True
        elif event == "app.result" and msg["action"] == "system_command":
            if msg["result"].get("open") == "config":
                self.settings()
        elif event == "debug.state" and msg["action"] == "open":
            self.show_debug(msg)

    def dismiss_dialogs(self):
        for attr in ("settings_window","debug_window"):
            window = getattr(self, attr)
            if window and window.winfo_exists():
                window.destroy()
            setattr(self, attr, None)

    def update_menu(self):
        if not self.menubar:
            return
        info = self.state_info
        if info.get("menu_visible", True):
            self.menu_row.grid()
        else:
            self.menu_row.grid_remove()
        debug = bool(info.get("debug"))
        if debug != self.debug_visible:
            if debug:
                self.menubar.insert_cascade(1, label=self.ui_text("debug"), menu=self.debug_menu)
            else:
                self.menubar.delete(1)
            self.debug_visible = debug
            self.refresh_menu_buttons(self.menubar)
        self.version_label.configure(text=f"{info.get('engine', 'PyEmuera')} {info.get('version', '')}".strip())
        for index, action in enumerate(FILE_KEYS):
            reason = self.action_blocked(action)
            self.file_menu.entryconfigure(index, state="disabled" if reason else "normal",
                                          accelerator=self.ui_text(reason) if reason else "")
        self.help_menu.entryconfigure(0, state="normal" if info else "disabled")

    def action_blocked(self, action):
        if action == "exit" and not self.state_info:
            return None  # A load failure can leave the runtime without a VM.
        if action == "title" and self.end_reason in ("analysis_complete", "game_error"):
            return "native.analysis" if self.end_reason == "analysis_complete" else "native.error_title"
        if action in WAIT_ACTIONS and not self.input:
            return "native.busy" if self.phase == "running" else "native.unavailable"
        if not self.state_info or self.available_actions.get(action) is False:
            return "native.unavailable"
        return None

    def enable_actions(self, result):
        self.available_actions = {item["action"]: item["enabled"] for item in result["actions"]}
        self.update_menu()

    def apply_geometry(self, result):
        cfg = {i["key"]: i["active"] for i in result["items"]}
        self.allow_macros = cfg["UseKeyMacro"]
        self.configure_input(cfg)
        self.set_display_size(cfg["WindowX"], max(1, cfg["WindowY"]-cfg["LineHeight"]))
        self.root.resizable(False,cfg["SizableWindow"])
        self.root.geometry("")
        if cfg["SetWindowPos"]:
            self.root.geometry(visible_origin(cfg["WindowPosX"], cfg["WindowPosY"], work_areas(self.root)))
        if cfg["SizableWindow"] and cfg["WindowMaximixed"]:
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                self.root.attributes("-zoomed", True)
            else:
                self.root.state("zoomed")
        self.finish_geometry()

    def geometry_unavailable(self, message):
        self.status.set(message)
        self.finish_geometry()

    def finish_geometry(self):
        self.root.update_idletasks()
        self.geometry_pending = False
        if self.viewport_request is not None:
            request, self.viewport_request = self.viewport_request, None
            self.reply_host_request(request)
        self.viewport_changed()

    def send_viewport(self):
        if self.geometry_pending:
            # The temporary Tk layout can exist before config.describe completes.
            self.viewport_job = None
            return
        super().send_viewport()

    def reply_host_request(self, msg):
        if msg["operation"] == "viewport" and self.geometry_pending:
            self.viewport_request = msg
            return
        super().reply_host_request(msg)

    def action(self, action):
        if not self.attached or self.action_blocked(action):
            return
        epoch, wait = self.epoch, self.input
        params = {"action": action}
        caption = ("native.caption." if action in ("title", "reload_all") else "native.") + action
        title = self.ui_text(caption)
        if action in ("exit", "reboot", "title", "reload_all"):
            if not confirm_exit(self.root, title, self.ui_text("native.confirm." + action),
                                self.ui_text("native.cancel")):
                return
            if action == "exit" and not self.state_info:
                self.close()
                return
        elif action == "reload_files":
            paths = filedialog.askopenfilenames(parent=self.root, initialdir=self.game / "ERB",
                                                title=title, filetypes=[(self.ui_text("native.erb_files"),
                                                                         ("*.erb", "*.ERB"))])
            if not paths:
                return
            for name in paths:
                path = Path(name)
                if not path.is_file():
                    messagebox.showerror("File Not Found", self.ui_text("native.not_found"), parent=self.root)
                    return
                if path.suffix.lower() != ".erb":
                    messagebox.showerror(self.ui_text("native.format_title"), self.ui_text("native.format_error"),
                                         parent=self.root)
                    return
            params["paths"] = list(paths)
        elif action == "reload_folder":
            path = filedialog.askdirectory(parent=self.root, initialdir=self.game / "ERB", mustexist=True, title=title)
            if not path:
                return
            params["directory"] = path
        elif action == "output_log":
            path = filedialog.asksaveasfilename(parent=self.root, initialdir=self.game, defaultextension=".log",
                                                initialfile=datetime.now().strftime("%Y%m%d-%H%M%S.log"), title=title,
                                                filetypes=[(self.ui_text("native.log_files"), "*.log")])
            if not path:
                return
            params["path"] = path
        # Native file dialogs run a nested event loop. The original timed
        # wait or even the entire runtime epoch may have finished by now.
        if self.closed or epoch != self.epoch or (action in WAIT_ACTIONS and wait is not self.input):
            return
        if self.action_blocked(action):
            return

        def failed(message):
            key = ("native.log_error" if action == "output_log" else
                   "native.reload_error" if action.startswith("reload_") else "native.unavailable")
            self.status.set(self.ui_text(key) + "\n" + message)

        self.rpc("app.invoke", params, error=failed)

    def copy_log(self):
        lines = []
        def receive(page):
            if "lines" not in page:
                fetch(self.request,"display.history",{"snapshot_id":page["snapshot_id"],"cursor":page["cursor"]},
                      8*1024*1024,lambda data:receive(json.loads(data)))
                return
            lines.extend(page["lines"])
            if page["has_more"]:
                self.rpc("display.history", {"snapshot_id":page["snapshot_id"],"cursor":page["next_cursor"]}, receive)
                return
            TextPreview(self, "native.clipboard", "\n".join(lines))
        self.rpc("display.history", {}, receive)

    def save_macros(self):
        if self.allow_macros:
            try:
                self.macros.save()
            except OSError as exc:
                self.status.set(self.ui_text("input.macro_error") + "\n" + str(exc))
                return False
        return True

    def close(self):
        if not self.closed:
            self.save_macros()
            super().close()

    def settings(self, scope="main"):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        parent = self.debug_window if scope == "debug" else self.root
        def loaded(data):
            if not parent or not parent.winfo_exists() or (self.settings_window and self.settings_window.winfo_exists()):
                return
            top = scope == "debug" and bool(parent.attributes("-topmost"))
            if top:
                parent.attributes("-topmost",False)
            def finished():
                self.settings_window = None
                if parent.winfo_exists():
                    if top:
                        parent.attributes("-topmost",True)
                    parent.focus_set()
            self.settings_window = SettingsDialog(self,parent,scope,data["items"],finished)
        self.rpc("config.describe", {"scope":scope}, loaded)

    def open_debug(self):
        self.rpc("debug.invoke", {"action":"open"}, self.show_debug)

    def show_debug(self, state):
        if self.debug_window and self.debug_window.winfo_exists():
            self.debug_window.lift()
        else:
            self.debug_window = DebugDialog(self,state)
            window = self.debug_window
            def size(result):
                if not window.winfo_exists():
                    return
                cfg = {item["key"]:item["active"] for item in result["items"]}
                window.minsize(320,240)
                geometry = f"{max(320,cfg['DebugWindowWidth'])}x{max(240,cfg['DebugWindowHeight'])}"
                if cfg["DebugSetWindowPos"]:
                    geometry += visible_origin(cfg["DebugWindowPosX"], cfg["DebugWindowPosY"], work_areas(window))
                window.geometry(geometry)
            self.rpc("config.describe",{"scope":"debug"},size)

    def refresh_debug(self):
        if self.debug_window and self.debug_window.winfo_exists():
            self.debug_window.refresh()

    def entry_key_action(self, symbol, kind):
        # Client.key still publishes down/up, but a cancellation must not consume the wait.
        if self.sequence.parts is not None:
            return self.sequence.stop if symbol == "Escape" else lambda: None
        if symbol == "Escape" and kind and kind not in KEY_WAITS and self.entry_text.get():
            return lambda: self.submit(key_skip=True)
        return None

    def submit(self, event=None, value=None, *, key_skip=False):
        if self.sequence.parts is not None:
            return "break"
        if value is None and self.input and self.entry.get().startswith("@") and len(self.entry.get()) > 1:
            if "one_" not in self.input["kind"] and self.input["kind"] != "mousekey":
                if self.available_actions.get("system_command") is False:
                    self.status.set(self.ui_text("native.unavailable"))
                    return "break"
                wait, command = self.input, self.entry.get()

                def clear_command(_):
                    if self.input is wait and self.entry.get() == command:
                        self.entry.delete(0, "end")

                self.rpc("app.invoke", {"action": "system_command", "command": command,
                                        "input_id": wait["input_id"]}, clear_command)
                return "break"
        if value is None and self.input and self.input["kind"] != "mousekey":
            text = self.entry_text.get()
            if "one_" in self.input["kind"]:
                if self.single_submitted is self.input:
                    return "break"
                text = text[len(self.one_prefix):]
            if key_skip or any(token in text for token in ("(", "\\n", "\\e", "\n", "\r")):
                return self.sequence.start(text, key_skip)
        return super().submit(event,value)
