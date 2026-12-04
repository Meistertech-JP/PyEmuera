"""Native diagnostic decisions on the JSONL v2 VM owner thread."""
from pathlib import Path
import time

from .errors import EraError, Location
from .jsonl_api import ProtocolError
from .settings import Settings
from .startup import replace_enabled
from .text import load_config, read_text


class Diagnostics:
    def __init__(self, session):
        self.session = session
        self.root = None
        self.config = {}
        self.analysis_positions = set()
        self.loop_ms = 0
        self.reset_loop(0)

    def initialize(self, root, encoding, *, analysis=False):
        self.root = root
        self.analysis_positions.clear()
        warnings = []
        self.config = load_config(root, encoding, warnings=warnings, analysis_mode=analysis)
        if "confirm" not in self.session.host_caps:
            return
        if warnings:
            self.startup_warning("config", "コンフィグファイル", "コンフィグエラー", warnings)
        if replace_enabled(self.config, analysis):
            csv = next(p for p in root.iterdir() if p.name.upper() == "CSV" and p.is_dir())
            path = next((p for p in csv.iterdir() if p.name.upper() == "_REPLACE.CSV" and p.is_file()), None)
            if path is not None:
                if not path.resolve().is_relative_to(root):
                    raise EraError("Replace file leaves game root", code="E_PATH")
                warnings = []
                Settings.from_texts([(path.relative_to(root).as_posix(), read_text(path, encoding)[0])], warnings)
                if warnings:
                    self.startup_warning("replace", "_Replace.csv", "_Replace.csvエラー", warnings)

    def startup_warning(self, kind, label, caption, warnings):
        # Both native dialogs are shown after flushing the loader's warning list.
        result = self.session.host_request("confirm", dict(kind=kind, caption=caption,
            message=label + "に異常があります\nEmueraを終了しますか", details=warnings, choices=["yes", "no"]))
        if result["answer"] == "yes":
            file, line, _ = warnings[0].split(":", 2)
            raise EraError(label + "に異常があり、終了が選択されたため処理を終了しました",
                           Location(file, int(line)), "E_INITIALIZATION_STOPPED")

    def reset_loop(self, steps):
        self.start_steps = steps
        self.start_time = time.monotonic()

    def check_loop(self, vm):
        count = vm.steps - self.start_steps
        if count % 10000 or not vm.location:
            return
        elapsed = int((time.monotonic() - self.start_time) * 1000)
        if elapsed < self.loop_ms:
            return
        pos = vm.location
        text = (f"現在、{Path(pos.path).name}の{pos.line}行目を実行中です。\n"
                f"最後の入力から{elapsed}ミリ秒経過し{count}行が実行されました。\n処理を中断し強制終了しますか？")
        result = self.session.host_request("confirm", dict(kind="infinite_loop", caption="無限ループの可能性があります",
            message=text, file=pos.path, line=pos.line, elapsed_ms=elapsed, lines=count, choices=["yes", "no"]))
        if result["answer"] == "yes":
            raise EraError("無限ループの疑いにより強制終了が選択されました", pos, "E_INFINITE_LOOP")
        self.reset_loop(vm.steps)

    def editor(self, params):
        error = self.session.error or {}
        if params:
            file, line = params.get("file"), params.get("line")
            if set(params) != {"file", "line"} or not isinstance(file, str) or type(line) is not int:
                raise ProtocolError("invalid_params", "Expected a reported file and integer line")
            stack = error.get("stack", ())
            if ((file, line) not in self.analysis_positions
                    and (file, line) != (error.get("file"), error.get("line"))
                    and not any((file, line) == (row["file"], row["line"]) for row in stack)):
                raise ProtocolError("no_source", "Unknown diagnostic location")
        else:
            file, line = error.get("file"), error.get("line")
        if not self.root or not file or type(line) is not int or line < 1:
            raise ProtocolError("no_source", "The current diagnostic has no source line")
        path = (self.root / file).resolve()
        if (not path.is_relative_to(self.root) and (file, line) not in self.analysis_positions) or not path.is_file():
            raise ProtocolError("no_source", "Diagnostic source is unavailable")
        config = self.config
        return dict(file=str(path), line=line, TextEditor=config.get("TextEditor", "notepad"),
                    EditorType=config.get("EditorType", "USER_SETTING"), EditorArgument=config.get("EditorArgument", ""))

    def analyze(self, options):
        from .analysis_mode import analyze, resolve_root

        root = resolve_root(options.analysis, options.analysis_root or options.game)
        self.initialize(root, options.encoding, analysis=True)
        result = analyze(options.analysis, root=root, encoding=options.encoding, debug=options.debug, output=options.analysis_log)
        for group in ("diagnostics", "load_errors"):
            for row in result.report[group]:
                file, line = row.get("file"), row.get("line")
                if file and line:
                    self.analysis_positions.add((file, line))
                self.session.event("diagnostic", severity="warning", file=file, line=line,
                                   message=row["reference_message"] if group == "diagnostics" else row["diagnostic_message"])
        self.session.event("diagnostic", code="I_ANALYSIS_COMPLETE", severity="info", sound="asterisk",
                           message="ファイル解析終了：Analysis.logに出力します")
