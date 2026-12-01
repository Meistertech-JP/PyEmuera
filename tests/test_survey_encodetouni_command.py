"""Replay the native command's capacity and UTF-16 conversion boundaries."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class EncodeToUniCommand(unittest.TestCase):
    def test_stop_after_observed_prefix(self):
        folder = Path(__file__).parent / 'fixtures/survey-encodetouni-command'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        self.assertEqual(len(cases), 2)
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(read(case['script']))
                (game / 'emuera.config').write_bytes(read(case['config']))
                native = read(case['native_log']).decode('utf-16').splitlines()
                line = case['stop_line']
                stop, = [i for i, s in enumerate(native) if s.startswith(f'SEARCHBOUND01.ERBの{line}行目')]
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 1)
                self.assertEqual(run.stdout.decode('utf8').splitlines(), native[:stop])
                if case['case_id'] == 'ENCODETOUNI_DEFAULT_CAPACITY_20261114':
                    message, = [s.removeprefix('エラー内容：') for s in native if s.startswith('エラー内容：')]
                    detail = ['E_INDEX: ' + message]
                else:
                    exception, parameter = native[stop + 1:stop + 3]
                    self.assertTrue(exception.startswith('System.ArgumentException:'))
                    detail = ['E_ARGUMENT: ' + exception, parameter]
                detail[0] = f'ERB/SEARCHBOUND01.ERB:{line}: ' + detail[0]
                self.assertNotEqual(detail[0], case['public_diagnostic'])
                self.assertEqual(run.stderr.decode('utf8').splitlines(), [
                    *detail, f'  at @SYSTEM_TITLE ERB/SEARCHBOUND01.ERB:{line}'])
