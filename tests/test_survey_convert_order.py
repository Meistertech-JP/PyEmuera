"""Replay the v24 CONVERT expression and command observations."""
import hashlib
import json
from pathlib import Path

from pyemuera.errors import EraError, QuitSignal
from test_core import Harness


class SurveyConvertOrder(Harness):
    def test_native_radix_and_value_evaluation(self):
        directory = Path(__file__).parent / 'fixtures' / 'survey-convert-order'
        for case in json.loads((directory / 'manifest.json').read_bytes())['cases']:
            with self.subTest(case=case['case_id']):
                raw = (directory / (case['case_id'] + '.ERB')).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), case['fixture_sha256'])
                vm = self.make(raw.decode('utf-8-sig'), inputs=['0'])
                if case['diagnostic']:
                    with self.assertRaises(EraError) as caught:
                        vm.call('SYSTEM_TITLE')
                    self.assertEqual(caught.exception.message, case['diagnostic'])
                    self.assertEqual(caught.exception.location.line, case['error_line'])
                else:
                    with self.assertRaises(QuitSignal):
                        vm.call('SYSTEM_TITLE')
                markers = [line for line in self.output.getvalue().splitlines()
                           if line in {'BEGIN', 'BEFORE', 'AFTER', 'BASE_EVAL', 'VALUE_EVAL'}
                           or line.startswith(('POS=', 'NEG=', 'RESULT='))]
                self.assertEqual(markers, case['lines'])
