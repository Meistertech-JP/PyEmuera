"""Replay POWER expression outcomes, including the native helper order and stop lines."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class PowerExpression(unittest.TestCase):
    def test_original_expression_paths(self):
        folder = Path(__file__).parent / 'fixtures/survey-power-expression'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        def markers(text):
            labels = ('BEGIN ', 'BEFORE ', 'ARG ', 'AFTER ', 'STATE ', 'EXTRA ', 'DONE ')
            return [line for line in text.splitlines() if line.startswith(labels)]

        for case in manifest['cases'] + manifest['controls']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                (game / 'ERB').mkdir()
                (game / 'ERB/MAIN.ERB').write_bytes(read(case['script']))
                (game / 'emuera.config').write_bytes(read(case['config']))
                native = read(case['native_log']).decode('utf-16')
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                expected = markers(native)
                self.assertEqual(markers(run.stdout.decode('utf-8')), expected)
                if case['stop'] is None:
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(len(expected), 8)
                    self.assertTrue(expected[-1].startswith('DONE '))
                else:
                    self.assertEqual(run.returncode, 1)
                    self.assertEqual(len(expected), 4)
                    line, message = case['stop'], case['diagnostic']
                    self.assertIn(f'MAIN.ERBの{line}行目', native)
                    self.assertIn('エラー内容：' + message, native)
                    self.assertIn(f'MAIN.ERB:{line}: E_ARITH: {message}', run.stderr.decode('utf-8'))
