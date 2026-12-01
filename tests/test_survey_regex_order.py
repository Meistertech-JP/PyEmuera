"""Compare observable regex operand evaluation with the v24 order sweep."""
import hashlib
import json
from pathlib import Path

from pyemuera.errors import EraError, QuitSignal
from test_core import Harness


class SurveyRegexOrder(Harness):
    def test_native_markers_and_stop_line(self):
        directory = Path(__file__).parent / "fixtures" / "survey-regex-order"
        cases = json.loads((directory / "manifest.json").read_bytes())["cases"]
        for case in cases:
            with self.subTest(case=case["case_id"]):
                raw = (directory / (case["case_id"] + ".ERB")).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), case["fixture_sha256"])
                vm = self.make(raw.decode("cp932"), encoding="cp932", inputs=["0"])
                if case["error_line"] is None:
                    with self.assertRaises(QuitSignal):
                        vm.call("SYSTEM_TITLE")
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.call("SYSTEM_TITLE")
                    self.assertEqual(caught.exception.code, "E_REGEX")
                    self.assertEqual(caught.exception.as_dict()["diagnostic_message"], case["native_diagnostic"])
                    self.assertEqual(caught.exception.location.line, case["error_line"])
                lines = self.output.getvalue().splitlines()
                markers = [line for line in lines if line in {"BEFORE", "AFTER"}
                           or line.endswith("_EVAL") or line.startswith("RESULT=")]
                self.assertEqual(markers, case["lines"])
