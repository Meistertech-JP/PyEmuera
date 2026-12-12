"""Physical source records follow the native ReadLine contract, not splitlines."""

import codecs
import struct
import unittest

from test_core import Harness
from pyemuera.display_elements import image_resource
from pyemuera.errors import EraError
from pyemuera.source_lines import source_lines
from pyemuera.startup import read_startup
from pyemuera.text import read_text


class PhysicalLines(unittest.TestCase):
    def test_empty_input_has_no_physical_lines(self):
        self.assertEqual(source_lines(''), [])

    def test_terminators_and_empty_records(self):
        cases = {
            '\n': [''], '\r': [''], '\r\n': [''],
            'a\n': ['a'], 'a\r': ['a'], 'a\r\n': ['a'],
            'a\n\n': ['a', ''], 'a\r\n\r\n': ['a', ''],
            '\r\na\rb\nc\r\n\n': ['', 'a', 'b', 'c', ''],
            'a\r\r\nb': ['a', '', 'b'], 'a': ['a'],
        }
        for text, expected in cases.items():
            with self.subTest(text=repr(text)):
                self.assertEqual(source_lines(text), expected)

    def test_unicode_and_control_separators_remain_data(self):
        # Every extra boundary accepted by str.splitlines is ordinary data here.
        for separator in ('\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'):
            with self.subTest(separator=repr(separator)):
                self.assertEqual(source_lines('a' + separator + 'b\n'), ['a' + separator + 'b'])


