"""Compare saved Native input and wait fixtures through the CLI boundary."""

from hashlib import sha256
import json
from unittest.mock import Mock, patch

from pyemuera.errors import EraError
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-native-wait-boundary'
MESSAGE_FIXTURES = FIXTURES.with_name('survey-message-skip-host')


class SurveyNativeWaitBoundary(Harness):
    def test_message_skip_forms_match_saved_enter_path_after_timed_default(self):
        manifest = json.loads((MESSAGE_FIXTURES / 'manifest.json').read_bytes())
        files = {}
        for name, digest in manifest['files'].items():
            raw = (MESSAGE_FIXTURES / name).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            files[name] = raw
        prefixes = ('MES_BEFORE ', 'MES_AFTER ')
        expected = [line for line in files['native-enter.log'].decode('utf-16').splitlines()
                    if line.startswith(prefixes)]
        self.assertEqual(len(expected), 16)
        self.assertEqual(expected, [line for line in files['public-enter.log'].decode('utf-16').splitlines()
                                    if line.startswith(prefixes)])
        right_click = files['native-right-click.log'].decode('utf-16').splitlines()
        for opcode in ('MESSKIP', 'MOUSESKIP'):
            self.assertIn(f'MES_AFTER TRUE_EXPR_{opcode} R0=761116 R1=861116 RS=[KEEP_RS] D=1', right_click)
            self.assertIn(f'MES_AFTER TRUE_METHOD_{opcode} R0=1 R1=861116 RS=[KEEP_RS] D=951116', right_click)

        body, _ = read_text(MESSAGE_FIXTURES / 'ERB/MESACTIVE01.ERB')
        config, _ = read_text(MESSAGE_FIXTURES / 'emuera.config')
        gamebase, _ = read_text(MESSAGE_FIXTURES / 'csv/GAMEBASE.csv')
        replay = [{'kind': 'wait', 'text': '', 'timeout': False},
                  {'kind': 'timed_string', 'text': '', 'timeout': True}]
        vm = self.make(body, config=config, csv={'GAMEBASE.csv': gamebase}, inputs=replay)
        vm.console.no_wait = False
        vm.run()
        lines = self.output.getvalue().splitlines()
        self.assertEqual([line for line in lines if line.startswith(prefixes)], expected)
        self.assertIn('MES_TIMER_EXPIRED', lines)
        self.assertIn('MES_DONE_ALL_FOUR_ROLES', lines)
        self.assertEqual(vm.console.input_count, 2)

    def material(self, name):
        manifest = json.loads((FIXTURES / 'manifest.json').read_bytes())
        case = manifest['cases'][name]
        material = {}
        folder = FIXTURES / name
        for path, ref in case['files'].items():
            raw = (folder / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), ref['sha256'])
            material[path] = raw
        return folder, case, material

    def assert_refusal_without_wait(self, vm, line):
        operations = {name: Mock(side_effect=AssertionError(name))
                      for name in ('input', 'wait', 'timed_wait')}
        with patch.multiple(vm.console, **operations):
            with self.assertRaises(EraError) as caught:
                vm.run()
        for operation in operations.values():
            operation.assert_not_called()
        self.assertEqual(caught.exception.code, 'E_UNSUPPORTED')
        self.assertEqual(caught.exception.location.line, line)
        return caught.exception.message

    def test_saved_inputmousekey_timeout_cases_evaluate_once_before_gui_wait(self):
        for suffix in ('timeout100', 'timeout100-skip', 'timeout100-skip-presnapshot'):
            with self.subTest(condition=suffix):
                folder, case, files = self.material('UIQUERY239_' + suffix)
                native = files['native.log'].decode('utf-16').splitlines()
                self.assertIn('DONE239', native)
                self.assertEqual(native[native.index('OBS239') + 1:native.index('ENDOBS239')],
                                 case['native_observed'])
                self.assertEqual(case['native_observed'][0], 'A=1')
                config, _ = read_text(folder / 'emuera.config')
                vm = self.make(files['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig'), config=config)
                vm.console.no_wait = False
                with patch('pyemuera.console.time.sleep') as wait, patch.object(vm.console, 'input') as host_input:
                    vm.run()
                wait.assert_called_once_with(0.1)
                host_input.assert_not_called()
                self.assertEqual(vm.get('A'), 1)
                self.assertEqual([vm.get(f'RESULT:{i}') for i in range(6)],
                                 [0 if case['in_skip'] else 4, 0, 0, 0, 0, 706])
                self.assertEqual(vm.get('RESULTS'), 'sentinel239')
                self.assertFalse(vm.console.skip_print)
                output = self.output.getvalue().splitlines()
                self.assertIn(case['before'], output)
                self.assertEqual(output[output.index('OBS239') + 1:output.index('ENDOBS239')],
                                 case['native_observed'])
                self.assertIn('DONE239', output)

    def test_saved_nonpositive_forced_twait_refuses_at_the_wait_statement(self):
        folder, case, files = self.material('TWAITZERO01')
        self.assertEqual(files['fixture/inputs.txt'], b'')
        config, _ = read_text(folder / 'fixture/emuera.config')
        script, _ = read_text(folder / 'fixture/ERB/TWAITZERO01.ERB')
        self.assertEqual(script.splitlines()[case['line'] - 1], 'TWAIT 0,1')
        vm = self.make(script, config=config)
        vm.console.no_wait = False
        message = self.assert_refusal_without_wait(vm, case['line'])
        self.assertEqual(message, case['original_cli_diagnostic'].split('E_UNSUPPORTED: ', 1)[1])
        output = self.output.getvalue().splitlines()
        self.assertIn(case['before'], output)
        self.assertNotIn('AFTER_TWAIT_ZERO', output)
