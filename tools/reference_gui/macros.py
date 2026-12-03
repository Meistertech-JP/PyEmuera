"""Emuera's 10 groups of 12 function-key macros in the game-local macro.txt."""
import codecs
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
