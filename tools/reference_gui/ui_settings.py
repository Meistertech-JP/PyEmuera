"""Reference GUI preferences, independent of a game's Emuera configuration."""
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def settings_directory():
    override = os.environ.get("PYEMUERA_CONFIG_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME")
    if not base:
        try:
            home = Path.home()
        except RuntimeError as exc:
            raise OSError("Cannot locate the user configuration directory") from exc
        base = home / "AppData" / "Roaming" if os.name == "nt" else home / ".config"
    return Path(base) / "PyEmuera"


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Invalid GUI preferences")
    return data


def load_language():
    try:
        value = _read(settings_directory() / "gui.json").get("language")
    except (ValueError, OSError):
        return "ja"
    return value if value in ("ja", "en") else "ja"


DEFAULTS = {
    "language": "ja",
    "translation_visible": True,
    "translation_detached": False,
    "translation_sash": 0.72,
    "translation_dpi": 0,
    "translation_geometry": "520x180+80+80",
    "translation_font": "TkDefaultFont",
    "translation_font_size": 11,
    "translation_foreground": "#202020",
    "translation_background": "#f4f4f4",
}


def load_gui_settings():
    """Read validated GUI-only preferences; malformed fields fall back independently."""
    try:
        raw = _read(settings_directory() / "gui.json")
    except (ValueError, OSError):
        raw = {}
    result = dict(DEFAULTS)
    if raw.get("language") in ("ja", "en"):
        result["language"] = raw["language"]
    if isinstance(raw.get("translation_visible"), bool):
        result["translation_visible"] = raw["translation_visible"]
    if isinstance(raw.get("translation_detached"), bool):
        result["translation_detached"] = raw["translation_detached"]
    sash = raw.get("translation_sash")
    if isinstance(sash, (int, float)) and not isinstance(sash, bool) and 0.2 <= sash <= 0.9:
        result["translation_sash"] = float(sash)
    dpi = raw.get("translation_dpi")
    if type(dpi) is int and 30 <= dpi <= 1000:
        result["translation_dpi"] = dpi
    geometry = raw.get("translation_geometry")
    if isinstance(geometry, str) and len(geometry) <= 80:
        result["translation_geometry"] = geometry
    font = raw.get("translation_font")
    if isinstance(font, str) and 0 < len(font) <= 100 and "\x00" not in font:
        result["translation_font"] = font
    size = raw.get("translation_font_size")
    if isinstance(size, int) and not isinstance(size, bool) and 6 <= size <= 48:
        result["translation_font_size"] = size
    for key in ("translation_foreground", "translation_background"):
        value = raw.get(key)
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            result[key] = value
    return result


def save_gui_settings(**updates):
    """Atomically update GUI preferences without dropping fields owned by other UI areas."""
    path = settings_directory() / "gui.json"
    data = _read(path)
    data.update(updates)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def save_language(language):
    if language not in ("ja", "en"):
        raise ValueError("Invalid GUI language")
    save_gui_settings(language=language)
