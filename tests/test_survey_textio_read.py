"""Replay LOADTEXT command and expression boundaries using the selected engine."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class TextFileReadSurvey(unittest.TestCase):
    def test_saved_incomplete_cp932_and_utf8_inputs(self):
        fixture = Path(__file__).parent / 'fixtures/survey-textio-read'
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(asset):
            raw = (fixture / asset).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), Path(asset).name)
            return raw

        def game_markers(lines):
            return [line for line in lines if line.startswith(('BEGIN ', 'BEFORE ', 'AFTER ', 'DONE '))]

        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 4)
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as folder:
                game = Path(folder)
                (game / 'CSV').mkdir()
                for name, asset in case['inputs'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(asset))
                expected = game_markers(read(case['native_log']).decode('utf-16').splitlines())
                self.assertEqual(len(expected), 4)
                result = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                    cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8'))
                self.assertEqual(game_markers(result.stdout.decode('utf-8').splitlines()), expected)
                self.assertEqual((game / 'txt07.txt').read_bytes(), read(case['inputs']['txt07.txt']))
