"""Replay the mixed-term PRINTVKW and PRINTVDW cases against Native observations."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/survey-printwait-mixed'


class PrintwaitMixedSurvey(unittest.TestCase):
    def test_mixed_terms_match_native_after_one_enter(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        self.assertEqual(set(manifest['conditions']),
                         {'PRINTVKW-kana2', 'PRINTVKW-kana3', 'PRINTVDW-kana0'})
        archive = getattr(pyemuera.__loader__, 'archive', None)
        pyz = Path(archive or ROOT / 'PyEmuera.pyz').resolve()
        config = (FIXTURE / 'emuera.config').read_bytes()
        self.assertEqual(hashlib.sha256(config).hexdigest(), manifest['config_sha256'])
        for condition, row in manifest['conditions'].items():
            with self.subTest(condition=condition), TemporaryDirectory() as directory:
                fixture = (FIXTURE / row['fixture']).read_bytes()
                self.assertEqual(hashlib.sha256(fixture).hexdigest(), row['fixture_sha256'])
                game = Path(directory)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                (game / 'ERB' / f"{row['case_id']}.ERB").write_bytes(fixture)
                (game / 'emuera.config').write_bytes(config)
                result = subprocess.run(
                    [sys.executable, '-I', '-X', 'utf8', '-B', str(pyz), '--debug', '.'],
                    cwd=game, input=b'\n', capture_output=True, timeout=25,
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))
                log = (game / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16').splitlines()
                self.assertEqual(
                    [line for line in log if line in row['expected_lines']],
                    row['expected_lines'],
                )
