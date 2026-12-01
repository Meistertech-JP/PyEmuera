"""Replay object-macro declarations from the two archived v24 runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class DefineObjectSurvey(unittest.TestCase):
    def test_duplicate_and_bare_header_declarations(self):
        fixture = Path(__file__).parent / 'fixtures/survey-define-object'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 2)

        def asset(digest):
            data = (fixture / 'objects' / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        engine = getattr(pyemuera.__loader__, 'archive', None)
        if engine is None:
            engine = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                for name, digest in case['input_files'].items():
                    (game / name).write_bytes(asset(digest))
                baseline = case['public_baseline']
                stdout = asset(baseline['stdout_sha256'])
                stderr = asset(baseline['stderr_sha256'])
                if baseline['game_log_sha256']:
                    self.assertIn('DEFINE_DUP_VALUE=2', asset(baseline['game_log_sha256']).decode('utf-16'))
                    self.assertIn(b'DEFINE_DUP_AFTER', stdout)
                else:
                    self.assertEqual(baseline['exit'], 1)
                    self.assertIn(b'Invalid #DEFINE', stderr)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(engine), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr.decode('utf8'))
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(),
                                 asset(case['native_log_sha256']))
