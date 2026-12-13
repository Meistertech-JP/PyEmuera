"""Look up interface text independently of the ERB and translation languages."""
import json
from importlib.resources import files


MESSAGES = json.loads((files(__package__) / "ui_strings.json").read_text(encoding="utf-8"))


def text(language, key, **values):
    return MESSAGES[key][language].format(**values)
