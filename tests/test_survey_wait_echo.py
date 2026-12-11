"""Native PRINTW tests for the display history after typed and blank Enter."""

from test_core import Harness


class SurveyWaitEcho(Harness):
    def test_wait_echo_is_visible_to_erb_without_changing_result(self):
        source = '''@SYSTEM_TITLE
RESULT=71
RESULTS=KEEP
A=LINECOUNT
WAIT_COMMAND
B=LINECOUNT
LOCALS:0 '= HTML_TOPLAINTEXT(HTML_GETPRINTEDSTR())
PRINTFORML LC_BEFORE={A}|LC_AFTER={B}|READBACK=[%LOCALS:0%]|NUM={RESULT}|STR=[%RESULTS%]
QUIT
'''
        cases = (
            ('PRINTW WAIT_TARGET', 'wait', 'ECHO_42', 'ECHO_42', 3),
            ('PRINTW WAIT_TARGET', 'wait', '', 'WAIT_TARGET', 2),
            ('PRINTL WAIT_TARGET\nFORCEWAIT', 'wait', 'ECHO_42', 'ECHO_42', 3),
            ('PRINTL WAIT_TARGET\nTWAIT 8000,0', 'timed_wait', 'ECHO_42', 'ECHO_42', 3),
        )
        for command, kind, submitted, last, line_count in cases:
            with self.subTest(command=command, submitted=submitted):
                entry = dict(kind=kind, text=submitted)
                vm = self.make(source.replace('WAIT_COMMAND', command), inputs=[entry])
                vm.console.no_wait = False
                vm.run()
                lines = self.output.getvalue().splitlines()
                self.assertEqual(lines, [
                    'Now Loading...',
                    'WAIT_TARGET',
                    *([submitted] if submitted else []),
                    f'LC_BEFORE=1|LC_AFTER={line_count}|READBACK=[{last}]|NUM=71|STR=[KEEP]',
                ])
                self.assertEqual(vm.console.input_count, 1)
