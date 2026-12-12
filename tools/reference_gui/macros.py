"""Emuera's 10 groups of 12 function-key macros in the game-local macro.txt."""
import codecs
from collections import deque
import os
import re
import tempfile


class Macros:
    def __init__(self, game):
        self.path = game / "macro.txt"
        self.group = 0
        self.names = [f"マクログループ{i}に設定" for i in range(10)]
        self.slots = [[""] * 12 for _ in self.names]
        self.dirty = False
        if not self.path.exists() or not self.path.resolve().is_relative_to(game.resolve()):
            return
        data = self.path.read_bytes()
        encoding = ("utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-16" if
                    data.startswith((codecs.BOM_UTF16_BE,codecs.BOM_UTF16_LE)) else "cp932")
        for line in data.decode(encoding,errors="replace").splitlines():
            group = re.fullmatch(r"グループ([0-9]):(.+)",line)
            slot = re.fullmatch(r"(?:G([1-9]):)?マクロキーF(1[0-2]|[1-9]):(.*)",line)
            if group:
                self.names[int(group[1])] = group[2]
            elif slot:
                self.slots[int(slot[1] or 0)][int(slot[2])-1] = slot[3]

    def set(self, index, text):
        if text and self.slots[self.group][index] != text:
            self.slots[self.group][index] = text
            self.dirty = True

    def save(self):
        if not self.dirty:
            return
        lines = [f"グループ{g}:{name}" for g,name in enumerate(self.names)]
        for g,group in enumerate(self.slots):
            prefix = f"G{g}:" if g else ""
            lines.extend(f"{prefix}マクロキーF{i}:{v}" for i,v in enumerate(group,1))
        with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:
            temp = f.name
        try:
            with open(temp,"wb") as f:
                f.write(("\r\n".join(lines)+"\r\n").encode("cp932","replace"))
            os.replace(temp,self.path)
            self.dirty = False
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


# EmueraConsole.cs:740,815–924,979–1051. Process the entire entry before
# truncating ONEINPUT. F-keys only restore text; the grammar also applies to
# ordinary typed entries even when UseKeyMacro is off.
def input_parts(text, limit=1 << 20):
    if len(text) > limit:
        raise ValueError("input expansion")
    if "(" in text:
        # Each nested group owns its own \e ... \n suppression flag.
        stack = []
        out, skip_n = [], False
        i = total = 0
        while i < len(text) or stack:
            if i == len(text) or (text[i] == ")" and stack):
                chunk = "".join(out)
                out, skip_n = stack.pop()
                if i < len(text):
                    i += 1
                    if text.startswith("*", i):
                        i += 1
                        start = i
                        while i < len(text) and text[i].isnumeric():
                            i += 1
                        digits = text[start:i].lstrip("0")
                        count = (int(digits) if len(digits) <= 10 and digits.isascii()
                                 and digits.isdigit() else 0)
                        if count > 2147483647:
                            count = 0
                        total += (count - 1) * len(chunk)
                        if total > limit:
                            raise ValueError("input expansion")
                        chunk *= count
                out.append(chunk)
                continue
            ch = text[i]
            i += 1
            if ch == "(":
                if len(stack) >= 64:
                    raise ValueError("input nesting")
                stack.append((out, skip_n))
                out, skip_n = [], False
                continue
            if ch == "\\":
                ch = text[i:i+1] or "\0"
                if i < len(text):
                    i += 1
                if ch == "e":
                    ch, skip_n = "\\e\n", True
                elif ch == "n":
                    ch, skip_n = ("" if skip_n else "\n"), False
                elif ch == "r":
                    ch = "\r"
                elif ch == "\n":
                    continue
            total += len(ch)
            if total > limit:
                raise ValueError("input expansion")
            out.append(ch)
        text = "".join(out)
    return re.split(r"\\n|\r\n?|\n", text)


class InputSequence:
    """One acknowledged GUI entry at a time. Never carry a tail across epochs."""
    def __init__(self, app):
        self.app = app
        self.parts = self.job = self.wait = None

    def stop(self):
        if self.job is not None:
            self.app.root.after_cancel(self.job)
        self.parts = self.job = self.wait = None

    def start(self, text, skip):
        app = self.app
        try:
            parts = input_parts(text)
        except ValueError:
            app.status.set(app.ui_text("input.macro_limit"))
            return "break"
        app.remember_input(text)
        app.one_prefix = ""
        self.parts = deque(parts)
        self.advance(app.input, skip)
        return "break"

    def event(self, msg):
        if self.parts is None:
            return
        event = msg.get("event")
        if event in ("session.ended", "input.expired"):
            self.stop()
        elif event == "input.accepted":
            if self.wait is None or self.wait["input_id"] != msg["input_id"] or not self.parts:
                self.stop()
            else:
                self.wait = None
        elif event == "input.requested":
            if self.wait is not None or self.job is not None or msg["kind"] == "mousekey":
                self.stop()
            else:
                self.schedule(msg)

    def schedule(self, wait):
        # Yield to Tk, including Escape, before the next part. No nested update().
        self.job = self.app.root.after(1, self.advance, wait)

    def advance(self, wait, skip=False):
        app = self.app
        self.job = None
        if app.closed or app.runtime_failed or app.input is not wait or wait["kind"] == "mousekey":
            self.stop()
            return
        text = self.parts.popleft()
        if r"\e" in text:
            text, skip = text.replace(r"\e", ""), True
        kind = wait["kind"]
        if "one_" in kind:
            text = text[:1]
        integer = "integer" in kind
        if integer:
            text = text.strip()
            valid = ((not text and wait.get("default") is not None)
                     or (re.fullmatch(r"[+-]?[0-9]{1,20}", text)
                         and -(1 << 63) <= int(text) < (1 << 63)))
            if not valid:
                # A rejected Int64 leaves the native program on the same wait.
                if self.parts:
                    self.schedule(wait)
                else:
                    self.stop()
                return
        self.wait = wait
        params = {"input_id": wait["input_id"],
                  "value": {"type": "integer" if integer else "string", "value": text}}
        if skip:
            params["message_skip"] = True
        owner = self.parts

        def finish(result):
            if self.parts is owner and not result["accepted"]:
                self.stop()

        def failed(error):
            if self.parts is owner:
                self.stop()
                app.status.set(str(error))

        app.request("input.submit", params, finish, failed)
