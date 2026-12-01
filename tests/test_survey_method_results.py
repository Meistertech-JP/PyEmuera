"""Compare normal expression and command results with saved Emuera observations."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/survey-method-results'


class SurveyMethodResults(unittest.TestCase):
    def test_basic_native_results(self):
        self.check_batch('basic', 8)

    def test_extended_native_results(self):
        self.check_batch('extended', 28)

    def check_batch(self, batch, count):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        files = manifest['batches'][batch]
        inputs = {}
        for name in ('MAIN.ERB', 'emuera.config', 'native.log'):
            path = FIXTURE / batch / name if name != 'emuera.config' else FIXTURE / name
            raw = path.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), files[name], name)
            inputs[name] = raw
        native = self.observations(inputs['native.log'].decode('utf-16'), count)
        markers = [line.split(' ', 1)[0] for line in native[:-1]]
        self.assertEqual(markers, files['markers'])

        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = ['-I', str(Path(archive).resolve())] if archive else [str(ROOT / 'run_pyemuera.py')]
        with TemporaryDirectory() as directory:
            game = Path(directory)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB/MAIN.ERB').write_bytes(inputs['MAIN.ERB'])
            (game / 'emuera.config').write_bytes(inputs['emuera.config'])
            result = subprocess.run(
                [sys.executable, '-X', 'utf8', *entry, '.', '--no-wait'],
                cwd=game, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8'))
        self.assertEqual(self.observations(result.stdout.decode('utf-8'), count), native)

    def observations(self, text, count):
        lines = [line for line in text.splitlines() if line.startswith(('S_', 'DONE_SENTINELS'))]
        self.assertEqual(len(lines), count + 1)
        self.assertEqual(lines[-1], 'DONE_SENTINELS')
        return lines
