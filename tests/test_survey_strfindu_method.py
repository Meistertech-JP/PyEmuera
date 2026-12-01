"""Check STRFIND and STRFINDU method results and side effects against native logs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyStrfinduMethod(unittest.TestCase):
    def test_method_transcripts(self):
        root = Path(__file__).parent / 'fixtures' / 'survey-strfindu-method'
        cases = json.loads((root / 'manifest.json').read_bytes())['cases']
        self.assertCountEqual([case['fixture'] for case in cases], [
            'STRFINDU_EMPTY_4', 'STRFINDU_A_NEG1', 'STRFINDU_A_5',
            'STRFINDU_EMPTY_NEG1', 'STRFINDU_EMPTY_5', 'STRFIND_normal',
        ])
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(fixture=case['fixture']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                fixture = root / case['fixture']
                for source, target, key in (
                    (fixture / 'MAIN.ERB', game / 'ERB/MAIN.ERB', 'fixture_sha256'),
                    (root / 'emuera.config', game / 'emuera.config', 'config_sha256'),
                ):
                    raw = source.read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), case[key])
                    target.write_bytes(raw)
                native = (fixture / 'native.utf16').read_bytes()
                self.assertEqual(hashlib.sha256(native).hexdigest(), case['native_log_sha256'])
                text = native.decode('utf-16')
                unfolded = text
                for offset in reversed(case['native_wrap_offsets']):
                    self.assertEqual(unfolded[offset:offset + 2], '\r\n')
                    unfolded = unfolded[:offset] + unfolded[offset + 2:]
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                actual = (game / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16')
                if actual != text:
                    self.assertEqual(actual, unfolded)
                for condition in case.get('conditions', []):
                    with self.subTest(case=condition['case_id']):
                        self.assertEqual(unfolded.splitlines().count(condition['after_marker']), 1)
