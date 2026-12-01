"""Check character-creation faults through the CLI with their original inputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyCharacterFaults(unittest.TestCase):
    def test_observed_stop_and_diagnostic(self):
        folder = Path(__file__).parent / 'fixtures/survey-character-faults'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                for name, source in case['inputs'].items():
                    raw = (folder / source['path']).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), source['sha256'])
                    target = Path(tmp) / name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(raw)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--debug', '.'],
                                     cwd=tmp, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 1)
                self.assertEqual(run.stdout.decode('utf-8').splitlines(), case['expected_stdout'])
                self.assertEqual(run.stderr.decode('utf-8').splitlines(), case['expected_stderr'])
