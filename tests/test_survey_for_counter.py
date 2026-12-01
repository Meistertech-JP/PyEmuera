"""Compare original loop fixtures with the transcribed native window captures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyForCounter(unittest.TestCase):
    def test_original_zero_descending_and_helper_observations(self):
        fixture = Path(__file__).parent / 'fixtures/survey-for-counter'
        entry = getattr(pyemuera.__loader__, 'archive', None) or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 3)

        def read(asset):
            data = (fixture / asset).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(asset).stem)
            return data

        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                for image in case['captures']:
                    read(image)
                for name, asset in case['inputs'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(asset))
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                     cwd=game, input=b'0\n', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr.decode('utf8'))
                self.assertEqual(run.stdout.decode('utf8').splitlines(), case['native_lines'])
