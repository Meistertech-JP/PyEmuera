"""Compare ARRAYSHIFT argument order and final array with the saved native trace."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class ArrayShiftOrder(unittest.TestCase):
    def test_markers_and_final_array(self):
        folder = Path(__file__).parent / 'fixtures/survey-arrayshift-order'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        def markers(text):
            return [line for line in text.splitlines() if line.startswith(('BEFORE', 'AFTER'))]

        self.assertEqual(len(cases), 3)
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                for name, source in case['files'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(source))
                expected = markers(read(case['native_log']).decode('utf-16'))
                self.assertEqual(len(expected), 2)
                self.assertNotEqual(case['before_markers'], expected)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(markers(run.stdout.decode('utf-8')), expected)
