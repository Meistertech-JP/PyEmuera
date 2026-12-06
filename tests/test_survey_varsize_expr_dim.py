"""Replay six VARSIZE expression cases backed by frozen native observations."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


FIXTURE_ROOT = Path(__file__).parent / 'fixtures' / 'varsize-expr-dim-native'
CASE_MAP = json.loads((FIXTURE_ROOT / 'case-map.json').read_text(encoding='utf-8'))
CASES = {case['case_id']: case for case in CASE_MAP['cases']}
EXPECTED_CLASSIFICATION = {
    'VARSIZE_EXPR_DIM_20261116_D3_DIM1': 'matched_control',
    'VARSIZE_EXPR_DIM_20261116_D2_PAST': 'historical_difference',
    'VARSIZE_EXPR_DIM_20261116_D3_PAST': 'historical_difference',
    'VARSIZE_EXPR_DIM_20261116_D2_NEG': 'historical_difference',
    'VARSIZE_EXPR_DIM_20261116_D3_NEG': 'historical_difference',
    'VARSIZE_EXPR_DIM_20261116_UNKNOWN_NAME': 'historical_difference',
}


class SurveyVarsizeExpressionDimension(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if set(CASES) != set(EXPECTED_CLASSIFICATION):
            raise AssertionError('VARSIZE case IDs do not match the regression inventory')
        for case_id, classification in EXPECTED_CLASSIFICATION.items():
            if CASES[case_id].get('historical_classification') != classification:
                raise AssertionError(f'Unexpected classification for {case_id}')

    def test_d3_dimension_one_control(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_D3_DIM1')

    def test_d2_past_last_dimension(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_D2_PAST')

    def test_d3_past_last_dimension(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_D3_PAST')

    def test_d2_negative_dimension(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_D2_NEG')

    def test_d3_negative_dimension(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_D3_NEG')

    def test_dynamic_unknown_name_stops_before_dimension(self):
        self.assert_case('VARSIZE_EXPR_DIM_20261116_UNKNOWN_NAME')

    def assert_case(self, case_id):
        case = CASES[case_id]
        fixture_id = case['fixture_id']
        native_logs = {}
        for run_id in ('native-01', 'native-02'):
            native = case['native'][run_id]
            raw_log = (FIXTURE_ROOT / native['raw_log_path']).read_bytes()
            self.assertEqual(
                hashlib.sha256(raw_log).hexdigest(),
                native['raw_sha256'],
                f'{fixture_id}/{run_id} native log hash',
            )
            native_logs[run_id] = raw_log
        self.assertEqual(native_logs['native-01'], native_logs['native-02'])

        native_first = case['native']['native-01']
        native_repeat = case['native']['native-02']
        observed_fields = (
            'target_before', 'target_after', 'follow', 'state',
            'helper_events', 'diagnostic',
        )
        self.assertEqual(
            {key: native_first[key] for key in observed_fields},
            {key: native_repeat[key] for key in observed_fields},
        )

        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory(prefix='varsize-expr-dim-') as directory:
            game = Path(directory)
            shutil.copytree(FIXTURE_ROOT / 'cases' / fixture_id, game, dirs_exist_ok=True)
            # The original fixture has an empty CSV directory, which Git omits.
            (game / 'csv').mkdir(exist_ok=True)
            for relative, expected_hash in case['input_sha256'].items():
                self.assertEqual(
                    hashlib.sha256((game / relative).read_bytes()).hexdigest(),
                    expected_hash,
                )

            environment = os.environ.copy()
            environment['PYTHONIOENCODING'] = 'utf-8'
            run = subprocess.run(
                [sys.executable, '-X', 'utf8', str(entry), '.'],
                cwd=game,
                input='',
                capture_output=True,
                text=True,
                encoding='utf-8',
                env=environment,
                timeout=30,
            )

        stdout = run.stdout
        stderr = run.stderr
        self.assertIn(f'PRE {fixture_id}', stdout)
        self.assertIn(f'TARGET_BEFORE {fixture_id}', stdout)
        markers = (
            f'PRE {fixture_id}', f'TARGET_BEFORE {fixture_id}',
            f'TARGET_AFTER {fixture_id}', f'STATE {fixture_id}',
            f'FOLLOW {fixture_id}', f'ARG NAME {fixture_id}',
            f'ARG DIM {fixture_id}',
        )
        stable_stdout = [line for line in stdout.splitlines() if line.startswith(markers)]
        if pyemuera.__version__ == '3.0.0':
            historical = case['release_3_0']
            historical_stdout = [line for line in historical['stdout'].splitlines()
                                 if line.startswith(markers)]
            self.assertEqual(stable_stdout, historical_stdout)
            self.assertEqual(stderr, historical['stderr'])
            self.assertEqual(run.returncode, 0 if historical['target_after'] else 1)
            return

        native_lines = native_logs['native-01'].decode('utf-16').splitlines()
        # Each of these two Native captures wraps one visible row in the log.
        wrap = {
            'D3_DIM1': ('STATE D3_DIM1', 'CELL2=232 CELL3=234'),
            'UNKNOWN_NAME': ('PRE UNKNOWN_NAME', ' O=0'),
        }.get(fixture_id)
        if wrap:
            head, tail = wrap
            start, = [i for i, row in enumerate(native_lines) if row.startswith(head)]
            self.assertEqual(native_lines[start + 1], tail)
            native_lines[start:start + 2] = [native_lines[start] + tail]
        self.assertEqual(stable_stdout, [line for line in native_lines if line.startswith(markers)])

        if fixture_id == 'D3_DIM1':
            self.assertEqual(run.returncode, 0, stderr)
            self.assertIn('TARGET_AFTER D3_DIM1', stdout)
            self.assertIn('STATE D3_DIM1 V=3 GUARD=881116 R=761116 R1=861116 S=[VS_RESULT_STRING] N=1 M=1 O=12 CELL2=232 CELL3=234', stdout)
            self.assertIn('FOLLOW D3_DIM1', stdout)
            self.assertTrue(native_first['target_after'])
            self.assertEqual(native_first['state']['value'], 3)
            self.assertEqual(native_first['state']['RESULT0'], 761116)
            self.assertEqual(native_first['state']['RESULT1'], 861116)
            self.assertEqual(native_first['state']['RESULTS0'], 'VS_RESULT_STRING')
            self.assertEqual(native_first['state']['cell2'], 232)
            self.assertEqual(native_first['state']['cell3'], 234)
            self.assertNotIn('E_', stderr)
            return

        self.assertEqual(run.returncode, 1)
        self.assertNotIn(f'TARGET_AFTER {fixture_id}', stdout)
        self.assertNotIn(f'FOLLOW {fixture_id}', stdout)
        self.assertEqual(native_first['fatal_after_state'], 'UNKNOWN')
        self.assertFalse(native_first['target_after'])
        self.assertFalse(native_first['follow'])
        location_pattern = r'MAIN\.ERBの(\d+)行目で(?:予期しない)?エラーが発生しました:Emuera1824\+v24'
        (location, stop), = [(line, int(match[1])) for line in native_lines
                             if (match := re.fullmatch(location_pattern, line))]
        self.assertEqual(stop, case['target_line'])
        diagnostic, = [line.removeprefix('エラー内容：') for line in native_lines
                       if line.startswith(('System.IndexOutOfRangeException:', 'エラー内容：'))]

        events = [line for line in stdout.splitlines() if line.startswith('ARG ')]
        if fixture_id == 'UNKNOWN_NAME':
            self.assertEqual([line.split()[1] for line in events], ['NAME', 'NAME'])
            self.assertIn('N=2 M=0 O=11', events[-1])
            self.assertTrue(any(
                line.startswith(f'ERB/MAIN.ERB:{stop}: ') and line.endswith(': ' + diagnostic)
                for line in stderr.splitlines()
            ), stderr)
            self.assertEqual(native_first['helper_events'][-1]['order_at_event'], 11)
            self.assertEqual(native_first['helper_events'][-1]['NAMEcount_at_event'], 2)
            self.assertEqual(native_first['helper_events'][-1]['DIMcount_at_event'], 0)
        else:
            self.assertEqual(len(events), 2)
            self.assertTrue(events[0].startswith('ARG NAME '))
            self.assertTrue(events[1].startswith('ARG DIM '))
            if fixture_id.endswith('_NEG'):
                diagnostic_lines = stderr.splitlines()
                start = diagnostic_lines.index(location)
                self.assertEqual(diagnostic_lines[start:start + 2], [location, diagnostic])
            else:
                self.assertIn(f'ERB/MAIN.ERB:{stop}: E_INDEX: {diagnostic}', stderr.splitlines())
            self.assertFalse(native_first['target_after'])


if __name__ == '__main__':
    unittest.main()
