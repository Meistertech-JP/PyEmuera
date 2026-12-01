"""Replay STRLEN and STRLENFORM against the v24 CP932 observations."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class CP932Length(unittest.TestCase):
    def test_original_four_conditions_and_helper_effects(self):
        fixture = Path(__file__).parent / 'fixtures' / 'survey-cp932-length'
        meta = json.loads((fixture / 'manifest.json').read_bytes())
        for name, digest in meta['files'].items():
            self.assertEqual(hashlib.sha256((fixture / name).read_bytes()).hexdigest(), digest, name)
        first = (fixture / 'native-01.log').read_bytes()
        self.assertEqual(first, (fixture / 'native-02.log').read_bytes())
        expected = [line for line in first.decode('utf-16').splitlines() if line.startswith('ZZ258_')]
        previous = (fixture / 'public-3.0.0.log').read_text(encoding='utf-16').splitlines()
        for index, case in enumerate(meta['cases'], start=1):
            prefix = f'ZZ258_A{index} R='
            native_value, = [line for line in expected if line.startswith(prefix)]
            previous_value, = [line for line in previous if line.startswith(prefix)]
            self.assertTrue(native_value.startswith(prefix + str(case['native_results'][0]) + ' '))
            self.assertTrue(previous_value.startswith(prefix + str(case['public_result']) + ' '))
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = Path(archive).resolve() if archive else fixture.parents[2] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'CSV').mkdir()
            (game / 'ERB').mkdir()
            for filename in ('ZZ258.ERB', 'ZZ258.ERH'):
                shutil.copyfile(fixture / filename, game / 'ERB' / filename)
            shutil.copyfile(fixture / 'emuera.config', game / 'emuera.config')
            result = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(entry), '.', '--no-wait'],
                                    cwd=game, input=b'', capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            actual = (game / '.pyemuera/logs/emuera.log').read_text(encoding='utf-16').splitlines()
            self.assertEqual([line for line in actual if line.startswith('ZZ258_')], expected)
