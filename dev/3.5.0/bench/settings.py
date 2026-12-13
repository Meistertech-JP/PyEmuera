"""Capture the stock settings dialog at the first wait. Do not save."""
from pathlib import Path
import sys
import time
import tkinter as tk

from capture import window
from measure import check
from reference_gui.menus import GameClient
from reference_gui.wire import Pipe


def capture_settings():
    check()
    out = Path("settings")
    out.mkdir(exist_ok=True)
    root = tk.Tk()
    game = Path("canvas").resolve()
    engine = Path("PyEmuera.pyz").resolve()
    pipe = Pipe([sys.executable, "-B", str(engine), str(game), "--jsonl-api",
                 "--jsonl-version", "2", "--seed", "350"])
    try:
        app = GameClient(root, pipe, game=game, engine=engine)
        deadline = time.monotonic() + 35
        opened = False
        while time.monotonic() < deadline:
            root.update()
            if not opened and app.input and app.frame and not app.frames:
                app.settings()
                opened = True
            if app.settings_window and app.settings_window.winfo_ismapped():
                root.update_idletasks()
                window(app.settings_window.winfo_id(), out / "settings.png")
                app.settings_window.dismiss()
                return
            time.sleep(.005)
        raise TimeoutError("No settings dialog")
    finally:
        pipe.close()
        root.destroy()


if __name__ == "__main__":
    capture_settings()
