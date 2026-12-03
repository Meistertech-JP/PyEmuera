"""Native-style application menus for the reference Tk client."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .chunks import fetch
from .client import Client
from .macros import Macros
from .dialogs import DebugDialog, SettingsDialog


ACTIONS = {"reboot": "再起動", "output_log": "ログを保存", "title": "タイトル画面へ戻る",
           "reload_all": "全コードを読み直す", "reload_folder": "フォルダを読み直す",
           "reload_files": "ファイルを読み直す", "exit": "終了"}


class GameClient(Client):
    def __init__(self, root, runtime, translation=None, *, game, engine=None):
        self.game = Path(game)
        self.errbacks = {}
        self.debug_window = self.settings_window = self.menubar = None
        self.boot_epoch = None
        self.state_info = {}
        self.exiting = False
        self.macros = Macros(self.game)
        self.allow_macros = True
        self.context = None
        super().__init__(root, runtime, translation, engine=engine)

    def rpc(self, method, params=None, callback=None, error=None):
        self.request(method, params, callback)
        if error:
            self.errbacks[str(self.next_id)] = error

    def add_runtime_menu(self):
        super().add_runtime_menu()
        bar = self.root.nametowidget(self.root.cget("menu"))
        self.menubar = bar
        self.file_menu = tk.Menu(bar, tearoff=False)
        bar.insert_cascade(0, label="ファイル", menu=self.file_menu)
        for action, label in ACTIONS.items():
            self.file_menu.add_command(label=label, command=lambda a=action:self.action(a))
        self.file_menu.insert_command(2, label="ログをクリップボードにコピー", command=self.copy_log)
        self.debug_menu = tk.Menu(bar, tearoff=False)
        self.debug_menu.add_command(label="デバッグウインドウを開く", command=self.open_debug)
        self.debug_menu.add_command(label="デバッグ情報の更新", command=self.refresh_debug)
        bar.insert_cascade(1, label="デバッグ", menu=self.debug_menu)
        self.help_menu = tk.Menu(bar, tearoff=False)
        self.help_menu.add_command(label="設定", command=self.settings)
        self.help_menu.add_command(label="PyEmuera", state="disabled")
        bar.insert_cascade(2, label="ヘルプ", menu=self.help_menu)
        self.update_menu()
        self.entry.bind("<Button-3>", self.edit_menu)
        for i in range(12):
            self.root.bind(f"<F{i+1}>", lambda e,n=i:self.macro(n,False))
            self.root.bind(f"<Shift-F{i+1}>", lambda e,n=i:self.macro(n,True))
        for i in range(10):
            self.root.bind(f"<Control-Key-{i}>",lambda e,n=i:self.macro_group(n))
        self.root.protocol("WM_DELETE_WINDOW", lambda:self.action("exit") if self.input else self.close())

    def handle(self, msg):
        new_epoch = self.epoch is not None and int(msg.get("epoch", self.epoch)) > int(self.epoch)
        if new_epoch:
            self.errbacks.clear()
            if msg.get("reason") == "reboot":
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
                self.rpc("config.describe", {}, self.apply_geometry)
                if msg["debug"]:
                    self.rpc("debug.describe", {}, lambda s:self.show_debug(s) if s["open"] else None)
        elif event in ("input.requested","input.accepted","input.expired","session.ended"):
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
        self.root.configure(menu=self.menubar if info.get("menu_visible",True) else "")
        self.menubar.entryconfigure("デバッグ", state="normal" if info.get("debug") else "disabled")
        self.help_menu.entryconfigure(1,label=f"{info.get('engine','PyEmuera')} {info.get('version','')}")
        for key in ("title","reload_all","reload_folder","reload_files"):
            self.file_menu.entryconfigure(ACTIONS[key], state="normal" if self.input else "disabled")

    def enable_actions(self, result):
        if self.menubar:
            for item in result["actions"]:
                if item["action"] in ACTIONS:
                    self.file_menu.entryconfigure(ACTIONS[item["action"]], state="normal" if item["enabled"] else "disabled")

    def apply_geometry(self, result):
        cfg = {i["key"]: i["active"] for i in result["items"]}
        self.allow_macros = cfg["UseKeyMacro"]
        self.canvas.configure(width=cfg["WindowX"],height=max(1,cfg["WindowY"]-cfg["LineHeight"]))
        self.root.resizable(False,cfg["SizableWindow"])
        self.root.geometry("")
        if cfg["SetWindowPos"]:
            self.root.geometry(f"+{cfg['WindowPosX']}+{cfg['WindowPosY']}")
        if cfg["WindowMaximixed"]:
            self.root.state("zoomed")

    def action(self, action):
        if not self.attached:
            return
        params = {"action":action}
        if action in ("exit","reboot","title","reload_all"):
            if not messagebox.askokcancel(ACTIONS[action], ACTIONS[action]+"しますか？", parent=self.root):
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
            window = tk.Toplevel(self.root)
            window.title("ログをクリップボードにコピー")
            box = tk.Text(window,width=72,height=17)
            box.pack(fill="both",expand=True)
            box.insert("end","\n".join(lines))
            box.tag_add("sel","1.0","end-1c")
            def copy():
                selected = box.tag_ranges("sel")
                if selected:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(box.get(*selected))
                window.destroy()
            ttk.Button(window,text="コピー",command=copy).pack()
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
