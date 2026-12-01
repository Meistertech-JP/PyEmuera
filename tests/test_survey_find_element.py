"""Check Native result, error and side-effect markers for 64 survey conditions."""
import hashlib
import io
import json
import tempfile
import re
from pathlib import Path

from pyemuera.errors import EraError, QuitSignal
import unittest

from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.program import Program
from pyemuera.runtime import VM


class SurveyFindElement(unittest.TestCase):
    def test_native_markers_and_diagnostics(self):
        directory = Path(__file__).parent / "fixtures" / "survey-find-element"
        manifest = json.loads((directory / "manifest.json").read_bytes())
        config = (directory / "emuera.config").read_bytes()
        for fixture, pins in manifest["fixtures"].items():
            raw = (directory / (fixture + ".ERB")).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), pins["erb_sha256"])
            self.assertEqual(hashlib.sha256(config).hexdigest(), pins["config_sha256"])
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            root = Path(temp.name)
            (root / "ERB").mkdir()
            (root / "CSV").mkdir()
            (root / "ERB" / "MAIN.ERB").write_bytes(raw)
            (root / "emuera.config").write_bytes(config)
            output = io.StringIO()
            vm = VM(Program(root), GameData(root), Console([], output, no_wait=True))
            failure = None
            try:
                vm.call("SYSTEM_TITLE")
            except QuitSignal:
                pass
            except EraError as exc:
                failure = exc
            lines = output.getvalue().splitlines()
            for case in manifest["cases"]:
                if case["fixture"] != fixture:
                    continue
                with self.subTest(case=case["case_id"]):
                    prefix = re.compile(r"^(BEFORE|AFTER|ARRAY|EVAL|ARG) " + re.escape(case["marker"]) + r"(?: |$)")
                    native_raw = (directory / "native" / (fixture + ".bin")).read_bytes()
                    self.assertEqual(len(native_raw), case["native_raw"]["size"])
                    self.assertEqual(hashlib.sha256(native_raw).hexdigest(), case["native_raw"]["sha256"])
                    native_lines = native_raw.decode("utf-16").splitlines()
                    native_trace = [line for line in native_lines if prefix.match(line)]
                    self.assertEqual(native_trace, case["lines"])
                    self.assertEqual([line for line in lines if prefix.match(line)], native_trace)
                    diagnostics = [line for line in native_lines if line.startswith("エラー内容：")]
                    stop_lines = [int(line) for line in re.findall(
                        r"^MAIN\.ERBの(\d+)行目でエラーが発生しました:Emuera1824\+v24$",
                        "\n".join(native_lines), re.MULTILINE,
                    )]
                    if case["outcome"] == "return":
                        self.assertEqual(diagnostics, [])
                        self.assertEqual(stop_lines, [])
                        self.assertIsNone(failure)
                    else:
                        self.assertEqual(diagnostics, [case["diagnostic"]])
                        self.assertEqual(len(stop_lines), 1)
                        [stop_line] = stop_lines
                        self.assertIsNotNone(failure)
                        self.assertIsNotNone(failure.location)
                        self.assertEqual(Path(failure.location.path).name, "MAIN.ERB")
                        self.assertEqual(failure.location.line, stop_line)
                        self.assertEqual(failure.as_dict()["diagnostic_message"],
                                         diagnostics[0].removeprefix("エラー内容："))
