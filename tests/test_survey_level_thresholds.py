"""Replay the ten level-table boundary conditions against the original native markers."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class LevelThresholds(unittest.TestCase):
    def test_e143e_original_display(self):
        folder = Path(__file__).parent / 'fixtures/survey-e143e'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), digest)
        expected = manifest['cases'][0]['native_lines']
        old = (folder / 'public.stdout.txt').read_text(encoding='utf-8-sig').splitlines()
        self.assertEqual([(a, b) for a, b in zip(old, expected) if a != b],
                         [('NONMONO=3,3', 'NONMONO=1,1')])
        self.assertEqual(len(old), len(expected))
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = Path(archive).resolve() if archive else Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'ERB').mkdir()
            (game / 'csv').mkdir()
            shutil.copy(folder / 'E143E.ERB', game / 'ERB')
            shutil.copy(folder / 'emuera.config', game)
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                 cwd=game, capture_output=True, input=b'', timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.decode('utf8').splitlines(), expected)

    def test_original_expressions_and_commands(self):
        folder = Path(__file__).parent / 'fixtures/survey-level-thresholds'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        def markers(text):
            labels = ('CASE=', 'TABLE_SIZE=', 'BEFORE ', 'HELPER_', 'AFTER ',
                      'DONE', 'TABLE=', 'PTABLE=', 'CMD_', 'MONO=', 'NONMONO=')
            return [line for line in text.splitlines() if line.startswith(labels)]

        self.assertEqual(len(cases), 10)
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                (game / 'ERB').mkdir()
                (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(read(case['script']))
                (game / 'emuera.config').write_bytes(read(case['config']))
                native = read(case['native_log']).decode('utf-16')
                expected = markers(native)
                self.assertTrue(expected)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertNotEqual(case['before']['markers'], expected)
                self.assertEqual(case['after']['markers'], expected)
                self.assertEqual(markers(run.stdout.decode('utf-8')), expected)
                self.assertEqual(run.returncode, case['after']['exit'])
                diagnostics = [line for line in run.stderr.decode('utf-8').splitlines()
                               if line and not line.startswith('[PyEmuera warning]')]
                stop = case['stop_line']
                if stop is None:
                    self.assertEqual(diagnostics, case['after']['diagnostics'])
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertTrue(expected[-1].startswith('DONE'))
                else:
                    self.assertEqual(run.returncode, 1)
                    self.assertIn(f'SEARCHBOUND01.ERBの{stop}行目', native)
                    message, = (line for line in native.splitlines()
                                if line.startswith('System.IndexOutOfRangeException:'))
                    self.assertEqual(diagnostics, [
                        f'ERB/SEARCHBOUND01.ERB:{stop}: E_INDEX: {message}',
                        *case['after']['diagnostics'][1:],
                    ])
