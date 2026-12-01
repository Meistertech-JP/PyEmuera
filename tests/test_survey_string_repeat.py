"""Compare string multiplication, effects and stop points to the v24 game transcript."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class StringRepeat(unittest.TestCase):
    def test_native_routes(self):
        fixture = Path(__file__).parent / 'fixtures/survey-string-repeat'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 6)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(member):
            data = (fixture / member).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(member).stem)
            return data

        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                for path, member in case['inputs'].items():
                    target = game / path
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(read(member))
                native = read(case['native_log']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                     cwd=game, input=b'0\n', capture_output=True, timeout=30)
                prefixes = ('EVENT ', 'REVIEW BEFORE', 'REVIEW AFTER', 'REVIEW DONE')
                expected = [s for s in native if s.startswith(prefixes)]
                self.assertTrue(expected)
                actual = run.stdout.decode('utf8').splitlines()
                self.assertEqual([s for s in actual if s.startswith(prefixes)], expected)
                errors = [s.removeprefix('エラー内容：') for s in native if s.startswith('エラー内容：')]
                if errors:
                    message, = errors
                    line, = [m[1] for s in native if (m := re.match(r'REVIEW\.ERBの(\d+)行目でエラー', s))]
                    self.assertEqual(run.returncode, 1)
                    self.assertIn(f'ERB/REVIEW.ERB:{line}: E_LIMIT: {message}', run.stderr.decode('utf8').splitlines())
                else:
                    self.assertTrue(expected[-1].startswith('REVIEW DONE'))
                    self.assertEqual(run.returncode, 0, run.stderr)
