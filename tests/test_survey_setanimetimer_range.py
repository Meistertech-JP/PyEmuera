"""Compare the ERB-visible SETANIMETIMER contract with Native records."""

from hashlib import sha256
import json

from pyemuera.errors import EraError
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-setanimetimer-range'


class SurveySetAnimeTimerRange(Harness):
    def test_original_expression_and_method_evaluate_once_before_range_error(self):
        manifest = json.loads((FIXTURES / 'manifest.json').read_bytes())
        config_path = FIXTURES / 'emuera.config'
        config, _ = read_text(config_path)
        for case in manifest['cases'].values():
            form = case['form']
            with self.subTest(form=form):
                source = (FIXTURES / form / 'SEARCHBOUND01.ERB').read_bytes()
                native = (FIXTURES / form / 'native.log').read_bytes()
                for field, data in (('fixture', source), ('native_log', native),
                                    ('config', config_path.read_bytes())):
                    self.assertEqual(sha256(data).hexdigest(), case[field]['sha256'])
                native_lines = native.decode('utf-16').splitlines()
                body = source.decode('utf-8-sig')
                self.assertIn(body.splitlines()[8], native_lines)
                self.assertIn('B234 1 above_max', native_lines)
                expected, = [line.split('\uff1a', 1)[1] for line in native_lines
                             if line.startswith('\u30a8\u30e9\u30fc\u5185\u5bb9\uff1aSETANIMETIMER')]
                vm = self.make(body, config=config)
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, 'E_ARGUMENT')
                self.assertEqual(caught.exception.location.line, 9)
                self.assertEqual(caught.exception.message, expected)
                self.assertEqual(vm.get('A'), 1)
                self.assertEqual(vm.get('B'), 0)
                self.assertEqual(vm.get('RESULT'), 701)
                output = self.output.getvalue().splitlines()
                self.assertIn('B234 1 above_max', output)
                self.assertNotIn('O234 1', output)
                self.assertNotIn('DONE234', output)

    def test_native_range_endpoints_and_first_operand_fault(self):
        cases = (('-2147483649', 'E_ARGUMENT', 1), ('-2147483648', None, 1),
                 ('32767', None, 1), ('32768', 'E_ARGUMENT', 1),
                 ('1/(A-A)', 'E_ARITH', 0))
        for interval, diagnostic, count in cases:
            with self.subTest(interval=interval):
                source = ('@SYSTEM_TITLE\nRESULT=77\n'
                          f'SETANIMETIMER TOUCH({interval})\nQUIT\n'
                          '@TOUCH(ARG)\n#FUNCTION\nA=A+1\nRETURNF ARG')
                vm = self.make(source)
                if diagnostic is None:
                    vm.run()
                    self.assertEqual(vm.get('RESULT'), 1)
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, diagnostic)
                    self.assertEqual(caught.exception.location.line, 3)
                    self.assertEqual(vm.get('RESULT'), 77)
                self.assertEqual(vm.get('A'), count)

    def test_sixteen_native_valid_intervals_reach_redraw_boundary(self):
        directory = ROOT / 'tests' / 'fixtures' / 'survey-setanimetimer-valid'
        cases = json.loads((directory / 'manifest.json').read_bytes())['cases']
        cfg = directory / 'emuera.config'
        config, _ = read_text(cfg)
        for case in cases.values():
            form = case['form']
            script = (directory / form / 'SEARCHBOUND01.ERB').read_bytes()
            native = (directory / form / 'native.log').read_bytes()
            for role, blob in (('fixture', script), ('native_log', native), ('config', cfg.read_bytes())):
                self.assertEqual(sha256(blob).hexdigest(), case[role]['sha256'])
            source = script.decode('utf-8-sig').splitlines()
            saved = [line for line in native.decode('utf-16').splitlines()
                     if line.startswith(('B234', 'V=', 'R=', 'E='))]
            self.assertEqual(saved, case['expected_markers'])
            self.assertEqual(len(saved), 32)
            for i, condition in enumerate(case['statements']):
                with self.subTest(form=form, condition=i + 1):
                    index = condition['line'] - 1
                    self.assertEqual(source[index], condition['source'])
                    before, value, result, effect = saved[4 * i:4 * i + 4]
                    self.assertEqual(source[index - 2], 'PRINTL ' + before)
                    self.assertEqual((value, result, effect), (
                        'V=1', 'R=1' if '-method-' in form else 'R=701', 'E=1',
                    ))
            vm = self.make('\n'.join(source), config=config)
            vm.run()
            prefixes = ('B234', 'O234', 'V=', 'R=', 'S=', 'E=', 'ENDOBS234', 'DONE234')
            self.assertEqual(
                [line for line in self.output.getvalue().splitlines() if line.startswith(prefixes)],
                [line for line in native.decode('utf-16').splitlines() if line.startswith(prefixes)],
            )
