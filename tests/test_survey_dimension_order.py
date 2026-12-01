"""Check declaration size limits and diagnostic order against native logs."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


FIXTURES = Path(__file__).resolve().parent / 'fixtures'
CASES = FIXTURES / 'survey-dimension-order'


class SurveyDimensionOrder(unittest.TestCase):
    def test_dimensions_are_checked_as_read_and_total_after_rank(self):
        manifest = json.loads((CASES / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None) or FIXTURES.parents[1] / 'run_pyemuera.py'
        self.assertEqual(len(manifest['cases']), 6)
        for case in manifest['cases']:
            name = case['case_id']
            with self.subTest(name=name), TemporaryDirectory() as temp:
                root = Path(temp)
                for path, digest in manifest['base_inputs'].items():
                    data = (FIXTURES / 'survey-persistent-charadata/objects' / (digest + '.bin')).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                    target = root / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                header = (case['header'] + '\r\n').encode('utf-8-sig')
                self.assertEqual(hashlib.sha256(header).hexdigest(), case['header_sha256'])
                (root / manifest['header_path']).write_bytes(header)
                raw = (CASES / (name + '.bin')).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), case['native_log_sha256'])
                native = raw.decode('utf-16').splitlines()
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                        cwd=root, input=b'', capture_output=True, timeout=30)
                stdout = result.stdout.decode('utf-8').splitlines()
                if name == 'max_ok':
                    self.assertEqual(result.returncode, 0)
                    self.assertIn('HEADER_BODY_REACHED', native)
                    self.assertEqual(stdout[:len(native)], native)
                else:
                    self.assertTrue(native[1].startswith('警告Lv2:PROBE.ERH:1行目:'))
                    message = native[1].split(':', 3)[3]
                    self.assertEqual(stdout, native[:1])
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr.decode('utf-8').splitlines(),
                                     [f'ERB/PROBE.ERH:1: E_DECLARATION: {message}'])
