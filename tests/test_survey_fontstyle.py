"""Replay FONTSTYLE boundaries and compare the entire OUTPUTLOG to the v24 hash."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyFontStyle(unittest.TestCase):
    def test_recorded_style_and_sentinels(self):
        fixtures = Path(__file__).parent / 'fixtures'
        directory = fixtures / 'survey-fontstyle'
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        manifest = json.loads((directory / 'manifest.json').read_bytes())
        config = (fixtures / manifest['config']).read_bytes()
        self.assertEqual(hashlib.sha256(config).hexdigest(), manifest['config_sha256'])
        for case in manifest['cases']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'CSV').mkdir()
                (root / 'ERB').mkdir()
                script = (directory / (case['case_id'] + '.ERB')).read_bytes()
                self.assertEqual(hashlib.sha256(script).hexdigest(), case['fixture_sha256'])
                (root / 'ERB/SEARCHBOUND01.ERB').write_bytes(script)
                (root / 'emuera.config').write_bytes(config)
                run = subprocess.run([sys.executable, str(entry), str(root)],
                                     input=b'', capture_output=True, timeout=30, cwd=root)
                self.assertEqual(run.returncode, 0, run.stderr)
                log = (root / '.pyemuera/logs/emuera.log').read_bytes()
                self.assertIn(case['style_line'], log.decode('utf-16').splitlines())
                self.assertEqual(hashlib.sha256(log).hexdigest(), case['native_log_sha256'])
