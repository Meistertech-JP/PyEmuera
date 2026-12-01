"""Observe mixed logical, arithmetic and ternary operands on the original ERB routes."""
from contextlib import redirect_stderr
import hashlib
import io
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM


class MixedOperators(unittest.TestCase):
    def test_reached_and_uncalled(self):
        folder = Path(__file__).parent / 'fixtures/survey-mixed-operators'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        self.assertEqual(len(cases), 13)
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                for destination, asset in case['inputs'].items():
                    path = game / destination
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(asset))
                native = read(case['native_log']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                # Compare the printed game markers independently of OUTPUTLOG's CLI notice.
                markers = ('C272 ', 'REVIEW ', 'EVENT ')
                expected = [line for line in native if line.startswith(markers)]
                self.assertTrue(expected)
                self.assertEqual([line for line in run.stdout.decode('utf8').splitlines()
                                  if line.startswith(markers)], expected)
                messages = [line.removeprefix('エラー内容：') for line in native
                            if line.startswith('エラー内容：')]
                if messages:
                    message, = messages
                    stop_line, = [m[1] for line in native
                                  if (m := re.match(r'REVIEW\.ERBの(\d+)行目でエラー', line))]
                    diagnostics = run.stderr.decode('utf8').splitlines()
                    code = case.get('cli_error_code', 'E_TYPE')
                    self.assertIn(f'ERB/REVIEW.ERB:{stop_line}: {code}: {message}', diagnostics)
                    if 'caller_line' in case:
                        caller = case['caller_line']
                        self.assertIn(f'↑REVIEW.ERBの{caller}行目（関数@SYSTEM_TITLE内）', native)
                        self.assertIn(f'  at @SYSTEM_TITLE ERB/REVIEW.ERB:{caller}', diagnostics)
                        self.assertIn(f'  at @ZZBAD ERB/REVIEW.ERB:{stop_line}', diagnostics)
                    self.assertEqual(run.returncode, 1)
                else:
                    self.assertEqual(messages, [])
                    self.assertIn('DONE', expected[-1])
                    self.assertEqual(run.returncode, 0, run.stderr)
        with self.subTest(case='CASE289_DEC_NONLVALUE_NEW_EXACT'):
            self._check_decrement_non_lvalue()

    def _check_decrement_non_lvalue(self):
        fixture = Path(__file__).parent / 'fixtures/survey-case289-dec-nonlvalue'
        expectation = json.loads((fixture / 'observation.json').read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'csv').mkdir()
            (game / 'ERB').mkdir()
            for name, expected_sha in expectation['inputs_sha256'].items():
                raw = (fixture / name).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected_sha)
                (game / name).write_bytes(raw)
            text = (game / 'ERB/REVIEW.ERB').read_text(encoding='utf-8-sig').splitlines()
            line = expectation['target_line']
            self.assertEqual(text[line - 1], expectation['target_statement'])
            output = io.StringIO()
            with redirect_stderr(io.StringIO()):
                vm = VM(Program(game), GameData(game), Console([''], output, no_wait=False), seed=123)
                with self.assertRaises(EraError) as caught:
                    vm.run()
            self.assertEqual(caught.exception.code, 'E_REFERENCE')
            self.assertEqual(Path(caught.exception.location.path).name, 'REVIEW.ERB')
            self.assertEqual(caught.exception.location.line, line)
            self.assertEqual(caught.exception.message, expectation['native_diagnostic_body'])
            observed = expectation['before_and_after_values']
            self.assertEqual({name: str(vm.get(name)) for name in observed}, observed)
            console = output.getvalue()
            self.assertIn('CASE289 PREFATAL_READY dec-nonlvalue', console)
            for name, value in observed.items():
                self.assertIn(f'CASE289 BEFORE {name}=[{value}]', console.splitlines())
            self.assertNotIn('REVIEW DONE dec-nonlvalue', console)
