"""Reference GUI preferences, independent of a game's Emuera configuration."""
import json
import os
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


def save_language(language):
    if language not in ("ja", "en"):
        raise ValueError("Invalid GUI language")
    path = settings_directory() / "gui.json"
    data = _read(path)
    data["language"] = language
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
