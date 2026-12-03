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

from .wire import MAX_LINE, Pipe, encode, read_record, replay


def default_engine(root):
    source = root / "run_pyemuera.py"
    return source if source.is_file() else root / "PyEmuera.pyz"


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("--engine", type=Path, default=default_engine(Path(__file__).resolve().parents[2]))
    parser.add_argument("--entry")
    parser.add_argument("--debug", action="store_true", help="Enable the ERB debug window")
    io = parser.add_mutually_exclusive_group()
    io.add_argument("--record", type=Path)
    io.add_argument("--replay", type=Path)
    parser.add_argument("--stdio", action="store_true", help="Relay public JSONL on stdin/stdout without Tk")
    parser.add_argument("--translation-profile", type=Path)
    args = parser.parse_args(argv)
    base = [sys.executable, "-B", *(["-S"] if sys.flags.no_site else []), "-u", str(args.engine.resolve())]
    cmd = base + [str(args.game.resolve()), "--jsonl-api", "--jsonl-version", "2"]
    if args.debug:
        cmd.append("--debug")
    if args.entry:
        cmd.extend(("--entry", args.entry))
    if args.replay:
        print(replay(cmd, args.replay))
        return
    root = None
    if not args.stdio:
        import tkinter as tk
        from .menus import GameClient
        root = tk.Tk()
    trace = args.record.open("xb") if args.record else None
    runtime = translation = None
    try:
        runtime = Pipe(cmd, trace)
        if root is None:
            relay(runtime)
            if runtime.proc.wait(timeout=2):
                raise SystemExit(runtime.proc.returncode)
        else:
            if args.translation_profile:
                translation = Pipe(base + ["--translation-jsonl", "--profile", str(args.translation_profile.resolve())])
            GameClient(root, runtime, translation, game=args.game.resolve())
            root.mainloop()
    finally:
        for peer in (runtime, translation):
            if peer:
                peer.close()
        if trace:
            trace.close()


if __name__ == "__main__":
    main()
