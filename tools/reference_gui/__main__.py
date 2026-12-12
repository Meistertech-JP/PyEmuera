"""Run the reference Tk GUI, record JSONL, or replay a recorded exchange without Tk."""
import argparse
import os
import sys
import threading
from pathlib import Path

if __name__ == "__main__" and not __package__:  # python tools/reference_gui GAME
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from reference_gui.__main__ import main
    raise SystemExit(main())

from .wire import MAX_LINE, ROOT, Pipe, default_engine, encode, engine_command, read_record, replay


def relay(peer):
    """Expose the public JSONL pipes to an external scripted client without a window."""
    def forward():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as incoming:
                while True:
                    peer.send(read_record(incoming, MAX_LINE))
        except EOFError:
            # Preserve EOF as EOF. A script can close after sending its last command.
            peer.finish_input()
        except (ValueError, OSError, BufferError) as exc:
            peer.error = exc

    threading.Thread(target=forward, daemon=True).start()
    while True:
        try:
            msg = peer.receive(1)
        except TimeoutError:
            continue
        except EOFError:
            break
        sys.stdout.buffer.write(encode(msg))
        sys.stdout.buffer.flush()


class GuiUnavailable(Exception):
    """Only a failed Tk startup permits an implicit fallback to the CLI."""


def _game_folder(engine):
    for folder in (engine.parent, Path.cwd()):
        try:
            if any(p.name.upper() == "ERB" and p.is_dir() for p in folder.iterdir()):
                return folder
        except OSError:
            continue
    return None


def launch_gui(game=None, *, debug=False):
    """Open the standalone GUI. Never retry CLI after starting a game."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except (ImportError, OSError) as exc:
        raise GuiUnavailable(str(exc)) from exc
    try:
        root = tk.Tk()
    except (tk.TclError, OSError) as exc:
        raise GuiUnavailable(str(exc)) from exc
    engine = default_engine(ROOT)
    try:
        folder = Path(game).expanduser().resolve() if game else _game_folder(engine)
        if folder is None:
            from .ui_settings import load_language
            root.withdraw()
            title = "Select the game folder" if load_language() == "en" else "ゲームフォルダーを選択"
            selected = filedialog.askdirectory(parent=root, mustexist=True, title=title)
            if not selected:
                return 0
            folder = Path(selected).resolve()
            root.deiconify()
        if folder.is_dir() and folder.name.upper() == "ERB":
            folder = folder.parent
        argv = [str(folder), "--engine", str(engine)]
        if debug:
            argv.append("--debug")
        main(argv, root=root)
        return 0
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass  # GameClient normally destroys its root on shutdown.


def main(argv=None, *, root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("--engine", type=Path, default=default_engine(ROOT))
    parser.add_argument("--entry")
    parser.add_argument("--analysis", nargs="+", type=Path, metavar="ERB_OR_FOLDER",
                        help="Analyze these sources with the game's configuration and write Analysis.log")
    parser.add_argument("--debug", action="store_true", help="Enable the ERB debug window")
    io = parser.add_mutually_exclusive_group()
    io.add_argument("--record", type=Path)
    io.add_argument("--replay", type=Path)
    parser.add_argument("--stdio", action="store_true", help="Relay public JSONL on stdin/stdout without Tk")
    parser.add_argument("--translation-profile", type=Path)
    args = parser.parse_args(argv)
    if args.analysis and args.entry:
        parser.error("--analysis and --entry are mutually exclusive")
    base = engine_command(args.engine)
    cmd = base + [str(args.game.resolve()), "--jsonl-api", "--jsonl-version", "2"]
    if args.analysis:
        cmd.extend(["--analysis", *(str(p.resolve()) for p in args.analysis)])
    if args.debug:
        cmd.append("--debug")
    if args.entry:
        cmd.extend(("--entry", args.entry))
    if args.replay:
        print(replay(cmd, args.replay))
        return
    if not args.stdio:
        import tkinter as tk
        from .menus import GameClient
        if root is None:
            root = tk.Tk()
    trace = args.record.open("xb") if args.record else None
    runtime = app = None
    try:
        runtime = Pipe(cmd, trace)
        if root is None:
            relay(runtime)
            if runtime.proc.wait(timeout=2):
                raise SystemExit(runtime.proc.returncode)
        else:
            app = GameClient(root, runtime, game=args.game.resolve(), engine=args.engine)
            if args.translation_profile:
                root.after_idle(app.switch_profile, args.translation_profile)
            root.mainloop()
    finally:
        if app is not None:
            app.stop_translation()
        if runtime is not None:
            runtime.close()
        if trace:
            trace.close()


if __name__ == "__main__":
    main()
