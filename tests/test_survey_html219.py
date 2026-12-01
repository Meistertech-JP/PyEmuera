"""Replay original HTML buffer queries and compare their retained native logs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class HtmlBufferQueries(unittest.TestCase):
    def test_html_display_readback_keeps_carriage_return_off_the_terminal(self):
        fixture = '''@SYSTEM_TITLE
#DIMS ZZP121_TOKEN
#DIMS ZZP121_HTML
#DIMS ZZP121_PLAIN
ZZP121_TOKEN '= UNICODE(13)
A = LINECOUNT
PRINTFORM X%ZZP121_TOKEN%Y
ZZP121_HTML '= HTML_POPPRINTINGSTR()
ZZP121_PLAIN '= HTML_TOPLAINTEXT(ZZP121_HTML)
B = LINECOUNT
PRINTFORML POP LEN={STRLENSU(ZZP121_PLAIN)} EQ={ZZP121_PLAIN == ("X" + ZZP121_TOKEN + "Y")} FIND={STRFINDU(ZZP121_PLAIN,ZZP121_TOKEN)} LINES={B-A}
A = LINECOUNT
PRINTFORML X%ZZP121_TOKEN%Y
ZZP121_HTML '= HTML_GETPRINTEDSTR()
ZZP121_PLAIN '= HTML_TOPLAINTEXT(ZZP121_HTML)
B = LINECOUNT
PRINTFORML GET LEN={STRLENSU(ZZP121_PLAIN)} EQ={ZZP121_PLAIN == ("X" + ZZP121_TOKEN + "Y")} FIND={STRFINDU(ZZP121_PLAIN,ZZP121_TOKEN)} LINES={B-A}
QUIT
'''
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB/MAIN.ERB').write_text(fixture, encoding='utf-8-sig')
            run = subprocess.run(
                [sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                cwd=game, input=b'', capture_output=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.replace(b'\r\n', b'\n').split(b'\n')[:-1], [
                b'Now Loading...', b'POP LEN=3 EQ=1 FIND=1 LINES=0',
                b'XY', b'GET LEN=3 EQ=1 FIND=1 LINES=1',
            ])

    def test_forced_empty_print_is_a_space_in_html_history(self):
        fixture = '''@SYSTEM_TITLE
PRINTVKL EMPTYV()
RESULTS = %HTML_TOPLAINTEXT(HTML_GETPRINTEDSTR())%

PRINTFORML READ=[%RESULTS%]
PRINTFORML LENGTH={STRLENS(RESULTS)}

IF RESULTS == " "
    PRINTL SPACE_BRANCH
ELSEIF RESULTS == ""
    PRINTL EMPTY_BRANCH
ELSE
    PRINTL OTHER_BRANCH
ENDIF
QUIT

@EMPTYV
#FUNCTIONS
RETURNF ""
'''
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for command, row, value, branch in (
            ('PRINTVKL EMPTYV()', ' ', ' ', 'SPACE_BRANCH'),
            ('PRINTVDL EMPTYV()', ' ', ' ', 'SPACE_BRANCH'),
            ('PRINTFORMSL EMPTYV()', ' ', ' ', 'SPACE_BRANCH'),
            ('PRINTL', ' ', ' ', 'SPACE_BRANCH'),
            ('PRINTDATAL\nDATAFORM %EMPTYV()%\nENDDATA', ' ', ' ', 'SPACE_BRANCH'),
            ('ADDVOIDCHARA\nPRINT_ABL 0', ' ', ' ', 'SPACE_BRANCH'),
            ('ADDVOIDCHARA\nPRINT_TALENT 0', ' ', ' ', 'SPACE_BRANCH'),
            ('ADDVOIDCHARA\nPRINT_MARK 0', ' ', ' ', 'SPACE_BRANCH'),
            ('ADDVOIDCHARA\nPRINT_EXP 0', ' ', ' ', 'SPACE_BRANCH'),
            ('PRINT Prefix\nPRINTVKL EMPTYV()', 'Prefix', 'Prefix', 'OTHER_BRANCH'),
        ):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                script = fixture.replace('PRINTVKL EMPTYV()', command, 1)
                (game / 'ERB/MAIN.ERB').write_text(script, encoding='utf-8-sig')
                run = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                    cwd=game, input=b'', capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout.decode('utf-8').splitlines(), [
                    'Now Loading...', row, f'READ=[{value}]',
                    f'LENGTH={len(value)}', branch,
                ])

    def test_original_active_sprite_metadata(self):
        folder = Path(__file__).parent / 'fixtures/survey-sprite-created'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for name, condition in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                files = condition['files']
                for relative, digest in files.items():
                    raw = (folder / 'objects' / digest).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
                    if relative != 'emuera.log':
                        path = game / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(raw)
                run = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                    cwd=game, input=b'0\n', capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                actual = (game / '.pyemuera/logs/emuera.log').read_bytes()
                native = (folder / 'objects' / files['emuera.log']).read_bytes()
                if condition['gui_fold']:
                    text = native.decode('utf-16')
                    expected, count = re.subn(r'(</nobr)\r\n(></p>\])', r'\1\2', text)
                    self.assertEqual(count, 1)
                    self.assertEqual(actual.decode('utf-16'), expected)
                else:
                    self.assertEqual(actual, native)

    def test_original_shape_and_image_tags(self):
        folder = Path(__file__).parent / 'fixtures/survey-shape229'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for name, case in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                for path, expected in case['files'].items():
                    data = (folder / name / path).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
                    if path == 'emuera.log':
                        native = data.decode('utf-16')
                    else:
                        copied = game / path
                        copied.parent.mkdir(parents=True, exist_ok=True)
                        copied.write_bytes(data)
                run = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                    cwd=game, input=b'0\n', capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                actual = (game / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16')
                # The archived GUI folds this printed value at the viewport
                # edge. The fixture contains no newline in the H229 value.
                match = re.search(r'^H229=\[(.*?)\]\r?$', native, re.M | re.S)
                self.assertIsNotNone(match)
                value = match[1]
                self.assertEqual(value.count('\r\n'), case['native_wraps'])
                expected = native[:match.start(1)] + value.replace('\r\n', '') + native[match.end(1):]
                self.assertEqual(actual, expected)

    def test_retained_runs(self):
        folder = Path(__file__).parent / 'fixtures/survey-html219'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        assets = {}
        for name, digest in manifest['files'].items():
            assets[name] = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(assets[name]).hexdigest(), digest)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for group, files in manifest['runs'].items():
            with self.subTest(group=group), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'csv').mkdir()
                (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(assets[files['erb']])
                (game / 'emuera.config').write_bytes(assets[files['config']])
                command = [sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait']
                if group == 'rule_strings':
                    command.extend(['--columns', '84'])
                run = subprocess.run(command, cwd=game, input=b'0\n', capture_output=True, timeout=30)
                native = assets[files['native']]
                if group in ('html_negative', 'rule_empty'):
                    self.assertEqual(run.returncode, 1)
                    text = native.decode('utf-16')
                    message = next(s.removeprefix('エラー内容：') for s in text.splitlines()
                                   if s.startswith('エラー内容：'))
                    self.assertIn('SEARCHBOUND01.ERBの6行目で', text)
                    self.assertEqual(run.stderr.decode('utf-8').splitlines()[0],
                                     'ERB/SEARCHBOUND01.ERB:6: E_ARGUMENT: ' + message)
                    self.assertIn('BEGIN219_' + group, run.stdout.decode('utf-8').splitlines())
                    self.assertNotIn('DONE219', run.stdout.decode('utf-8').splitlines())
                    continue
                self.assertEqual(run.returncode, 0, run.stderr)
                actual = (game / '.pyemuera/logs/emuera.log').read_bytes()
                if group == 'rule_strings':
                    # Only unwrap a Native screen break inside the three known ASCII rule values.
                    expected, folds = re.subn(r'(TEXT=\[[-ab]+)\r\n([-ab]+\])',
                                              r'\1\2', native.decode('utf-16'))
                    self.assertEqual(folds, 3)
                    self.assertEqual(actual.decode('utf-16'), expected)
                else:
                    self.assertEqual(actual, native)
