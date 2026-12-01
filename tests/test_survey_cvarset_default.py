"""Compare the one-argument character setter with both saved native runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import pyemuera


FIXTURES = Path(__file__).parent / 'fixtures/survey-cvarset-default'


class CharacterSetDefault(unittest.TestCase):
    def replay(self, archive_name, digest, prefix, count):
        entry = getattr(pyemuera.__loader__, 'archive', None) or (
            Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        )
        path = FIXTURES / archive_name
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

        def observations(text):
            return [line for line in text.splitlines()
                    if line.startswith(prefix) or line == 'DONE']

        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            with zipfile.ZipFile(path) as bundle:
                bundle.extractall(game)
            run = subprocess.run(
                [sys.executable, '-X', 'utf8', str(entry), str(game), '--no-wait'],
                cwd=game, capture_output=True, input=b'', timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            actual = observations(run.stdout.decode('utf8'))
            for side in ('native-01', 'native-02'):
                expected = observations((game / (side + '.bin')).read_text('utf16'))
                self.assertEqual(len(expected), count)
                self.assertEqual(actual, expected)

    def test_default_index_and_value(self):
        cases = json.loads((FIXTURES / 'manifest.json').read_bytes())['cases']
        self.assertEqual([c['marker'] for c in cases], ['C192X13', 'C192X17'])
        for case in cases:
            with self.subTest(case=case['case_id']):
                self.replay(case['archive'], case['sha256'], case['marker'] + ' ', 20)

    def test_completed_range_batch(self):
        self.replay('completed18.zip',
                    '33ea9fe36db515d2c29f69381c479a6f415d1f17e677aaaea660e7660623193d',
                    'C192X', 295)
