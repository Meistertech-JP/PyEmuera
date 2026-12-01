"""Replay range and search argument side effects from the two frozen batches."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyArrayOrder(unittest.TestCase):
    def test_two_original_batches(self):
        fixture = Path(__file__).parent / 'fixtures/survey-array-order'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for family, files in manifest['families'].items():
            with self.subTest(family=family), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                originals = {}
                for name, digest in files.items():
                    data = (fixture / family / name).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                    if name.endswith('.log'):
                        originals[name] = data
                    else:
                        target = game / 'ERB' / name if name.endswith('.ERB') else game / name
                        target.write_bytes(data)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--debug', '.'],
                                     cwd=game, input=b'', capture_output=True, timeout=60)
                self.assertEqual(run.returncode, 0, run.stderr)
                observed = (game / '.pyemuera/logs/emuera.log').read_bytes()
                for repeat in ('native-01.emuera.log', 'native-02.emuera.log'):
                    self.assertEqual(observed, originals[repeat], repeat)
                lines = observed.decode('utf-16').splitlines()
                for case in manifest['cases']:
                    if case['family'] == family:
                        for row in case['observations']:
                            matches = [s.strip() for s in lines if s.strip().startswith(row['marker'] + ' ')]
                            self.assertEqual(matches, [row['expected_native']], case['case_id'])
