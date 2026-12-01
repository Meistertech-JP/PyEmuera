"""Verify the first operand boundary and Native draw-method signatures."""

from hashlib import sha256
import json

from pyemuera.errors import EraError
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-graphics-draw-destination'


class SurveyGraphicsDrawDestination(Harness):
    def test_six_saved_cases_match_first_operand_before_destination_lookup(self):
        manifest = json.loads((FIXTURES / 'manifest.json').read_bytes())
        cfg = FIXTURES / 'emuera.config'
        config, _ = read_text(cfg)
        for case in manifest['cases'].values():
            tag = case['condition']
            with self.subTest(case=tag):
                source = (FIXTURES / tag / 'SEARCHBOUND01.ERB').read_bytes()
                native = (FIXTURES / tag / 'native.log').read_bytes()
                for key, raw in (('fixture', source), ('native_log', native), ('config', cfg.read_bytes())):
                    self.assertEqual(sha256(raw).hexdigest(), case[key]['sha256'])
                line = case['statement_line']
                body = source.decode('utf-8-sig')
                self.assertEqual(body.splitlines()[line - 1], case['target_statement'])
                native_lines = native.decode('utf-16').splitlines()
                self.assertIn('EVAL=1', native_lines)
                self.assertIn('RET=0', native_lines)
                vm = self.make(body, config=config)
                vm.run()
                prefixes = ('OBS235', 'RET=', 'RESULT=', 'RESULTS=', 'EVAL=',
                            'P00=', 'P32=', 'ENDOBS235', 'DONE235')
                output = self.output.getvalue().splitlines()
                self.assertEqual([s for s in output if s.startswith(prefixes)],
                                 [s for s in native_lines if s.startswith(prefixes)])
                self.assertIn('DONE235', output)

    def test_draw_argument_counts_omissions_and_matrix_shape_precede_operand_effects(self):
        gargs = 'TOUCH(235),236,0,0,4,3,0,0,4,3'
        sargs = 'TOUCH(235),"missing",0,0,4,3'
        cases = (
            ('GDRAWG', 'TOUCH(235),236', 'E_ARGUMENT'),
            ('GDRAWG', 'TOUCH(235),,0,0,4,3,0,0,4,3', 'E_ARGUMENT'),
            ('GDRAWG', gargs + ',1', 'E_REFERENCE'),
            ('GDRAWG', gargs + ',ONE', 'E_REFERENCE'),
            ('GDRAWG', gargs + ',', None),
            ('GDRAWG', gargs + ',CM2', None),
            ('GDRAWG', gargs + ',CM3', None),
            ('GDRAWSPRITE', 'TOUCH(235),0', 'E_TYPE'),
            ('GDRAWSPRITE', 'TOUCH(235),"missing",0', 'E_ARGUMENT'),
            ('GDRAWSPRITE', 'TOUCH(235),"missing",0,0', None),
            ('GDRAWSPRITE', sargs + ',STRM', 'E_REFERENCE'),
            ('GDRAWSPRITE', sargs + ',CM2', None),
            ('GDRAWGWITHMASK', 'TOUCH(235),236,237,0', 'E_ARGUMENT'),
            ('GDRAWGWITHMASK', 'TOUCH(235),236,237,0,1/0', 'E_ARITH'),
        )
        for name, operands, error in cases:
            for form in ('expression', 'statement'):
                with self.subTest(name=name, operands=operands, form=form):
                    call = f'B={name}({operands})' if form == 'expression' else f'{name} {operands}'
                    body = (f'@SYSTEM_TITLE\n#DIM ONE,5\n#DIM CM2,5,5\n#DIM CM3,2,5,5\n#DIMS STRM,5,5\n'
                            f'RESULT=701\n{call}\nQUIT\n'
                            '@TOUCH(ARG)\n#FUNCTION\nA+=1\nRETURNF ARG')
                    vm = self.make(body)
                    if error:
                        with self.assertRaises(EraError) as caught:
                            vm.run()
                        self.assertEqual(caught.exception.code, error)
                        self.assertEqual(caught.exception.location.line, 7)
                    else:
                        vm.run()
                        self.assertEqual(vm.get('B') if form == 'expression' else vm.get('RESULT'), 0)
                    self.assertEqual(vm.get('A'), int(error is None))
                    self.assertEqual(vm.get('RESULT'), 701 if error or form == 'expression' else 0)
