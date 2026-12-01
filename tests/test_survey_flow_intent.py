"""Check startup warnings separately from loop values and a reached SIF error."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys

import pyemuera


class SurveyFlowIntent(unittest.TestCase):
    def test_list_reaches_first_defined_function(self):
        fixture = Path(__file__).parent / 'fixtures/survey-flow-intent/TRYJUMPLISTDBG01.ERB'
        raw = fixture.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         '83f2e9f5217ae6b96e2b1f7658cde81566c8a139f9d10c8b412d499898a25d6d')
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for op in (b'TRYJUMPLIST', b'TRYCALLLIST'):
            with self.subTest(op=op), tempfile.TemporaryDirectory() as temp:
                game = Path(temp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                source = raw.splitlines(keepends=True)
                (game / 'ERB' / fixture.name).write_bytes(b''.join(
                    line.replace(b'TRYJUMPLIST', op) if line.strip() == b'TRYJUMPLIST' else line
                    for line in source))
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), str(game)],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                expected = ['Now Loading...', 'BEFORE_TRYJUMPLIST', 'GOOD_BODY']
                if op == b'TRYCALLLIST':
                    expected.append('AFTER_TRYJUMPLIST')
                self.assertEqual(run.stdout.decode('utf-8').splitlines(), expected)

    def test_native_warning_and_stop_order(self):
        directory = Path(__file__).parent / 'fixtures' / 'survey-flow-intent'
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in json.loads((directory / 'manifest.json').read_bytes())['cases']:
            cid = case['case_id']
            with self.subTest(case=cid), tempfile.TemporaryDirectory() as temp:
                game = Path(temp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                raw = (directory / (cid + '.ERB')).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), case['fixture_sha256'])
                (game / 'ERB' / (cid + '.ERB')).write_bytes(raw)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), str(game)],
                                     cwd=game, input=b'0\n', capture_output=True, timeout=30)
                lines = run.stdout.decode('utf-8').splitlines()
                if case['error_line'] is None:
                    self.assertEqual(run.returncode, 0)
                    log = (game / '.pyemuera/logs/emuera.log').read_bytes()
                    self.assertEqual(hashlib.sha256(log).hexdigest(), case['native_log_sha256'])
                    self.assertIn('DONE', lines)
                else:
                    self.assertEqual(lines, case['before_error'])
                    self.assertEqual(run.returncode, 1)
                    self.assertIn(f"{cid}.ERB:{case['error_line']}: E_SYNTAX: {case['diagnostic']}",
                                  run.stderr.decode('utf-8'))

    def test_trycalllist_frozen_input_executes_body_and_returns(self):
        """Replay the frozen TRYCALLLIST01 original input through the package entry.

        The native evidence is two identical isolated -Debug console.log traces
        with four TRACE markers and exit 0. DEBUGPRINTFORML is debug-channel
        output and does not appear in the package's standard output, so this
        regression asserts the printed equivalents GOOD_BODY and AFTER plus a
        clean exit instead of the debug marker text itself.
        """
        fixture = Path(__file__).parent / 'fixtures/survey-flow-intent/TRYCALLLISTDBG01.ERB'
        raw = fixture.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         '87364a8b1955d0cb9fb4e47ea1aa89a695c7e879d690085e3a7b6f8693389f53')
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB' / fixture.name).write_bytes(raw)
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), str(game)],
                                 cwd=game, input=b'', capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.decode('utf-8').splitlines(),
                             ['Now Loading...', 'BEFORE', 'GOOD_BODY', 'AFTER'])
            self.assertEqual(run.stderr, b'')
