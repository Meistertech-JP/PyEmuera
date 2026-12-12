"""Restart the current v2 game in a terminal. No VM or save access.

Keep one CliSwitch per GameClient, call observe after processing each v2
message and install on each new PyEmuera menu (including language changes).
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import NamedTuple

from .wire import PROTOCOL, child_environment, engine_command


_TEXT = {
    "title": ("CLI で再起動", "Restart in CLI"),
    "confirm": ("CLI でゲームを再起動します。保存していない進行は失われます。\n"
                "CLI で最後までプレイできるかは確認できません。画像や入力の一部は使えません。",
                "Restart the game in the CLI? Unsaved progress will be lost.\n"
                "CLI compatibility is unknown. Some graphics and input features are unavailable."),
    "inactive": ("ゲームに接続していません。", "No active game connection."),
    "busy": ("通常の入力待ちになってから切り替えてください。", "Wait for a game input prompt."),
    "mousekey": ("INPUTMOUSEKEY のマウス・キー入力は CLI では使えません。",
                 "The CLI cannot deliver INPUTMOUSEKEY mouse or key events."),
    "pointer": ("MOUSEX・MOUSEY に必要な画面座標を CLI では取得できません。",
                "The CLI cannot read the pointer coordinates needed by MOUSEX or MOUSEY."),
    "keys": ("この環境の CLI ではキーの押下状態を取得できません。",
             "This terminal cannot query key states."),
    "mode": ("現在の起動オプションを CLI に引き継げません。",
             "This launch mode cannot be carried over to the CLI."),
    "terminal": ("対話端末がありません。端末から同じ Python で --cli を指定してください。",
                 "No interactive terminal. Use --cli from a terminal with the same Python."),
    "python": ("同じ Python 環境のコンソール版を確認できません。",
               "Cannot verify a console interpreter from the same Python installation."),
    "engine": ("同じ PyEmuera の CLI 起動を確認できません。", "Cannot verify CLI support in this PyEmuera."),
    "game": ("ゲームの ERB または CSV が見つかりません。", "The game's ERB or CSV files are missing."),
    "changed": ("入力待ちが変わったか、確認できませんでした。もう一度お試しください。",
                "The input prompt changed or could not be verified. Please try again."),
    "stop": ("正常終了を確認できないため、CLI は起動していません。ゲームの終了を確認してください。",
             "The CLI was not started. Check that the previous game has exited cleanly."),
    "failed": ("CLI を起動できなかったか、実行が中断されました。端末のエラーをご確認ください。",
               "The CLI failed to start or stopped unexpectedly. See the terminal for the error."),
    "new_console": ("新しいコンソールで開きます。", "A new console will open."),
    "return": ("GUI に戻るには、ゲームの終了を確認してから同じゲームを --gui で起動してください。",
               "To return to the GUI, wait for the game to exit, then restart the same game with --gui."),
}


class _Unavailable(Exception):
    """The first argument is a local message key, never arbitrary child output."""


def _has_terminal():
    try:
        return (all(stream is not None and stream.isatty() and os.isatty(fd)
                    for fd, stream in enumerate((sys.stdin, sys.stdout, sys.stderr)))
                and (not hasattr(os, "tcgetpgrp") or os.tcgetpgrp(0) == os.getpgrp()))
    except (AttributeError, OSError, ValueError):
        return False


def _console():
    if not sys.executable:
        raise _Unavailable("python")
    exe = Path(sys.executable)
    windows = sys.platform == "win32"
    # Keep the executable path (including venv symlinks). Never search PATH.
    windowed = windows and re.fullmatch(r"((?:python|pypy)[\d.]*)w([\d.]*t?\.exe)", exe.name, re.I)
    if windowed:
        exe = exe.with_name("".join(windowed.groups()))
    if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise _Unavailable("python")
    # CREATE_NO_WINDOW may still report three ttys on Windows. Never reuse
    # a possibly invisible console. POSIX requires a foreground terminal.
    if not windows and not _has_terminal():
        raise _Unavailable("terminal")
    return str(exe), windows


_FLAGS = {"--debug", "--allow-rng-reseed", "--wait", "--no-wait"}
_OPTIONS = {"--entry", "--encoding", "--save-format", "--native-rng", "--seed",
            "--max-steps", "--max-frames", "--expression-backend", "--columns"}


def _command(client):
    # The GUI builds this argv in reference_gui.__main__. Never replay an
    # analysis, service, automation or unrecognised option as a normal game.
    base = engine_command(client.engine)
    game = str(client.game.resolve())
    args = list(client.runtime.proc.args)
    prefix = [*base, game, "--jsonl-api", "--jsonl-version", "2"]
    if args[:len(prefix)] != prefix:
        raise _Unavailable("mode")
    rest = iter(args[len(prefix):])
    options = []
    for arg in rest:
        name, sep, value = arg.partition("=")
        if arg in _FLAGS:
            options.append(arg)
        elif name in _OPTIONS:
            if not sep:
                value = next(rest, None)
                if value is None or value.startswith("--"):
                    raise _Unavailable("mode")
            options.append(f"{name}={value}")
        else:
            raise _Unavailable("mode")
    base[0], new_console = _console()
    if not Path(base[-1]).is_file() or not os.access(base[-1], os.R_OK):
        raise _Unavailable("engine")
    return [*base, "--cli", game, *options], new_console


def _check_game(game):
    # Same directory / ERB directory / single source conventions as the CLI.
    single = game.is_file() and game.suffix.lower() == ".erb"
    if not single and not game.is_dir():
        raise _Unavailable("game")
    folder = game.parent if single else game
    root = folder.parent if folder.name.upper() == "ERB" else folder
    try:
        dirs = {p.name.upper(): p for p in root.iterdir() if p.is_dir()}
        if "CSV" in dirs and (single or ("ERB" in dirs and any(
                p.suffix.lower() == ".erb" and p.is_file() for p in dirs["ERB"].rglob("*")))):
            return
    except OSError:
        pass
    raise _Unavailable("game")


# Use a real (hidden) console for the probe. A successful --help over PIPE
# alone says nothing about standard handles in a pythonw-launched process.
_CONSOLE_PROBE = """
import os, sys
identity = [sys.implementation.name, sys.version, sys.prefix, sys.base_prefix]
if identity != sys.argv[1:]:
    sys.exit(1)
