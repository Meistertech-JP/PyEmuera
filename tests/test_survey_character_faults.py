"""Check character-creation faults through the CLI with their original inputs."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM


class SurveyCharacterFaults(unittest.TestCase):
    def test_omitted_character_index_respects_native_evaluation_boundary(self):
        partial = 'キャラクタ配列変数CFLAGの引数は省略できません(コンフィグにより禁止が選択されています)'
        for statement, message, trace in (
            ('A = OBS_SIDE() + CFLAG:(OBS_SIDE())', partial, ['OBS_BEFORE']),
            ('CFLAG:(OBS_SIDE()) = OBS_SIDE()', partial, ['OBS_BEFORE']),
            ('A = OBS_SIDE() + CFLAG', '変数CFLAGに必要な引数が不足しています',
             ['OBS_BEFORE', 'OBS_SIDE_EFFECT']),
        ):
            with self.subTest(statement=statement), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                (game / 'emuera.config').write_text(
                    'キャラクタ変数の引数を補完しない:YES\n', encoding='utf-8-sig')
                (game / 'ERB/MAIN.ERB').write_text(
                    '@SYSTEM_TITLE\nPRINTL OBS_BEFORE\n' + statement +
                    '\nPRINTL OBS_AFTER\nRETURN\n\n@OBS_SIDE()\n#FUNCTION\n'
                    'PRINTL OBS_SIDE_EFFECT\nRETURNF 1\n',
                    encoding='utf-8-sig',
                )
                output = io.StringIO()
                vm = VM(Program(game), GameData(game), Console([], output, no_wait=True))
                with self.assertRaises(EraError) as caught:
                    vm.call('SYSTEM_TITLE')
                error = caught.exception
                self.assertEqual((Path(error.location.path).name, error.location.line), ('MAIN.ERB', 3))
                self.assertEqual(error.as_dict()['diagnostic_message'], message)
                self.assertEqual(output.getvalue().splitlines(), trace)

    def test_observed_stop_and_diagnostic(self):
        folder = Path(__file__).parent / 'fixtures/survey-character-faults'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                for name, source in case['inputs'].items():
                    raw = (folder / source['path']).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), source['sha256'])
                    target = Path(tmp) / name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(raw)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--debug', '.'],
                                     cwd=tmp, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 1)
                self.assertEqual(run.stdout.decode('utf-8').splitlines(), case['expected_stdout'])
                self.assertEqual(run.stderr.decode('utf-8').splitlines(), case['expected_stderr'])
