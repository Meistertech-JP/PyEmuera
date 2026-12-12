"""Determine clickable portions of plain PRINT, following ButtonStringCreator.syn.

HTML and explicit PRINTBUTTON parts already carry their own input semantics.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .errors import EraError
from .expr import _number_token


_TOKENS = re.compile(r"\[[^\[\]]*(?:\]|$)|[ \t\u3000]+|[^\[\] \t\u3000]+")
_NUMBER = re.compile(r"\[\s*((?:0[xXbB])?[+-]?[0-9]+(?:[eEpP][0-9]+)?)\s*\]")


class DisplayButton(tuple):
    """One native button, even when its neighbour accepts the same input."""

    __hash__ = object.__hash__

    def __eq__(self, other):
        return self is other

    def __ne__(self, other):
        return self is not other

    @classmethod
    def from_html(cls, parts):
        button = cls(parts)
        spelling = parts[0]
        if spelling is not None:
            # HtmlManager retains both the attribute and its Int64.TryParse result.
            match = re.fullmatch(r"([+-]?)0*([0-9]{1,19})", spelling.rstrip("\0").strip(" \t\r\n\v\f"))
            if match:
                number = int(match[1] + match[2])
                if -(1 << 63) <= number < (1 << 63):
                    button.integer_value = number
        return button


def button_ranges(text):
    """Return the end offset and optional Int64 input of each native button."""
    if "[" not in text or "]" not in text:
        return [(len(text), None)]
    tokens = []
    offset = 0
    for match in _TOKENS.finditer(text):
        if match.start() != offset:
            return [(len(text), None)]
        token = match[0]
        offset = match.end()
        value = None
        number = _NUMBER.fullmatch(token)
        if number:
            try:
                value = _number_token(number[1])
            except (EraError, ValueError):
                pass
        tokens.append((token, value, offset))
    if offset != len(text):
        return [(len(text), None)]
    cores = [i for i, (_, value, _) in enumerate(tokens) if value is not None]
    if len(cores) < 2:
        return [(len(text), tokens[cores[0]][1] if cores else None)]
    def has_label(items):
        return any(t[0] not in " \t\u3000" for t, _, _ in items)

    prefix = has_label(tokens[:cores[0]])
    suffix = has_label(tokens[cores[-1] + 1:])
    left, right = prefix and not suffix, suffix and not prefix
    runs = []
    button = None
    label = False
    start = 0
    for token, value, end in tokens:
        pos = end - len(token)
        if value is not None:
            if button is not None or right:
                if start < pos:
                    runs.append((pos, button))
                start, button, label = pos, value, False
            elif left:
                runs.append((end, value))
                start, button, label = end, None, False
            else:
                button, label = value, False
        elif token[0] not in " \t\u3000":
            label = True
        elif not left and not right and button is not None and label and len(token) >= 2:
            runs.append((pos, button))
            start, button, label = pos, None, False
    if start < len(text):
        runs.append((len(text), button))
    return runs


def with_implicit_buttons(runs):
    """Map plain-text ranges back onto their original styles without touching history."""
    pending = []

    def flush():
        merged = "".join(text for text, _ in pending)
        if "[" not in merged or "]" not in merged:
            yield from pending
            return
        spans = iter(button_ranges(merged))
        end, value = next(spans)
        button = DisplayButton((value, None, None)) if value is not None else None
        offset = 0
        for text, mark in pending:
            i = 0
            while i < len(text):
                if offset == end:
                    end, value = next(spans)
                    button = DisplayButton((value, None, None)) if value is not None else None
                size = min(end - offset, len(text) - i)
                style = replace(mark, button=button) if button is not None else mark
                yield text[i:i + size], style
                i += size
                offset += size

    for text, mark in runs:
        if mark.button is not None or mark.element is not None:
            yield from flush()
            pending.clear()
            yield text, mark
        else:
            pending.append((text, mark))
    yield from flush()
