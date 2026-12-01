"""Compare each original PRINTKD212 block, including padding, blank rows and state."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


FIXTURE = Path(__file__).parent / 'fixtures/survey-printkd212'


def blocks(text, markers):
    lines = text.replace('\r\n', '\n').split('\n')
    result = {}
    for marker in markers:
        begin, = [i for i, line in enumerate(lines) if line == marker + '_BEGIN']
        end, = [i for i, line in enumerate(lines) if line.startswith(marker + '_STATE ')]
        if begin >= end:
            raise ValueError(f'Invalid PRINT block: {marker}')
        result[marker] = lines[begin + 1:end + 1]
    return result


class SurveyPrintKD212(unittest.TestCase):
    def test_original_batch_against_two_native_runs(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        for name, entry in manifest['files'].items():
            self.assertEqual(hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest(), entry['sha256'])
        markers = [case['marker'] for case in manifest['cases']]
        self.assertEqual(len(set(markers)), 88)
        self.assertEqual(len(markers), 88)
        native = blocks((FIXTURE / 'native-01.emuera.log').read_bytes().decode('utf-16'), markers)
        self.assertEqual(native, blocks((FIXTURE / 'native-02.emuera.log').read_bytes().decode('utf-16'), markers))
        baseline = blocks((FIXTURE / 'historical-3.0-outputlog.txt').read_bytes().decode('utf-8'), markers)

        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            for name, dst in [('SEARCHBOUND01.ERB', game / 'ERB/SEARCHBOUND01.ERB'), ('emuera.config', game / 'emuera.config')]:
                dst.write_bytes((FIXTURE / name).read_bytes())
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--debug', '.'], cwd=game,
                                 input=b'', capture_output=True, timeout=90)
            self.assertEqual(run.returncode, 0, run.stderr)
            actual = blocks((game / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16'), markers)
        for case in manifest['cases']:
            marker = case['marker']
            with self.subTest(case=case['case_id']):
                self.assertEqual(native[marker] == baseline[marker], case['category'] == 'exact_selected_text_state_match')
                self.assertEqual(actual[marker], native[marker])
