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


class SettingsDialog(tk.Toplevel):
    def __init__(self, app, parent, scope, items, on_close):
        super().__init__(parent)
        self.app, self.scope, self.on_close = app, scope, on_close
        self.title("設定" if scope == "main" else "デバッグ設定")
        self.transient(parent)
        self.items = {row["key"]: row for row in items}
        self.draft = {}
        self.tree = ttk.Treeview(self, columns=("value",), selectmode="browse", height=17)
        self.tree.heading("#0", text="設定項目")
        self.tree.heading("value", text="保存値")
        self.tree.column("#0", width=310)
        self.tree.column("value", width=160)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        for row in items:
            self.tree.insert("", "end", iid=row["key"], text=row["label"], values=(display(row["persisted"]),))
        self.hint = tk.StringVar(self)
        ttk.Label(self, textvariable=self.hint).grid(row=1, column=0, sticky="w")
        self.value = tk.StringVar(self)
        self.editor = ttk.Combobox(self, textvariable=self.value)
        self.editor.grid(row=2, column=0, sticky="ew", padx=4)
        self.selected = None
        self.trace = self.value.trace_add("write", self.edit)
        options = tk.Menubutton(self,text="設定操作",relief="raised")
        self.actions = tk.Menu(options,tearoff=False)
        options.configure(menu=self.actions)
        options.grid(row=3,column=0,sticky="w")
        self.actions.add_command(label="現在のウィンドウサイズを取得",command=self.capture_size)
        self.actions.add_command(label="現在のウィンドウ位置を取得",command=self.capture_position)
        if scope == "main":
            self.actions.add_command(label="フォント一覧を取得",command=self.fonts)
            self.actions.add_command(label="色を選択",command=self.pick_color)
            self.actions.add_command(label="テキストエディタを選択",command=self.pick_editor)
            for preset in ("Emuera標準","eramaker互換","ユーザー向け","開発者向け"):
                self.actions.add_command(label=preset,command=lambda name=preset:self.preset(name))
        bar = ttk.Frame(self)
        bar.grid(row=3, column=0, sticky="e")
        for title, callback in (("保存", self.save), ("保存して再起動", lambda:self.save(True)),
                                ("キャンセル", self.dismiss)):
            if scope == "main" or title != "保存して再起動":
                ttk.Button(bar, text=title, command=callback).pack(side="left")
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.selection_set(items[0]["key"])
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.protocol("WM_DELETE_WINDOW", self.dismiss)
        self.grab_set()

    def select(self, event=None):
        selected = self.tree.selection()
        if not selected:
            return
        row = self.items[selected[0]]
        self.selected = None
        self.value.set(self.draft.get(row["key"], display(row["persisted"])))
        choices = row.get("choices", ("YES","NO") if row["type"] == "bool" else ())
        state = "disabled" if row["fixed"] else "readonly" if choices else "normal"
        if row["key"] == "EditorArgument" and self.draft.get("EditorType",self.items["EditorType"]["persisted"]) != "USER_SETTING":
            state = "disabled"
        if row["key"] == "FontName":
            choices = getattr(self,"font_choices", ())
        self.editor.configure(values=choices, state=state)
        self.selected = row["key"]
        info = f"適用中 {display(row['active'])}　{row['file']}"
        if row["fixed"]:
            info += "　固定設定"
        elif "min" in row:
            info += f"　{row['min']} ～ {row['max']}"
        self.hint.set(info)

    def edit(self, *_):
        key = self.selected
        if not key or self.items[key]["fixed"]:
            return
        text = self.value.get()
        self.tree.set(key, "value", text)
        if text == display(self.items[key]["persisted"]):
            self.draft.pop(key, None)
        else:
            self.draft[key] = text

    def stage(self,key,value):
        row = self.items[key]
        if row["fixed"]:
            return False
        text = display(value)
        if text == display(row["persisted"]):
            self.draft.pop(key,None)
        else:
            self.draft[key] = text
        self.tree.set(key,"value",text)
        if self.selected == key:
            self.select()
        return True

    def capture_size(self):
        if self.scope == "debug":
            self.stage("DebugWindowWidth", self.master.winfo_width())
            self.stage("DebugWindowHeight",self.master.winfo_height())
        else:
            self.stage("WindowX",self.app.canvas.winfo_width())
            self.stage("WindowY",self.app.canvas.winfo_height()+self.items["LineHeight"]["active"])

    def capture_position(self):
        keys = ("DebugWindowPosX","DebugWindowPosY") if self.scope == "debug" else ("WindowPosX","WindowPosY")
        self.stage(keys[0],self.master.winfo_x())
        self.stage(keys[1],self.master.winfo_y())

    def fonts(self):
        self.font_choices = sorted(set(font.families(self)), key=str.casefold)
        self.tree.selection_set("FontName")
        self.select()

    def pick_color(self):
        row = self.items[self.selected]
        if row["type"] != "Color" or row["fixed"]:
            self.hint.set("編集する色の設定項目を選択してください")
            return
        value = colorchooser.askcolor(parent=self, initialcolor="#%02x%02x%02x" % tuple(row["persisted"]))[0]
        if value:
            self.stage(row["key"], [round(c) for c in value])

    def pick_editor(self):
        if not self.items["TextEditor"]["fixed"]:
            path = filedialog.askopenfilename(parent=self)
            if path:
                self.stage("TextEditor",path.replace("/", "\\") if self.tk.call("tk","windowingsystem")=="win32" else path)

    def preset(self,name):
        if name in ("Emuera標準","eramaker互換"):
            keys = ("CompatiErrorLine","CompatiCALLNAME","CompatiRAND","CompatiFunctionNoignoreCase",
                    "CompatiCallEvent","CompatiSPChara","TimesNotRigorousCalculation")
            changes = dict.fromkeys(keys, name=="eramaker互換")
            changes.update(CompatiLinefeedAs1739=False,CompatiFuncArgOptional=False,CompatiFuncArgAutoConvert=False)
        else:
            dev = name == "開発者向け"
            changes = dict(DisplayReport=dev,ReduceArgumentOnLoad="NO" if dev else "YES",
                           DisplayWarningLevel=0 if dev else 1,IgnoreUncalledFunction=True,
                           FunctionNotFoundWarning="IGNORE",FunctionNotCalledWarning="IGNORE")
        fixed = [key for key,value in changes.items() if not self.stage(key,value)]
        if fixed:
            self.hint.set("固定設定　" + "、".join(self.items[k]["label"] for k in fixed))

    def save(self, reboot=False):
        changes = {}
        try:
            for key, text in self.draft.items():
                kind = self.items[key]["type"]
                if kind == "int":
                    changes[key] = int(text)
                elif kind == "bool":
                    changes[key] = {"YES":True, "NO":False}[text]
                elif kind == "Color":
                    changes[key] = [int(c.strip()) for c in text.split(",")]
                else:
                    changes[key] = text
        except (KeyError, ValueError):
            self.hint.set(self.items[key]["label"] + " の値を確認してください")
            return
        if changes:
            self.app.rpc("config.set", {"scope":self.scope, "values":changes,
                         "save_mode":"save_reboot" if reboot else "save"},
                         lambda _:self.dismiss(), self.show_save_error)
        elif reboot:
            self.app.rpc("app.invoke", {"action":"reboot"}, lambda _:self.dismiss(), self.show_save_error)
        else:
            self.dismiss()

    def show_save_error(self, message):
        if self.hint is not None:
            self.hint.set(message)

    def dismiss(self):
        if self.winfo_exists():
            self.destroy()
            self.on_close()

    def destroy(self):
        # The Tcl variable trace keeps its bound Python callback alive.
        if getattr(self, "trace", None) is not None:
            self.value.trace_remove("write", self.trace)
            self.trace = None
        super().destroy()
        self.hint = self.value = None


