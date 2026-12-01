"""Check header-load diagnostics against the original Native logs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class DefineParametersSurvey(unittest.TestCase):
    def test_header_warning_precedes_stop_for_each_original_declaration(self):
        fixture = Path(__file__).parent / 'fixtures/survey-define-parameters'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual({case['case_id'] for case in cases}, {
            'DEFINE_BAD_ARGUMENT_SEPARATOR_20261115', 'DEFINE_UNCLOSED_ARGUMENT_LIST_20261115',
            'MACROFUNC01',
        })

        def read(digest):
            data = (fixture / 'objects' / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        engine = getattr(pyemuera.__loader__, 'archive', None)
        if engine is None:
            engine = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                for path, digest in case['input_files'].items():
                    (game / path).write_bytes(read(digest))
                expected = read(case['native_log_sha256']).decode('utf-16').splitlines()
                if 'native_capture_sha256' in case:
                    read(case['native_capture_sha256'])
                    self.assertEqual(expected, case['visible_prefix'])
                self.assertIn(b'E_UNSUPPORTED', read(case['baseline_stderr_sha256']))
                run = subprocess.run([sys.executable, '-X', 'utf8', str(engine), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 1)
                self.assertEqual(run.stdout.decode('utf8').splitlines(), expected[:1])
                self.assertEqual(run.stderr.decode('utf8').splitlines(), expected[1:])
