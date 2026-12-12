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
    def test_eramaker_compatibility_preserves_zero_draws_and_uses_15_bits(self):
        # The seeded values were observed with Emuera 1.824+v24.
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'CSV').mkdir()
            (game / 'ERB').mkdir()
            (game / 'emuera.config').write_text(
                '擬似変数RANDの仕様をeramakerに合わせる:YES\n', encoding='utf-8-sig')
            (game / 'ERB/MAIN.ERB').write_text(
                '@SYSTEM_TITLE\n'
                'RANDOMIZE 12345\n'
                'PRINTFORML FIRST={RAND:32768}\n'
                'PRINTFORML SECOND={RAND:32768}\n'
                'RANDOMIZE 12345\n'
                'PRINTFORML BARE={RAND}\n'
                'PRINTFORML ZERO={RAND:0}\n'
                'PRINTFORML AFTER_FIRST={RAND:32768}\n'
                'PRINTFORML AFTER_SECOND={RAND:32768}\n'
                'RANDOMIZE 12345\n'
                'PRINTFORML POS={RAND:19}\n'
                'RANDOMIZE 12345\n'
                'PRINTFORML NEG={RAND:(-19)}\n'
                'RANDOMIZE 12345\n'
                'PRINTFORML LIMIT={RAND:65536}\n'
                'RETURN\n', encoding='utf-8-sig')
            output = io.StringIO()
            vm = VM(Program(game), GameData(game), Console([], output, no_wait=True), seed=0)
            vm.call('SYSTEM_TITLE')
            self.assertEqual(output.getvalue().splitlines(), [
                'FIRST=15847', 'SECOND=22557', 'BARE=0', 'ZERO=0',
                'AFTER_FIRST=15847', 'AFTER_SECOND=22557', 'POS=1', 'NEG=1', 'LIMIT=15847',
            ])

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
