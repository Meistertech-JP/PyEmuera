"""Replay STRFIND and STRFINDU boundaries against original native OUTPUTLOG bytes."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyStrfinduStart(unittest.TestCase):
    def test_native_logs(self):
        fixtures = Path(__file__).parent / 'fixtures' / 'survey-strfindu-start'
        cases = json.loads((fixtures / 'manifest.json').read_bytes())['cases']
        expected = {'STRFINDU_EMPTY_END01', 'SEARCHBOUND01', 'SEARCHRANGE_UNEG', 'SEARCHRANGE_UOVER'}
        expected.update('SEARCH02_STRFINDU_' + suffix for suffix in
                        ('A_NEG1', 'A_5', 'EMPTY_NEG1', 'EMPTY_5', 'EMPTY_4'))
        self.assertCountEqual([case['case_id'] for case in cases], expected)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                for source, target, key in (
                    (case['case_id'] + '.ERB', 'ERB/' + case.get('erb', 'SEARCHBOUND01.ERB'), 'fixture_sha256'),
                    ('emuera.config', 'emuera.config', 'config_sha256'),
                ):
                    data = (fixtures / source).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), case[key])
                    (game / target).write_bytes(data)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                if 'expected_eof' in case:
                    self.assertEqual(run.returncode, 1)
                    self.assertIn(case['expected_eof'], run.stderr.decode('utf-8'))
                else:
                    self.assertEqual(run.returncode, 0, run.stderr)
                log = (game / '.pyemuera/logs/emuera.log').read_bytes()
                self.assertEqual(hashlib.sha256(log).hexdigest(), case['native_log_sha256'])
                for condition in case.get('conditions', []):
                    with self.subTest(case=condition['case_id']):
                        prefix = 'ZZBATCH_' + condition['case_id'] + '_'
                        markers = [line[len(prefix):] for line in log.decode('utf-16').splitlines()
                                   if line.startswith(prefix)]
                        self.assertEqual(markers, condition['markers'])
