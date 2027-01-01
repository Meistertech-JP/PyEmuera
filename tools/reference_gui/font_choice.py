"""Language-specific fallback for a single Tk interpreter. No font installation."""
import sys
import tkinter.font as tkfont
import unicodedata
from functools import lru_cache

_LANG = {"japanese": "ja", "chinese-hans": "zh-cn", "chinese-hant": "zh-tw",
         "korean": "ko", "jp": "ja"}
_FACES = {
    "ja": ("JP", ("Noto Sans JP", "IPAexゴシック", "IPAexGothic", "IPAGothic",
                   "IPAゴシック", "Hiragino Sans", "Yu Gothic", "Meiryo"),
           ("Noto Serif JP", "IPAex明朝", "IPAexMincho", "IPAMincho", "Hiragino Mincho ProN"),
           ("IPAGothic", "IPAゴシック", "VL Gothic", "MS Gothic")),
    "zh-cn": ("SC", ("Noto Sans SC", "Microsoft YaHei", "PingFang SC", "WenQuanYi Zen Hei"),
              ("Noto Serif SC", "SimSun"), ()),
    "zh-tw": ("TC", ("Noto Sans TC", "Microsoft JhengHei", "PingFang TC"),
              ("Noto Serif TC", "PMingLiU"), ()),
    "zh-hk": ("HK", ("Noto Sans HK", "PingFang HK"), ("Noto Serif HK",), ()),
    "ko": ("KR", ("Noto Sans KR", "Malgun Gothic", "Apple SD Gothic Neo"),
           ("Noto Serif KR", "Batang"), ("GulimChe",)),
}


def language(value):
    lang = str(value).strip().lower().replace("_", "-")
    lang = _LANG.get(lang, lang)
    if lang.startswith("zh"):
        if "hk" in lang:
            return "zh-hk"
        return "zh-tw" if any(v in lang for v in ("hant", "tw", "mo")) else "zh-cn"
    return lang.split("-")[0]


def key(name):
    return unicodedata.normalize("NFKC", name).casefold()


def choose(families, requested, lang, default):
    """Keep explicit families, even when the user prefers another regional face."""
    wanted = key(requested)
    if wanted in families:
        return families[wanted], "installed"
    face = _FACES.get(language(lang))
    if face:
        suffix, sans, serif, fixed = face
        mono = any(v in wanted for v in ("mono", "fixed", "courier", "等幅")) or wanted in (
            "ms ゴシック", "ms gothic", "ms 明朝", "ms mincho")
        mincho = any(v in wanted for v in ("明朝", "mincho", "ming", "song", "serif")) and "sans" not in wanted
        roman = ("Noto Serif CJK " + suffix, *serif)
        gothic = ("Noto Sans CJK " + suffix, *sans)
        names = roman + gothic if mincho else gothic + roman
        if mono and not mincho:
            names = ("Noto Sans Mono CJK " + suffix, *fixed) + names
        for name in names:
            if key(name) in families:
                return families[key(name)], "language-fallback" if requested else "language-default"
    return default, "platform-default"


class TkFonts:
    def __init__(self, root):
        self.root = root
        self.installed = {key(f): f for f in tkfont.families(root) if not f.startswith("@")}
        self.original = {name: root.tk.call("font", "actual", name, "-family")
                         for name in tkfont.names(root) if name.startswith("Tk")}
        self.default = self.original["TkDefaultFont"]
        self.resolve = lru_cache(maxsize=256)(self._resolve)

    def _resolve(self, requested, lang):
        # Windows also accepts localized aliases not enumerated in Tk's family list.
        if sys.platform == "win32" and requested and key(requested) in (
                "ms ゴシック", "ms gothic", "ms 明朝", "ms mincho", "mspゴシック", "ms pgothic"):
            return requested, "windows-alias"
        return choose(self.installed, requested, lang, self.default)

    def interface(self, lang):
        if sys.platform == "win32":
            return
        for name, original in self.original.items():
            # Change only named UI fonts in this interpreter. Track the defaults
            # separately so that switching UI language cannot change game metrics.
            wanted = "monospace" if name == "TkFixedFont" else ""
            family, why = self.resolve(wanted, lang)
            if why == "platform-default":
                family = original
            self.root.tk.call("font", "configure", name, "-family", family)
