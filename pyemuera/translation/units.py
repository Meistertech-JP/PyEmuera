"""Extract translatable leaves of committed display nodes; never rewrite the document."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .profiles import ProviderError


def string(value, *, limit=65536, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value):
        raise ProviderError("invalid_params")
    return value


def counter(value):
    value = string(value, limit=32)
    if not re.fullmatch(r"0|[1-9][0-9]*", value):
        raise ProviderError("invalid_revision")
    return value


@dataclass(frozen=True)
class Part:
    node_id: str
    revision: str
    field: str
    text: str
    literal: bool = False


@dataclass(frozen=True)
class Unit:
    parts: tuple[Part, ...]

    @property
    def refs(self):
        return tuple(dict.fromkeys((p.node_id, p.revision) for p in self.parts))

    @property
    def source(self):
        return "".join(p.text for p in self.parts)

    @property
    def natural(self):
        return any(not p.literal and any(c.isalpha() for c in _LITERAL.sub("", p.text)) for p in self.parts)


# Existing literal markers are themselves escaped, so text cannot collide with
# service-inserted tokens. Keep layout whitespace and inline structural values.
_MARKER = re.compile(r"⟦T[0-9]+⟧")
_LITERAL = re.compile(
    r"⟦T[0-9]+⟧|⟦|⟧|(?:\r\n|[\r\n\t\u3000])+|^ +| +$| {2,}|"
    r"https?://[^\s<>]+|\[[+-]?\d+\]|[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|"
    r"[A-Za-z]+\d+[A-Za-z0-9_]*|"
    r"\d+(?:[.,:/]\d+)*|\[[=.#*| \-]{2,}\]|[=#*|_\-]{3,}|[─-╿■□●○█-▟]+"
)


class Protected:
    """Markers encode both immutable literals and boundaries between display leaves."""

    def __init__(self, unit, terms=()):
        self.unit = unit
        self.values = []
        chunks = []

        def token(value):
            mark = f"⟦T{len(self.values)}⟧"
            self.values.append(value)
            return mark

        pattern = _LITERAL
        if terms:
            pattern = re.compile("|".join(map(re.escape, terms)) + "|" + _LITERAL.pattern)
        for index, part in enumerate(unit.parts):
            if index:
                chunks.append(token(None))
            chunks.append(token(part.text) if part.literal else pattern.sub(lambda m: token(m[0]), part.text))
        self.text = "".join(chunks)

    def restore(self, translated):
        if not isinstance(translated, str) or not translated.strip() or len(translated) > 131072:
            raise ProviderError("invalid_translation")
        matches = list(_MARKER.finditer(translated))
        remaining = _MARKER.sub("", translated)
        if any(c in remaining for c in "⟦⟧\r\n\t") or any(ord(c) < 32 for c in remaining):
            raise ProviderError("token_mismatch")
        if [m[0] for m in matches] != [f"⟦T{i}⟧" for i in range(len(self.values))]:
            raise ProviderError("token_mismatch")
        fields = [[]]
        start = 0
        for match, value in zip(matches, self.values):
            fields[-1].append(translated[start:match.start()])
            if value is None:
                fields.append([])
            else:
                fields[-1].append(value)
            start = match.end()
        fields[-1].append(translated[start:])
        texts = ["".join(f) for f in fields]
        for part, text in zip(self.unit.parts, texts):
            if (part.literal and part.text != text) or (part.text.strip() and not text.strip()):
                raise ProviderError("token_mismatch")
        return texts


_TEXT = {"text", "span", "style", "label", "status", "heading", "nonbutton", "button", "tooltip", "line"}
_STRUCTURAL = {"number", "identifier", "gauge", "map", "separator", "control", "whitespace", "protected", "input_value"}


def display_units(node):
    """One paragraph may contain styled runs. Each button and tooltip is a distinct unit.

    Fields in results are paths into the submitted public node. Layout, button
    values, input contents, image payloads and raw HTML never enter the prompt.
    """
    node_id = string(node.get("node_id"), limit=256)
    revision = counter(node.get("node_revision"))
    groups = []
    paragraph = []

    def flush():
        if paragraph:
            groups.append(Unit(tuple(paragraph)))
        paragraph.clear()

    def add(text, field, literal=False):
        if text is not None:
            text = string(text, empty=True)
            if text:
                paragraph.append(Part(node_id, revision, field, text, literal))

    def visit(span, path):
        if not isinstance(span, dict):
            raise ProviderError("invalid_node")
        kind = span.get("kind", span.get("type", "text"))
        role = span.get("role", kind)
        if kind not in _TEXT | _STRUCTURAL or role in {"input", "command", "image", "asset"}:
            flush()
            return
        isolated = kind in {"button", "tooltip", "status"} or role in {"button", "status", "column", "tooltip"}
        if isolated:
            flush()
        runs = span.get("spans", span.get("runs"))
        if runs is not None:
            if not isinstance(runs, list) or len(runs) > 512:
                raise ProviderError("invalid_node")
            key = "spans" if "spans" in span else "runs"
            for i, run in enumerate(runs):
                visit(run, f"{path}{key}.{i}.")
        else:
            field = "label" if kind == "button" and "label" in span else "text"
            text = span.get(field)
            # An unresolved Emuera image/shape is displayed as literal AltText.
            if not (isinstance(text, str) and re.fullmatch(r"<(?:img|shape)\b[^>]*>", text, re.I)):
                add(text, path + field, role in _STRUCTURAL or kind in _STRUCTURAL)
        if isolated:
            flush()
        for key in ("title", "tooltip"):
            if span.get(key):
                flush()
                add(span[key], path + key)
                flush()

    visit(node, "")
    flush()
    return groups
