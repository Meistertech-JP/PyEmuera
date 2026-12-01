"""Replay literal, evaluated and empty PRINT variants against v24's line log."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class PrintPlainSingle(unittest.TestCase):
    def test_native_line_blocks(self):
        fixture = Path(__file__).parent / 'fixtures/survey-printplain-196'
        manifest = json.loads((fixture / 'manifest.json').read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((fixture / name).read_bytes()).hexdigest(), digest)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        entry = Path(entry).resolve() if entry else Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            (game / 'CSV').mkdir()
            (game / 'ERB').mkdir()
            shutil.copy(fixture / 'emuera.config', game)
            shutil.copy(fixture / 'SEARCHBOUND01.ERB', game / 'ERB')
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'], cwd=game,
                                 capture_output=True, input=b'', timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr.decode())
            observed = (game / '.pyemuera/logs/emuera.log').read_text(encoding='utf-16').splitlines()
        native = (fixture / 'native.log').read_text(encoding='utf-16').splitlines()
        earlier = (fixture / 'public-3.0.0.log').read_text(encoding='utf-16').splitlines()
        self.assertEqual(len(manifest['cases']), 20)
        for case in manifest['cases']:
            with self.subTest(case=case['case_id']):
                begin = case['marker'] + '_BEGIN'
                end = case['marker'] + '_END'
                blocks = []
                for lines in (native, earlier, observed):
                    self.assertEqual(lines.count(begin), 1)
                    self.assertEqual(lines.count(end), 1)
                    start, stop = lines.index(begin), lines.index(end)
                    self.assertLess(start, stop)
                    blocks.append(lines[start:stop + 1])
                self.assertEqual(blocks[0] != blocks[1], case['historical_layout_difference'])
                self.assertEqual(blocks[0], blocks[2])
