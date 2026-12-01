"""Check the observed prefix, stopping line and diagnostic for failed additions."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/survey-addchara-errors'


class SurveyAddcharaErrors(unittest.TestCase):
    def object_bytes(self, digest):
        data = (FIXTURE / 'objects' / (digest + '.bin')).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
        return data

    def test_error_prevents_after_count_and_done_markers(self):
        entry = getattr(pyemuera.__loader__, 'archive', None) or ROOT / 'run_pyemuera.py'
        cases = json.loads((FIXTURE / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 2)
        for case in cases:
            with self.subTest(case=case['case_id']), TemporaryDirectory() as temporary:
                for path, digest in case['inputs'].items():
                    target = Path(temporary) / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(self.object_bytes(digest))
                native = self.object_bytes(case['native_log_sha256']).decode('utf-16').splitlines()
                self.assertEqual(native[2], 'BEFORE N=0')
                self.assertTrue(native[3].startswith('SEARCHBOUND01.ERBの4行目でエラー'))
                self.assertTrue(native[5].startswith('エラー内容：'))
                message = native[5].removeprefix('エラー内容：')
                public = self.object_bytes(case['public_stderr_sha256']).decode('cp932').splitlines()
                code = 'E_ARGUMENT' if native[4] == 'ADDCHARA' else 'E_CSV'
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--debug', '.'],
                                        cwd=temporary, input=b'', capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.decode('utf8').splitlines(), native[:3])
                expected = [f'ERB/SEARCHBOUND01.ERB:4: {code}: {message}',
                            '  at @SYSTEM_TITLE ERB/SEARCHBOUND01.ERB:4']
                self.assertEqual(result.stderr.decode('utf8').splitlines(), expected)
                if code == 'E_CSV':
                    self.assertEqual(public, expected)
                else:
                    self.assertEqual(public[0], expected[0].replace('ADDCHARA命令:', ''))

    def test_character_count_after_error_matches_native_debugger(self):
        cases = json.loads((FIXTURE / 'manifest.json').read_bytes())['cases']
        self.assertEqual(len(cases), 2)
        for case in cases:
            with self.subTest(case=case['case_id']), TemporaryDirectory() as temporary:
                game = Path(temporary)
                for relative, digest in case['inputs'].items():
                    target = game / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(self.object_bytes(digest))
                debugger = self.object_bytes(case['post_error_debugger']['sha256']).decode('utf-8')
                counts = [
                    int(line.split('=', 1)[1])
                    for line in debugger.splitlines()
                    if line.startswith(('OBS31A N=', 'OBS31B N='))
                ]
                self.assertEqual(len(counts), 2)
                self.assertEqual(counts[0], counts[1])
                vm = VM(Program(game), GameData(game), Console([], io.StringIO(), no_wait=True))
                with self.assertRaises(EraError) as error:
                    vm.call('SYSTEM_TITLE')
                code = 'E_ARGUMENT' if case['case_id'] == 'ADDCHARA_NOARGS_20261113' else 'E_CSV'
                self.assertEqual(error.exception.code, code)
                self.assertEqual(error.exception.location.line, 4)
                self.assertEqual(Path(error.exception.location.path).name, 'SEARCHBOUND01.ERB')
                self.assertEqual(vm.eval('CHARANUM'), counts[0])
