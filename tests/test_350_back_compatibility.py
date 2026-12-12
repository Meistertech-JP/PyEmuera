"""ParserMediator.Warn's isBackComp flag applies to a subset of Lv0 diagnostics."""
from pathlib import Path
from unittest.mock import patch
from test_core import Harness
from pyemuera.analysis_mode import analyze
from pyemuera.load_arguments import display_diagnostics


class BackCompatibilityWarnings(Harness):
    def shown(self, body, *, level=0, reduce='YES', option='', fixed=''):
        cfg = f'DisplayWarningLevel:{level}\nReduceArgumentOnLoad:{reduce}\n{option}'
        vm = self.make('@SYSTEM_TITLE\n' + body + '\nQUIT\n', config=cfg,
                       csv={'_fixed.config': fixed} if fixed else {})
        display_diagnostics(vm)
        return [line for line in self.output.getvalue().splitlines() if line.startswith('警告Lv')]

    def test_default_yes_level_and_fixed_override(self):
        body = 'REPEAT 0\nREND'
        self.assertEqual(len(self.shown(body)), 1)
        self.assertEqual(self.shown(body, level=1), [])
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:NO\n'), [])
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:YES\n',
                                    fixed='eramaker互換性に関する警告を表示する:NO\n'), [])

    def test_repeat_constant_reduction_and_noncompatibility_message(self):
        body = 'REPEAT 1-2\nREND\nREPEAT A\nREND\nREPEAT 1\nREND\nREPEAT\nREND'
        warnings = self.shown(body)
        self.assertEqual([w.split(':')[0] for w in warnings], ['警告Lv0', '警告Lv1', '警告Lv0'])
        self.assertIn('2行目:REPEAT命令:0回以下', warnings[0])
        self.assertIn('8行目:REPEAT命令:省略できない', warnings[1])
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:NO\n'), warnings[1:2])

    def test_return_after_folding(self):
        warnings = self.shown('RETURN\nRETURN 1+2\nRETURN A\nRETURN A+1\nRETURN 1,2')
        self.assertEqual(len(warnings), 3)
        for i, term in enumerate(('変数', '数式', '複数の値'), 4):
            self.assertIn(f'{i}行目:RETURN命令:RETURNの引数に{term}', warnings[i-4])

    def test_all_int_any_commands_but_not_other_builders(self):
        ops = ('RETURN', 'PRINT_RECT', 'ADDCHARA', 'ADDSPCHARA', 'DELCHARA',
               'ADDCOPYCHARA', 'PICKUPCHARA')
        body = '\n'.join(op + ' 1,2' for op in ops) + '\nSWAPCHARA 1,2\nCOPYCHARA 1,2'
        warnings = self.shown(body)
        self.assertEqual(len(warnings), len(ops))
        for op, line in zip(ops, warnings):
            self.assertIn(f'{op}命令:{op}の引数に複数の値', line)
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:NO\n'), [])

    def test_sif_physical_gap_after_argument_checks(self):
        body = 'SIF 1\n;gap\nPRINTL first\nSIF 0\n\nPRINTL next\nSIF 1\nPRINTL adjacent\nRETURN A'
        warnings = self.shown(body)
        self.assertEqual(len(warnings), 3)
        self.assertIn('RETURN命令', warnings[0])
        self.assertIn('2行目:SIF文の次の行が空行またはコメント行', warnings[1])
        self.assertIn('5行目:SIF文の次の行が空行またはコメント行', warnings[2])
        self.assertEqual(self.shown(body, reduce='NO'), warnings[1:])
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:NO\n'), [])

    def test_faulty_targets_and_argument_errors_stay_errors(self):
        body = 'SIF 1\n;gap\nIF 1\nENDIF\nRETURN "wrong",2'
        warnings = self.shown(body)
        self.assertTrue(warnings)
        self.assertTrue(all(w.startswith('警告Lv2:') for w in warnings))
        self.assertEqual(self.shown(body, option='WarnBackCompatibility:NO\n'), warnings)

    def test_ordinary_level_zero_warning_is_independent(self):
        shown = self.shown('A == 1\nRETURN A', option='WarnBackCompatibility:NO\n')
        self.assertEqual(len(shown), 1)
        self.assertIn('代入演算子', shown[0])

    def test_analysis_ignores_minimum_but_honors_compatibility_switch(self):
        for setting, expected in [('YES', [0, 1, 0, 0]), ('NO', [1])]:
            with self.subTest(setting=setting):
                root = self.make(
                    '@SYSTEM_TITLE\nSIF 1\n;gap\nPRINTL ok\nRETURN A\nREPEAT\nREND\nQUIT',
                    config='DisplayWarningLevel:3\nReduceArgumentOnLoad:NO\n'
                           f'WarnBackCompatibility:{setting}\n',
                ).root
                with patch.object(Path, 'write_bytes', autospec=True) as capture:
                    analyze([root / 'ERB' / 'Main.ERB'], root=root)
                capture.assert_called_once()
                log = capture.call_args.args[1].decode('utf-16')
                levels = [int(s[4]) for s in log.splitlines() if s.startswith('警告Lv')]
                self.assertEqual(levels, expected)
