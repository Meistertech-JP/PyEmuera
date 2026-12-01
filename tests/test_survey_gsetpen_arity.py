"""Shared GSETPEN validation and the explicit CLI graphics boundary."""

from hashlib import sha256
import json

from pyemuera.audit import audit
from pyemuera.errors import EraError
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-gsetpen-arity'


class SurveyGsetpenArity(Harness):
    def test_original_expression_and_method_reach_matching_arity_error(self):
        cases = json.loads((FIXTURES / 'manifest.json').read_bytes())['cases']
        config_path = FIXTURES / 'emuera.config'
        config, _ = read_text(config_path)
        for form, case in cases.items():
            with self.subTest(form=form):
                source = (FIXTURES / form / 'GRAPHICS233.ERB').read_bytes()
                native = (FIXTURES / form / 'native.log').read_bytes()
                for field, artifact in (('fixture', source), ('native_log', native),
                                        ('native_config', config_path.read_bytes())):
                    self.assertEqual(sha256(artifact).hexdigest(), case[field]['sha256'])
                native_lines = native.decode('utf-16').splitlines()
                body = source.decode('utf-8-sig')
                self.assertEqual(body.splitlines()[8], next(
                    line for line in native_lines if 'GSETPEN' in line and '\u95a2\u6570' not in line))
                expected, = [line.split('\uff1a', 1)[1] for line in native_lines
                             if line.startswith('\u30a8\u30e9\u30fc\u5185\u5bb9\uff1aGSETPEN')]
                self.assertIn('BEFORE_ARITY3', native_lines)
                self.assertTrue(any('GRAPHICS233.ERB\u306e9\u884c\u76ee' in line for line in native_lines))
                vm = self.make(body, config=config)
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, 'E_ARGUMENT')
                self.assertEqual(caught.exception.location.line, 9)
                self.assertEqual(caught.exception.message, expected)
                output = self.output.getvalue().splitlines()
                self.assertIn('BEFORE_ARITY3', output)
                self.assertFalse(any(line.startswith(('OBS_ARITY3=', 'DONE', 'ENDOBS')) for line in output))
                self.assertEqual(vm.get('RESULT'), 701)
                self.assertEqual(vm.get('RESULTS'), '"sentinel233"')
                self.assertEqual(vm.get('FLAG:233'), 0)

    def test_wrong_type_and_valid_gui_refusal_are_distinct(self):
        for operator in ('LOCAL = GSETPEN({})', 'GSETPEN {}'):
            for args, wrong_type in (('"x",2', True), ('1,2', False)):
                with self.subTest(operator=operator, args=args):
                    body = ('@SYSTEM_TITLE\nRESULT = 77\n' + operator.format(args)
                            + '\nA=LOCAL\nPRINTL AFTER\nQUIT')
                    vm = self.make(body)
                    if wrong_type:
                        with self.assertRaises(EraError) as caught:
                            vm.run()
                        self.assertEqual(caught.exception.code, 'E_TYPE')
                        self.assertEqual(caught.exception.location.line, 3)
                        self.assertEqual(vm.get('RESULT'), 77)
                        self.assertNotIn('AFTER', self.output.getvalue().splitlines())
                    else:
                        vm.run()
                        self.assertIn('AFTER', self.output.getvalue().splitlines())
                        if operator.startswith('LOCAL'):
                            self.assertEqual(vm.get('A'), 0)
                            self.assertEqual(vm.get('RESULT'), 77)
                        else:
                            self.assertEqual(vm.get('RESULT'), 0)
                    self.assertTrue(any(
                        item['code'] == 'E_UNSUPPORTED' and 'GSETPEN' in item['message']
                        for item in audit(vm.program, vm.data)['issues']))
