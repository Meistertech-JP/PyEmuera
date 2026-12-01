"""Replay the retained numeric assignment and compare the native debugger fields."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from test_core import Console, GameData, Program, VM
from pyemuera.errors import EraError


class SurveyNumericStop(unittest.TestCase):
    def test_state_after_invalid_destination(self):
        fixture = Path(__file__).parent / 'fixtures/survey-numeric-stop'
        case, = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        native = (fixture / case['native_readback']).read_bytes()
        self.assertEqual(hashlib.sha256(native).hexdigest(), case['native_readback_sha256'])
        reads = [line for line in native.decode('utf-8').splitlines() if line.startswith('V0=')]
        self.assertEqual(len(reads), 2)
        self.assertEqual(reads[0], reads[1])

        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            (game / 'CSV').mkdir()
            for name, digest in case['input_sha256'].items():
                data = (fixture / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                path = game / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            vm = VM(Program(game), GameData(game), Console([], io.StringIO(), no_wait=True), seed=123)
            with self.assertRaises(EraError) as caught:
                vm.call('SYSTEM_TITLE')
            self.assertEqual(caught.exception.code, 'E_INDEX')
            self.assertEqual(caught.exception.location.line, 14)
            self.assertEqual(Path(caught.exception.location.path).name, 'REVIEW.ERB')
            variables = {'V0': 'ZZV:0', 'V1': 'ZZV:1', 'A': 'A', 'B': 'B', 'C': 'C', 'E': 'E', 'F': 'F'}
            observed = '|'.join(f'{label}={vm.get(name)}' for label, name in variables.items())
            self.assertEqual(observed, reads[0])
