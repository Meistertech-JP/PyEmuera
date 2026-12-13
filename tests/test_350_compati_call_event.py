"""Ordinary event calls, Emuera1824+v24 LabelDictionary and CalledFunction."""

from test_core import Harness
from pyemuera.errors import EraError


OPTION = 'イベント関数のCALLを許可する'
MESSAGE = (
    'イベント関数@EVENTTRAINに対し通常のCALLが行われました'
    f'(このエラーは互換性オプション「{OPTION}」により無視できます)'
)
HANDLERS = (
    '@EVENTTRAIN\n#LATER\nPRINTL FIRST\nRETURN 0\n'
    '@EVENTTRAIN\n#PRI\nPRINTL PRIORITY\nRETURN 0\n'
)


class CompatiCallEvent(Harness):
    def game(self, body, config=None, handlers=HANDLERS):
        return self.make(
            f'@SYSTEM_TITLE\nPRINTL BEFORE\n{body}\nPRINTL AFTER\nQUIT\n{handlers}',
            config=config,
        )

    def assert_stops(self, vm, line, *, static, visible=True):
        with self.assertRaises(EraError) as caught:
            vm.run('SYSTEM_TITLE')
        error = caught.exception
        self.assertEqual((error.code, error.location.path, error.location.line),
                         ('E_FUNCTION', 'ERB/Main.ERB', line))
        self.assertEqual(error.as_dict()['diagnostic_message'], MESSAGE)
        self.assertEqual(
            [(d.severity, d.location.line, d.reference_message)
             for d in vm.program.argument_diagnostics],
            [(2, line, MESSAGE)] if static else [],
        )
        output = self.output.getvalue().splitlines()
        self.assertEqual(MESSAGE in self.output.getvalue(), static and visible)
        self.assertEqual(output[-1], 'BEFORE')

    def test_default_and_no_stop_on_call_even_if_warning_hidden(self):
        self.assert_stops(self.game('CALL eventtrain'), 3, static=True)
        config = f'{OPTION}:NO\n表示する最低警告レベル:3\n'
        self.assert_stops(self.game('CALL EVENTTRAIN', config), 3, static=True, visible=False)

    def test_constant_in_skipped_branch_warns_at_call_and_continues(self):
        vm = self.game('IF 0\nCALLFORM EVENTTRAIN\nENDIF', 'CompatiCallEvent:NO\n')
        vm.run()
        output = self.output.getvalue().splitlines()
        self.assertIn('警告Lv2:Main.ERB:4行目:' + MESSAGE, output)
        self.assertEqual(output[-2:], ['BEFORE', 'AFTER'])

    def test_statement_calls_and_jumps_reject_declared_event_even_with_try(self):
        for op in ('TRYCALL', 'JUMP', 'TRYJUMP', 'TRYCCALL', 'TRYCJUMP',
                   'CALLFORM', 'TRYCALLFORM', 'JUMPFORM', 'TRYJUMPFORM',
                   'TRYCCALLFORM', 'TRYCJUMPFORM'):
            with self.subTest(op=op):
                body = op + ' EVENTTRAIN'
                if op.startswith(('TRYCC', 'TRYCJ')):
                    body += '\nCATCH\nPRINTL CAUGHT\nENDCATCH'
                self.assert_stops(self.game(body, f'{OPTION}:NO\n'), 3, static=True)

    def test_dynamic_target_and_lists_stop_on_executed_instruction(self):
        for op in ('CALLFORM', 'TRYJUMPFORM'):
            with self.subTest(op=op):
                vm = self.game(f'STR=EVENTTRAIN\n{op} %STR%')
                self.assert_stops(vm, 4, static=False)
        for op in ('TRYCALLLIST', 'TRYJUMPLIST'):
            with self.subTest(op=op):
                vm = self.game(f'{op}\nFUNC MISSING\nFUNC EVENTTRAIN\nENDFUNC')
                self.assert_stops(vm, 3, static=False)

    def test_yes_calls_first_definition_only_and_callevent_keeps_priority(self):
        for config, body in ((f'{OPTION}:YES\n', 'CALL EVENTTRAIN'),
                             ('CompatiCallEvent:YES\n', 'STR=EVENTTRAIN\nCALLFORM %STR%')):
            with self.subTest(config=config):
                vm = self.game(body + '\nCALLEVENT EVENTTRAIN', config)
                vm.run()
                self.assertFalse(vm.program.argument_diagnostics)
                self.assertEqual(self.output.getvalue().splitlines()[-5:],
                                 ['BEFORE', 'FIRST', 'PRIORITY', 'FIRST', 'AFTER'])

    def test_no_preserves_callevent_missing_try_and_ordinary_names(self):
        vm = self.game(
            'TRYCALL EVENTSHOP\nCALL EVENTCUSTOM\nCALLEVENT EVENTTRAIN',
            f'{OPTION}:NO\n', HANDLERS + '@EVENTCUSTOM\nPRINTL CUSTOM\nRETURN\n',
        )
        vm.run()
        self.assertFalse(vm.program.argument_diagnostics)
        self.assertEqual(self.output.getvalue().splitlines()[-5:],
                         ['BEFORE', 'CUSTOM', 'PRIORITY', 'FIRST', 'AFTER'])
