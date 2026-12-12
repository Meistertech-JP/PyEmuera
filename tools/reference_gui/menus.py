"""Native-style application menus for the reference Tk client."""
import json
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .chunks import fetch
from .client import Client
from .macros import Macros
from .dialogs import DebugDialog, SettingsDialog, show_copyable_text, show_exit_confirmation
from .i18n import text


ACTIONS = {key: text("ja", "native." + key) for key in (
    "reboot", "output_log", "title", "reload_all", "reload_folder", "reload_files", "exit"
)}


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


class GameClient(Client):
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
        self.macros = Macros(self.game)
        self.allow_macros = True
        self.context = None
        super().__init__(root, runtime, translation, engine=engine)
        self.entry.bind("<Button-3>", self.edit_menu)
        for i in range(12):
            self.root.bind(f"<F{i+1}>", lambda e,n=i:self.macro(n,False))
            self.root.bind(f"<Shift-F{i+1}>", lambda e,n=i:self.macro(n,True))
        self.root.bind("<F10>", self.focus_menu, add=True)
        for i in range(10):
            self.root.bind(f"<Control-Key-{i}>",lambda e,n=i:self.macro_group(n))
        self.root.protocol("WM_DELETE_WINDOW", self.close)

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
            if sys.platform != "win32":
                self.menu_buttons.bind("<Configure>", self.reflow_menu_buttons)
        self.refresh_menu_buttons(bar)

    def refresh_menu_buttons(self, bar):
        for child in self.menu_buttons.winfo_children():
            child.destroy()
        buttons = []
        for index in range(bar.index("end") + 1):
            button = ttk.Menubutton(self.menu_buttons, text=bar.entrycget(index, "label"),
                                    menu=bar.entrycget(index, "menu"), direction="below", takefocus=True)
            if sys.platform == "win32":
                button.pack(side="left")
            button.bind("<Return>", lambda e: e.widget.event_generate("<<Invoke>>"))
            button.bind("<Down>", lambda e: e.widget.event_generate("<<Invoke>>"))
            button.bind("<Escape>", lambda e: self.entry.focus_set())
            buttons.append(button)
        for index, button in enumerate(buttons):
            button.bind("<Left>", lambda e, other=buttons[index - 1]: other.focus_set())
            button.bind("<Right>", lambda e, other=buttons[(index + 1) % len(buttons)]: other.focus_set())
        if sys.platform != "win32":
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
        self.file_menu = tk.Menu(bar, tearoff=False)
        bar.add_cascade(label=self.ui_text("file"), menu=self.file_menu)
        for action in ACTIONS:
            label = self.ui_text("native." + action)
            self.file_menu.add_command(label=label, command=lambda a=action:self.action(a))
        self.file_menu.insert_command(2, label=self.ui_text("native.clipboard"), command=self.copy_log)
        self.debug_menu = tk.Menu(bar, tearoff=False)
        self.debug_menu.add_command(label=self.ui_text("native.debug_open"), command=self.open_debug)
        self.debug_menu.add_command(label=self.ui_text("native.debug_refresh"), command=self.refresh_debug)
        self.debug_visible = False
        self.help_menu = tk.Menu(bar, tearoff=False)
        self.help_menu.add_command(label=self.ui_text("native.settings"), command=self.settings)
        bar.add_cascade(label=self.ui_text("help"), menu=self.help_menu)

    def handle(self, msg):
        new_epoch = self.epoch is not None and int(msg.get("epoch", self.epoch)) > int(self.epoch)
        if new_epoch:
            self.errbacks.clear()
            self.available_actions.clear()
            if msg.get("reason") == "reboot":
                self.geometry_pending = True
                self.viewport_request = None
                if self.allow_macros:
                    self.macros.save()
                self.macros = Macros(self.game)
                self.dismiss_dialogs()
        rid = str(msg.get("id"))
        handler = self.errbacks.pop(rid,None) if "ok" in msg else None
        super().handle(msg)
        if not self.root.winfo_exists() or msg.get("epoch") != self.epoch:
            return
        if handler and msg.get("ok") is False:
            handler(msg["error"]["message"])
        event = msg.get("event")
        if event == "app.state":
            self.state_info = msg
            self.root.title(msg["caption"])
            self.update_menu()
            if self.boot_epoch != self.epoch:
                self.boot_epoch = self.epoch
                self.rpc("config.describe", {}, self.apply_geometry, self.geometry_unavailable)
                if msg["debug"]:
                    self.rpc("debug.describe", {}, lambda s:self.show_debug(s) if s["open"] else None)
        elif event in ("input.requested","input.accepted","input.expired","session.ended"):
            self.available_actions.clear()
            self.update_menu()
            if event == "input.requested":
                self.rpc("app.actions", {}, self.enable_actions)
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
        for action in ACTIONS:
            default = bool(self.input) or action not in ("title","reload_all","reload_folder","reload_files")
            enabled = self.available_actions.get(action, default)
            self.file_menu.entryconfigure(self.ui_text("native." + action), state="normal" if enabled else "disabled")

    def enable_actions(self, result):
        self.available_actions = {item["action"]: item["enabled"] for item in result["actions"]}
        self.update_menu()

    def apply_geometry(self, result):
        cfg = {i["key"]: i["active"] for i in result["items"]}
        self.allow_macros = cfg["UseKeyMacro"]
        self.set_display_size(cfg["WindowX"], max(1, cfg["WindowY"]-cfg["LineHeight"]))
        self.root.resizable(False,cfg["SizableWindow"])
        self.root.geometry("")
        if cfg["SetWindowPos"]:
            self.root.geometry(f"+{cfg['WindowPosX']}+{cfg['WindowPosY']}")
        if cfg["WindowMaximixed"]:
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
        if not self.attached:
            return
        params = {"action":action}
        if action == "exit":
            if not confirm_exit(self.root, self.ui_text("native.exit"), self.ui_text("native.confirm.exit"),
                                self.ui_text("native.cancel")):
                return
        elif action in ("reboot","title","reload_all"):
            if not messagebox.askokcancel(self.ui_text("native." + action), self.ui_text("native.confirm." + action), parent=self.root):
                return
        elif action == "reload_files":
            paths = filedialog.askopenfilenames(parent=self.root, initialdir=self.game/"ERB",
                                                filetypes=[("ERB","*.erb")])
            if not paths:
                return
            params["paths"] = list(paths)
        elif action == "reload_folder":
            path = filedialog.askdirectory(parent=self.root, initialdir=self.game/"ERB",mustexist=True)
            if not path:
                return
            params["directory"] = path
        elif action == "output_log":
            path = filedialog.asksaveasfilename(parent=self.root, initialdir=self.game,defaultextension=".log",
                                                initialfile="emuera.log",filetypes=[("ログ","*.log")])
            if not path:
                return
            params["path"] = path
        self.rpc("app.invoke", params, lambda _:setattr(self,"exiting",True) if action=="exit" else None)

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
            show_copyable_text(self.root, self.ui_text("native.clipboard"), "\n".join(lines), self.ui_text("native.copy"))
        self.rpc("display.history", {}, receive)

    def edit_menu(self,event):
        if self.context:
            self.context.destroy()
        menu = self.context = tk.Menu(self.entry,tearoff=False)
        groups = tk.Menu(menu,tearoff=False)
        keys = tk.Menu(menu,tearoff=False)
        for i,name in enumerate(self.macros.names):
            groups.add_command(label=name,command=lambda n=i:self.macro_group(n))
        for i,value in enumerate(self.macros.slots[self.macros.group]):
            keys.add_command(label=f"マクロ{i+1:02d}",command=lambda n=i:self.macro(n,False),
                             state="normal" if value else "disabled")
        enabled = "normal" if self.input and self.allow_macros else "disabled"
        menu.add_cascade(label="マクロ",menu=keys,state=enabled)
        menu.add_cascade(label="マクログループ",menu=groups,state=enabled)
        selected = self.entry.selection_present()
        for title, cmd, enabled in (("切り取り","<<Cut>>",selected),("コピー","<<Copy>>",selected),
                                    ("貼り付け","<<Paste>>",True),("削除","<<Clear>>",selected)):
            menu.add_command(label=title,state="normal" if enabled else "disabled",
                             command=lambda c=cmd:self.entry.event_generate(c))
        menu.add_command(label="実行",state="normal" if self.input else "disabled",command=self.enter_from_menu)
        try:
            menu.tk_popup(event.x_root,event.y_root)
        finally:
            menu.grab_release()

    def macro_group(self, index):
        if self.allow_macros and self.input:
            self.macros.group = index
            self.status.set(self.macros.names[index])
            return "break"

    def macro(self, index, store):
        if self.allow_macros and self.input:
            if store:
                self.macros.set(index,self.entry.get())
            else:
                self.entry.delete(0,"end")
                self.entry.insert(0,self.macros.slots[self.macros.group][index])
                self.entry.icursor("end")
            return "break"

    def close(self):
        if self.allow_macros:
            self.macros.save()
        super().close()

    def enter_from_menu(self):
        self.enter(None)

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
                    geometry += f"+{cfg['DebugWindowPosX']}+{cfg['DebugWindowPosY']}"
                window.geometry(geometry)
            self.rpc("config.describe",{"scope":"debug"},size)

    def refresh_debug(self):
        if self.debug_window and self.debug_window.winfo_exists():
            self.debug_window.refresh()

    def submit(self, event=None, value=None):
        if value is None and self.input and self.entry.get().startswith("@") and len(self.entry.get()) > 1:
            if "one_" not in self.input["kind"] and self.input["kind"] != "mousekey":
                self.rpc("app.invoke", {"action":"system_command","command":self.entry.get(),
                                        "input_id":self.input["input_id"]}, lambda _: self.entry.delete(0,"end"))
                return "break"
        return super().submit(event,value)
