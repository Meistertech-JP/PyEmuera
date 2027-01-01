"""Select a frontend before importing Tk, the VM or a JSONL service."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__


def parser():
    p = argparse.ArgumentParser(
        prog='PyEmuera',
        description='ぱみゅーら - independent Python implementation for Emuera1824+v24 variants.',
    )
    p.add_argument(
        'game', nargs='?', help='Game folder with ERB/CSV, ERB folder, or one ERB file'
    )
    p.add_argument('--version', action='version', version='PyEmuera ' + __version__)
    p.add_argument(
        '--describe',
        metavar='NAME',
        help='Print the bundled command/function/syntax/variable contract without loading a game',
    )
    p.add_argument(
        '--analysis',
        nargs='+',
        metavar='ERB_OR_FOLDER',
        help='Native-style analysis only; writes UTF-16 Analysis.log without game flow',
    )
    p.add_argument(
        '--analysis-root',
        metavar='GAME',
        help='Configuration/CSV root for --analysis (default inferred from first target)',
    )
    p.add_argument(
        '--analysis-log',
        metavar='FILE.log',
        help='Analysis transcript destination (default GAME/Analysis.log)',
    )
    p.add_argument(
        '--check',
        action='store_true',
        help='Static inventory and declaration validation; no game flow',
    )
    p.add_argument(
        '--report', metavar='FILE.json', help='Write static compatibility report'
    )
    p.add_argument(
        '--error-report',
        metavar='FILE.json',
        help='Write error details if the run fails',
    )
    p.add_argument(
        '--session-report',
        metavar='FILE.json',
        help='Record source hashes, reached functions, bounded instruction history and outcome',
    )
    p.add_argument(
        '--record-inputs',
        metavar='FILE.json',
        help='Opt in to recording actual input text for replay; review before sharing',
    )
    p.add_argument(
        '--profile-vm',
        metavar='FILE.json',
        help='Opt-in instrumented VM time/back-edge report; affects real-time speed',
    )
    p.add_argument(
        '--trace-vars',
        help='Comma-separated watched variables; requires --trace-report',
    )
    p.add_argument(
        '--trace-functions', help='Comma-separated function-entry watchpoints'
    )
    p.add_argument(
        '--trace-report',
        metavar='FILE.json',
        help='Opt-in variable values/character names; review before sharing',
    )
    p.add_argument(
        '--unbuffered-output',
        action='store_true',
        help='Disable terminal write coalescing for diagnostics',
    )
    p.add_argument(
        '--overwrite-reports',
        action='store_true',
        help='Explicitly allow replacing existing JSON reports (never ERB/CSV/save files)',
    )
    p.add_argument(
        '--save-format',
        choices=('json', 'emuera-text', 'emuera-binary'),
        help='Writable format in .pyemuera only; existing native .sav files are read automatically',
    )
    p.add_argument(
        '--native-rng',
        choices=('source', 'restore'),
        default=None,
        help='source: only ERB INITRAND/DUMPRAND synchronizes native RANDDATA; restore: automatically roundtrip it',
    )
    p.add_argument(
        '--allow-rng-reseed',
        action='store_true',
        help='Explicitly allow a fresh SFMT state when exporting a legacy Python-RNG JSON save',
    )
    p.add_argument(
        '--color',
        choices=('auto', 'always', 'never'),
        default='auto',
        help='ANSI text color/style; auto enables it only on a terminal',
    )
    p.add_argument(
        '--renderer',
        choices=('auto', 'diff', 'stream'),
        default='auto',
        help='auto: retained frame when repaint is needed; diff: force; stream: append until a global background repaint, then retain the main-screen viewport',
    )
    p.add_argument(
        '--columns',
        type=int,
        default=100,
        help='Logical text width for rule strings; default 100',
    )
    p.add_argument(
        '--layout',
        choices=('terminal', 'raw'),
        default='terminal',
        help='Project CP932 logical cells for a modern terminal (default), or emit original characters',
    )
    p.add_argument(
        '--ambiguous-width',
        type=int,
        choices=(1, 2),
        default=1,
        help='Actual terminal width of Unicode ambiguous characters, normally 1',
    )
    p.add_argument(
        '--encoding',
        default='auto',
        help='auto: Emuera BOM/CP932 contract; explicit cp932/utf-8/etc. is a strict override',
    )
    p.add_argument(
        '--entry',
        help='Run one @function first; BEGIN/LOADDATA still enter system flow',
    )
    p.add_argument(
        '--inputs', type=Path, help='UTF-8 lines or a PyEmueraInput1 JSON replay'
    )
    waits = p.add_mutually_exclusive_group()
    waits.add_argument(
        '--no-wait',
        dest='no_wait',
        action='store_const',
        const=True,
        default=None,
        help='WAIT does not consume input',
    )
    waits.add_argument(
        '--wait',
        dest='no_wait',
        action='store_const',
        const=False,
        help='WAIT consumes input (default for a new session)',
    )
    p.add_argument(
        '--seed',
        type=int,
        help='Emuera SFMT seed (low 32 bits); old Python JSON retains its old RNG stream',
    )
    p.add_argument(
        '--allow-replay-mismatch',
        action='store_true',
        help='Allow changed source/engine/settings for diagnostics; prints a warning',
    )
    p.add_argument(
        '--max-steps',
        type=int,
        default=0,
        help='Cumulative instruction limit; default 0 is unlimited, N > 0 stops at the configured limit',
    )
    p.add_argument('--max-frames', type=int, default=4096, help='ERB call-stack budget')
    p.add_argument('--expression-backend', choices=('legacy', 'closures'), default=None,
                   help='Expression evaluator (default: legacy; experimental closures are opt-in)')
    p.add_argument('--debug', action='store_true', help='Enable [IF_DEBUG] blocks')
    p.add_argument(
        '--traceback',
        action='store_true',
        help='Show Python tracebacks for engine debugging',
    )
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--diagnose', action='store_true',
                       help='Show local environment information as JSON (standalone pyz or source tree)')
    modes.add_argument('--gui', action='store_true',
                       help='Open the GUI (optional --debug and GAME). Default for interactive zipapp launch without arguments')
    modes.add_argument('--cli', action='store_true', help='Use the terminal even without a game argument')
    modes.add_argument('--jsonl-api', action='store_true', help='Serve the JSON Lines external API on stdin/stdout')
    modes.add_argument('--translation-jsonl', action='store_true', help='Serve the independent translation JSONL service')
    p.add_argument('--jsonl-version', type=int, choices=(1, 2), help='Runtime JSONL protocol version (default 1)')
    p.add_argument('--profile', type=Path, help='JSON profile for --translation-jsonl')
    return p


def _terminal(stream):
    if not stream.isatty():
        return False
    if sys.platform != 'win32':
        return True
    # Windows also reports NUL as a tty. Only query the actual stream's
    # console mode, without opening a console or changing its settings.
    import ctypes
    import msvcrt
    from ctypes import wintypes
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(wintypes.DWORD())))


def interactive():
    """Missing pythonw handles are not pipes. Unknown hosts stay on the CLI."""
    windowed = sys.platform == 'win32' and Path(sys.executable or '').stem.lower().startswith(('pythonw', 'pypyw'))
    try:
        return all(windowed if stream is None else _terminal(stream)
                   for stream in (sys.stdin, sys.stdout))
    except (AttributeError, ImportError, OSError, TypeError, ValueError):
        return False


def prepare(argv=None, *, zipapp=False):
    """Return parsed CLI options or the exit status of a completed frontend."""
    args = list(sys.argv[1:] if argv is None else argv)
    p = parser()
    options = p.parse_args(args)
    if options.describe is not None:
        import json
        from .registry import describe
        details = describe(options.describe)
        print(json.dumps(details, ensure_ascii=False, indent=2))
        return 0 if len(details) > 2 else 2
    if options.jsonl_version is not None and not options.jsonl_api:
        p.error('--jsonl-version requires --jsonl-api')
    if options.profile is not None and not options.translation_jsonl:
        p.error('--profile requires --translation-jsonl')
    if options.diagnose:
        if not zipapp and not (Path(__file__).resolve().parents[1] / 'tools/reference_gui/environment_report.py').is_file():
            p.error('For the environment report, run python PyEmuera.pyz --diagnose')
        import json
        from tools.reference_gui.environment_report import collect
        from .graphics_draw import image_backend
        print(json.dumps(collect(version=__version__, backend=image_backend()), indent=2))
        return 0

    if options.gui:
        # argparse already identified the mode and positional path. Reject
        # even explicit defaults (--color auto) instead of silently dropping them.
        for arg in args:
            if arg == '--':
                break
            if arg.startswith('--') and arg not in ('--gui', '--debug'):
                p.error('--gui accepts only --debug and an optional game path')
        if not interactive():
            p.error('--gui requires unredirected standard input and output; use --cli for automation')
    elif args or not zipapp or not interactive():
        return options

    # pip installs the engine and CLI only. Do not resolve an unrelated
    # top-level "tools" package when running the installed command.
    if not zipapp and not (Path(__file__).resolve().parents[1] / "tools/reference_gui/__main__.py").is_file():
        p.error('For the GUI, run python PyEmuera.pyz --gui GAME')
    from tools.reference_gui.__main__ import GuiUnavailable, launch_gui
    try:
        return launch_gui(options.game, debug=options.debug)
    except GuiUnavailable as exc:
        if options.gui:
            message = f'Cannot start GUI ({exc}). Try: python PyEmuera.pyz --cli GAME'
            if sys.stderr is None and sys.platform == 'win32':
                import ctypes
                ctypes.windll.user32.MessageBoxW(None, message, 'PyEmuera', 0x10)
            else:
                print(message, file=sys.stderr)
            return 1
        return options


def entrypoint():
    """Only the standalone zipapp opts into implicit GUI startup."""
    result = prepare(zipapp=True)
    if isinstance(result, int):
        raise SystemExit(result)
    from .cli import entrypoint as run_cli
    run_cli(result)
