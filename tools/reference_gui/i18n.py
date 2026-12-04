"""Look up interface text independently of the ERB and translation languages."""
import json
from pathlib import Path


MESSAGES = json.loads(Path(__file__).with_name("ui_strings.json").read_text(encoding="utf-8"))


def text(language, key, **values):
    return MESSAGES[key][language].format(**values)
