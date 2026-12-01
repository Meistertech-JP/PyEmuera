"""Replay 26 original CSV string inputs and compare to Native observations."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera

FIXTURE = Path(__file__).parent/'fixtures/survey-csv-string-original'


class CsvStringOriginal(unittest.TestCase):
    def test_original_normal_and_fault_routes(self):
        cases = json.loads((FIXTURE/'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        entry = entry or Path(pyemuera.__file__).resolve().parents[1]/'run_pyemuera.py'

        def read_object(pin):
            raw = (FIXTURE/'objects'/pin).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), pin)
            return raw

        self.assertEqual(len(cases), 26)
        for cid, case in cases.items():
            with self.subTest(case=cid), TemporaryDirectory() as temp:
                root = Path(temp)
                for name, pin in case['inputs'].items():
                    target = root/name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(read_object(pin))
                native = read_object(case['native_log_sha256']).decode('utf-16')
                native_markers = [line for line in native.splitlines() if line.startswith('CS_')]
                self.assertTrue(native_markers)
                native_stop = re.findall(r'^SEARCHBOUND01\.ERBの(\d+)行目でエラー', native, re.M)
                diagnostic = case['py_diagnostic_code']
                expected_line = case['stop_line']
                self.assertEqual(native_stop, [] if expected_line is None else [str(expected_line)])
                self.assertEqual('CS_DONE' in native_markers, not native_stop)
                if native_stop:
                    reason = {'E_ARITH': '0による除算', 'E_ARGUMENT': 'SPキャラ関係の機能は標準では使用できません'}
                    self.assertIn(reason[diagnostic], native)
                run = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--debug'],
                    cwd=root, input=b'', capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, int(bool(native_stop)), run.stderr)
                stdout = run.stdout.decode('utf-8')
                stderr = run.stderr.decode('utf-8')
                self.assertEqual([line for line in stdout.splitlines() if line.startswith('CS_')], native_markers)
                public_stop = re.findall(r'^ERB/SEARCHBOUND01\.ERB:(\d+): (E_[A-Z_]+):', stderr, re.M)
                self.assertEqual(public_stop, [(native_stop[0], diagnostic)] if native_stop else [])