if not all(s is not None and s.isatty() and os.isatty(i)
           for i, s in enumerate((sys.stdin, sys.stdout, sys.stderr))):
    sys.exit(2)
"""


def _preflight(command, new_console, env):
    # Both probes run without a game argument. --help exits in argparse.
    cli = command.index("--cli")
    if new_console:
        hidden = subprocess.STARTUPINFO()
        hidden.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        hidden.wShowWindow = subprocess.SW_HIDE
        identity = [sys.implementation.name, sys.version, sys.prefix, sys.base_prefix]
        try:
            probe = subprocess.run([*command[:cli-1], "-c", _CONSOLE_PROBE, *identity],
                                   creationflags=subprocess.CREATE_NEW_CONSOLE,
                                   startupinfo=hidden, env=env, timeout=5)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise _Unavailable("python") from None
        if probe.returncode:
            raise _Unavailable("terminal" if probe.returncode == 2 else "python")
    try:
        help_result = subprocess.run([*command[:cli+1], "--help"], env=env, timeout=5,
                                     creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise _Unavailable("engine") from None
    if help_result.returncode or b"--cli" not in help_result.stdout:
        raise _Unavailable("engine")


# A new Windows console normally disappears along with a failing CLI. Leave
# its original diagnostics visible. The child receives the exact argv list.
_KEEP_ERROR = """
import subprocess, sys
code = subprocess.call(sys.argv[2:])
if code:
    try:
        input(sys.argv[1])
    except EOFError:
        pass
