"""Replay the raw OUTPUTLOG for all 24 conditions in the saved button fixture."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class ButtonLog(unittest.TestCase):
    def test_carriage_return_in_button_labels(self):
        folder = Path(__file__).parent / 'fixtures/survey-button216'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            for name, digest in manifest['files'].items():
                data = (folder / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                if not name.endswith('.log'):
                    target = game / name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(data)
            run = subprocess.run(
                [sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                cwd=game, input=b'0\n', capture_output=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            expected = (folder / 'native.log').read_bytes()
            self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), expected)
            old = (folder / 'historical.log').read_bytes().decode('utf-16')
            for case in manifest['cases']:
                marker = case['marker']
                with self.subTest(case=case['case_id']):
                    start = marker + '_BEGIN\r\n'
                    end = marker + '_END'
                    for text, expected_label in ((expected.decode('utf-16'), 'A\rB'), (old, 'AB')):
                        self.assertEqual(text.count(start), 1)
                        block = text.split(start, 1)[1].split(end, 1)[0]
                        self.assertIn(expected_label, block)