class PhysicalSourceReaders(Harness):
    def test_erb_print_preserves_unicode_separators_without_extra_commands(self):
        for separator in ('\u2028', '\u2029'):
            with self.subTest(separator=repr(separator)):
                value = 'A' + separator + 'B'
                vm = self.make('@MAIN\nPRINTL ' + value + '\nRETURN\n')
                self.assertEqual(vm.program.original_source['ERB/Main.ERB'],
                                 ['@MAIN', 'PRINTL ' + value, 'RETURN'])
                self.assertEqual(vm.program.load_errors, [])
                vm.call('MAIN')
                self.assertEqual(self.output.getvalue(), value + '\n')

    def test_erb_assignment_preserves_embedded_separators(self):
        value = 'A\u2028B\u2029C'
        vm = self.make('@MAIN\nSTR \'= "' + value + '"\nRETURN\n')
        vm.call('MAIN')
        self.assertEqual(vm.get('STR'), value)

    def test_comment_markers_keep_expression_and_literal_boundaries(self):
        source = (
            'PRINTL LITERAL;!;bang;#;debug\n'
            'PRINTFORML QUOTED=%"VALUE;!;bang;#;debug"%\n'
            'STR:0 = X;!;Y;#;Z\nPRINTFORML RAW=[%STR:0%]\n'
            'STR:0 = {1;!;+2}\nPRINTFORML RAW_FORM=[%STR:0%]\n'
            'STR:0 = X;TAIL\nPRINTFORML RAW_ORDINARY=[%STR:0%]\n'
            'A=1;!;+2\nPRINTFORML EXPR={A}\n'
            'A=1;#;+2\nPRINTFORML DEBUG={A}\n'
            ';#;;!;PRINTL LEADING_DEBUG_BANG\n'
            ';!;;#;PRINTL LEADING_BANG_DEBUG\n'
            'PRINTFORML FORM_BANG={1;!;+2}\n'
            ';#;PRINTFORML FORM_DEBUG={1;#;+2}\nRETURN'
        )
        common = (
            'LITERAL;!;bang;#;debug\nQUOTED=VALUE;!;bang;#;debug\n'
            'RAW=[X;!;Y;#;Z]\nRAW_FORM=[3]\nRAW_ORDINARY=[X;TAIL]\nEXPR=3\n'
        )
        expected = {
            False: common + 'DEBUG=1\nFORM_BANG=3\n',
            True: common + 'DEBUG=3\nLEADING_DEBUG_BANG\nLEADING_BANG_DEBUG\nFORM_BANG=3\nFORM_DEBUG=3\n',
        }
        for debug, output in expected.items():
            with self.subTest(debug=debug):
                self.script(source, debug=debug)
                self.assertEqual(self.output.getvalue(), output)

    def test_comment_markers_preserve_diagnostic_stop(self):
        cases = {
            'PRINTFORML FORM_DEBUG={1;#;+2}': "'{'が使われましたが対応する'}'が見つかりません",
            'A=1;!;2': '式が異常です',
        }
        for statement, reason in cases.items():
            with self.subTest(statement=statement):
                vm = self.make('@MAIN\nPRINTL START\n' + statement + '\nPRINTL UNREACHABLE')
                with self.assertRaises(EraError) as caught:
                    vm.call('MAIN')
                error = caught.exception
                self.assertEqual(error.diagnostic_message or error.message, reason)
                self.assertEqual(error.location.line, 3)
                self.assertEqual(self.output.getvalue(), 'START\n')

    def test_form_conditional_reports_the_first_missing_delimiter(self):
        cases = {
            r'\@1': r"'\@'が使われましたが対応する'?'が見つかりません",
            r'\@1?LEFT': r"'\@','?'が使われましたが対応する'#'が見つかりません",
            r'\@1?LEFT#RIGHT': r"'\@','?','#'が使われましたが対応する'\@'が見つかりません",
            r'[\@1?OK#%\@]': "字句解析中に対応する'['のない']'を発見しました",
        }
        for text, reason in cases.items():
            with self.subTest(text=text):
                vm = self.make('@MAIN\nPRINTL BEFORE\nPRINTFORML ' + text + '\nPRINTL AFTER')
                with self.assertRaises(EraError) as caught:
                    vm.call('MAIN')
                self.assertEqual(caught.exception.diagnostic_message, reason)
                self.assertEqual(caught.exception.location.line, 3)
                self.assertEqual(self.output.getvalue(), 'BEFORE\n')

    def test_erb_diagnostic_uses_physical_line_after_unicode_data(self):
        vm = self.make('@MAIN\r\nPRINTL A\u2028B\u2029C\r\n\r\nTHROW failure\r\n')
        with self.assertRaises(EraError) as caught:
            vm.call('MAIN')
        self.assertEqual(caught.exception.location.path, 'ERB/Main.ERB')
        self.assertEqual(caught.exception.location.line, 4)

    def test_erb_cr_lf_crlf_and_trailing_newline_execute_identically(self):
        for newline in ('\r', '\n', '\r\n'):
            for trailing in ('', newline):
                with self.subTest(newline=repr(newline), trailing=bool(trailing)):
                    vm = self.make(newline.join(('@MAIN', '', 'A=7', 'RETURN')) + trailing)
                    vm.call('MAIN')
                    self.assertEqual(vm.get('A'), 7)
                    self.assertEqual(vm.program.original_source['ERB/Main.ERB'],
                                     ['@MAIN', '', 'A=7', 'RETURN'])

    def test_joined_body_keeps_physical_whitespace(self):
        vm = self.make('@MAIN\n{\n}\n{\nPRINTL\n\n  \n{ \n{X}\n}\nPRINTL AFTER_BODY\nRETURN')
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), '    {  {X} \nAFTER_BODY\n')

    def test_joined_body_validates_braces_only_in_active_source(self):
        vm = self.make('@MAIN\n[SKIPSTART]\n}\n{ ;tail\n[SKIPEND]\n{\nPRINTL\nAFTER_SKIP\n}\nRETURN')
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), 'AFTER_SKIP \n')

    def test_joined_body_diagnostics_use_native_physical_positions(self):
        cases = [
            ('}', 2, "予期しない行連結終端記号'}'が見つかりました"),
            ('{ ;tail\nQUIT', 2, "行連結始端記号'{'の行に'{'以外の文字を含めることはできません"),
            ('{\nPRINTL line\n} ;tail', 4, "行連結終端記号'}'の行に'}'以外の文字を含めることはできません"),
            ('{\n{\n}', 3, "予期しない行連結始端記号'{'が見つかりました"),
            ('{\nPRINTL line', 2, "行連結始端記号'{'が使われましたが終端記号'}'が見つかりません"),
        ]
        for body, line, message in cases:
            with self.subTest(body=body):
                with self.assertRaises(EraError) as caught:
                    self.make('@MAIN\n' + body)
                self.assertEqual(caught.exception.code, 'E_SYNTAX')
                self.assertEqual(caught.exception.location.line, line)
                self.assertEqual(caught.exception.message, message)

    def test_erb_preprocessor_recovers_from_bracket_warnings_in_normal_play(self):
        vm = self.make('@SYSTEM_TITLE\n[ENDIF]\n[IF_NDEBUG]\nPRINTL PLAYED\nQUIT')
        vm.run()
        output = self.output.getvalue()
        self.assertIn('警告Lv1:Main.ERB:2行目:対応する[IF]のない[ENDIF]です\n[ENDIF]\n', output)
        self.assertIn('警告Lv1:Main.ERB:[ENDIF]がありません\n', output)
        self.assertTrue(output.endswith('PLAYED\n'))

    def test_duplicate_function_warning_uses_native_configuration_and_source_name(self):
        source = ('@SYSTEM_TITLE\nCALL F\nQUIT\n@F\nPRINTL FIRST\nRETURN\n'
                  '@F\nPRINTL SECOND\nRETURN\n')
        for setting in ('YES', 'NO'):
            with self.subTest(setting=setting):
                vm = self.make(source, csv={'_fixed.config':
                    '同名の非イベント関数が複数定義されたとき警告する:' + setting})
                vm.run()
                actual = self.output.getvalue()
                warning = '警告Lv1:Main.ERB:7行目:関数@Fは既に定義(Main.ERBの4行目)されています'
                self.assertEqual(warning in actual, setting == 'YES')
                self.assertTrue(actual.endswith('FIRST\n'))

    def test_bad_label_stops_before_game_input(self):
        cases = [('@', '関数名が不正であるか存在しません'),
                 ('$BROKEN (', "字句解析中に対応する')'のない'('を発見しました")]
        for label, message in cases:
            with self.subTest(label=label):
                vm = self.make('@SYSTEM_TITLE\nPRINTL UNREACHABLE\nQUIT\n' + label)
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, 'E_LOAD')
                self.assertEqual(caught.exception.location.line, 4)
                self.assertIn(message, self.output.getvalue())
                self.assertNotIn('UNREACHABLE', self.output.getvalue())

    def test_inner_erb_preprocessor_state_can_enable_an_inactive_outer_branch(self):
        vm = self.make('@SYSTEM_TITLE\n[IF NO_MACRO]\n[IF_NDEBUG]\nPRINTL INNER\n'
                       '[ENDIF]\n[ELSE]\nPRINTL OUTER\n[ENDIF]\nQUIT')
        vm.run()
        self.assertTrue(self.output.getvalue().endswith('INNER\nOUTER\n'))

    def test_empty_erb_and_erh_have_no_synthetic_lines(self):
        vm = self.make('')
        self.assertEqual(vm.program.original_source['ERB/Main.ERB'], [])
        path = vm.root / 'ERB' / 'Empty.ERH'
        path.write_bytes(b'')
        self.assertEqual(list(vm.program._lines(path)), [])
        self.assertEqual(vm.program.original_source['ERB/Empty.ERH'], [])

    def test_erh_macro_preserves_unicode_value_for_execution(self):
        for newline in ('\r', '\n', '\r\n'):
            with self.subTest(newline=repr(newline)):
                value = 'A\u2028B\u2029C'
                vm = self.make('@MAIN\nSTR \'= TEXT\nRETURN\n',
                               headers='#DEFINE TEXT "' + value + '"' + newline)
                self.assertEqual(vm.program.macros['TEXT'], '"' + value + '"')
                self.assertEqual(vm.program.load_errors, [])
                vm.call('MAIN')
                self.assertEqual(vm.get('STR'), value)

    def test_erh_diagnostic_uses_physical_line_after_unicode_data(self):
        with self.assertRaises(EraError) as caught:
            self.make(headers='#DEFINE TEXT "A\u2028B\u2029C"\r\n\r\n[ENDIF]\r\n')
        self.assertEqual(caught.exception.location.path, 'ERB/Header.ERH')
        self.assertEqual(caught.exception.code, 'E_SYNTAX')
        self.assertEqual(caught.exception.location.line, 3)

    def test_csv_gamebase_value_and_name_rows_preserve_unicode(self):
        value = 'A\u2028B\u2029C'
        vm = self.make(csv={'GameBase.csv': 'タイトル,' + value + '\n',
                            'ABL.csv': '0,' + value + '\n1,next\n'})
        self.assertEqual(vm.data.gamebase['TITLE'], value)
        self.assertEqual(vm.data.csv_rows['ABL'], [['0', value], ['1', 'next']])

    def test_csv_cr_lf_crlf_empty_and_trailing_records(self):
        for newline in ('\r', '\n', '\r\n'):
            for trailing in ('', newline):
                with self.subTest(newline=repr(newline), trailing=bool(trailing)):
                    vm = self.make(csv={'ABL.csv': newline.join(('', '0,first', '', '1,last')) + trailing,
                                        'Empty.csv': ''})
                    self.assertEqual(vm.data.csv_rows['ABL'], [['0', 'first'], ['1', 'last']])
                    self.assertEqual(vm.data.csv_rows['EMPTY'], [])

    def test_csv_size_diagnostic_uses_physical_record_and_source(self):
        text = ';note\u2028inside\u2029comment\r\n\r\nUNKNOWN,100\r\n'
        vm = self.make(csv={'VariableSize.csv': text})
        self.assertEqual(len(vm.data.size_diagnostics), 1)
        diagnostic = vm.data.size_diagnostics[0]
        self.assertEqual(diagnostic.location.path, 'CSV/VariableSize.csv')
        self.assertEqual(diagnostic.location.line, 3)
        self.assertEqual(diagnostic.source_text, 'UNKNOWN,100')

    def test_rename_csv_preserves_unicode_replacement(self):
        value = 'A\u2028B\u2029C'
        vm = self.make('@MAIN\nPRINTL [[TOKEN]]\nRETURN\n',
                       csv={'_fixed.config': '_Rename.csvを利用する:YES',
                            '_Rename.csv': value + ',TOKEN\n'})
        self.assertEqual(vm.program.renames['TOKEN'], value)
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), value + '\n')

    def test_rename_csv_chains_in_row_order(self):
        cases = [
            ('[[B]],A\nSECOND,B\n', '<SECOND>\n'),
            ('SECOND,B\n[[B]],A\n', '<[[B]]>\n'),
        ]
        for rows, expected in cases:
            with self.subTest(rows=rows):
                vm = self.make('@MAIN\nPRINTL <[[A]]>\nRETURN\n',
                               csv={'_fixed.config': '_Rename.csvを利用する:YES',
                                    '_Rename.csv': rows})
                vm.call('MAIN')
                self.assertEqual(self.output.getvalue(), expected)

    def test_rename_csv_reads_escaped_comma_and_empty_key(self):
        vm = self.make('@MAIN\nPRINTL <[[Probe]]>\nPRINTL <[[]]>\nRETURN\n',
                       csv={'_fixed.config': '_Rename.csvを利用する:YES',
                            '_Rename.csv': 'LEFT\\,RIGHT,Probe\nEMPTY_KEY,\n'})
        vm.call('MAIN')
        self.assertEqual(self.output.getvalue(), '<LEFT,RIGHT>\n<EMPTY_KEY>\n')

    def test_replace_csv_startup_and_settings_use_same_physical_value(self):
        value = 'A\u2028B\u2029C'
        vm = self.make(csv={'_Replace.csv': 'LoadLabel,' + value + '\r\nMoneyLabel,' + value + '\r\n'})
        startup, _ = read_startup(vm.root)
        self.assertEqual(startup.load_label, value)
        self.assertEqual(vm.data.settings.load_label, value)
        self.assertEqual(vm.data.settings.money_label, value)

    def test_resource_csv_comment_does_not_turn_into_active_declaration(self):
        vm = self.make()
        folder = vm.root / 'RESOURCES'
        folder.mkdir()
        (folder / 'resource.csv').write_text(';comment\u2028name,image.png\u2029other,image.png\n',
                                            encoding='utf-8-sig')
        self.assertEqual(vm.eval('SPRITECREATED("name")'), 0)

    def test_resource_csv_diagnostic_uses_physical_line(self):
        vm = self.make()
        folder = vm.root / 'RESOURCES'
        folder.mkdir()
        (folder / 'resource.csv').write_text(';comment\u2028inside\u2029comment\r\n\r\nname,image.png\r\n',
                                            encoding='utf-8-sig', newline='')
        (folder / 'image.png').write_bytes(b'\x89PNG\r\n\x1a\n')
        with self.assertRaises(EraError) as caught:
            vm.eval('SPRITECREATED("name")')
        self.assertEqual(caught.exception.code, 'E_RESOURCE')
        self.assertEqual(caught.exception.location.line, 3)

    def test_image_resource_csv_keeps_unicode_resource_name(self):
        import zlib

        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

        vm = self.make()
        folder = vm.root / 'resources'
        folder.mkdir()
        value = 'A\u2028B\u2029C'
        (folder / 'resource.csv').write_text(value + ',image.png\n', encoding='utf-8-sig')
        (folder / 'image.png').write_bytes(
            b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 12, 34, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\0' * (34 * 37))) + chunk(b'IEND', b'')
        )
        resource = image_resource(vm, value)
        self.assertIsNotNone(resource)
        self.assertEqual((resource['width'], resource['height']), (12, 34))

    def test_bom_and_pending_eof_decoder_contract_is_unchanged(self):
        vm = self.make()
        path = vm.root / 'ERB' / 'Decoder.ERB'
        cases = [
            (codecs.BOM_UTF8 + b'@MAIN\nRETURN\n\xe3\x81', '@MAIN\nRETURN\n'),
            (codecs.BOM_UTF16_LE + '@MAIN\r\nRETURN\r\n'.encode('utf-16-le') + b'X', '@MAIN\r\nRETURN\r\n'),
            (b'@MAIN\nRETURN\n\x81', '@MAIN\nRETURN\n'),
        ]
        for raw, expected in cases:
            with self.subTest(raw=repr(raw)):
                path.write_bytes(raw)
                self.assertEqual(read_text(path)[0], expected)
                lines = list(vm.program._lines(path))
                self.assertEqual([line.text for line in lines], ['@MAIN', 'RETURN'])
                self.assertEqual([line.location.line for line in lines], [1, 2])
