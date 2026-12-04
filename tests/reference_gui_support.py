"""Window setup shared by tests of the optional Tk client."""


def create_tk_root(case, *, cleanup=True):
    """Open a real test window, with automatic cleanup by default."""
    try:
        import tkinter as tk
    except ModuleNotFoundError as exc:
        if exc.name not in ("tkinter", "_tkinter"):
            raise
        case.skipTest(f"Tk window requires the optional Python module {exc.name!r}")

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        reason = str(exc)
        if (reason == "no display name and no $DISPLAY environment variable"
                or reason.startswith(("couldn't connect to display ", "couldn't open display "))):
            case.skipTest(f"Tk cannot open a display: {reason}")
        raise
    if cleanup:
        case.addCleanup(root.destroy)
    return root
