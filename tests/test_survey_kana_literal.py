"""Replay the original PRINTK sequence and the independent single-literal fixture."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class KanaLiteral(unittest.TestCase):
    def test_outputlog_bytes(self):
        fixture = Path(__file__).parent / 'fixtures/survey-kana-literal'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((fixture / name).read_bytes()).hexdigest(), digest)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for stage in ('sequence', 'standalone'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'csv').mkdir()
                (game / 'ERB').mkdir()
                (game / 'ERB/SEARCHBOUND01.ERB').write_bytes((fixture / (stage + '.ERB')).read_bytes())
                (game / 'emuera.config').write_bytes((fixture / 'emuera.config').read_bytes())
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                expected = (fixture / (stage + '.native.log')).read_bytes()
                baseline = (fixture / (stage + '.3.0.0.log')).read_bytes()
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), expected)
                rows = expected.decode('utf-16').splitlines()
                old_rows = baseline.decode('utf-16').splitlines()
                self.assertEqual(len(rows), len(old_rows))
                changed = {i for i, row in enumerate(rows) if row != old_rows[i]}
                cases = [case for case in manifest['cases'] if case['stage'] == stage]
                claimed = {rows.index(case['marker'] + '_BEGIN') + 1 if case['marker'] else 1 for case in cases}
                self.assertEqual(changed, claimed)
