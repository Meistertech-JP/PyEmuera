from __future__ import annotations

import copy
import unittest

from pyemuera.errors import EraError
from test_core import CHARA, Harness


class SurveySaveDeclarations(Harness):
    def assert_declaration_error(self, headers, expected, *, source='@MAIN\nRETURN\n', config=None):
        with self.assertRaises(EraError) as caught:
            self.make(source=source, headers=headers, config=config)
        self.assertEqual(caught.exception.code, 'E_DECLARATION')
        self.assertEqual(caught.exception.message, expected)

    def test_decl28_binary_character_savedata_round_trip_has_no_extra_warning(self):
        vm = self.make(
            source=(
                '@SYSTEM_TITLE\n'
                'ADDCHARA 0\n'
                'SAVED_VALUE=31\n'
                'SAVED_TEXT \'= "HELLO"\n'
                'CUSTOM:0:1=42\n'
                'CUSTOMS:0:1 \'= "CHARACTER"\n'
                'SAVEDATA 0,"DECL28"\n'
                'SAVED_VALUE=0\n'
                'SAVED_TEXT \'= ""\n'
                'CUSTOM:0:1=0\n'
                'CUSTOMS:0:1 \'= ""\n'
                'LOADDATA 0\n'
                'QUIT\n'
                '@EVENTLOAD\n'
                'PRINTFORML AFTER={SAVED_VALUE},%SAVED_TEXT%,{CUSTOM:0:1},%CUSTOMS:0:1%\n'
                'PRINTFORML DONE\n'
                'QUIT\n'
            ),
            headers=(
                '#DIM SAVEDATA CHARADATA CUSTOM,3\n'
                '#DIMS SAVEDATA CHARADATA CUSTOMS,3\n'
                '#DIM SAVEDATA SAVED_VALUE,2\n'
                '#DIMS SAVEDATA SAVED_TEXT,2'
            ),
            csv=CHARA,
            config='セーブデータをバイナリ形式で保存する:YES\n',
        )
        vm.saves.format = 'emuera-binary'
        vm.saves.native_rng = 'source'
        rng_before_run = copy.deepcopy(vm.rng.getstate())
        vm.run()

        self.assertIn('AFTER=31,HELLO,42,CHARACTER\n', self.output.getvalue())
        self.assertIn('DONE\n', self.output.getvalue())
        self.assertEqual(vm.get('SAVED_VALUE'), 31)
        self.assertEqual(vm.get('SAVED_TEXT'), 'HELLO')
        self.assertEqual(vm.get('CUSTOM:0:1'), 42)
        self.assertEqual(vm.get('CUSTOMS:0:1'), 'CHARACTER')
        self.assertEqual(vm.rng.getstate(), rng_before_run)
        self.assertNotIn('native-rng', vm.console.warning_keys)

    def test_const_savedata_conflict_preserves_native_modifier_order(self):
        self.assert_declaration_error(
            '#DIM SAVEDATA CONST VALUE,2',
            'CONSTとSAVEDATAキーワードは同時に指定できません',
        )
        self.assert_declaration_error(
            '#DIM CONST SAVEDATA VALUE,2',
            'SAVEDATAとCONSTキーワードは同時に指定できません',
        )

    def test_ref_savedata_conflict_is_checked_before_global_ref_fallback(self):
        self.assert_declaration_error(
            '#DIM REF SAVEDATA REF_VALUE,0',
            'SAVEDATAとREFキーワードは同時に指定できません',
        )
        self.assert_declaration_error(
            '#DIM SAVEDATA REF REF_VALUE,0',
            'REFとSAVEDATAキーワードは同時に指定できません',
        )

    def test_duplicate_savedata_is_rejected(self):
        self.assert_declaration_error(
            '#DIM SAVEDATA SAVEDATA VALUE,2',
            'SAVEDATAキーワードが二重に指定されています',
        )

    def test_private_savedata_is_rejected_for_numeric_and_string_declarations(self):
        for declaration in (
            '#DIM SAVEDATA LOCAL_VALUE,2',
            '#DIMS SAVEDATA LOCAL_TEXT,2,3',
        ):
            with self.subTest(declaration=declaration):
                source = f'@MAIN\nRETURN\n@LOCAL\n{declaration}\nRETURN\n'
                vm = self.make(source=source)
                warning, = vm.program.lexical_diagnostics
                self.assertEqual(warning.reference_message,
                                 'ローカル変数の宣言にSAVEDATAキーワードは指定できません')
                self.assertEqual(warning.source_text, declaration)
                with self.assertRaises(EraError) as caught:
                    vm.run(entry='MAIN')
                self.assertEqual((caught.exception.code, caught.exception.location.line), ('E_LOAD', 4))
                self.assertEqual(vm.steps, 0)

    def test_savedata_schema_requires_binary_config(self):
        failures = (
            (
                '#DIM SAVEDATA CHARADATA INT_CHAR,3',
                'キャラ型変数にSAVEDATAフラグを付ける場合には「バイナリ型セーブ」オプションが必須です',
            ),
            (
                '#DIMS SAVEDATA CHARADATA STR_CHAR,3',
                'キャラ型変数にSAVEDATAフラグを付ける場合には「バイナリ型セーブ」オプションが必須です',
            ),
            (
                '#DIMS SAVEDATA TEXT_GRID,2,3',
                '文字列型の多次元配列変数にSAVEDATAフラグを付ける場合には「バイナリ型セーブ」オプションが必須です',
            ),
        )
        config = 'セーブデータをバイナリ形式で保存する:NO\n'
        for declaration, expected in failures:
            with self.subTest(declaration=declaration):
                self.assert_declaration_error(
                    declaration,
                    expected,
                    config=config,
                )


if __name__ == '__main__':
    unittest.main()