class DebugDialog(tk.Toplevel):
    def __init__(self, app, state):
        super().__init__(app.root)
        self.app = app
        self.title("デバッグ")
        self.top = tk.BooleanVar(self, state["topmost"])
        self.attributes("-topmost", self.top.get())
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text="最前面", variable=self.top, command=self.change_top).pack(side="left")
        ttk.Button(bar, text="設定", command=lambda:app.settings("debug")).pack(side="left")
        ttk.Button(bar, text="更新", command=self.refresh).pack(side="left")
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        watch, trace, console = (ttk.Frame(self.tabs) for _ in range(3))
        for title, pane in (("ウォッチ",watch),("トレース",trace),("コンソール",console)):
            self.tabs.add(pane, text=title)
        self.watch = tk.Text(watch, width=42, height=7, wrap="none")
        self.watch.pack(fill="both", expand=True)
        self.watch.bind("<Control-Return>", lambda _:self.store())
        buttons = ttk.Frame(watch)
        buttons.pack()
        for title, command in (("評価", self.store), ("読込", lambda:self.invoke("watch_load", self.load_watch)),
                               ("保存", lambda:self.store(save=True))):
            ttk.Button(buttons,text=title,command=command).pack(side="left")
        self.values = self.output(watch)
        self.trace = self.output(trace)
        self.console = self.output(console)
        self.command = ttk.Entry(console)
        self.command.pack(fill="x")
        self.command.bind("<Return>", self.execute)
        self.command.bind("<Up>", lambda _:self.recall(-1))
        self.command.bind("<Down>", lambda _:self.recall(1))
        self.history = []
        self.index = 0
        self.watch_loaded = self.loading_watch = False
        self.tabs.bind("<<NotebookTabChanged>>", lambda _:self.refresh())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.load_watch()

    @staticmethod
    def output(parent):
        widget = tk.Text(parent, width=54, height=8, state="disabled", wrap="none")
        widget.pack(fill="both", expand=True)
        return widget

    def show(self, widget, value):
        if self.winfo_exists():
            widget.configure(state="normal")
            widget.delete("1.0","end")
            widget.insert("end",value)
            widget.configure(state="disabled")

    def invoke(self, action, done=None, **params):
        self.app.rpc("debug.invoke", {"action":action, **params}, (lambda _:done()) if done else None)

    def change_top(self):
        self.app.rpc("debug.invoke", {"action":"topmost","value":self.top.get()},
                     lambda s:self.attributes("-topmost", s["topmost"]) if self.winfo_exists() else None)

    def recall(self, direction):
        self.index = min(len(self.history), max(0,self.index+direction))
        self.command.delete(0,"end")
        if self.index < len(self.history):
            self.command.insert(0,self.history[self.index])
        return "break"

    def execute(self, event=None):
        text = self.command.get()
        if text.strip():
            self.history.append(text)
            self.index = len(self.history)
            self.command.delete(0,"end")
            self.app.rpc("debug.invoke", {"action":"command","erb_text":text}, lambda _:self.refresh(),
                         lambda _:self.refresh())
        return "break"

    def expressions(self):
        return [line for line in self.watch.get("1.0","end-1c").splitlines() if line.strip()]

    def store(self, save=False):
        self.invoke("watch_set", (lambda:self.invoke("watch_save", self.refresh)) if save else self.refresh,
                    expressions=self.expressions())
        return "break"

    def load_watch(self, retries=3):
        self.watch_loaded = False
        if not self.app.input or self.loading_watch or not self.winfo_exists():
            return
        self.loading_watch = True
        wait_at_request = self.app.input
        def load(result):
            self.loading_watch = False
            self.watch_loaded = True
            if self.winfo_exists():
                self.watch.delete("1.0","end")
                self.watch.insert("end","\n".join(r["expression"] for r in result["rows"]))
                self.show_values(result)
                if self.app.input is not wait_at_request:
                    self.refresh()
        def unavailable(message):
            self.loading_watch = False
            if not self.winfo_exists():
                return
            if self.app.input is wait_at_request and retries:
                self.after(100,lambda:self.load_watch(retries-1))
            else:
                self.show(self.values,message)
        self.app.rpc("debug.inspect", {"kind":"watch"}, load, unavailable)

    def show_values(self, result):
        self.show(self.values,"\n".join(r["expression"] + " = " + (r["value"] if "value" in r else r["error"]["message"])
                                        for r in result["rows"]))

    def refresh(self):
        if not self.winfo_exists():
            return
        index = self.tabs.index("current")
        if index == 0:
            if not self.watch_loaded:
                self.load_watch()
                return
            if not self.app.input:
                return
            self.app.rpc("debug.inspect", {"kind":"watch","expressions":self.expressions()}, self.show_values)
        elif index == 1:
            self.app.rpc("debug.inspect", {"kind":"trace"}, lambda r:self.show(self.trace,
                         "\n".join(f"{f['function']}  {f['file']}:{f['line']}" for f in r["frames"])))
        else:
            self.app.rpc("debug.inspect", {"kind":"console"},
                         lambda r:self.show(self.console, "\n".join([*r["lines"],r["current"]])))

    def close(self):
        def closed():
            self.app.debug_window = None
            self.destroy()
        self.invoke("watch_set", lambda:self.invoke("close", closed), expressions=self.expressions())
