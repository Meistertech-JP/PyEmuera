"""Compare rule text, logical line counts and the terminal error separately."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyDrawline(unittest.TestCase):
    def test_width_and_pending_output(self):
        fixture = Path(__file__).parent / 'fixtures/survey-drawline-202'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((fixture / name).read_bytes()).hexdigest(), digest)
        native = (fixture / 'native.log').read_text(encoding='utf16').splitlines()
        earlier = (fixture / 'public.log').read_text(encoding='utf16').splitlines()
        def block(lines, marker):
            return lines[lines.index(marker + '_BEGIN') + 1:lines.index(marker + '_END')]
        width, = [len(s) for s in block(native, 'C202_13') if set(s) == {'-'}]
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = Path(archive).resolve() if archive else Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for columns in (None, width):
            with self.subTest(columns=columns), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                shutil.copy(fixture / 'SEARCHBOUND01.ERB', game / 'ERB')
                shutil.copy(fixture / 'emuera.config', game)
                args = [] if columns is None else ['--columns', str(columns)]
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', *args],
                                     cwd=game, capture_output=True, input=b'', timeout=30)
                log = (game / '.pyemuera/logs/emuera.log').read_text(encoding='utf16').splitlines()
                for case in manifest['cases'][:-1]:
                    marker = case['marker']
                    expected = block(native, marker)
                    actual = block(log, marker)
                    self.assertNotEqual(expected, block(earlier, marker))
                    self.assertEqual(actual[-1], expected[-1], marker)
                    if columns is not None:
                        self.assertEqual(''.join(actual[:-1]), ''.join(expected[:-1]), marker)
                        if marker in ('C202_13', 'C202_18'):
                            self.assertEqual(actual, expected)
                stop, = [m[1] for s in native if (m := re.match(r'SEARCHBOUND01\.ERBの(\d+)行目でエラー', s))]
                message, = [s.removeprefix('エラー内容：') for s in native if s.startswith('エラー内容：')]
                self.assertEqual(run.returncode, 1)
                self.assertIn(f'ERB/SEARCHBOUND01.ERB:{stop}: E_ARGUMENT: {message}', run.stderr.decode().splitlines())
                for marker in ('C202_20_STATE', 'C202_20_END', 'C202_DONE'):
                    self.assertNotIn(marker, run.stdout.decode())
