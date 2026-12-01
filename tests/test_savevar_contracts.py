from __future__ import annotations
import unittest

from test_core import Harness
from pyemuera.errors import EraError


class SaveVarContracts(Harness):
    def test_savevar_missing_arguments_rejected(self):
        vm = self.make('@MAIN\nSAVEVAR "file", "desc"\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_reaches_source_unimplemented_with_valid_shape(self):
        vm = self.make('@MAIN\nA=1\nSAVEVAR "file", "desc", A\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')

    def test_savevar_numeric_filename_rejected_as_type(self):
        vm = self.make('@MAIN\nA=1\nSAVEVAR 123, "desc", A\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_TYPE')

    def test_loadvar_reaches_source_unimplemented(self):
        vm = self.make('@MAIN\nLOADVAR "file"\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')

    def test_loadvar_missing_argument_rejected(self):
        vm = self.make('@MAIN\nLOADVAR\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_loadvar_numeric_rejected_as_type(self):
        vm = self.make('@MAIN\nLOADVAR 42\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_TYPE')


    def test_savevar_expression_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'A=1' + chr(10) + 'SAVEVAR "f", "d", A+1' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_literal_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", 1' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_duplicate_variable_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", A, A' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_duplicate_variable_different_indices_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'A:0=1' + chr(10) + 'SAVEVAR "f", "d", A:0, A:1' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_local_variable_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", LOCAL:0' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_const_variable_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", MYCONST' + chr(10),
                       headers='#DIM CONST MYCONST = 42')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')
        self.assertEqual(caught.exception.message, 'SAVEVAR命令:第3引数に変数以外を指定することはできません')

    def test_savevar_window_title_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", WINDOW_TITLE' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')

    def test_savevar_charanum_rejected(self):
        vm = self.make('@MAIN' + chr(10) + 'SAVEVAR "f", "d", CHARANUM' + chr(10))
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertIn(caught.exception.code, ('E_VARIABLE', 'E_ARGUMENT'))

    def test_savevar_dynamic_filename_side_effect_not_evaluated(self):
        """Audit F01: Native DoInstruction throws before evaluating FN()."""
        vm = self.make(
            '@FN' + chr(10) + 'B = B + 1' + chr(10) + 'RETURN "file"' + chr(10)
            + '@MAIN' + chr(10) + 'SAVEVAR FN(), "d", A' + chr(10)
        )
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')
        self.assertEqual(vm.get('B'), 0)

    def test_loadvar_dynamic_filename_side_effect_not_evaluated(self):
        """Audit F01: LOADVAR also reaches NotImplCodeEE without evaluation."""
        vm = self.make(
            '@FN' + chr(10) + 'B = B + 1' + chr(10) + 'RETURN "file"' + chr(10)
            + '@MAIN' + chr(10) + 'LOADVAR FN()' + chr(10)
        )
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')
        self.assertEqual(vm.get('B'), 0)

    def test_savevar_index_side_effect_not_evaluated(self):
        """Audit F01: variable index expressions are not evaluated either."""
        vm = self.make(
            '@IDX' + chr(10) + 'B = B + 1' + chr(10) + 'RETURN 0' + chr(10)
            + '@MAIN' + chr(10) + 'SAVEVAR "f", "d", A:IDX()' + chr(10)
        )
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')
        self.assertEqual(vm.get('B'), 0)

    def test_savevar_description_side_effect_not_evaluated(self):
        """Audit F01: description expressions are not evaluated either."""
        vm = self.make(
            '@FN' + chr(10) + 'B = B + 1' + chr(10) + 'RETURN "desc"' + chr(10)
            + '@MAIN' + chr(10) + 'SAVEVAR "f", FN(), A' + chr(10)
        )
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_SOURCE_UNIMPLEMENTED')
        self.assertEqual(vm.get('B'), 0)

if __name__ == '__main__':
    unittest.main()


