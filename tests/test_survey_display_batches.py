"""Replay the original Native display-state, PRINTDATA and HTML batches."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera

FIXTURE = Path(__file__).parent / 'fixtures/survey-display-batches'


class SurveyDisplayBatches(unittest.TestCase):
    def test_original_shared_batches_match_native_logs(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        entry = entry or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        checked = 0
        for name, batch in manifest['batches'].items():
            with self.subTest(batch=name), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                (game / 'CSV').mkdir()
                for relative, reference in batch['inputs'].items():
                    raw = (FIXTURE / name / relative).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), reference['sha256'])
                    target = game / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
                native = (FIXTURE / name / 'native.log').read_bytes()
                self.assertEqual(sha256(native).hexdigest(), batch['native_log_sha256'])
                result = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                    cwd=game, input=b'', capture_output=True, timeout=45,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                engine_log = (game / '.pyemuera/logs/emuera.log').read_bytes()
                self.assertEqual(engine_log, native)
                lines = engine_log.decode('utf-16').splitlines()
                for case_id, case in manifest['cases'].items():
                    if case['batch'] != name:
                        continue
                    with self.subTest(case=case_id):
                        self.assertTrue(case['expected_lines'])
                        pos = 0
                        for expected in case['expected_lines']:
                            pos = lines.index(expected, pos) + 1
                        checked += 1
        self.assertEqual(checked, 64)