sys.exit(code)
"""


def _run_cli(command, new_console, env, language):
    flags = 0
    if new_console:
        flags = subprocess.CREATE_NEW_CONSOLE
        prompt = "Press Enter to close." if language == "en" else "Enter キーで閉じます。"
        command = [command[0], "-B", "-I", "-S", "-c", _KEEP_ERROR, prompt, *command]
    # Stay in the foreground until the CLI exits so the calling shell cannot
    # also start reading its terminal. The Tk client has already closed.
    return subprocess.run(command, env=env, creationflags=flags, shell=False).returncode


class _Target(NamedTuple):
    proc: subprocess.Popen
    session: str
    epoch: str
    input_id: str
    kind: str
    command: list[str]
    new_console: bool


class CliSwitch:
    """Own only menu/observation state. GameClient still owns both pipes."""

    def __init__(self, client):
        self.client = client
        self.generation = None
        self.blocked = self.primitive = self.pending = None

    def _text(self, key):
        return _TEXT[key][self.client.ui_language == "en"]

    def observe(self, msg):
        """Feed validated v2 messages here, including host requests and expiry."""
        c = self.client
        generation = (msg.get("session"), msg.get("epoch"))
        if msg.get("protocol") != PROTOCOL or generation != (c.session, c.epoch):
            return
        if generation != self.generation:
            self.generation = generation
            self.blocked = self.primitive = None
        # hello.required_host_capabilities describes the GUI protocol itself.
        # In particular viewport, fonts, images and buttons do not prove that
        # the game needs coordinate input.
        event = msg.get("event")
        if event == "host.request":
            if msg["operation"] == "pointer.position":
                self.blocked = "pointer"
            elif msg["operation"] == "key.state" and sys.platform != "win32":
                self.blocked = "keys"
        elif event == "input.requested":
            self.primitive = msg["input_id"] if msg["kind"] == "mousekey" else None
        elif event in ("input.accepted", "input.expired") and msg["input_id"] == self.primitive:
            # A timed INPUTMOUSEKEY may expire in the CLI too. Only an actual
            # primitive event proves that this path used GUI input.
            if event == "input.accepted":
                self.blocked = "mousekey"
            self.primitive = None

    def _plan(self):
        c = self.client
        if (c.closed or c.exiting or not c.attached or not c.session or c.runtime_failed
                or c.runtime.error is not None or c.runtime.proc.poll() is not None):
            raise _Unavailable("inactive")
        if (c.session, c.epoch) == self.generation and self.blocked:
            raise _Unavailable(self.blocked)
        if c.input and c.input["kind"] == "mousekey":
            raise _Unavailable("mousekey")
        if not c.input or not c.available_actions.get("exit", True):
            raise _Unavailable("busy")
        return _command(c)

    def reason(self):
        """An empty string means that a restart can be offered with a warning."""
        if self.pending is not None:
            return self._text("busy")
        try:
            self._plan()
        except _Unavailable as exc:
            return self._text(str(exc))
        except (OSError, ValueError, RuntimeError):
            return self._text("game")
        return ""

    def install(self, menu):
        """Add to the PyEmuera menu. Disabled items cannot show click help."""
        title = self._text("title") + "…"
        menu.add_command(label=title, command=self.request)
        index = menu.index("end")

        def refresh():
            reason = self.reason()
            menu.entryconfigure(index, state="disabled" if reason else "normal",
                                label=f"{title}  ({reason})" if reason else title)

        menu.configure(postcommand=refresh)
        refresh()

    def _error(self, key):
        from tkinter import messagebox
        c = self.client
        message = self._text(key)
        if key in ("stop", "failed"):
            message += "\n" + self._text("return")
        messagebox.showerror(self._text("title"), message, parent=None if c.closed else c.root)

    def _snapshot(self):
        c = self.client
        command, new_console = self._plan()
        return _Target(c.runtime.proc, c.session, c.epoch, c.input["input_id"], c.input["kind"],
                       command, new_console)

    def request(self):
        """Confirm once, then revalidate the same wait through public get_state."""
        from tkinter import messagebox
        if self.pending is not None:
            return
        c = self.client
        token = self.pending = object()

        def fail(key="changed"):
            if self.pending is token:
                self.pending = None
                if not c.closed:
                    self._error(key)

        def finish(state):
            if self.pending is not token or c.closed:
                return
            current = state.get("input") or {}
            try:
                if (state.get("phase") != "input" or current.get("input_id") != snapshot.input_id
                        or current.get("kind") != snapshot.kind or c.next_id != request_id
                        or self._snapshot() != snapshot):
                    return fail()
            except (_Unavailable, OSError, ValueError, RuntimeError):
                return fail()
            self._restart(snapshot.command, snapshot.new_console, env)

        def checked(state):
            # Never destroy Tk in the middle of GameClient.handle. A later
            # client request (e.g. input.submit) invalidates the state reply.
            if self.pending is token and not c.closed:
                c.root.after_idle(lambda: finish(state))

        request_id = None

        def query():
            nonlocal request_id
            if c.closed or self.pending is not token:
                return
            try:
                if self._snapshot() != snapshot:
                    return fail()
                c.request("get_state", callback=checked, on_error=lambda _: fail())
                request_id = c.next_id
                # An epoch change discards old callbacks in Client.handle.
                c.root.after(5000, fail)
            except (_Unavailable, OSError, ValueError, RuntimeError, BufferError):
                fail()

        try:
            snapshot = self._snapshot()
            message = self._text("confirm")
            if snapshot.new_console:
                message += "\n" + self._text("new_console")
            if not messagebox.askokcancel(self._text("title"), message, parent=c.root,
                                          default=messagebox.CANCEL, icon="warning"):
                self.pending = None
                return
            if c.closed or self._snapshot() != snapshot:
                return fail()
            env = child_environment(*c.translation_credential_names)
            _check_game(c.game.resolve())
            _preflight(snapshot.command, snapshot.new_console, env)
            # Let the modal dialog's focus/viewport updates run first.
            c.root.after_idle(query)
        except _Unavailable as exc:
            fail(str(exc))
        except (OSError, ValueError, RuntimeError, BufferError):
            fail()

    def _restart(self, command, new_console, env):
        c = self.client
        try:
            c.request("shutdown")
            # session.ended alone does not mean that the OS process exited.
            # Pipe.close() can kill a slow writer, so leave it to the owner.
            if c.runtime.proc.wait(timeout=3) != 0:
                raise _Unavailable("stop")
        except (_Unavailable, OSError, ValueError, BufferError, subprocess.SubprocessError):
            self.pending = None
            self._error("stop")
            return

        c.session = None  # Client.close must not queue a second shutdown.
        self.pending = None
        try:
            c.close()
            status = _run_cli(command, new_console, env, c.ui_language)
        except (OSError, ValueError, subprocess.SubprocessError):
            status = 1
        if status not in (0, 130):
            self._error("failed")
