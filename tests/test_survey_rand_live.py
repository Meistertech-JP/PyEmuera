"""Compare live RNG state at the exact RAND rejection site with native debugger readings."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM


class RandLive(unittest.TestCase):
    def test_rejected_draw_preserves_state(self):
        folder = Path(__file__).parent / 'fixtures/survey-rand-live'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        slots = manifest['slots']
        self.assertEqual(len(slots), 625)
        slot_text = ','.join(f'{i}={value}' for i, value in enumerate(slots))
        for case in manifest['cases']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                for name, source in case['inputs'].items():
                    data = (folder / source).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), Path(source).stem)
                    path = game / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(data)
                output = io.StringIO()
                vm = VM(Program(game), GameData(game), Console([], output, no_wait=True), seed=123)
                with self.assertRaises(EraError) as caught:
                    vm.call('SYSTEM_TITLE')
                exc = caught.exception
                self.assertEqual(exc.code, 'E_ARGUMENT')
                self.assertEqual(exc.diagnostic_message, case['native_message'])
                self.assertEqual((Path(exc.location.path).name, exc.location.line), ('MAIN.ERB', case['stop']))
                self.assertIn(f"BOUND COUNT=1 VALUE={case['bound']}", output.getvalue())
                self.assertNotIn('AFTER_TARGET', output.getvalue())
                for name, value in case['globals'].items():
                    self.assertEqual(vm.get(name), value)
                for number, phase in enumerate(('BEFORE', 'BEFORE_VERIFY')):
                    snapshot = game / '.pyemuera/text-sav' / f'txt{number:02}.txt'
                    fields = snapshot.read_text(encoding='utf-8-sig').split('|')
                    self.assertEqual(fields[2], phase)
                    self.assertIn('HELP=0', fields)
                    self.assertEqual(fields[-2], slot_text)
                self.assertEqual(vm.rng.get_native(), slots)
