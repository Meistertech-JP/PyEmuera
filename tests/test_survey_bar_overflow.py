"""Match raw bar output for the archived mixed-form and native cast probes."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/survey-bar-overflow'


class SurveyBarOverflow(unittest.TestCase):
    def test_outputlog_including_argument_order_and_bar_line_endings(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        assets = {}
        for name, digest in manifest['files'].items():
            data = (FIXTURE / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            assets[name] = data
        native = assets['survey-native.bin'].decode('utf-16').splitlines()
        public = assets['survey-public.bin'].decode('utf-16').splitlines()
        self.assertEqual(len(native), len(public))
        self.assertEqual([i for i, (n, p) in enumerate(zip(native, public), 1) if n != p],
                         [81, 84, 87, 90])
        entry = getattr(pyemuera.__loader__, 'archive', None) or ROOT / 'run_pyemuera.py'
        for probe, erb in [('survey', 'SEARCHBOUND01.ERB'), ('cast', 'CAST.ERB')]:
            with self.subTest(probe=probe), TemporaryDirectory() as temporary:
                game = Path(temporary)
                (game / 'ERB').mkdir()
                (game / 'csv').mkdir()
                (game / 'emuera.config').write_bytes(assets['config.bin'])
                (game / 'ERB' / erb).write_bytes(assets[probe + '-erb.bin'])
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                        cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(),
                                 assets[probe + '-native.bin'])
