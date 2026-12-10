"""Replay text-file invocation and real destination collisions with the selected engine."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyTextFileInvocation(unittest.TestCase):
    def test_native_transcripts_and_written_files(self):
        fixture = Path(__file__).parent / 'fixtures/survey-textfile-invocation'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None) or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def read(asset):
            raw = (fixture / asset).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), Path(asset).name)
            return raw

        for label, route in manifest['routes'].items():
            with self.subTest(route=label), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                for name, asset in route['inputs'].items():
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(read(asset))
                if route['collision']:
                    for name in ('txt07.txt', '.pyemuera/text-root/txt07.txt'):
                        (game / name).mkdir(parents=True)
                arguments = route.get('cli_arguments', ['.', '--no-wait'])
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), *arguments],
                                        cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8'))
                expected = read(route['native_log'])
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), expected)
                for name, digest in route['written_files'].items():
                    self.assertEqual(hashlib.sha256((game / name).read_bytes()).hexdigest(), digest, name)
                if route['collision']:
                    for name in ('txt07.txt', '.pyemuera/text-root/txt07.txt'):
                        self.assertTrue((game / name).is_dir())
