"""Replay both GETNUM222 call forms with their original input bytes."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/survey-getnumb-dynamic'


class SurveyGetnumbDynamic(unittest.TestCase):
    def read_object(self, digest):
        raw = (FIXTURE / 'objects' / (digest + '.bin')).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
        return raw

    def test_second_name_evaluation_raises_in_helper_in_both_call_forms(self):
        cases = json.loads((FIXTURE / 'manifest.json').read_bytes())['cases']
        self.assertEqual([case['mode'] for case in cases], ['expression', 'method'])
        entry = getattr(pyemuera.__loader__, 'archive', None) or ROOT / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as temporary:
                for name, digest in case['inputs'].items():
                    path = Path(temporary) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(self.read_object(digest))
                native = self.read_object(case['native_log_sha256']).decode('utf-16').splitlines()
                self.assertIn('SEARCHBOUND01.ERBの29行目でエラーが発生しました', native[2])
                self.assertEqual(native[3], 'RETURNF TOSTR(1/(2-A))')
                self.assertIn('関数：@ZZ222BAD', native[5])
                self.assertIn('5行目（関数@SYSTEM_TITLE内）', native[-1])
                public = self.read_object(case['public_stderr_sha256']).decode('utf-8').splitlines()
                self.assertIn('ERB/SEARCHBOUND01.ERB:5: E_VARIABLE:', public[0])
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                        cwd=temporary, capture_output=True, input=b'', timeout=30)
                self.assertTrue(native[4].startswith('エラー内容：'))
                message = native[4].removeprefix('エラー内容：')
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.decode('utf8').splitlines(), native[:2])
                self.assertEqual(result.stderr.decode('utf8').splitlines(), [
                    'ERB/SEARCHBOUND01.ERB:29: E_ARITH: ' + message,
                    '  at @SYSTEM_TITLE ERB/SEARCHBOUND01.ERB:5',
                    '  at @ZZ222BAD ERB/SEARCHBOUND01.ERB:29',
                ])
