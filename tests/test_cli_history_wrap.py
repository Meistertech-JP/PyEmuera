from collections import deque
from unittest.mock import patch

from pyemuera.outputlog import logical_bytes
from test_core import Harness


def html(body):
    return "<p align='left'><nobr>" + body + '</nobr></p>'


def saved_log(vm):
    return (vm.data.root / '.pyemuera/logs/emuera.log').read_bytes()


class CliHistoryWrap(Harness):
    def test_native_after_row_and_previous_index(self):
        # B058, Native raw.bin and HTML_GETPRINTEDSTR(0) split REPLACEMENT.
        previous = 'ARG3 COUNT=3 ORDER=123 INT=777 STR=[SENTINEL]'
        first = 'AFTER SUBSTRING_EXPR_UTF16_HIGH COUNT=3 ORDER=123 INT=777 LEN=1 HIGH=1 LOW=0 REPLACE'
        second = 'MENT=0 CTRL_A=1 CTRL_B=0 RS=[SENTINEL]'
        vm = self.script(f'''PRINTL {previous}
A=LINECOUNT
PRINTFORML {first}{second}
B=LINECOUNT
STR:1 '= HTML_GETPRINTEDSTR(0)
STR:2 '= HTML_GETPRINTEDSTR(1)
OUTPUTLOG''')
        self.assertEqual(vm.get('B') - vm.get('A'), 1)
        self.assertEqual(vm.get('STR:1'), html(first + '<br>' + second))
        self.assertEqual(vm.get('STR:2'), html(previous))
        self.assertEqual(saved_log(vm), (previous+'\r\n'+first+'\r\n'+second+'\r\n').encode('utf-16'))
        self.assertIn(first + second + '\n', self.output.getvalue())
        self.assertIn((first + second + '\n').encode(), logical_bytes(vm.console))

    def test_configured_width_exact_fit_and_overflow(self):
        # A 92px window with 18px type fits 9 or 10 half-cells depending on
        # the TextRenderer margin. A change of font size also moves the break.
        for mode, size, count in [('TEXTRENDERER',18,9), ('WINAPI',18,10), ('TEXTRENDERER',12,15)]:
            with self.subTest(mode=mode, size=size):
                row = 'a' * count
                vm = self.script(f'''PRINTL {row}
PRINTL {row}b
OUTPUTLOG''', config=f'WindowX:92\nFontSize:{size}\nTextDrawingMode:{mode}\n')
                self.assertEqual(saved_log(vm), (row+'\r\n'+row+'\r\nb\r\n').encode('utf-16'))
                self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(2)'), html(row))
                self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(1)'), html(row + '<br>b'))

    def test_styled_pending_wrap_clear_and_reuse(self):
        vm = self.script('''PRINTL previous
PRINT AAAAAAAA
FONTBOLD
PRINTL 語BC
STR:1 '= HTML_GETPRINTEDSTR()
STR:2 '= HTML_GETPRINTEDSTR(1)
CLEARLINE 1
B=LINECOUNT
REUSELASTLINE temp
PRINTL short
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        self.assertEqual(vm.get('STR:1'), html('AAAAAAAA<b>語</b><br><b>BC</b>'))
        self.assertEqual(vm.get('STR:2'), html('previous'))
        self.assertEqual(vm.get('B'), 1)
        self.assertEqual(saved_log(vm), 'previous\r\nshort\r\n'.encode('utf-16'))

    def test_special_and_mixed_rows_keep_their_print_contract(self):
        word = '0123456789ABC'
        vm = self.script(f'''PRINTSINGLE {word}
PRINTPLAIN {word}
PRINTL tail
PRINTBUTTON "{word}",17
PRINTL
HTML_PRINT "<nobr>{word}</nobr>"
DRAWLINE
PRINTL {word}
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        lines = saved_log(vm).decode('utf-16').splitlines()
        self.assertEqual(lines[:4], [word, word+'tail', word, word])
        self.assertEqual(len(lines[4]), vm.console.columns)
        self.assertEqual(lines[5:], [word[:10],word[10:]])
        self.assertEqual(vm.eval('LINECOUNT'), 7)
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(6)'), html(word))
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(3)'), html(word))
        self.assertIn("<button value='17'>"+word+'</button>', vm.eval('HTML_GETPRINTEDSTR(4)'))

    def test_embedded_breaks_keep_independent_rows_and_ignore_pending_tail(self):
        vm = self.script('''PRINTFORM 0123456789AB%UNICODE(10)%short%UNICODE(10)%abcdefghijk
A=LINECOUNT
STR:1 '= HTML_GETPRINTEDSTR()
STR:2 '= HTML_GETPRINTEDSTR(1)
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        self.assertEqual(vm.get('A'), 2)
        self.assertEqual(saved_log(vm), '0123456789\r\nAB\r\nshort\r\n'.encode('utf-16'))
        self.assertEqual(vm.get('STR:1'), html('short'))
        self.assertEqual(vm.get('STR:2'), html('0123456789<br>AB'))
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(1)'), html('abcdefghij<br>k'))

    def test_print_then_empty_printl_or_outputlog_and_html_escaping(self):
        word = "012345678<&>'\""
        escaped = html('012345678&lt;<br>&amp;&gt;&apos;&quot;')
        vm = self.make(f'''@FIRST
PRINT {word}
PRINTL
PRINT {word}
OUTPUTLOG
@SECOND
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        vm.call('FIRST')
        prefix = '012345678<\r\n' + word[10:] + '\r\n'
        self.assertEqual(saved_log(vm), prefix.encode('utf-16'))
        self.assertEqual(vm.eval('LINECOUNT'), 3)
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(1)'), escaped)
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(2)'), escaped)
        vm.call('SECOND')
        notice = '※※※ログファイルをemuera.logに出力しました※※※\r\n'
        self.assertEqual(saved_log(vm), (prefix * 2 + notice).encode('utf-16'))
        self.assertTrue(self.output.getvalue().startswith((word + '\n') * 2))

    def test_control_text_preserves_distinct_log_and_stdout(self):
        vm = self.script('''PRINTFORM 0123456789%UNICODE(13)%ab
PRINTL xyz
PRINTL 0123456789\tcd
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        self.assertEqual(saved_log(vm).decode('utf-16'), '0123456789\rabxyz\r\n0123456789\tcd\r\n')
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(2)'), html('0123456789\rabxyz'))
        self.assertTrue(self.output.getvalue().startswith('0123456789abxyz\n0123456789\tcd\n'))

    def test_discard_and_temporary_replacement_reset_pending_policy(self):
        vm = self.script('''PRINTPLAIN excluded
STR:0 '= HTML_POPPRINTINGSTR()
PRINTL abcdefghijk
PRINTPLAIN other
REUSELASTLINE temp
PRINTL 0123456789ABC
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        self.assertEqual(vm.get('STR:0'), 'excluded')
        self.assertEqual(saved_log(vm).decode('utf-16'),
                         'abcdefghij\r\nk\r\nother\r\n0123456789\r\nABC\r\n')

    def test_retention_evicts_the_entire_logical_row(self):
        vm = self.make('''@FIRST
PRINTL 0123456789abcdefghijABCDEFGHIJtail
OUTPUTLOG
@NEXT
PRINTL one
PRINTL two
OUTPUTLOG''', config='WindowX:93\nFontSize:18\nMaxLog:3\n')
        # Exercise the CLI's bounded logical deques at a small capacity.
        # The GUI separately applies MaxLog to individual display rows.
        con = vm.console
        self.assertEqual(con.log_lines.maxlen, 10000)
        for name in ('lines', 'log_lines', 'markup_lines', '_rule_lines', '_markup_line_groups',
                     '_display_line_groups', '_screen_rows'):
            setattr(con, name, deque(maxlen=3))
        vm.call('FIRST')
        self.assertEqual(saved_log(vm).decode('utf-16'), '0123456789\r\nabcdefghij\r\nABCDEFGHIJ\r\ntail\r\n')
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(1)'), html('0123456789<br>abcdefghij<br>ABCDEFGHIJ<br>tail'))
        self.assertEqual(vm.eval('LINECOUNT'), 2)
        vm.call('NEXT')
        self.assertEqual(saved_log(vm).decode('utf-16').splitlines()[-2:], ['one','two'])
        self.assertNotIn('tail', saved_log(vm).decode('utf-16'))
        self.assertEqual(vm.eval('HTML_GETPRINTEDSTR(3)'), '')
        self.assertEqual(vm.eval('LINECOUNT'), 5)

    def test_short_text_skips_metrics_and_unmeasured_font_keeps_its_row(self):
        vm = self.make('''@MAIN
PRINTL あいう
SETFONT "Arial"
PRINTL 0123456789abcdefghij
SETFONT ""
PRINTL next
OUTPUTLOG''', config='WindowX:93\nFontSize:18\n')
        with patch('pyemuera.cli_history.display_width', side_effect=AssertionError('unexpected measurement')):
            vm.call('MAIN')
        self.assertEqual(saved_log(vm).decode('utf-16').splitlines(), ['あいう','0123456789abcdefghij','next'])
        self.assertNotIn('<br>', vm.eval('HTML_GETPRINTEDSTR(2)'))
