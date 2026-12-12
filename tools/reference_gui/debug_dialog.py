"""Emuera-style debugger. The JSONL v2 runtime owns ERB execution and files."""
import tkinter as tk
from tkinter import ttk

from .debug_watch import WatchPane, scrolled_text, show_text


LABELS = {
    "title": ("PyEmuera - デバッグウインドウ", "PyEmuera - Debug window"),
    "file": ("ファイル(F)", "File"),
    "settings_menu": ("設定(C)", "Configuration"),
    "config": ("コンフィグ(C)", "Configure…"),
    "save_menu": ("ウォッチリストの保存", "Save watch list"),
    "load_menu": ("ウォッチリストの読込", "Load watch list"),
    "watch": ("変数ウォッチ", "Watch"),
    "trace": ("スタックトレース", "Stack trace"),
    "console": ("コンソール", "Console"),
    "expression": ("対象", "Expression"),
    "value": ("値", "Value"),
    "evaluate": ("評価", "Evaluate"),
    "save": ("保存", "Save"),
    "load": ("読込", "Load"),
    "bulk": ("一括編集", "Edit all"),
    "list": ("一覧", "List"),
    "top": ("最前面に表示", "Always on top"),
    "settings": ("設定", "Settings"),
    "refresh": ("データ更新", "Refresh"),
    "close": ("閉じる", "Close"),
    "wait": ("ゲームの入力待ち中に操作してください。", "Wait for the game to request input."),
    "offline": ("ランタイムと通信できません。", "The runtime is unavailable."),
    "read_error": ("ウォッチリストを読み込めません。", "Could not load the watch list."),
    "save_error": ("ウォッチリストを保存できません。", "Could not save the watch list."),
    "close_error": ("デバッグ情報を保存して閉じられません。", "Could not save and close the debugger."),
    "error": ("操作に失敗しました。", "Operation failed."),
}


