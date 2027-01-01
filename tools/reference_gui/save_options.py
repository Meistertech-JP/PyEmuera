"""Per-game save-format preferences for the reference GUI.

Only a format identifier is stored. The game path is used as a one-way key and
is never written to the preferences file or its name.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .ui_settings import settings_directory


FORMATS = ("json", "emuera-text", "emuera-binary")
DEFAULT_FORMAT = "json"

_LABELS = {
    "ja": {
        "menu": "保存形式（次回起動）",
        "json": "PyEmuera JSON",
        "emuera-text": "Emuera テキスト",
        "emuera-binary": "Emuera バイナリ",
        "info": "保存先と制限",
        "saved": "このゲームを次に起動したときから新しい保存形式を使います。",
        "failed": "保存形式の設定を保存できませんでした。ゲーム側のファイルは変更していません。",
        "info_body": (
            "JSONは .pyemuera/saves/、Emueraテキストとバイナリは共通の"
            " .pyemuera/native-saves/ に保存します。同じ番号を保存するとその保存先を上書きします。"
            "読み込みは選択した保存先、もう一方、本家の .sav の順です。"
            "選択だけでは既存セーブを変更しません。Emuera形式でも"
            "ゲーム状態のすべてを保存できるとは限りません。"
            "設定はユーザー設定フォルダー内のGUI専用ファイルに保存し、"
            "ゲームのパスや設定ファイルは書き込みません。"
        ),
    },
    "en": {
        "menu": "Save format (next launch)",
        "json": "PyEmuera JSON",
        "emuera-text": "Emuera text",
        "emuera-binary": "Emuera binary",
        "info": "Save location and limits",
        "saved": "Saved for the next launch. The running game keeps its current format.",
        "failed": "Could not save the format preference. No game files were changed.",
        "info_body": (
            "JSON uses .pyemuera/saves/. Text and binary share .pyemuera/native-saves/. "
            "Saving to the same slot replaces it in the selected folder. Loading checks "
            "that folder first, then the other folder, then original Emuera saves. "
            "Changing the preference alone leaves saves untouched. Emuera formats may "
            "not preserve every part of every game state. The "
            "preference is stored in a GUI-only file in the user configuration folder; "
            "no game path or game configuration file is written."
        ),
    },
}


def _game_key(game) -> str:
    path = Path(game).expanduser().resolve(strict=False)
    identity = os.path.normcase(str(path))
    return hashlib.sha256(os.fsencode(identity)).hexdigest()


def _preference_path(game) -> Path:
    return settings_directory() / "save-options" / (_game_key(game) + ".json")


def load_save_format(game, *, default=DEFAULT_FORMAT) -> str | None:
    """Load a game's GUI preference, falling back safely to the historical default."""
    try:
        path = _preference_path(game)
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, RuntimeError, UnicodeError, ValueError):
        return default
    if (isinstance(data, dict) and data.get("version") == 1
            and data.get("save_format") in FORMATS):
        return data["save_format"]
    return default


def save_save_format(game, save_format: str) -> None:
    """Atomically persist only the validated format identifier."""
    if save_format not in FORMATS:
        raise ValueError("Invalid save format")
    path = _preference_path(game)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({"version": 1, "save_format": save_format}, stream)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def add_save_options_menu(menu_bar, game, language="ja"):
    """Add and return a bilingual format submenu; changes apply next launch.

    The caller owns menu placement and lifecycle (including rebuilding it when
    the GUI language changes).
    """
    import tkinter as tk
    from tkinter import messagebox

    lang = "en" if language == "en" else "ja"
    labels = _LABELS[lang]
    current = tk.StringVar(master=menu_bar, value=load_save_format(game))
    submenu = tk.Menu(menu_bar, tearoff=False)

    def choose(value):
        try:
            save_save_format(game, value)
        except (OSError, ValueError):
            messagebox.showerror(labels["menu"], labels["failed"], parent=menu_bar.winfo_toplevel())
            current.set(load_save_format(game))
            return
        current.set(value)
        messagebox.showinfo(labels["menu"], labels["saved"], parent=menu_bar.winfo_toplevel())

    for value in FORMATS:
        submenu.add_radiobutton(label=labels[value], value=value, variable=current,
                                command=lambda selected=value: choose(selected))
    submenu.add_separator()
    submenu.add_command(label=labels["info"], command=lambda: messagebox.showinfo(
        labels["info"], labels["info_body"], parent=menu_bar.winfo_toplevel()))
    menu_bar.add_cascade(label=labels["menu"], menu=submenu)
    return submenu
