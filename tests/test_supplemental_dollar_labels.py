"""Regression tests for source-registered local $ labels."""
from test_core import Harness
from pyemuera.errors import EraError


class DollarLabels(Harness):
    def label_diagnostics(self, vm):
        self.assertEqual(vm.program.load_errors, [])
        self.assertEqual(vm.program.lexical_diagnostics, [])
        return [
            (d.severity, d.category, d.phase, d.location.line, d.source_text,
             d.reference_message)
            for d in vm.program.definition_diagnostics
        ]

    def test_duplicate_in_same_function_keeps_first_target(self):
        vm = self.make(
            '@SYSTEM_TITLE\nPRINTL before\nCALL WORKER\nPRINTL after\nQUIT\n'
            '@WORKER\nGOTO TARGET\nPRINTL missed\n$Target\nPRINTL first\nRETURN\n'
            '$TARGET\nPRINTL second\nRETURN'
        )
        self.assertEqual(self.label_diagnostics(vm), [
            (2, 'duplicate_goto_label', 'lexical-registration', 12, '$TARGET',
             'ラベル名$TARGETは既に同じ関数内(Main.ERBの9行目)で使用されています'),
        ])
        self.assertEqual(vm.steps, 0)
        vm.run()
        output = self.output.getvalue()
        self.assertLess(output.index('警告Lv2:'), output.index('before\n'))
        self.assertIn('before\nfirst\nafter\n', output)
        self.assertNotIn('second\n', output)
        self.assertNotIn('missed\n', output)
        self.assertEqual(vm.exit_reason, 'quit')

    def test_numeric_suffix_is_ignored_and_warned_before_goto(self):
        vm = self.make(
            '@SYSTEM_TITLE\nPRINTL before\nGOTO TARGET\nPRINTL missed\n'
            '  $TARGET 1 ; comment\nPRINTL reached\nQUIT'
        )
        self.assertEqual(self.label_diagnostics(vm), [
            (1, 'goto_label_arguments', 'lexical-registration', 5,
             '  $TARGET 1 ; comment', '$で始まるラベルに引数が設定されています'),
        ])
        vm.run()
        output = self.output.getvalue()
        self.assertLess(output.index('警告Lv1:'), output.index('before\n'))
        self.assertIn('before\nreached\n', output)
        self.assertNotIn('missed\n', output)
        self.assertEqual(vm.exit_reason, 'quit')

    def test_suffix_warning_precedes_duplicate_and_threshold_hides_only_lv1(self):
        source = (
            '@SYSTEM_TITLE\n$TARGET\nPRINTL first\n$TARGET 1\nPRINTL second\nQUIT'
        )
        vm = self.make(source, csv={'_fixed.config': 'DisplayWarningLevel:2\n'})
        self.assertEqual([d[:2] for d in self.label_diagnostics(vm)], [
            (1, 'goto_label_arguments'), (2, 'duplicate_goto_label'),
        ])
        vm.run()
        output = self.output.getvalue()
        self.assertNotIn('警告Lv1:', output)
        self.assertIn('警告Lv2:Main.ERB:4行目:', output)
        self.assertIn('first\nsecond\n', output)

    def test_same_clean_label_in_two_functions_is_local(self):
        vm = self.make(
            '@SYSTEM_TITLE\nCALL WORKER\nGOTO TARGET\nPRINTL missed\n'
            '$TARGET\nPRINTL title\nQUIT\n'
            '@WORKER\nGOTO TARGET\nPRINTL missed\n$TARGET\nPRINTL worker\nRETURN'
        )
        self.assertEqual(self.label_diagnostics(vm), [])
        vm.run()
        self.assertIn('worker\ntitle\n', self.output.getvalue())
        self.assertNotIn('missed\n', self.output.getvalue())

    def test_unclosed_suffix_does_not_create_a_jump_destination(self):
        vm = self.make('@SYSTEM_TITLE\nGOTO TARGET\n$TARGET (\nQUIT')
        self.assertNotIn('TARGET', vm.program.functions['SYSTEM_TITLE'][0].labels)
        self.assertFalse(any(d.category == 'goto_label_arguments'
                             for d in vm.program.definition_diagnostics))
        with self.assertRaises(EraError) as caught:
            vm.run()
        # Native refuses the script during loading with CompatiErrorLine:NO.
        self.assertEqual(caught.exception.code, 'E_LOAD')
        self.assertEqual(caught.exception.location.line, 3)
        self.assertEqual(vm.steps, 0)