class DebugDialog(tk.Toplevel):
    def __init__(self, app, state):
        super().__init__(app.root)
        self.app = app
        self.epoch = getattr(app, "epoch", None)
        self.watch_loaded = self.loading_watch = False
        self.watch_error = state.get("watch_error")
        self.busy = None
        self.retry = None
        self.notice = None
        self.history = []
        self.index = 0
        self.last_index = None
        self.top = tk.BooleanVar(self, state["topmost"])
        self.attributes("-topmost", self.top.get())
        self.minsize(320, 240)

        self.menubar = tk.Menu(self, tearoff=False)
        self.file_menu = tk.Menu(self.menubar, tearoff=False)
        self.settings_menu = tk.Menu(self.menubar, tearoff=False)
        self.menubar.add_cascade(menu=self.file_menu)
        self.menubar.add_cascade(menu=self.settings_menu)
        for callback in (self.save_watch, self.reload_watch, self.close):
            self.file_menu.add_command(command=callback)
        self.settings_menu.add_command(command=self.settings)
        self.configure(menu=self.menubar)

        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x", padx=5, pady=5)
        self.buttons = {"top": ttk.Checkbutton(bar, variable=self.top, command=self.change_top)}
        self.buttons["top"].pack(side="left")
        for key, callback in (("close", self.close), ("refresh", self._refresh_key), ("settings", self.settings)):
            button = self.buttons[key] = ttk.Button(bar, command=callback, width=-5)
            button.pack(side="right", padx=2)
        self.status = tk.Text(self, height=2, width=1, wrap="char", relief="flat", font="TkDefaultFont",
                              foreground="#b03020", state="disabled", exportselection=False)
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=4, pady=(4, 0))
        self.pane = WatchPane(self.tabs, self)
        self.watch, self.values = self.pane.watch, self.pane.values
        self.tree, self.editor = self.pane.tree, self.pane.editor
        trace, console = ttk.Frame(self.tabs), ttk.Frame(self.tabs)
        for page in (self.pane, trace, console):
            self.tabs.add(page)
        self.trace = scrolled_text(trace)
        self.command = ttk.Entry(console, exportselection=False)
        self.command.pack(side="bottom", fill="x", pady=(3, 0))
        self.console = scrolled_text(console)
        self.command.bind("<Return>", self.execute)
        self.command.bind("<KP_Enter>", self.execute)
        self.command.bind("<Up>", lambda _: self.recall(-1))
        self.command.bind("<Down>", lambda _: self.recall(1))
        self.bind("<Control-r>", self._refresh_key)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.set_language(getattr(app, "ui_language", "ja"))
        self._enable()
        self.load_watch()
        self.current_tab = 0
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)

    def text(self, key):
        return LABELS[key][self.language == "en"]

    def set_language(self, language):
        """Relabel live widgets without committing drafts or evaluating ERB."""
        self.language = "en" if language == "en" else "ja"
        self.title(self.text("title"))
        for menu, index, key, letter in ((self.menubar, 0, "file", "F"),
                                         (self.menubar, 1, "settings_menu", "C"),
                                         (self.settings_menu, 0, "config", "C")):
            label = self.text(key)
            menu.entryconfigure(index, label=label, underline=label.index(letter))
        for index, key in enumerate(("save_menu", "load_menu", "close")):
            self.file_menu.entryconfigure(index, label=self.text(key))
        for index, key in enumerate(("watch", "trace", "console")):
            self.tabs.tab(index, text=self.text(key))
        for key, button in self.buttons.items():
            button.configure(text=self.text(key))
        self.pane.set_language(self.text)
        if self.notice:
            self._notice(*self.notice)

    def _notice(self, key=None, detail=""):
        if key is None:
            self.notice = None
            self.status.pack_forget()
            return
        self.notice = key, detail
        show_text(self.status, (self.text(key) + " " + detail).strip())
        self.status.pack(side="bottom", fill="x", padx=5, before=self.tabs)

    def _rpc(self, method, params, done, failed=None):
        epoch = self.epoch

        def deliver(callback, result):
            if self.winfo_exists() and epoch == getattr(self.app, "epoch", None):
                callback(result)

        def error(message):
            deliver(failed or (lambda msg: self._notice("error", msg)), message)

        if getattr(self.app, "runtime_failed", False):
            error(self.text("offline"))
            return
        try:
            self.app.rpc(method, params, lambda result: deliver(done, result), error)
        except (OSError, ValueError, BufferError) as exc:
            error(str(exc))

    def _invoke(self, action, done, failed=None, **params):
        self._rpc("debug.invoke", {"action": action, **params}, done, failed)

    def can_edit(self):
        return self.watch_loaded and not self.busy

    def _enable(self):
        self.pane.set_enabled(self.can_edit())
        for index in (0, 1):
            self.file_menu.entryconfigure(index, state="normal" if self.can_edit() else "disabled")
        self.file_menu.entryconfigure(2, state="disabled" if self.busy else "normal")
        self.buttons["close"].state(["disabled" if self.busy else "!disabled"])

    def settings(self):
        # GameClient owns the modal dialog and temporary topmost suspension.
        if self.busy != "close":
            self.app.settings("debug")

    def change_top(self):
        value = self.top.get()
        self.buttons["top"].state(["disabled"])

        def finish(result):
            self.buttons["top"].state(["!disabled"])
            self.top.set(result["topmost"])
            self.attributes("-topmost", self.top.get())

        def failed(message):
            finish({"topmost": not value})
            self._notice("error", message)

        self._invoke("topmost", finish, failed, value=value)

    def recall(self, direction):
        if not self.app.input:
            return "break"
        end = len(self.history)
        if self.index == end and self.last_index is not None:
            index = self.last_index + (direction > 0)
        else:
            index = self.index + direction
        if 0 <= index <= end:
            self.index = index
            self.command.delete(0, "end")
            if index < end:
                self.command.insert(0, self.history[index])
                self.command.selection_range(0, "end")
        return "break"

    def execute(self, event=None):
        text = self.command.get()
        if not text.strip() or self.busy == "close":
            return "break"
        if not self.app.input:
            self._notice("wait")
            return "break"
        self._notice()
        selected = self.index if self.index < len(self.history) and self.history[self.index] == text else None
        self.history.append(text)
        if len(self.history) > 100:
            self.history.pop(0)
            selected = selected - 1 if selected else None
        self.index, self.last_index = len(self.history), selected
        self.command.delete(0, "end")

        def rejected(message):
            self._notice("error", message)
            self._console()

        self._invoke("command", lambda _: self._console(), rejected, erb_text=text)
        return "break"

    def _console(self):
        def loaded(result):
            show_text(self.console, "\n".join([*result["lines"], result["current"]]))
            self.console.see("end")
        self._rpc("debug.inspect", {"kind": "console"}, loaded)

    def _refresh_key(self, event=None):
        if self.tabs.index("current") == 0 and self.can_edit() and self.pane.editing is not None:
            self.store()
        else:
            self.refresh()
        return "break"

    def _tab_changed(self, event):
        index = self.tabs.index("current")
        if index != self.current_tab:
            self.current_tab = index
            self.refresh()
            if index == 2:
                self.command.focus_set()

    def refresh(self):
        if not self.winfo_exists():
            return
        # GameClient drops outstanding RPCs on a new epoch (e.g. ERB reload).
        if self.epoch != getattr(self.app, "epoch", None):
            self.epoch = self.app.epoch
            self.busy = None
            self.loading_watch = False
            self._cancel_retry()
            self.buttons["top"].state(["!disabled"])
            self._enable()
        if self.busy:
            return
        initial = not self.watch_loaded
        if initial:
            self.load_watch()
        index = self.tabs.index("current")
        if index == 0:
            if not initial:
                self._evaluate()
        elif index == 1:
            def loaded(result):
                show_text(self.trace, "\n".join(f"{f['function']}  {f['file']}:{f['line']}"
                                                for f in result["frames"]))
            self._rpc("debug.inspect", {"kind": "trace"}, loaded)
        else:
            self._console()

    def expressions(self):
        return self.pane.expressions()

    def _evaluate(self, edited=None):
        wait = self.app.input
        if not wait:
            return
        self.pane.sync()
        targets = self.pane.rows.copy() if edited is None else [edited]
        if not targets:
            return

        def loaded(result):
            if wait is not self.app.input or self.busy == "load":
                return
            # Keep references to the exact rows sent. Editing or removing a row
            # replaces its dict, so a late response cannot overwrite its successor.
            for target, row in zip(targets, result["rows"]):
                target.clear()
                target.update(row)
            self.pane.draw()

        self._rpc("debug.inspect", {"kind": "watch",
                                    "expressions": [row["expression"] for row in targets]}, loaded)

    def row_changed(self, row):
        # Run only the edited row, after validation by the public watch service.
        self._notice()
        wait = self.app.input

        def updated(result):
            self.watch_error = None
            if wait is self.app.input and any(item is row for item in self.pane.rows):
                self._evaluate(row)

        self._invoke("watch_set", updated, expressions=self.expressions())

    def _finish(self, error=None, message=""):
        self.busy = None
        self._enable()
        self._notice(error, message)

    def store(self, save=False):
        if not self.can_edit():
            return "break"
        self.pane.commit(notify=False)
        expressions = self.pane.sync()
        if self.watch_error and not expressions:
            self._notice("read_error", self.watch_error["message"])
            return "break"
        self.busy = "save" if save else "evaluate"
        self._enable()

        def failed(message):
            self._finish("save_error" if save else "error", message)

        def updated(result):
            self.watch_error = None
            if save:
                self._invoke("watch_save", lambda _: self._finish(), failed)
            else:
                self._finish()
                self._evaluate()

        self._invoke("watch_set", updated, failed, expressions=expressions)
        return "break"

    def save_watch(self):
        return self.store(save=True)

    def reload_watch(self):
        if not self.can_edit():
            return
        if not self.app.input:
            self._notice("wait")
            return
        self.busy = "load"
        self._enable()

        def loaded(result):
            self.watch_error = result.get("watch_error")
            # The runtime has replaced its list. If the wait just expired,
            # retrieve that list at the next input without submitting stale rows.
            self.watch_loaded = False
            self.busy = None
            self._enable()
            self.load_watch()

        self._invoke("watch_load", loaded, lambda msg: self._finish("read_error", msg))

    def _cancel_retry(self):
        if self.retry is not None:
            self.after_cancel(self.retry)
            self.retry = None

    def load_watch(self, retries=3):
        if self.loading_watch or self.busy or not self.app.input:
            return
        wait = self.app.input
        self._cancel_retry()
        self.loading_watch = True

        def loaded(result):
            self.loading_watch = False
            if self.busy == "close":
                return
            if self.pane.editing is not None:
                self.pane.cancel()
            self.pane.replace(result["rows"])
            self.watch_loaded = True
            self._finish()
            if self.watch_error:
                self._notice("read_error", self.watch_error["message"])
            if wait is not self.app.input:
                self.refresh()

        def unavailable(message):
            self.loading_watch = False
            if self.busy == "close":
                return
            if retries and self.app.input:
                self.retry = self.after(100, retry)
            else:
                self._finish("read_error", message)

        def retry():
            self.retry = None
            self.load_watch(retries - 1)

        self._rpc("debug.inspect", {"kind": "watch"}, loaded, unavailable)

    def close(self):
        if self.busy or not self.winfo_exists():
            return
        self._cancel_retry()
        if self.watch_loaded:
            self.pane.commit(notify=False)
        self.busy = "close"
        self._enable()

        def failed(message):
            self._finish("close_error", message)

        def closed(result):
            if self.app.debug_window is self:
                self.app.debug_window = None
            self.destroy()

        def finish(result):
            self._invoke("close", closed, failed)

        # Until the first successful read, the runtime alone has the watch list.
        # A watch_set([]) would also clear its protection for an unreadable file.
        expressions = self.expressions()
        if self.watch_loaded and (expressions or not self.watch_error):
            self._invoke("watch_set", finish, failed, expressions=expressions)
        else:
            finish(None)

    def destroy(self):
        self._cancel_retry()
        super().destroy()
        self.top = None
