"""Replay the shared 62-observation string invocation ERB against both native runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class StringInvocationSurvey(unittest.TestCase):
    def test_shared_input_and_all_native_log_bytes(self):
        fixture = Path(__file__).parent / 'fixtures/survey-string-invocation'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        assets = {}
        for role, record in manifest['assets'].items():
            data = (fixture / record['path']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), record['sha256'], role)
            assets[role] = data

        native = assets['native'].decode('utf-16').splitlines()
        previous = assets['baseline'].decode('utf-16').splitlines()
        self.assertEqual(len(native), len(previous))
        differences = [line.split()[0] for line, old in zip(native, previous) if line != old]
        self.assertCountEqual(differences, [marker for case in manifest['cases']
                                            for marker in case['divergent_markers']])
        self.assertEqual(len(differences), 8)
        conditions = json.loads(assets['conditions'])
        self.assertEqual(len(conditions), 62)
        for case in manifest['cases']:
            self.assertEqual(case['markers'], [
                row['marker'] for row in conditions
                if 'STRINGINVOKE_' + row['function'] + row['context'] == case['case_id']
            ])
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as temporary:
            game = Path(temporary)
            (game / 'CSV').mkdir()
            (game / 'ERB').mkdir()
            (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(assets['erb'])
            (game / 'emuera.config').write_bytes(assets['config'])
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                 cwd=game, input=b'', capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr.decode('utf8'))
            self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), assets['native'])
