"""CLI deadline and primitive input boundaries for INPUTMOUSEKEY."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from test_core import Harness, ROOT
from pyemuera.diagnostic_format import reference_message
from pyemuera.errors import EraError
from pyemuera.text import read_text


FIXTURE = ROOT / 'tests' / 'fixtures' / 'cli_inputmousekey' / 'original'
SOURCE = FIXTURE / 'ERB' / 'SEARCHBOUND01.ERB'
CONFIG = FIXTURE / 'emuera.config'


class InputMouseKeyCLI(Harness):
    def make_original(self, source=None):
        source = SOURCE.read_text(encoding='utf-8-sig') if source is None else source
        config, _ = read_text(CONFIG)
        return self.make(source, config=config)

    def test_exact_uiquery239_reaches_native_argument_error(self):
        source_bytes = SOURCE.read_bytes()
        receipt = json.loads((FIXTURE.parent / 'manifest.json').read_bytes())
        reference = receipt['cases']['UIQUERY239_evaluation-error']
        native = (FIXTURE / 'native.log').read_bytes()
        self.assertEqual(hashlib.sha256(native).hexdigest(), reference['native_log_sha256'])
        native_lines = native.decode('utf-16').splitlines()
        self.assertIn('INPUTMOUSEKEY 1/(A-A)', native_lines)
        self.assertEqual(
            hashlib.sha256(source_bytes).hexdigest(),
            '11683b77df3c84b5ce483b076ae041b9dd17505008db72d29b26b147b87eb9e4',
        )
        self.assertEqual(
            hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
            'f08f478f133fa2b1b0887d3a48934138860f3b13be623ecbba453ed85e9a11cc',
        )
        vm = self.make_original()
        with self.assertRaises(EraError) as caught:
            vm.run()
        self.assertEqual(caught.exception.code, 'E_ARITH')
        self.assertEqual(caught.exception.location.line, 12)
        rendered = reference_message(caught.exception.message, caught.exception.code)
        self.assertIn('\u30a8\u30e9\u30fc\u5185\u5bb9\uff1a' + rendered, native_lines)
        self.assertEqual(rendered, reference['original_native_error'])
        self.assertEqual(vm.get('A'), 0)
        self.assertEqual(vm.get('RESULT'), 701)
        self.assertEqual([vm.get(f'RESULT:{i}') for i in range(1, 6)], [702, 703, 704, 705, 706])
        self.assertEqual(vm.get('RESULTS'), 'sentinel239')
        self.assertNotIn('OBS239', self.output.getvalue())

    def test_valid_operand_runs_side_effect_then_refuses_gui_without_input(self):
        source = SOURCE.read_text(encoding='utf-8-sig').replace(
            'INPUTMOUSEKEY 1/(A-A)', 'INPUTMOUSEKEY ZZ239(0)'
        )
        vm = self.make_original(source)
        with patch.object(vm.console, 'input', side_effect=AssertionError('input wait')):
            with self.assertRaises(EraError) as caught:
                vm.run()
        self.assertEqual(caught.exception.code, 'E_UNSUPPORTED')
        self.assertIn('primitive mouse/key input', caught.exception.message)
        self.assertEqual(vm.get('A'), 1)
        self.assertEqual(vm.get('RESULT'), 701)
        self.assertEqual([vm.get(f'RESULT:{i}') for i in range(1, 6)], [702, 703, 704, 705, 706])
        self.assertEqual(vm.get('RESULTS'), 'sentinel239')
        self.assertNotIn('OBS239', self.output.getvalue())

    def test_skip_does_not_suppress_extended_command_or_its_operand(self):
        vm = self.make('@MAIN\nA=0\nINPUTMOUSEKEY ZZ239(9)\nB=RESULT\nRETURN\n@ZZ239(ARG)\n#FUNCTION\nA=A+1\nRETURNF ARG')
        vm.console.skip_print = True
        vm.console.no_wait = False
        with patch('pyemuera.console.time.sleep') as wait, patch.object(vm.console, 'input') as host_input:
            vm.call('MAIN')
        wait.assert_called_once_with(0.009)
        host_input.assert_not_called()
        self.assertEqual(vm.get('B'), 4)
        self.assertEqual(vm.get('A'), 1)
        self.assertTrue(vm.console.skip_print)

    def test_omitted_optional_time_still_refuses_without_waiting(self):
        for suffix in ('', ' -1', ' 2147483648', ' 4294967296'):
            with self.subTest(suffix=suffix):
                vm = self.make(f'@MAIN\nINPUTMOUSEKEY{suffix}\nRETURN')
                with patch.object(vm.console, 'input', side_effect=AssertionError('input wait')):
                    with self.assertRaises(EraError) as caught:
                        vm.call('MAIN')
                self.assertEqual(caught.exception.code, 'E_UNSUPPORTED')

    def test_non_integer_builder_type_fails_before_gui_refusal(self):
        vm = self.make('@MAIN\nINPUTMOUSEKEY "not an integer"\nRETURN')
        with patch.object(vm.console, 'input', side_effect=AssertionError('input wait')):
            with self.assertRaises(EraError) as caught:
                vm.call('MAIN')
        self.assertEqual(caught.exception.code, 'E_TYPE')

    def test_unknown_command_keeps_load_time_rejection_without_operand_evaluation(self):
        vm = self.make('@SYSTEM_TITLE\nUNKNOWN ++A,ZZ239(1)\nQUIT\n@ZZ239(ARG)\n#FUNCTION\nA=A+1\nRETURNF ARG')
        with self.assertRaises(EraError) as caught:
            vm.run()
        self.assertEqual(caught.exception.code, 'E_LOAD')
        self.assertEqual(vm.get('A'), 0)
