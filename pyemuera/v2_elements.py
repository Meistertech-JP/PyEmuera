"""Structured Emuera display parts, with AltText retained for ERB readback."""

from __future__ import annotations

import re

from .html1824 import _ATTR, error, unescape
from .named_colors import COLORS


def number(value):
    value = value.strip()
    if not re.fullmatch(r"[+-]?[0-9]+", value):
        raise error("Expected a signed 32-bit display coordinate")
    digits = value.lstrip("+-").lstrip("0") or "0"
    if len(digits) > 10:
        raise error("Display coordinate outside Int32 range")
    n = int(digits) * (-1 if value.startswith("-") else 1)
    if not -(2**31) <= n < 2**31:
        raise error("Display coordinate outside Int32 range")
    return n


def color(value):
    if value.startswith("#"):
        # HtmlManager.stringToColorInt32 accepts a base-16 value through 0xFFFFFF.
        digits = value[1:]
        if re.fullmatch(r"(?:\+)?(?:0[xX])?[0-9a-fA-F]+", digits) is None:
            raise error("Invalid HTML color")
        rgb = int(digits, 16)
    else:
        rgb = COLORS.get(value.lower(), -1) if value.lower() != "transparent" else -1
    if not 0 <= rgb <= 0xFFFFFF:
        raise error("Invalid HTML color")
    return f"#{rgb:06X}"


class DisplayTag(str):
    """Canonical AltText may contain quotes in a sprite name. Keep decoded attrs."""

    def __new__(cls, tag, attrs):
        value = "<" + tag + "".join(f" {k}='{v}'" for k, v in attrs.items()) + ">"
        obj = super().__new__(cls, value)
        obj.tag, obj.attrs = tag, attrs
        return obj


def html_element(tag, attrs, default_color=0xC0C0C0, default_focus=0xFFFF00):
    if tag == "img":
        if "src" not in attrs or set(attrs) - {"src", "srcb", "height", "width", "ypos"}:
            raise error("Invalid img attributes")
        fields = {"src": attrs["src"]}
        if "srcb" in attrs:
            fields["srcb"] = attrs["srcb"]
        for key in ("height", "width", "ypos"):
            if key in attrs:
                value = number(attrs[key])
                if value:
                    fields[key] = value
    else:
        if not {"type", "param"} <= attrs.keys() or set(attrs) - {"type", "param", "color", "bcolor"}:
            raise error("Invalid shape attributes")
        params = [number(part) for part in attrs["param"].split(",")]
        fields = {"type": attrs["type"].lower(), "param": ", ".join(map(str, params))}
        if "color" in attrs:
            fields["color"] = color(attrs["color"])
        if "bcolor" in attrs:
            selected = color(attrs["bcolor"])
            if selected != f"#{default_focus:06X}":
                fields["bcolor"] = selected
    element = DisplayTag(tag, fields)
    if tag == "shape":
        element.colors = (fields.get("color", f"#{default_color:06x}"),
                          fields.get("bcolor", f"#{default_focus:06x}"))
    return element


def element_node(element, style, resolve):
    if isinstance(element, DisplayTag):
        tag, attrs = element.tag, element.attrs
    else:
        tag = element[1:].split(" ", 1)[0].lower()
        attrs = {m[1].lower(): unescape(m[3]) for m in _ATTR.finditer(element)}
    size = style["size_px"]
    if tag == "img":
        image = resolve(tag, dict(attrs), style) if resolve else None
        if image:
            return {"type": "image", "src": attrs["src"], "srcb": attrs.get("srcb"),
                    "text": "", **image}
    else:
        shape = attrs["type"]
        values = [int(v) for v in attrs["param"].split(",")]
        if len(values) == 1:
            box = (0, 0, values[0], 100)
        else:
            box = values
        if ((shape == "space" and len(values) == 1 and values[0] >= 0) or
                (shape == "rect" and len(box) == 4 and box[0] >= 0 and box[2] > 0 and box[3] > 0)):
            x, y, w, h = (int(v * size / 100) for v in box)
            advance = int((box[0] + box[2]) * size / 100)
            fg, focus = getattr(element, "colors",
                                (attrs.get("color", style["color"]),
                                 attrs.get("bcolor", style["focus_color"])))
            return {"type": "shape", "shape": shape, "parameters": values,
                    "geometry": [x, y, advance - x, max(1, h)], "advance": advance,
                    "color": fg, "focus_color": focus, "text": ""}
    # Native error parts display AltText (unknown sprite or unsupported shape).
    return {"type": "text", "text": str(element), "unbreakable": True}
