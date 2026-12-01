"""Check side-effecting BIT operands and destination indices in two native batches."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class BitWrite(unittest.TestCase):
    def test_native_read_modify_write_order(self):
        folder = Path(__file__).parent / 'fixtures/survey-bit-write'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        total = 0
        for batch, inputs in manifest['batches'].items():
            with self.subTest(batch=batch), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                for name, source in inputs['files'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(source))
                native = read(inputs['native_log']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                output = run.stdout.decode('utf-8').splitlines()
                for case in manifest['cases']:
                    if case['batch'] != batch:
                        continue
                    with self.subTest(case=case['case_id']):
                        labels = set(case['markers'])
                        expected = [s for s in native if s.partition(' ')[0] in labels]
                        self.assertEqual([s.partition(' ')[0] for s in expected], case['markers'])
                        self.assertTrue(all(a != b for a, b in zip(expected, case['baseline'], strict=True)))
                        self.assertEqual([s for s in output if s.partition(' ')[0] in labels], expected)
                        total += len(expected)
        self.assertEqual(total, 18)
