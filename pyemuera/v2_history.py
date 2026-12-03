"""Retained WinForms-style display lines for the JSONL GUI console."""
from .console import Console
from .errors import EraError
from .v2_buttons import DisplayButton
from .v2_display import CommittedRuns, install_row_ids


class SingleLine:
    """PrintSingleLine flushes one display row, including text beyond the viewport."""
    nobr = True


class PlainText(DisplayButton):
    """One AppendPlainText part. Its LF characters belong to the string."""


def native_drawable_width(config):
    width = int(config.get("ウィンドウ幅", 760))
    if config.get("描画インターフェース", "TEXTRENDERER") != "WINAPI":
        width -= max(2, int(config.get("フォントサイズ", 18)) // 6)
    return width


class DisplayHistoryConsole(Console):
    def _font_metrics_style(self, *, current=False):
        config = self.owner.vm.data.config
        family = config.get("フォント名", "ＭＳ ゴシック")
        bits = self.ui.get("style", 0) if current else 0
        return {"family": self.ui.get("font", family) if current else family,
                "size_px": int(config.get("フォントサイズ", 18)),
                "bold": bool(bits & 1), "italic": bool(bits & 2),
                "underline": bool(bits & 4), "overstrike": bool(bits & 8)}

    def gui_rule_string(self, pattern):
        # EmueraConsole.getStBar uses Config.Font and Config.DrawableWidth.
        config = self.owner.vm.data.config
        style = self._font_metrics_style()
        target = native_drawable_width(config)
        measure = self.owner.frames.document.text_width
        advance = measure(pattern, style)
        if advance == 0:
            raise EraError("区切り線の描画幅が0です", code="E_ARGUMENT")
        # Measure whole shaped strings, including kerning across repetitions.
        count = max(2, target // advance + 1)
        text = pattern * count
        while measure(text, style) < target:
            text += text
            if len(text) > 65536:
                raise EraError("区切り線の幅を確定できません", code="E_LIMIT")
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(text[:mid], style) <= target:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo]

    def gui_column_text(self, text, column, field_length):
        from .text import display_width

        right = column == "right"
        count = field_length if right else field_length + 1
        padding = count - display_width(text)
        if padding <= 0:
            return text
        measure = self.owner.frames.document.text_width
        target = measure(" " * count, self._font_metrics_style())
        style = self._font_metrics_style(current=True)
        text = " " * padding + text if right else text + " " * padding
        while measure(text, style) > target:
            if right and text.startswith(" "):
                text = text[1:]
            elif not right and text.endswith(" "):
                text = text[:-1]
            else:
                break
        return text

    def gui_write_single(self, text):
        previous = self._display_group
        self._display_group = SingleLine()
        try:
            self.write(self.print_buffer_text(text), True)
        finally:
            self._display_group = previous

    def gui_write_segment(self, text, *, value, plain, newline):
        """Flush button boundaries around PRINTPLAIN, PRINTC and PRINTBUTTON."""
        from .v2_buttons import button_ranges

        previous = self.button_context
        self._native_print_buffer = (0, 0, None)
        try:
            if plain or value is not None:
                spans = [(len(text), value)]
            else:
                text = self.print_buffer_text(text)
                spans = button_ranges(text)
            start = 0
            part_type = PlainText if plain else DisplayButton
            for end, button in spans:
                self.button_context = part_type((button, None, None))
                if start < end:
                    self.write(text[start:end])
                start = end
        finally:
            self.button_context = previous
            self._native_print_buffer = (0, 0, None)
        if newline:
            self.write("", True)

    def gui_pop_printing_html(self, *, default_color, default_font):
        """Flush the pending buffer to physical HTML rows without adding to history."""
        if not self.markup_current:
            return ""
        frames = self.owner.frames
        width, _ = self.owner.vm.host_adapter.client_size()
        alignment = self.ui.get("alignment", "LEFT") if self.ui else "LEFT"
        rows = frames.document.split_runs(self.markup_current, self._display_group, width,
                                          alignment=alignment, **frames.layout_options())
        html = "<br>".join(frames.document.serialize_row(row, default_color, default_font)
                           for row in rows)
        self.discard_current()
        return html

    def configure_history(self, max_log):
        # Reload may replace the document while retaining the same console.
        data = getattr(self.owner.vm, "data", None)
        self.owner.frames.document.drawable_width = native_drawable_width(data.config if data else {})
        if getattr(self, "_history_ready", False):
            return
        if max_log < 1:
            raise ValueError("GUI history must retain at least one display line")
        for name in ("lines", "_display_line_groups", "_markup_line_groups", "markup_lines",
                     "_rule_lines", "_screen_rows", "log_lines"):
            rows = getattr(self, name)
            setattr(self, name, type(rows)(rows, maxlen=max_log))
        install_row_ids(self)
        self._history_ready = True

    def _before_system_row_commit(self):
        if not isinstance(self.button_context, PlainText):
            super()._before_system_row_commit()

    def _append_markup(self, text, style, markup_element=None):
        if not getattr(self, "_history_ready", False):
            return super()._append_markup(text, style, markup_element)
        self._flushed_runs = []
        if isinstance(self.button_context, PlainText):
            super()._append_markup("", style)
            if text:
                self.markup_current.append((text, self._markup_style))
            return
        if isinstance(self._display_group, SingleLine):
            # Append goes straight to FlushSingleLine, even for embedded LF.
            super()._append_markup("", style)
            self._flushed_runs.append([(text.removesuffix("\n"), self._markup_style)])
            self.markup_current = []
            return
        # Console's original style/buffer logic is shared with the CLI. A GUI
        # newline commits to the native display-line list after host measurement.
        for i, chunk in enumerate(text.split("\n")):
            if i:
                self._flushed_runs.append(self.markup_current)
                self.markup_current = []
            super()._append_markup(chunk, style, markup_element if i == 0 else None)

    def _append_history(self, text, newline, log_text, rule, style):
        if not getattr(self, "_history_ready", False):
            return super()._append_history(text, newline, log_text, rule, style)
        if isinstance(self.button_context, PlainText):
            self.current += text
            self.log_current += text if log_text is None else log_text
            return
        if self._flushed_runs:
            flushed, self._flushed_runs = self._flushed_runs, []
            frames = self.owner.frames
            width, _ = self.owner.vm.host_adapter.client_size()
            options = frames.layout_options()
            alignment = self.ui.get("alignment", "LEFT") if self.ui else "LEFT"
            original_group = self._display_group
            try:
                for runs in flushed:
                    # Explicit HTML breaks retain the logical identity installed
                    # by HTML_PRINT. Each ordinary embedded newline starts a new line.
                    group = original_group if original_group is not None else object()
                    self._display_group = group
                    rows = frames.document.split_runs(runs, original_group, width,
                                                      alignment=alignment, **options)
                    for parts in rows:
                        start = not self._display_line_groups or self._display_line_groups[-1] is not group
                        physical = CommittedRuns(parts, start, rule=rule)
                        self.markup_lines.append((physical, alignment))
                        self._markup_line_groups.append(group)
                        self._display_line_groups.append(group)
                        self._rule_lines.append((style, alignment) if rule else None)
                        self._screen_rows.append(1)
                        line = "".join(mark.element if mark.element is not None else value
                                       for value, mark in parts)
                        self.log_lines.append(line)
                        self.lines.append(line)
                        if start:
                            self.line_count += 1
            finally:
                self._display_group = original_group
            self._reset_shape_projection()
        logged = text if log_text is None else log_text + ("\n" if newline else "")
        self.current = text.rsplit("\n", 1)[-1] if "\n" in text else self.current + text
        self.log_current = logged.rsplit("\n", 1)[-1] if "\n" in logged else self.log_current + logged

    def _oldest_is_continuation(self):
        if not self.markup_lines:
            return False
        return not getattr(self.markup_lines[0][0], "logical_start", True)

    def clear_lines(self, n, *, preserve_current=False):
        orphan = self._oldest_is_continuation()
        super().clear_lines(n, preserve_current=preserve_current)
        # EmueraConsole.deleteLine decrements only for a retained IsLogicalLine.
        if orphan and not self.markup_lines:
            self.line_count += 1

    def _remove_completed_tail(self):
        orphan = self._oldest_is_continuation()
        super()._remove_completed_tail()
        if orphan and not self.markup_lines:
            self.line_count += 1
