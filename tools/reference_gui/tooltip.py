"""Display the published HTML or background-button title under the pointer."""
import tkinter as tk


class Tooltip:
    def __init__(self, canvas):
        self.canvas = canvas
        self.target = None
        self.job = None
        self.window = None
        self.point = (0, 0)

    def clear(self):
        if self.job is not None:
            self.canvas.after_cancel(self.job)
            self.job = None
        self.hide()
        self.target = None

    def hide(self):
        self.job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None

    def update(self, identity, title, settings, x, y):
        self.point = (x, y)
        if not title:
            self.clear()
            return
        target = (identity, title, settings)
        if target == self.target:
            return
        self.clear()
        self.target = target
        self.job = self.canvas.after(settings.get("delay", 500), self.show)

    def show(self):
        self.job = None
        _, title, settings = self.target
        win = self.window = tk.Toplevel(self.canvas, takefocus=False)
        win.withdraw()
        win.overrideredirect(True)
        windows = win.tk.call("tk", "windowingsystem") == "win32"
        foreground = "SystemInfoText" if windows else "#000000"
        background = "SystemInfoBackground" if windows else "#ffffe1"
        if "foreground" in settings:
            foreground = f"#{settings['foreground']:06x}"
        if "background" in settings:
            background = f"#{settings['background']:06x}"
        label = tk.Label(win, text=title, foreground=foreground, background=background,
                         justify="left", relief="solid", borderwidth=1, padx=3)
        label.pack()
        x, y = self.point
        x += self.canvas.winfo_rootx()
        y += self.canvas.winfo_rooty() + 18
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.lift()
        # Native duration zero delegates to the host's ordinary tooltip lifetime.
        self.job = self.canvas.after(settings.get("duration") or 5000, self.hide)
