"""A08 real Tk menus/dialogs -> runtime JSONL -> ERB/file/window readback."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from host_probe_a08_actions import SCRIPT
from host_probe_a08_dialogs import Modal
from tools.reference_gui.__main__ import default_engine
from tools.reference_gui.menus import ACTIONS, GameClient
from tools.reference_gui.wire import Pipe


def probe_cliplog(app, until, button):
    # Virtualize the Tk host command in this interpreter before opening any preview.
    # The menu, history request, selection and copy button all use their real callbacks.
    root = app.root
    calls = []

    def capture(*args):
        calls.append(args)
        return ""

    def open_preview():
        title = "ログをクリップボードにコピー"
        app.file_menu.invoke(title)
        window = until(lambda: next((w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
                                     and w.title() == title and w.winfo_ismapped()), None), "mapped log preview")
        box, = (w for w in window.winfo_children() if isinstance(w, tk.Text))
        assert "前【未翻訳の原文】後" in box.get("1.0", "end-1c")
        return window, box

    root.tk.call("rename", "clipboard", "a08_original_clipboard")
    try:
        root.tk.createcommand("clipboard", capture)
        window, box = open_preview()
        assert not calls, calls
        box.tag_remove("sel", "1.0", "end")
        assert not box.tag_ranges("sel")
        button(window, "コピー").invoke()
        assert not window.winfo_exists() and not calls, calls

        window, box = open_preview()
        selected = "未翻訳の原文"
        start = box.search(selected, "1.0", stopindex="end")
        assert start
        box.tag_remove("sel", "1.0", "end")
        box.tag_add("sel", start, f"{start} + {len(selected)} chars")
        assert box.get(*box.tag_ranges("sel")) == selected and not calls
        button(window, "コピー").invoke()
        assert not window.winfo_exists()
        assert [call[0] for call in calls] == ["clear", "append"], calls
        assert calls[1][-1] == selected, calls
        return {"opened_calls": [], "unselected_calls": [], "selected_calls": calls}
    finally:
        root.tk.deletecommand("clipboard")
        root.tk.call("rename", "a08_original_clipboard", "clipboard")


def run(cliplog_only=False):
    work = ROOT/".work/3.2.0/host-probe-temp"
    work.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        game = Path(temp)
        for directory in ("ERB","CSV","debug"):
            (game/directory).mkdir()
        (game/"CSV/GAMEBASE.CSV").write_text("コード,12345\n","utf-8-sig")
        (game/"CSV/_fixed.config").write_text("フォントサイズ:18\n","cp932")
        (game/"emuera.config").write_text("ウィンドウ幅:760\n","cp932")
        (game/"debug/watchlist.csv").write_bytes(b"A\r\n")
        source = SCRIPT.replace("OUTPUTLOG\nA = 41","OUTPUTLOG\nPRINTL 前【未翻訳の原文】後\nDEBUGPRINTL probe\nA = 41")
        (game/"ERB/MAIN.ERB").write_text(source,"utf-8-sig")
        value = game/"ERB/VALUE.ERB"
        def replace(n):
            value.write_text(f"@VALUE\nA += {n}\nRETURN\n@STATICVALUE\nB = {n}\nRETURN\n","utf-8-sig")
        replace(1)
        # The reference client, real Tcl/Tk and public child are used in their ordinary configuration.
        root = tk.Tk()
        child = Pipe([sys.executable,"-B","-S","-u",str(os.environ.get("PYEMUERA_TEST_PYZ") or default_engine(ROOT)),str(game),
                      "--jsonl-api","--jsonl-version","2","--debug"])
        own = SimpleNamespace(pid=os.getpid(), poll=lambda:None)
        try:
            app = GameClient(root,child,game=game)
            def until(fn,label,limit=6):
                end = time.monotonic()+limit
                while time.monotonic()<end:
                    root.update()
                    result = fn()
                    if result:
                        return result
                    time.sleep(.008)
                debug = app.debug_window
                state = (debug.watch.get("1.0","end"), debug.values.get("1.0","end")) if debug and debug.winfo_exists() else None
                raise AssertionError(f"{label}: {app.status.get()}, input={app.input}, watch={state}, title={root.title()}")
            def button(window,label):
                pending = [window]
                while pending:
                    widget = pending.pop()
                    if isinstance(widget,ttk.Button) and widget.cget("text")==label:
                        return widget
                    pending.extend(widget.winfo_children())
                raise AssertionError(f"Button missing: {label}")
            def settings():
                return until(lambda:app.settings_window and app.settings_window.winfo_ismapped(),"visible settings")
            def change(key,val):
                window = app.settings_window
                window.tree.selection_set(key)
                root.update()
                assert window.selected==key
                window.value.set(val)
                root.update()
            def logged(prefix):
                # Read back the displayed Tk text fragments after layout and clipping.
                canvas = app.canvas
                x, y = canvas.canvasx(0), canvas.canvasy(0)
                visible = canvas.find_overlapping(x,y,x+canvas.winfo_width(),y+canvas.winfo_height())
                return any(canvas.type(item)=="text" and prefix in canvas.itemcget(item,"text") for item in visible)
            def wait_input(kind="integer",previous=None):
                return until(lambda:app.input and app.input["kind"]==kind and app.input["input_id"]!=previous
                             and app.input["input_id"],kind)
            first = wait_input()
            cliplog = probe_cliplog(app, until, button)
            if cliplog_only:
                return cliplog
            until(lambda:root.title()=="A08 actions (Debug Mode)" and app.canvas.winfo_width()==760,"caption/initial width")
            debug = until(lambda:app.debug_window if app.debug_window and app.debug_window.winfo_ismapped() else None,
                          "debug startup")
            until(lambda:"A = 41" in debug.values.get("1.0","end"),"watch")
            app.debug_menu.invoke("デバッグ情報の更新")
            debug.tabs.select(1)
            until(lambda:"SYSTEM_TITLE" in debug.trace.get("1.0","end"),"native call frame")
            debug.tabs.select(2)
            until(lambda:"probe" in debug.console.get("1.0","end"),"debug output")
            debug.command.focus_force()
            for command in ("A + 1","A = 41","INPUT"):
                debug.command.insert(0,command)
                debug.command.event_generate("<Return>")
                until(lambda:command in debug.console.get("1.0","end"),command)
            console = debug.console.get("1.0","end")
            assert "\n42\n" in console and "INPUT命令は使用できません" in console
            assert app.input["input_id"]==first
            button(debug,"設定").invoke()
            settings()
            assert not debug.attributes("-topmost")
            button(app.settings_window,"キャンセル").invoke()
            until(lambda:bool(debug.attributes("-topmost")),"modal topmost restored")
            assert not (game/"debug/debug.config").exists()
            debug.tabs.select(0)
            debug.watch.delete("1.0","end")
            debug.watch.insert("1.0","A\nA+2")
            button(debug,"保存").invoke()
            until(lambda:(game/"debug/watchlist.csv").read_bytes()==b"A\r\nA+2\r\n","watchlist file")
            debug.close()
            until(lambda:not debug.winfo_exists(),"debug window closed")
            assert (game/"debug/console.log").is_file()
            app.debug_menu.invoke("デバッグウインドウを開く")
            until(lambda:app.debug_window and app.debug_window.winfo_ismapped(),"reopened debug")
            debug = app.debug_window
            until(lambda:"A+2 = 43" in debug.values.get("1.0","end"),"persisted watch reevaluated")

            app.entry.insert(0,"@CONFIG")
            app.enter(None)
            settings()
            change("FontSize","18")
            assert app.settings_window.editor.instate(["disabled"])
            window = app.settings_window
            window.actions.invoke("現在のウィンドウサイズを取得")
            window.actions.invoke("現在のウィンドウ位置を取得")
            window.actions.invoke("フォント一覧を取得")
            assert len(window.font_choices)>0
            window.actions.invoke("eramaker互換")
            assert window.draft["CompatiErrorLine"] == "YES"
            window.actions.invoke("開発者向け")
            assert window.draft["DisplayReport"] == "YES"
            change("WindowX","800")
            button(app.settings_window,"キャンセル").invoke()
            assert "ウィンドウ幅:760" in (game/"emuera.config").read_text("cp932")
            app.help_menu.invoke("設定")
            settings()
            change("WindowX","800")
            button(app.settings_window,"保存").invoke()
            until(lambda:app.settings_window is None,"Save")
            assert "ウィンドウ幅:800" in (game/"emuera.config").read_text("cp932")
            assert app.canvas.winfo_width()==760
            app.help_menu.invoke("設定")
            settings()
            change("WindowX","824")
            epoch = app.epoch
            button(app.settings_window,"保存して再起動").invoke()
            until(lambda:app.epoch!=epoch and app.input and app.canvas.winfo_width()==824,"reboot/width")

            total = 41
            results = {}
            static_targets = {}
            for n,action in enumerate(("reload_files","reload_folder","reload_all"),2):
                replace(n)
                epoch = app.epoch
                with Modal(own,value=value if action=="reload_files" else None):
                    app.file_menu.invoke(ACTIONS[action])
                until(lambda:app.epoch!=epoch and app.input and app.input["kind"]=="key_wait",action)
                until(lambda:logged("再読み込み完了"),"temporary reload confirmation")
                app.rpc("input.key",{"input_id":app.input["input_id"],"keycode":13,"down":True})
                token = wait_input()
                app.entry.delete(0,"end")
                app.entry.insert(0,"0")
                app.enter(None)
                wait_input(previous=token)
                total += n
                until(lambda:logged(f"A08_RESULT={total}"),"replacement code drew its result")
                results[action] = total
                until(lambda:logged("A08_STATIC=2"), "static target bound to prior caller")
                latest = [n["text"] for n in app.nodes.values() if n.get("text","").startswith("A08_STATIC=")]
                assert latest and latest[-1]=="A08_STATIC=2",latest
                static_targets[action] = 2
            with Modal(own,accept=False):
                app.file_menu.invoke(ACTIONS["title"])
            token = app.input["input_id"]
            app.entry.insert(0,"0")
            app.enter(None)
            wait_input(previous=token)
            until(lambda:logged("A08_RESULT=54"),"cancel preserves game")
            app.file_menu.invoke("ログをクリップボードにコピー")
            logview = until(lambda:next((w for w in root.winfo_children() if isinstance(w,tk.Toplevel)
                                        and w.title()=="ログをクリップボードにコピー"),None),"log preview window")
            preview = next(w for w in logview.winfo_children() if isinstance(w,tk.Text))
            assert "A08_RESULT=54" in preview.get("1.0","end")
            logview.destroy()
            app.entry.delete(0,"end")
            app.entry.focus_force()
            app.entry.event_generate("<Control-Key-2>")
            app.entry.insert(0,"macro-data")
            app.entry.event_generate("<Shift-F3>")
            app.entry.delete(0,"end")
            app.entry.event_generate("<F3>")
            assert app.entry.get()=="macro-data" and app.macros.group==2
            app.entry.delete(0,"end")
            dest = game/"selected.log"
            with Modal(own,value=dest):
                app.file_menu.invoke(ACTIONS["output_log"])
            until(lambda:dest.is_file(),"selected log saved")
            assert "A08_RESULT=54" in dest.read_text("utf-16")
            epoch = app.epoch
            with Modal(own):
                app.file_menu.invoke(ACTIONS["title"])
            until(lambda:app.epoch!=epoch and app.input and logged("A08_TITLE") and not logged("A08_RESULT="),
                  "return to title/history cleared")
            epoch = app.epoch
            with Modal(own):
                app.file_menu.invoke(ACTIONS["reboot"])
            until(lambda:app.epoch!=epoch and app.input and logged("A08_TITLE") and app.canvas.winfo_width()==824,
                  "menu reboot")
            with Modal(own):
                app.file_menu.invoke(ACTIONS["exit"])
            end = time.monotonic()+4
            while not app.closed and time.monotonic()<end:
                root.update()
                time.sleep(.01)
            assert app.closed
            assert "G2:マクロキーF3:macro-data" in (game/"macro.txt").read_text("cp932")
            return {"cliplog":cliplog,"caption":"A08 actions (Debug Mode)","saved_width":800,"live_after_save":760,"reboot_width":824,
                    "static_targets":static_targets,"reload_sums":results,"cancelled_title_sum":54,"menu_reboot":True,"exit_closed":app.closed,
                    "debug_console":console.splitlines(),"watch_file":"A / A+2","modal_topmost_restored":True}
        finally:
            try:
                if root.winfo_exists():
                    root.destroy()
            except tk.TclError:
                pass
            child.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cliplog-only", action="store_true", help="Run only the virtualized Tk clipboard check")
    print(json.dumps(run(cliplog_only=parser.parse_args().cliplog_only),ensure_ascii=False,indent=2))
