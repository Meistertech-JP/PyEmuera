"""Conversions for the config.describe/config.set wire format. No runtime imports."""
import re


def integer(text):
    if not re.fullmatch(r"[+-]?[0-9]+", text.strip()):
        raise ValueError
    return int(text)


def convert(row, text):
    """Return a typed value or reject the entire edit before issuing config.set."""
    kind = row["type"]
    if kind == "bool":
        if text in ("YES", "NO"):
            return text == "YES"
    elif kind == "int":
        value = integer(text)
        if row["min"] <= value <= row["max"]:
            return value
    elif kind == "Color":
        values = [integer(part) for part in text.split(",")]
        if len(values) == 3 and all(0 <= v <= 255 for v in values):
            return values
    elif kind == "string":
        key = row["key"]
        if len(text) > 4096 or any(c in text for c in "\0\r\n"):
            raise ValueError
        if ":" in text and (key != "TextEditor" or not text.partition(":")[2].startswith("\\")):
            raise ValueError
        if key == "EditorArgument" or (text and text == text.strip()):
            return text
    elif text in row["choices"]:
        return text
    raise ValueError


# ConfigDialog.cs 542–603. The three older Emuera options remain off in both
# compatibility presets. Neither analysis preset changes WarnBackCompatibility.
ERAMAKER = ("CompatiErrorLine", "CompatiCALLNAME", "CompatiRAND", "CompatiFunctionNoignoreCase",
            "CompatiCallEvent", "CompatiSPChara", "TimesNotRigorousCalculation")
LEGACY = ("CompatiLinefeedAs1739", "CompatiFuncArgOptional", "CompatiFuncArgAutoConvert")


def preset_values(name):
    if name in ("Emuera標準", "eramaker互換"):
        return {**dict.fromkeys(ERAMAKER, name == "eramaker互換"), **dict.fromkeys(LEGACY, False)}
    if name in ("ユーザー向け", "開発者向け"):
        dev = name == "開発者向け"
        return dict(DisplayReport=dev, ReduceArgumentOnLoad="YES" if dev else "NO",
                    DisplayWarningLevel=0 if dev else 1, IgnoreUncalledFunction=True,
                    FunctionNotFoundWarning="IGNORE", FunctionNotCalledWarning="IGNORE")
    raise ValueError(name)
