"""Two-column watch list and the multiline editor for pasting ERB expressions."""
import tkinter as tk
from tkinter import ttk


def scrolled_text(parent, *, editable=False):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    box = tk.Text(frame, wrap="none", width=30, height=3, exportselection=False,
                  state="normal" if editable else "disabled")
    box.grid(row=0, column=0, sticky="nsew")
    vertical = ttk.Scrollbar(frame, command=box.yview)
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=box.xview)
    horizontal.grid(row=1, column=0, sticky="ew")
    box.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    return box


def show_text(box, text):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("end", text)
    box.configure(state="disabled")


class WatchPane(ttk.Frame):
    def __init__(self, parent, dialog):
        super().__init__(parent)
        self.dialog = dialog
        self.rows = []
        self.editing = None
        self.bulk = False
        bar = ttk.Frame(self)
        bar.pack(side="bottom", pady=3)
        self.buttons = {}
        for key, callback in (("bulk", self.toggle), ("evaluate", dialog.store),
                              ("load", dialog.reload_watch), ("save", dialog.save_watch)):
            button = self.buttons[key] = ttk.Button(bar, command=callback, width=-5)
            button.pack(side="left", padx=2)

        self.listing = ttk.Frame(self)
        self.listing.pack(fill="both", expand=True)
        self.listing.columnconfigure(0, weight=1)
        self.listing.rowconfigure(0, weight=1)
        tree = self.tree = ttk.Treeview(self.listing, columns=("expression", "value"),
                                        show="headings", selectmode="browse", height=6)
        tree.column("expression", width=147, minwidth=65)
        tree.column("value", width=97, minwidth=65)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(self.listing, command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")

        def scrolled(first, last):
            scroll.set(first, last)
            self.position_editor()

        tree.configure(yscrollcommand=scrolled)
        tree.bind("<Configure>", self.position_editor)
        tree.bind("<B1-Motion>", self.position_editor, add=True)
        tree.bind("<ButtonRelease-1>", self.click)
        tree.bind("<F2>", self.begin_edit)
        tree.bind("<Return>", self.begin_edit)
        tree.bind("<Delete>", self.remove)
        tree.bind("<Control-Return>", lambda _: dialog.store())
        self.editor = ttk.Entry(tree, exportselection=False)
        self.editor.bind("<Return>", self.accept)
        self.editor.bind("<KP_Enter>", self.accept)
        self.editor.bind("<Escape>", self.cancel)
        self.editor.bind("<Control-Return>", lambda _: dialog.store())
        self.editor.bind("<Tab>", self.accept)

        self.multiline = ttk.Frame(self)
        self.watch = scrolled_text(self.multiline, editable=True)
        self.watch.bind("<Control-Return>", lambda _: dialog.store())
        self.values = scrolled_text(self.multiline)
        self.replace([])

    def set_language(self, text):
        for key in self.tree["columns"]:
            self.tree.heading(key, text=text(key))
        for key, button in self.buttons.items():
            button.configure(text=text("list" if self.bulk and key == "bulk" else key))

    def set_enabled(self, enabled):
        self.watch.configure(state="normal" if enabled else "disabled")
        self.editor.state(["!disabled" if enabled else "disabled"])
        for button in self.buttons.values():
            button.state(["!disabled" if enabled else "disabled"])

    def toggle(self):
        if self.bulk:
            self.sync()
            self.multiline.pack_forget()
            self.listing.pack(fill="both", expand=True)
            self.tree.focus_set()
        else:
            self.commit()
            self.listing.pack_forget()
            self.multiline.pack(fill="both", expand=True)
            self.watch.focus_set()
        self.bulk = not self.bulk
        self.set_language(self.dialog.text)

    def expressions(self):
        return [line for line in self.watch.get("1.0", "end-1c").splitlines() if line.strip()]

    def replace(self, rows):
        self.rows = rows
        self.watch.configure(state="normal")
        self.watch.delete("1.0", "end")
        self.watch.insert("1.0", "\n".join(row["expression"] for row in rows))
        self.draw()

    def sync(self):
        """Keep the multiline draft intact, even when some lines are blank."""
        expressions = self.expressions()
        if expressions != [r["expression"] for r in self.rows]:
            self.rows = [{"expression": line} for line in expressions]
            self.draw()
        return expressions

    def draw(self):
        # Reuse the items, keeping selection, scroll position and any open editor.
        tree = self.tree
        items = tree.get_children()
        lines = []
        for index, row in enumerate([*self.rows, {"expression": ""}]):
            if index >= len(items):
                tree.insert("", "end", iid=str(index))
            value = row["error"]["message"] if "error" in row else row.get("value", "")
            tree.item(str(index), values=(row["expression"], value))
            if row["expression"]:
                lines.append(row["expression"] + " = " + value)
        for item in items[len(self.rows) + 1:]:
            tree.delete(item)
        if not tree.focus():
            tree.focus("0")
        show_text(self.values, "\n".join(lines))

    def click(self, event):
        item = self.tree.identify_row(event.y)
        if not self.dialog.can_edit() or not item or self.tree.identify_region(event.x, event.y) != "cell":
            self.position_editor()
            return
        index = int(item)
        if self.editing is not None and self.editing != index:
            removed = self.editing < index and not self.editor.get().strip()
            self.commit()
            index -= int(removed)
        self.tree.focus(str(index))
        self.begin_edit()

    def begin_edit(self, event=None):
        if not self.dialog.can_edit() or self.bulk:
            return "break"
        item = self.tree.focus()
        if self.editing is None and item:
            self.editing = int(item)
            self.tree.selection_set(item)
            self.tree.see(item)
            self.position_editor()
            self.editor.delete(0, "end")
            if self.editing < len(self.rows):
                self.editor.insert(0, self.rows[self.editing]["expression"])
            self.editor.selection_range(0, "end")
        self.editor.focus_set()
        return "break"

    def position_editor(self, event=None):
        if self.editing is not None:
            box = self.tree.bbox(str(self.editing), "expression")
            if box:
                x, y, width, height = box
                self.editor.place(x=x, y=y, width=width, height=height)
            else:
                self.editor.place_forget()

    def cancel(self, event=None):
        self.editing = None
        self.editor.place_forget()
        self.tree.focus_set()
        return "break"

    def accept(self, event=None):
        self.commit()
        self.tree.focus_set()
        return "break"

    def remove(self, event=None):
        if self.dialog.can_edit() and self.tree.focus():
            self.begin_edit()
            self.editor.delete(0, "end")
            self.accept()
        return "break"

    def commit(self, *, notify=True):
        """Commit the active row once. Saving/closing must never run an expression."""
        if self.editing is None:
            return
        index, self.editing = self.editing, None
        expression = self.editor.get()
        self.editor.place_forget()
        if not expression.strip():
            if index == len(self.rows):
                return
            self.rows.pop(index)
        elif index == len(self.rows):
            self.rows.append({"expression": expression})
        elif expression == self.rows[index]["expression"]:
            return
        else:
            self.rows[index] = {"expression": expression}
        self.replace(self.rows)
        self.tree.focus(str(index))
        self.tree.selection_set(str(index))
        if notify:
            self.dialog.row_changed(self.rows[index] if expression.strip() else None)
