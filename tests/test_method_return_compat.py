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

NESTED_RETURNF_ORDER = """@SYSTEM_TITLE
A=0
PRINTL BEFORE_NESTED
PRINTFORML NUM={OUTER_NUM()}
PRINTFORML A={A}
PRINTFORML TEXT=%OUTER_TEXT()%
PRINTL AFTER_NESTED
OUTPUTLOG
QUIT

@OUTER_NUM()
#FUNCTION
A=A*10+1
RETURNF INNER_TEXT(A++)

@INNER_TEXT(ARG)
#FUNCTIONS
A=A*10+3
RETURNF ARG*10+A

@OUTER_TEXT()
#FUNCTIONS
RETURNF INNER_NUM()

@INNER_NUM()
#FUNCTION
RETURNF "nested-actual"
"""

CROSS_ACCESSOR = """@SYSTEM_TITLE
PRINTL BEFORE_CROSS_ACCESSOR
PRINTFORML RET=%CROSS_NUM()%
PRINTL AFTER_CROSS_ACCESSOR
QUIT

@CROSS_NUM()
#FUNCTION
RETURNF 1
"""

CROSS_NUMBER = """@SYSTEM_TITLE
PRINTL BEFORE_CROSS_NUMBER
PRINTFORML RET={CROSS_STR()}
PRINTL AFTER_CROSS_NUMBER
QUIT

@CROSS_STR()
#FUNCTIONS
RETURNF "x"
"""


class MethodReturnCompatibility(unittest.TestCase):
    def run_source(self, source, csv=None, run=True):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'ERB').mkdir()
            (root / 'CSV').mkdir()
            (root / 'ERB' / 'MAIN.ERB').write_text(
                source, encoding='utf-8-sig', newline=''
            )
            for name, text in (csv or {}).items():
                (root / 'CSV' / name).write_text(text, encoding='utf-8-sig')
            output = io.StringIO()
            vm = VM(Program(root), GameData(root), Console([], output, no_wait=True), seed=123)
            if run:
                vm.run('SYSTEM_TITLE')
            return vm, output.getvalue()

    def check_original_return(self, case_id):
        fixtures = Path(__file__).parent / 'fixtures/survey-method-return-native'
        manifest = json.loads((fixtures / 'cases.json').read_bytes())
        case = next(row for row in manifest['cases'] if row['case_id'] == case_id)

        def original(path, digest):
            raw = (fixtures / path).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            return raw

        with tempfile.TemporaryDirectory() as temporary:
            game = Path(temporary)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(
                original(f'{case_id}/fixture.ERB', case['fixture_sha256'])
            )
            (game / 'emuera.config').write_bytes(original(manifest['config'], manifest['config_sha256']))
            native = original(f'{case_id}/native-01/emuera.log', case['native_log_sha256'])
            output = io.StringIO()
            vm = VM(Program(game), GameData(game), Console([], output, no_wait=True), seed=123)
            vm.run('SYSTEM_TITLE')
            self.assertEqual(vm.exit_reason, 'quit')
            self.assertEqual(output.getvalue().splitlines(), native.decode('utf-16').splitlines()
                             + ['※※※ログファイルをemuera.logに出力しました※※※'])

    def test_numeric_method_declared_contract_reads_string_actual_as_zero(self):
        self.check_original_return('FUNCTION_OPPOSITE_RETURN_STRING')

    def test_string_method_declared_contract_reads_numeric_actual_as_empty(self):
        self.check_original_return('FUNCTIONS_OPPOSITE_RETURN_NUMBER')

    def test_nested_root_calls_preserve_actual_payload_and_side_effect_order(self):
        vm, output = self.run_source(NESTED_RETURNF_ORDER)
        self.assertEqual(vm.exit_reason, 'quit')
        self.assertEqual(
            output,
            'Now Loading...\nBEFORE_NESTED\nNUM=33\nA=23\nTEXT=nested-actual\nAFTER_NESTED\n'
            '※※※ログファイルをemuera.logに出力しました※※※\n',
        )

    def test_string_accessor_rejects_numeric_method_before_its_body_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'ERB').mkdir()
            (root / 'CSV').mkdir()
            (root / 'ERB' / 'MAIN.ERB').write_text(
                CROSS_ACCESSOR, encoding='utf-8-sig', newline=''
            )
            output = io.StringIO()
            vm = VM(Program(root), GameData(root), Console([], output, no_wait=True), seed=123)
            with self.assertRaises(EraError) as caught:
                vm.run('SYSTEM_TITLE')
            self.assertEqual(caught.exception.code, 'E_TYPE')
            self.assertIn('%%の中の式が文字列式ではありません', caught.exception.message)
            self.assertNotIn('AFTER_CROSS_ACCESSOR', output.getvalue())

    def test_numeric_context_rejects_string_method_before_its_body_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'ERB').mkdir()
            (root / 'CSV').mkdir()
            (root / 'ERB' / 'MAIN.ERB').write_text(
                CROSS_NUMBER, encoding='utf-8-sig', newline=''
            )
            output = io.StringIO()
            vm = VM(Program(root), GameData(root), Console([], output, no_wait=True), seed=123)
            with self.assertRaises(EraError) as caught:
                vm.run('SYSTEM_TITLE')
            self.assertEqual(caught.exception.code, 'E_TYPE')
            self.assertIn('{}の中の式が数式ではありません', caught.exception.message)
            self.assertNotIn('AFTER_CROSS_NUMBER', output.getvalue())

    def test_cvarset_index_reads_actual_payload_and_writes_once(self):
        source = """@SYSTEM_TITLE
CVARSET CFLAG,INDEX_NUMBER(),1,0,1
RETURN
@INDEX_NUMBER()
#FUNCTIONS
A=A+1
RETURNF 7
"""
        csv = {
            'Chara7.csv': '番号,7\n名前,test\n呼び名,call\n基礎,0,100\n能力,0,2\n',
            'Abl.csv': '0,test\n',
            'Train.csv': '1,test\n',
        }
        vm, _ = self.run_source(source, csv, run=False)
        vm.data.add_character(7)
        vm.run('SYSTEM_TITLE')
        self.assertEqual(vm.exit_reason, 'returned')
        self.assertEqual(vm.get('CFLAG:0:7'), 1)
        self.assertEqual(vm.get('A'), 1)


if __name__ == '__main__':
    unittest.main()
