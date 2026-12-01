"""Check GETNUM's ordinal CSV names against the saved native transcript."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import pyemuera
from test_core import Harness


class SurveyGetnumCase(Harness):
    def test_original_case(self):
        fixture = Path(__file__).parent / 'fixtures/survey-getnum-case'
        case, = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            for name, digest in case['input_sha256'].items():
                raw = (fixture / name).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
                (game / name).parent.mkdir(exist_ok=True)
                (game / name).write_bytes(raw)
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'], cwd=game,
                                 input=b'', capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 1)
            self.assertIn(b'ERB/GETNUMCASE01.ERB:8: E_INPUT_EOF', run.stderr)
            log = (game / '.pyemuera/logs/emuera.log').read_bytes()
            self.assertEqual(hashlib.sha256(log).hexdigest(), case['native_log_sha256'])

    def test_lowest_matching_index_in_final_name_table(self):
        vm = self.make(csv={'Talent.csv': '7,Alpha\n4,alpha\n1,Alpha\n3,obsolete\n3,current\n'})
        for name, expected in [('Alpha', 1), ('alpha', 4), ('ALPHA', -1),
                               ('obsolete', -1), ('current', 3), ('', -1)]:
            with self.subTest(name=name):
                self.assertEqual(vm.eval(f'GETNUM(TALENT,"{name}")'), expected)
