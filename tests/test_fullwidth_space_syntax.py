"""Native v24 expression whitespace, separate from raw command/FORM text."""
from test_core import Harness
from pyemuera.errors import EraError


OPTION = '全角スペースをホワイトスペースに含める'
MESSAGE = (
    '字句解析中に予期しない全角スペースを発見しました'
    '(この警告はシステムオプション「' + OPTION + '」により無視できます)'
)
PREFIX_MESSAGE = MESSAGE.removeprefix('字句解析中に')
LOAD_STOP = 'ERBコードに解釈不可能な行があるためEmueraを終了します'


class FullWidthSpaceSyntax(Harness):
    def test_strict_prefix_warns_at_load_and_never_enters_the_script(self):
        for line in ('PRINTVL\u30001+2', ' \t\u3000A=1+2'):
            with self.subTest(line=line):
                vm = self.make(
                    f'@SYSTEM_TITLE\nB=7\nPRINTL BEFORE\n{line}\nPRINTL AFTER\nQUIT',
                    config=f'{OPTION}:NO',
                )
                diagnostic, = vm.program.lexical_diagnostics
                self.assertEqual(
                    (diagnostic.phase, diagnostic.severity, diagnostic.location.line,
                     diagnostic.source_text, diagnostic.reference_message),
                    ('lexical-registration', 2, 4, line, PREFIX_MESSAGE),
                )
                self.assertEqual(vm.program.argument_diagnostics, [])
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual((caught.exception.code, caught.exception.location.line), ('E_LOAD', 4))
                self.assertEqual((vm.steps, vm.get('B')), (0, 0))
                self.assertEqual(self.output.getvalue().splitlines()[-3:],
                                 [f'警告Lv2:Main.ERB:4行目:{PREFIX_MESSAGE}', line, LOAD_STOP])

    def test_compati_error_line_only_allows_startup(self):
        for line in ('PRINTVL\u3000++A', '\u3000A=9'):
            for reached in (True, False):
                with self.subTest(line=line, reached=reached):
                    vm = self.make(
                        f'@SYSTEM_TITLE\nPRINTL BEFORE\nIF {int(reached)}\n{line}\n'
                        'ENDIF\nPRINTL AFTER\nQUIT',
                        config=f'{OPTION}:NO\nCompatiErrorLine:YES\nロード時に引数を解析する:YES',
                    )
                    if reached:
                        with self.assertRaises(EraError) as caught:
                            vm.run()
                        self.assertEqual(
                            (caught.exception.code, caught.exception.location.line, caught.exception.message),
                            ('E_SYNTAX', 4, PREFIX_MESSAGE),
                        )
                    else:
                        vm.run()
                        self.assertEqual(vm.exit_reason, 'quit')
                    self.assertEqual(vm.get('A'), 0)
                    output = self.output.getvalue().splitlines()
                    warning = f'警告Lv2:Main.ERB:4行目:{PREFIX_MESSAGE}'
                    self.assertLess(output.index(warning), output.index('BEFORE'))
                    self.assertEqual('AFTER' in output, not reached)

    def test_strict_prefix_keeps_lexical_warning_order(self):
        vm = self.make(
            '@SYSTEM_TITLE\nPRINTVL\u30001+2\nUNKNOWN_COMMAND\n\u3000A=5\nQUIT',
            config=f'{OPTION}:NO\nロード時に引数を解析する:YES',
        )
        self.assertEqual(
            [d.location.line for d in vm.program.lexical_diagnostics], [2, 3, 4],
        )
        with self.assertRaises(EraError) as caught:
            vm.run()
        self.assertEqual((caught.exception.code, caught.exception.location.line), ('E_LOAD', 2))
        warnings = [line for line in self.output.getvalue().splitlines() if line.startswith('警告Lv')]
        self.assertEqual(warnings, [
            f'警告Lv2:Main.ERB:2行目:{PREFIX_MESSAGE}',
            '警告Lv2:Main.ERB:3行目:解釈できない行です',
            f'警告Lv2:Main.ERB:4行目:{PREFIX_MESSAGE}',
        ])

    def test_invalid_subcommand_does_not_compile_as_a_member_of_its_block(self):
        for body, result in (
            ('PRINTDATAL\nDATA\u3000bad\nDATA good\nENDDATA\nQUIT', 'good'),
            ('SELECTCASE 1\nCASE\u30001\nCASEELSE\nPRINTL good\nENDSELECT\nQUIT', 'good'),
            ('TRYCALLLIST\nFUNC\u3000MISSING\nFUNC COMPLETE\nENDFUNC\nQUIT\n'
             '@COMPLETE\nPRINTL good\nRETURN', 'good'),
        ):
            with self.subTest(body=body):
                vm = self.make('@SYSTEM_TITLE\n' + body, config=f'{OPTION}:NO\nCompatiErrorLine:YES')
                diagnostic, = vm.program.lexical_diagnostics
                self.assertEqual((diagnostic.location.line, diagnostic.reference_message),
                                 (3, PREFIX_MESSAGE))
                vm.run()
                self.assertIn(result, self.output.getvalue().splitlines())

    def test_strict_expression_does_not_reuse_permissive_parse(self):
        source = (
            '@MAIN\nA=0\nRESULT:0=701\nRESULT:1=702\nRESULTS=KEEP\n'
            'PRINTL SW_BEFORE\nA=1\u3000+2\nPRINTFORML SW_AFTER A={A}\n'
            'PRINTFORML R0={RESULT:0} R1={RESULT:1} S=%RESULTS%\nRETURN'
        )
        for value in ('YES', 'NO', 'YES'):
            with self.subTest(value=value):
                vm = self.make(source, config=f'{OPTION}:{value}')
                if value == 'YES':
                    vm.call('MAIN')
                    self.assertEqual(vm.get('A'), 3)
                    self.assertEqual(self.output.getvalue(), 'SW_BEFORE\nSW_AFTER A=3\nR0=701 R1=702 S=KEEP\n')
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.call('MAIN')
                    error = caught.exception.as_dict()
                    self.assertEqual((error['code'], error['file'], error['line'], error['diagnostic_message']),
                                     ('E_SYNTAX', 'ERB/Main.ERB', 7, MESSAGE))
                    self.assertEqual(error['stack'][-1]['function'], 'MAIN')
                    self.assertEqual(vm.program.original_source['ERB/Main.ERB'][6], 'A=1\u3000+2')
                    self.assertEqual(vm.get('A'), 0)
                    self.assertEqual(self.output.getvalue(), 'SW_BEFORE\n')
                    self.assertEqual((vm.get('RESULT:0'), vm.get('RESULT:1'), vm.get('RESULTS')),
                                     (701, 702, 'KEEP'))

    def test_left_and_right_rhs_edges_and_later_array_operand(self):
        for body in ('B=\u30001', 'B=1\u3000 ', 'B+=1\u3000,', 'B=A++, 1\u3000+2'):
            with self.subTest(body=body):
                vm = self.make('@MAIN\nA=5\n' + body, config=f'{OPTION}:NO')
                with self.assertRaisesRegex(EraError, '予期しない全角スペース'):
                    vm.call('MAIN')
                self.assertEqual((vm.get('A'), vm.get('B')), (5, 0))

    def test_explicit_load_parse_preserves_diagnostic_and_source(self):
        vm = self.make('@SYSTEM_TITLE\nA=1\u3000+2\nQUIT',
                       config=f'{OPTION}:NO\nロード時に引数を解析する:YES')
        diagnostic, = vm.program.argument_diagnostics
        self.assertEqual(diagnostic.location.line, 2)
        self.assertEqual(diagnostic.reference_message, MESSAGE)
        self.assertEqual(diagnostic.source_text, 'A=1\u3000+2')

    def test_raw_and_quoted_strings_keep_full_width_space_in_no_mode(self):
        vm = self.script(
            'A=1 \t+2\nSTR = \u3000raw\u3000 \t\n'
            'STR:1 \'= "\u3000quoted\u3000"\nPRINTL \u3000text\u3000\n'
            'PRINTFORML \u3000{A}\u3000\n{\nPRINTL first\n\u3000second\n}',
            config=f'{OPTION}:NO',
        )
        self.assertEqual((vm.get('STR'), vm.get('STR:1')), ('\u3000raw\u3000', '\u3000quoted\u3000'))
        self.assertEqual(vm.eval('A\u00a0'), 3)
        # Native retains the continuation body's U+3000 and appends one ASCII
        # space after each physical body line, even in strict whitespace mode.
        self.assertEqual(self.output.getvalue(), '\u3000text\u3000\n\u30003\u3000\nfirst \u3000second \n')

    def test_yes_consumes_one_full_width_command_separator(self):
        self.script('\u3000PRINTVL\u30001+2\nPRINTL\u3000\u3000text\u3000', config=f'{OPTION}:YES')
        self.assertEqual(self.output.getvalue(), '3\n\u3000text\u3000\n')
