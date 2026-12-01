"""Replay GETCHARA's optional argument with SP compatibility disabled."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class CharaSPDisabledSurvey(unittest.TestCase):
    def test_original_normal_and_faulting_optional_operands(self):
        root = Path(__file__).parent / 'fixtures/survey-chara-sp-disabled'
        cases = json.loads((root / 'manifest.json').read_bytes())['cases']
        self.assertEqual([c['source_case'] for c in cases], [
            'normal-off', 'getchara-expr-off-fault', 'getchara-cmd-off-fault'
        ])

        def asset(digest):
            data = (root / 'objects' / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        def markers(data):
            return [line for line in data.decode('utf-16').splitlines() if line.startswith('CL_')]

        engine = getattr(pyemuera.__loader__, 'archive', None)
        if engine is None:
            engine = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                for name, digest in case['input_files'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(asset(digest))
                native_bytes = asset(case['native_log_sha256'])
                native = markers(native_bytes)
                previous = markers(asset(case['baseline_log_sha256']))
                self.assertNotEqual(native, previous)
                self.assertEqual(native[-1], 'CL_DONE')
                run = subprocess.run([sys.executable, '-X', 'utf8', str(engine), '.', '--no-wait'],
                                     input=b'', cwd=game, capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr.decode('utf8'))
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), native_bytes)
