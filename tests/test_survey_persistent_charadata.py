"""Replay character declaration failures using the saved native diagnostics."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


FIXTURE = Path(__file__).parent / 'fixtures/survey-persistent-charadata'


class SurveyPersistentCharadata(unittest.TestCase):
    def object_bytes(self, digest):
        raw = (FIXTURE / 'objects' / (digest + '.bin')).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
        return raw

    def test_saved_character_declaration_diagnostics(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None) or Path(__file__).resolve().parents[1] / 'run_pyemuera.py'
        self.assertEqual(len(manifest['cases']), 5)
        for case in manifest['cases']:
            with self.subTest(case_id=case['case_id']), TemporaryDirectory() as temporary:
                for member, digest in case['inputs'].items():
                    target = Path(temporary) / member
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(self.object_bytes(digest))
                self.object_bytes(case['public_stdout'])
                self.object_bytes(case['public_stderr'])
                native = self.object_bytes(case['native_log']).decode('utf-16').splitlines()
                warning = re.fullmatch(r'警告Lv2:(.+):(\d+)行目:(.+)', native[1])
                self.assertIsNotNone(warning)
                file, line, _ = warning.groups()
                result = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--save-format', 'emuera-binary',
                     '--native-rng', 'source'], cwd=temporary, input=b'', capture_output=True, timeout=30,
                )
                self.assertEqual(result.returncode, 1)
                stdout = result.stdout.decode('utf-8').splitlines()
                stderr = result.stderr.decode('utf-8').splitlines()
                if file.endswith('.ERH'):
                    self.assertEqual(stdout, native[:1])
                    self.assertEqual(stderr, native[1:3])
                else:
                    self.assertEqual(stdout, native[:4])
                    self.assertEqual(stderr, [f'ERB/{file}:{line}: E_LOAD: {native[3]}'])
