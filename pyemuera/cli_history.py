"""Fixed-grid readback for ordinary CLI PRINT. A physical break belongs to
the completed logical row, so retained terminal rows and raw stdout can keep
their own widths. Special commands (including PRINTSINGLE) own their layout.
"""
from .text import display_width
from .v2_display import DisplayDocument, HtmlLineGroup, native_drawable_width


class WrappedRuns(tuple):
    """Original styled runs plus their display rows at commit time."""

    def __new__(cls, runs, physical):
        result = super().__new__(cls, runs)
        result.physical = physical
        result.log_text = WrappedLogText(physical)
        return result


class WrappedLogText(str):
    """Keep the logical snapshot intact while exposing native OUTPUTLOG rows."""

    def __new__(cls, physical):
        lines = [''.join(text for text, _ in row) for row in physical]
        result = super().__new__(cls, ''.join(lines))
        result.outputlog_text = '\r\n'.join(lines)
        return result


def text_metrics(text, style):
    # Nearest integral pixel for a string on the CLI's fixed half-cell grid.
    return {'width': (display_width(text) * style['size_px'] + 1) // 2}


class CliHistoryLayout:
    def __init__(self, config):
        self.width = max(1, native_drawable_width(config))
        self.font_size = max(1, int(config.get('フォントサイズ', 18)))
        self.document = DisplayDocument(text_metrics)
        self.ordinary_print = False

    def wrapped_line(self, runs, alignment):
        # The CLI display_width metric charges at most two half-cells per
        # Python character (including supplementary scalars). No encoding or
        # font measurement is needed when even the upper bound fits.
        if sum(len(text) for text, _ in runs) * self.font_size <= self.width:
            return None
        # Only the fixed MS Gothic grid has a measured Native wrap here.
        # Preserve existing readback for arbitrary SETFONT / configured faces.
        if any(mark.font not in ('ＭＳ ゴシック', 'MS Gothic') for _, mark in runs):
            return None
        extent = sum((display_width(text) * self.font_size + 1) // 2 for text, _ in runs)
        if extent <= self.width:
            return None
        # Keep the CLI runs' existing markup; implicit GUI buttons are not
        # part of a CLI ordinary print.
        physical = tuple(tuple(row) for row in self.document.split_runs(
            runs, HtmlLineGroup(False), self.width, font_size=self.font_size,
            line_height=1, button_wrap=False, alignment=alignment))
        return WrappedRuns(runs, physical)
