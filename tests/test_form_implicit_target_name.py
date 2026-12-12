"""Native implicit NAME:TARGET access through the FORM *** token."""
from test_core import Harness
from pyemuera.call_syntax import constant_form_name
from pyemuera.errors import EraError


class ImplicitTargetName(Harness):
    def test_scalar_name_is_read_again_after_target_and_name_change(self):
        self.script(
            'ADDVOIDCHARA\nADDVOIDCHARA\nNAME:0 = N0\nNAME:1 = N1\n'
            'CALLNAME:0 = C0\nASSI=1\nTARGET=0\nCALL REPORT\n'
            'TARGET=1\nNAME:1 = CHANGED\nCALL REPORT\nRETURN\n'
            '@REPORT\nPRINTFORML [{1+2}|***|%NAME:TARGET%]\nRETURN'
        )
        self.assertEqual(self.output.getvalue(), '[3|N0|N0]\n[3|CHANGED|CHANGED]\n')

    def test_token_boundaries_and_plain_text(self):
        self.script(
            'ADDVOIDCHARA\nNAME:0 = N0\nTARGET=0\n'
            'PRINTFORML [*|**|***|****|******|*+*|\\***]\n'
            'PRINTL raw ***\nPRINTSL "quoted ***"\n'
            'PRINTSL @"formatted ***"\nPRINTFORML [%\"***\"%]\nPRINTSL STRFORM("***")'
        )
        self.assertEqual(
            self.output.getvalue(),
            '[*|**|N0|N0*|N0N0|*+*|***]\nraw ***\nquoted ***\nformatted N0\n[***]\nN0\n',
        )

    def test_disabled_expansion_does_not_read_invalid_target(self):
        vm = self.make(
            '@MAIN\nTARGET=-1\nPRINTFORML [***|******|{1+2}]\n'
            'PRINTSL @"***"\nPRINTSL STRFORM("***")\nRETURN',
            config='FORM中の三連記号を展開しない:YES\n',
        )
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), '[***|******|3]\n***\n***\n')

    def test_no_target_compatibility_still_allows_explicit_token_binding(self):
        vm = self.make(
            '@MAIN\nADDVOIDCHARA\nNAME:0 = N0\nTARGET=0\nPRINTFORML ***\nRETURN',
            config='SystemNoTarget:YES\nSystemIgnoreTripleSymbol:NO\n',
        )
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), 'N0\n')

    def test_bad_target_stops_at_reached_form_like_explicit_name_access(self):
        for prefix, target, source_line in (
            ('ADDVOIDCHARA\nTARGET=-1\n', -1, 5),
            ('TARGET=0\n', 0, 4),
        ):
            for word in ('***', '%NAME:TARGET%'):
                with self.subTest(target=target, word=word):
                    vm = self.make(
                        '@SYSTEM_TITLE\n' + prefix + 'PRINTL before\n'
                        f'PRINTFORML X=[{word}]\nPRINTL after\nQUIT',
                        config='SystemIgnoreTripleSymbol:NO\n',
                    )
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.location.line, source_line)
                    self.assertEqual(
                        caught.exception.as_dict()['diagnostic_message'],
                        f'キャラクタ配列変数NAMEの第１引数({target})はキャラ登録番号の範囲外です',
                    )
                    self.assertIn('before\n', self.output.getvalue())
                    self.assertNotIn('X=[', self.output.getvalue())
                    self.assertNotIn('after\n', self.output.getvalue())

    def test_conditional_only_reads_target_for_selected_branch(self):
        self.script('TARGET=-1\nPRINTFORML [\\@0?***#safe\\@]\nRETURN')
        self.assertEqual(self.output.getvalue(), '[safe]\n')

    def test_callform_treats_token_as_dynamic(self):
        vm = self.make(
            '@SYSTEM_TITLE\nADDVOIDCHARA\nNAME:0 = CHILD\nTARGET=0\nCALLFORM ***\nQUIT\n'
            '@CHILD\nPRINTL child reached\nRETURN'
        )
        vm.run()
        self.assertIn('child reached\n', self.output.getvalue())

    def test_static_name_detection_honors_config_and_lexical_boundaries(self):
        for symbol in ('***', '+++', '===', '///', '$$$'):
            with self.subTest(symbol=symbol):
                self.assertIsNone(constant_form_name(symbol))
                self.assertEqual(constant_form_name(
                    symbol, config={'SystemIgnoreTripleSymbol': 'YES'}
                ), symbol)
        self.assertEqual(constant_form_name(r'\***'), '***')
        self.assertEqual(constant_form_name('%"***"%'), '***')

    def test_role_symbols_resolve_live_names_and_boundaries(self):
        self.script(
            'ADDVOIDCHARA\nADDVOIDCHARA\nNAME:0 = N0\nNAME:1 = N1\n'
            'CALLNAME:0 = C0\nCALLNAME:1 = C1\n'
            'TARGET=0\nMASTER=1\nPLAYER=0\nASSI=1\nCALL SHOW\n'
            'TARGET=1\nMASTER=0\nPLAYER=1\nASSI=0\nCALL SHOW\n'
            'PRINTFORML [++++|====|////|$$$$|\\+++|\\===|\\///|\\$$$]\nRETURN\n'
            '@SHOW\nPRINTFORML [***|+++|===|///|$$$]\nRETURN'
        )
        self.assertEqual(
            self.output.getvalue(),
            '[N0|C1|C0|N1|C0]\n[N1|C0|C1|N0|C1]\n[C0+|C1=|N0/|C1$|+++|===|///|$$$]\n',
        )

    def test_expansion_reads_target_after_previous_operand_effect(self):
        self.script(
            'ADDVOIDCHARA\nADDVOIDCHARA\nNAME:0 = N0\nNAME:1 = N1\nTARGET=0\n'
            'PRINTFORML [{TARGET++}|***|{TARGET}]\nRETURN'
        )
        self.assertEqual(self.output.getvalue(), '[0|N1|1]\n')
