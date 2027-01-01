"""Runtime-owned pixel layout for JSONL v2. Only the host measures actual fonts.

Console owns the ERB history. The serial numbers on its immutable completed
rows distinguish repeated identical prints, destruction and history rollover.
All methods that read or mutate Console run on the VM thread.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass, replace
from itertools import groupby
from weakref import ref

from .v2_buttons import with_implicit_buttons


def native_drawable_width(config):
    width = int(config.get("ウィンドウ幅", 760))
    if config.get("描画インターフェース", "TEXTRENDERER") != "WINAPI":
        width -= max(2, int(config.get("フォントサイズ", 18)) // 6)
    return width


class _NumberedRows(deque):
    def __init__(self, original, console):
        super().__init__(maxlen=original.maxlen)
        self.ids = deque(maxlen=self.maxlen)
        self.logical_ids = deque(maxlen=self.maxlen)
        self.next_id = 1
        self._owner = ref(console)
        previous = None
        for row, group in zip(original, console._markup_line_groups):
            self._append(row, group is not None and group is previous)
            previous = group

    def append(self, row):
        owner = self._owner()
        groups = owner._markup_line_groups
        self._append(row, groups and owner._display_group is not None and
                     owner._display_group is groups[-1])

    def _append(self, row, continued):
        logical = self.logical_ids[-1] if continued and self.logical_ids else self.next_id
        super().append(row)
        self.ids.append(self.next_id)
        self.logical_ids.append(logical)
        self.next_id += 1

    def pop(self):
        row = super().pop()
        self.ids.pop()
        self.logical_ids.pop()
        return row

    def clear(self):
        super().clear()
        self.ids.clear()
        self.logical_ids.clear()


def install_row_ids(console):
    if not isinstance(console.markup_lines, _NumberedRows):
        console.markup_lines = _NumberedRows(console.markup_lines, console)


@dataclass(frozen=True, eq=False)
class HtmlLineGroup:
    """A single HTML_PRINT can produce several physical rows."""

    nobr: bool


class CommittedRuns(tuple):
    """Parts on one physical display line, with the native IsLogicalLine flag."""

    def __new__(cls, parts, logical_start, *, rule=False):
        row = super().__new__(cls, parts)
        row.logical_start = logical_start
        row.rule = rule
        return row


def _style(mark, size):
    return {
        "family": mark.font, "size_px": size, "color": f"#{mark.color:06x}",
        "focus_color": f"#{mark.focus:06x}", "bold": bool(mark.bits & 1),
        "italic": bool(mark.bits & 2), "underline": bool(mark.bits & 4),
        "overstrike": bool(mark.bits & 8),
    }


class DisplayDocument:
    def __init__(self, measure, resolve_element=None):
        self.measure = measure
        self.resolve_element = resolve_element
        self.drawable_width = None
        self.document_revision = 0
        self.layout_revision = 0
        self._previous_nodes = {}
        self._metrics = OrderedDict()
        self.font_language = None
        self._screen = None

    def invalidate_metrics(self):
        """Call when DPI, available fonts, or the host measurement mode changes."""
        self._metrics.clear()

    def text_width(self, text, style):
        if not text:
            return 0
        key = (style["family"], style["size_px"], style["bold"], style["italic"], text)
        if key in self._metrics:
            self._metrics.move_to_end(key)
            return self._metrics[key]
        if self.font_language:
            style = dict(style, language=self.font_language)
        width = self.measure(text, style)["width"]
        if type(width) is not int or width < 0:
            raise ValueError("font.measure must return a nonnegative integer width")
        if len(text) <= 1024:
            self._metrics[key] = width
            if len(self._metrics) > 1024:
                self._metrics.popitem(last=False)
        return width

    def _node(self, row_id, logical_id, index, text, mark, size, button_id, rule):
        node = {
            "node_id": f"{row_id}.{index}", "logical_line_id": str(logical_id),
            "type": "text", "text": text, "style": _style(mark, size),
        }
        if self.font_language:
            node["style"]["language"] = self.font_language
        if mark.explicit_color and mark.element is None:
            # HtmlManager fixes the foreground even for a font tag that
            # explicitly repeats ForeColor. Keep it across backlog scrolling.
            node["explicit_color"] = True
        if mark.button is not None:
            value, title, pos = mark.button
            node.update(title=title, position=pos, button_id=button_id)
            if value is not None:
                node.update(type="button", value=str(value),
                            value_type="integer" if type(value) is int else "string")
                integer_value = getattr(mark.button, "integer_value", None)
                if integer_value is not None:
                    node["integer_value"] = str(integer_value)
        if mark.element is not None:
            from .v2_elements import element_node

            node.update(element_node(mark.element, node["style"], self.resolve_element))
        if rule and node["type"] == "text":
            node["role"] = "separator"
        return node

    def _revision(self, node):
        previous = self._previous_nodes.get(node["node_id"])
        if previous:
            node["node_revision"] = previous["node_revision"]
            if node == previous:
                return previous
        node["node_revision"] = str(self.document_revision + 1)
        return node

    def _fit(self, text, start, room, style):
        """Find a prefix by measuring the actual shaped string, including kerning."""
        lo, hi = start, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.text_width(text[start:mid], style) <= room:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def _line_parts(self, runs, group, row_id, logical_id, font_size):
        rule = getattr(runs, "rule", False)
        if not isinstance(group, HtmlLineGroup) and not isinstance(runs, CommittedRuns):
            runs = with_implicit_buttons(runs)
        prior_button = button_id = None
        for i, (text, mark) in enumerate(runs):
            if mark.button != prior_button:
                button_id = f"{row_id}:b{i}" if mark.button is not None else None
                prior_button = mark.button
            node = self._node(row_id, logical_id, i, text, mark, font_size, button_id, rule)
            yield node, mark

    def split_runs(self, runs, group, width, *, font_size, line_height, button_wrap, alignment,
                   linefeed_as_1739=False):
        """Apply native wrapping once as the buffered line is committed."""
        by_id = {n["node_id"]: (n, m) for n, m in self._line_parts(runs, group, "commit", 0, font_size)}
        nodes = [node for node, _ in by_id.values()]
        for row in self._rows(nodes, 0, width, 0, line_height, alignment,
                              getattr(group, "nobr", False), button_wrap, linefeed_as_1739):
            parts = []
            for f in row["fragments"]:
                node, mark = by_id[f["node_id"]]
                parts.append((node["text"][f["start"]:f["end"]] if mark.element is None else "", mark))
            yield parts

    @staticmethod
    def serialize_row(runs, default_color, default_font):
        from .html1824 import button_tags, serialize

        pieces = []
        for button, parts in groupby(runs, lambda pair: pair[1].button):
            opening = closing = ""
            if button and (button[0] is not None or button[1] or button[2] is not None):
                opening, closing = button_tags(button)
            styled = ((text, replace(mark, button=None)) for text, mark in parts)
            pieces.append(opening + serialize(styled, default_font=default_font,
                                              default_color=default_color) + closing)
        return "".join(pieces)

    def printed_html(self, console, index, width, *, font_size, line_height, button_wrap,
                     default_color, default_font, linefeed_as_1739=False):
        """Serialize a completed logical line from the same fragments the host paints.

        HtmlManager.DisplayLine2Html uses one wrapper per button per physical row.
        A read by ERB neither presents a frame nor changes its hit-testing state.
        """
        groups = zip(reversed(console.markup_lines), reversed(console._markup_line_groups))
        selected = []
        previous = None
        for row, group in groups:
            if group is None or group is not previous:
                if selected:
                    break
                index -= 1
            previous = group
            if index == -1:
                selected.append((row, group))
        if not selected:
            return ""

        body = []
        for (runs, alignment), group in reversed(selected):
            rows = (runs,) if isinstance(runs, CommittedRuns) else self.split_runs(
                runs, group, width, font_size=font_size, line_height=line_height,
                button_wrap=button_wrap, alignment=alignment, linefeed_as_1739=linefeed_as_1739)
            for row in rows:
                body.append(self.serialize_row(row, default_color, default_font))
        alignment = selected[-1][0][1].lower()
        return f"<p align='{alignment}'><nobr>{'<br>'.join(body)}</nobr></p>"

    def _rows(self, nodes, logical_id, width, y, step, alignment, nobr, button_wrap, linefeed_as_1739):
        # v24 splits against Config.DrawableWidth but aligns against WindowX.
        # A narrower host canvas is an additional limit on soft wraps.
        wrap_width = width if self.drawable_width is None else min(width, self.drawable_width)
        fragments = []
        rows = []
        x = 0

        def finish():
            nonlocal fragments, x, y
            shift = 0
            if alignment == "CENTER":
                shift = width // 2 - x // 2
            elif alignment == "RIGHT":
                shift = width - x
            for part in fragments:
                part["x"] += shift
            rows.append({"type": "line", "logical_line_id": str(logical_id), "y": y,
                         "height": step, "fragments": fragments})
            fragments = []
            y += step
            x = 0

        carry = 0.0
        for index, node in enumerate(nodes):
            group = node.get("button_id")
            new_group = not index or nodes[index - 1].get("button_id") != group
            if node.get("position") is not None and new_group:
                position = node["position"] * node["style"]["size_px"] / 100
                x = int(position)
                carry = position - x
            if button_wrap and new_group and fragments and not nobr and ("value" in node or linefeed_as_1739):
                # v24 ButtonsToDisplayLines treats a non-clickable group like a button
                # in 1739 mode. Adjacent untagged styles share the same group (None).
                span_width = 0
                for j in range(index, len(nodes)):
                    part = nodes[j]
                    if part.get("button_id") != group:
                        break
                    span_width += (part["advance"] if "advance" in part
                                   else self.text_width(part["text"], part["style"]))
                if x + span_width > wrap_width:
                    finish()
            text, style = node["text"], node["style"]
            if node["type"] in ("image", "shape"):
                advance = node["advance"]
                dx, dy, w, h = node["geometry"]
                if node["type"] == "shape":
                    params = node["parameters"]
                    local_x = params[0] if len(params) == 4 else 0
                    local_w = params[2] if len(params) == 4 else params[0]
                    size = node["style"]["size_px"]
                    total = carry + (local_x + local_w) * size / 100
                    dx = int(carry + local_x * size / 100)
                    advance = int(total)
                    w = advance - dx
                    carry = total - advance
                else:
                    carry = node.get("x_subpixel", 0)
                if fragments and x + advance > wrap_width and not nobr:
                    finish()
                fragments.append({"node_id": node["node_id"], "start": 0, "end": len(text),
                                  "x": x + dx, "y": y + dy, "width": w, "height": h})
                x += advance
                continue
            start = 0
            if node.get("unbreakable") and text:
                measured = self.text_width(text, style)
                if fragments and x + measured > wrap_width and not nobr:
                    finish()
                fragments.append({"node_id": node["node_id"], "start": 0, "end": len(text),
                                  "x": x, "y": y, "width": measured, "height": step})
                x += measured
                continue
            while start < len(text):
                end = len(text)
                measured = self.text_width(text[start:end], style)
                if not nobr and x + measured > wrap_width:
                    end = self._fit(text, start, wrap_width - x, style)
                    if end == start:
                        if fragments:
                            finish()
                            continue
                        end += 1  # A glyph wider than an empty viewport still makes progress.
                    measured = self.text_width(text[start:end], style)
                fragments.append({"node_id": node["node_id"], "start": start, "end": end,
                                  "x": x, "y": y, "width": measured, "height": step})
                x += measured
                start = end
                if start < len(text):
                    finish()
        finish()
        return rows

    def update(self, console, width, height, *, font_size=18, line_height=19,
               button_wrap=False, linefeed_as_1739=False, prepare_view=None):
        if min(width, height, font_size, line_height) < 1:
            raise ValueError("viewport and font dimensions must be positive")
        install_row_ids(console)
        history = console.markup_lines
        ui = console.ui or {}
        entries = list(zip(history.ids, history.logical_ids, history, console._markup_line_groups))
        if console.markup_current:
            groups = console._markup_line_groups
            pending_logical = history.next_id
            if groups and console._display_group is not None and console._display_group is groups[-1]:
                pending_logical = history.logical_ids[-1]
            entries.append((history.next_id, pending_logical,
                            (console.markup_current, ui.get("alignment", "LEFT")), console._display_group))
        nodes, rows, logical_rows = {}, [], []
        for row_id, logical_id, (runs, alignment), group in entries:
            line = [n for n, _ in self._line_parts(runs, group, row_id, logical_id, font_size)]
            nodes.update((n["node_id"], n) for n in line)
            pending = row_id == history.next_id
            nobr = isinstance(runs, CommittedRuns) or getattr(group, "nobr", False)
            logical_rows.append((row_id, logical_id, alignment, nobr, pending))
            display_rows = self._rows(line, logical_id, width, len(rows) * line_height,
                                      line_height, alignment, nobr, button_wrap, linefeed_as_1739)
            for i, row in enumerate(display_rows):
                row.update(row_id=f"{row_id}:{i}", pending=pending, alignment=alignment)
            rows.extend(display_rows)
        # EmueraConsole.OnPaint places the last physical line at client height
        # minus LineHeight, even when the history does not fill the viewport.
        text_height = len(rows) * line_height
        top_padding = max(0, height - text_height)
        if top_padding:
            for row in rows:
                row["y"] += top_padding
                for fragment in row["fragments"]:
                    fragment["y"] += top_padding
        if prepare_view is not None:
            prepare_view(nodes, rows, max(height, text_height))
        nodes = {key: self._revision(node) for key, node in nodes.items()}
        background = f"#{ui.get('bgcolor', 0):06x}"
        screen = self._screen
        if (not screen or nodes != self._previous_nodes or logical_rows != self._logical_rows
                or background != screen["background"]):
            self.document_revision += 1
        if (not screen or rows != screen["rows"] or width != screen["width"]
                or height != screen["height"]):
            self.layout_revision += 1
        self._logical_rows = logical_rows
        self._previous_nodes = nodes
        hits = [dict(f, value=n.get("value"), value_type=n.get("value_type"), title=n.get("title"),
                     **({"integer_value": n["integer_value"]} if "integer_value" in n else {}))
                for row in rows for f in row["fragments"] for n in (nodes[f["node_id"]],)
                if "value" in n or n.get("title")]
        self._screen = {
            "nodes": list(nodes.values()), "rows": rows, "hit_regions": hits,
            "width": width, "height": height, "content_height": max(height, text_height),
            "background": background, "document_revision": str(self.document_revision),
            "layout_revision": str(self.layout_revision),
            "history_first": str(history.ids[0] if history.ids else history.next_id),
        }
        return self._screen

    def hit_test(self, x, y, scroll_y=0):
        s = self._screen
        if not s or not (0 <= x < s["width"] and 0 <= y < s["height"]):
            return None
        y += scroll_y
        for hit in reversed(s["hit_regions"]):
            if hit["x"] <= x < hit["x"] + hit["width"] and hit["y"] <= y < hit["y"] + hit["height"]:
                return hit
        return None
