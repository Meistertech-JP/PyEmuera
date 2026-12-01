"""Replay the four historical CP932 fixtures against the Native screen results."""
import hashlib
import json
from pathlib import Path

from pyemuera.errors import QuitSignal
from test_core import Harness


class SurveyStringOrder(Harness):
    def test_case_range_and_relational_operator_use_distinct_bounds(self):
        vm = self.make()
        self.assertTrue(vm._case("a", '"a" TO "a"'))
        self.assertFalse(vm._case("a", 'IS <= "a"'))
        self.assertTrue(vm._case(1, 'IS <= 1'))
        self.assertTrue(vm._case(1, '1 TO 1'))
        self.assertEqual(vm.eval('"𐀀" < ""'), 1)

    def test_recorded_result_lines(self):
        fixtures = Path(__file__).parent / "fixtures" / "survey-string-order"
        manifest = json.loads((fixtures / "manifest.json").read_bytes())
        for case in manifest["cases"]:
            with self.subTest(case=case["case_id"]):
                data = (fixtures / case["fixture"]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), case["fixture_sha256"])
                vm = self.make(data.decode("cp932"), encoding="cp932", inputs=["0"])
                try:
                    vm.call("SYSTEM_TITLE")
                except QuitSignal:
                    pass
                lines = self.output.getvalue().splitlines()
                self.assertEqual(lines[:len(case["expected_lines"])], case["expected_lines"])
                self.assertIn("DONE", lines)
