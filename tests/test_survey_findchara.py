"""Original FindcharaMethod fixtures with expectations from Native output logs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import pyemuera

from pyemuera.errors import EraError, QuitSignal
from test_core import Harness


class SurveyFindChara(Harness):
    def test_original_boundary_runs(self):
        fixture = Path(__file__).parent / 'fixtures/survey-findchara-boundary'
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def original(digest):
            data = (fixture / 'objects' / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        def markers(lines):
            return [line for line in lines if re.match(r'^[A-Z][A-Z0-9_]*(?: |$)', line)]

        for case in json.loads((fixture / 'manifest.json').read_bytes())['cases']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                for name, digest in case['inputs'].items():
                    dest = game / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(original(digest))
                native = original(case['native_log_sha256']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'], cwd=game,
                                     input=b'', capture_output=True, timeout=30)
                messages = [s.removeprefix('エラー内容：') for s in native if s.startswith('エラー内容：')]
                if messages:
                    message, = messages
                    stop, = [(i, match) for i, s in enumerate(native)
                             if (match := re.match(r'^(\w+\.ERB)の(\d+)行目でエラー', s))]
                    i, match = stop
                    filename, line = match.groups()
                    self.assertIn(f'ERB/{filename}:{line}: E_INDEX: {message}',
                                  run.stderr.decode('utf8').splitlines())
                    native = native[:i]
                self.assertEqual(run.returncode, int(bool(messages)), run.stderr)
                expected = markers(native)
                self.assertTrue(expected)
                self.assertEqual(markers(run.stdout.decode('utf8').splitlines()), expected)

    def test_bounds_before_search_value(self):
        directory = Path(__file__).parent / 'fixtures' / 'survey-findchara'
        for case in json.loads((directory / 'manifest.json').read_bytes()):
            with self.subTest(case=case['case_id']):
                raw = (directory / (case['case_id'] + '.ERB')).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), case['fixture_sha256'])
                vm = self.make(raw.decode('cp932'), inputs=['0'])
                if case['error']:
                    with self.assertRaises(EraError) as caught:
                        vm.call('SYSTEM_TITLE')
                    self.assertEqual(caught.exception.message, case['error'])
                    self.assertEqual(caught.exception.location.line, case['line'])
                else:
                    with self.assertRaises(QuitSignal):
                        vm.call('SYSTEM_TITLE')
                markers = [line for line in self.output.getvalue().splitlines()
                           if line.startswith('RESULT=') or line in {'BEFORE', 'AFTER', 'VALUE_EVAL'}]
                self.assertEqual(markers, case['markers'])
