"""Observed save-fault boundaries that stay inside the recorded conditions.

LOADGLOBAL partial commits apply only to native text globals. JSON validation
remains atomic. LOADDATA still stops when CHKDATA is not OK, including a
missing file. CHKDATA reports the native numeric-read message for both the
expression and the command form.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera
from pyemuera.errors import EraError
from test_core import Harness


GLOBAL_HEADER = (
    '#DIM GLOBAL SAVEDATA ZZ205G,3 = 7,8,9\n'
    '#DIMS GLOBAL SAVEDATA ZZ205GS,2 = "LEFT","RIGHT"\n'
)
PROBE = (
    '@SYSTEM_TITLE\n'
    'GLOBAL:0=900\n'
    'GLOBAL:1=901\n'
    'GLOBALS:0 \'= "SENTINEL0"\n'
    'GLOBALS:1 \'= "SENTINEL1"\n'
    'ZZ205G:0=901\n'
    'ZZ205G:1=902\n'
    'ZZ205G:2=903\n'
    'ZZ205GS:0 \'= "MUT0"\n'
    'ZZ205GS:1 \'= "MUT1"\n'
    'RESULT=777\n'
    'LOADGLOBAL\n'
    'PRINTFORML CORRUPT_RESULT={RESULT}\n'
    'PRINTFORML CORRUPT_GLOBAL0={GLOBAL:0}\n'
    'PRINTFORML CORRUPT_GLOBAL1={GLOBAL:1}\n'
    'PRINTFORML CORRUPT_GLOBALS0=[%GLOBALS:0%]\n'
    'PRINTFORML CORRUPT_GLOBALS1=[%GLOBALS:1%]\n'
    'PRINTFORML CORRUPT_USER0={ZZ205G:0}\n'
    'PRINTFORML CORRUPT_USER1={ZZ205G:1}\n'
    'PRINTFORML CORRUPT_USER2={ZZ205G:2}\n'
    'PRINTFORML CORRUPT_USERS0=[%ZZ205GS:0%]\n'
    'PRINTFORML CORRUPT_USERS1=[%ZZ205GS:1%]\n'
    'PRINTL CORRUPT_LOAD_CONTINUED\n'
    'QUIT\n'
)


class SurveySaveFaults(Harness):
    def test_deldata_readonly_slot_preserves_bytes_and_reports_line_five(self):
        fixtures = Path(__file__).resolve().parent / 'fixtures'
        case = fixtures / 'survey-saveio204-delete'
        expected = json.loads((case / 'manifest.json').read_bytes())
        program = (case / 'SEARCHBOUND01.ERB').read_bytes()
        config = (fixtures / expected['shared_config']).read_bytes()
        probe = bytes.fromhex(expected['probe_hex'])
        for data, key in ((program, 'erb'), (config, 'config'), (probe, 'slot')):
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected['sha256'][key])
        archive = getattr(pyemuera.__loader__, 'archive', None)
        pyz = Path(archive).resolve() if archive else fixtures.parents[1] / 'PyEmuera.pyz'
        with TemporaryDirectory() as temporary:
            game = Path(temporary)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB/SEARCHBOUND01.ERB').write_bytes(program)
            (game / 'emuera.config').write_bytes(config)
            slot = game / '.pyemuera/saves/3.json'
            slot.parent.mkdir(parents=True)
            slot.write_bytes(probe)
            slot.chmod(stat.S_IREAD)
            try:
                result = subprocess.run(
                    [sys.executable, '-I', '-X', 'utf8', str(pyz), '.', '--no-wait'],
                    cwd=game, input=b'0\n', capture_output=True, timeout=45,
                )
                self.assertEqual(slot.read_bytes(), probe)
                self.assertFalse((game / '.pyemuera/deleted-saves/3.json').exists())
                (game / 'ERB/SEARCHBOUND01.ERB').write_text(
                    '@SYSTEM_TITLE\nCHKDATA 3\nPRINTFORML SLOT_STATUS={RESULT}\nQUIT\n',
                    encoding='ascii',
                )
                reopened = subprocess.run(
                    [sys.executable, '-I', '-X', 'utf8', str(pyz), '.', '--no-wait'],
                    cwd=game, input=b'', capture_output=True, timeout=45,
                )
                self.assertEqual(reopened.returncode, 0, reopened.stderr)
                self.assertIn('SLOT_STATUS=4', reopened.stdout.decode('utf-8').splitlines())
            finally:
                if slot.exists():
                    slot.chmod(stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual(result.returncode, 1)
        output = result.stdout.decode('utf-8').splitlines()
        self.assertIn('BEFORE', output)
        self.assertNotIn('AFTER', output)
        self.assertIn('ERB/SEARCHBOUND01.ERB:5: E_SAVE_IO: ' + expected['message'],
                      result.stderr.decode('utf-8'))

    def test_truncated_native_global_keeps_builtin_prefix(self):
        vm = self.make(PROBE, headers=GLOBAL_HEADER)
        vm.saves.format = 'emuera-text'
        raw = (
            '0\r\n0\r\n50\r\n-51\r\n__FINISHED\r\n'
            'BUILTIN0\r\nBUILTIN1\r\n__FINISHED\r\n'
            '__EMUERA_1808_STRAT__\r\nZZ205G\r\n70\r\n80\r\n'
        )
        (vm.data.root / 'global.sav').write_bytes(raw.encode('ascii'))

        vm.run()

        text = self.output.getvalue()
        self.assertIn('CORRUPT_RESULT=0\n', text)
        self.assertIn('CORRUPT_GLOBAL0=50\n', text)
        self.assertIn('CORRUPT_GLOBAL1=-51\n', text)
        self.assertIn('CORRUPT_GLOBALS0=[BUILTIN0]\n', text)
        self.assertIn('CORRUPT_GLOBALS1=[BUILTIN1]\n', text)
        self.assertIn('CORRUPT_USER0=901\n', text)
        self.assertIn('CORRUPT_USERS0=[MUT0]\n', text)
        self.assertIn('CORRUPT_LOAD_CONTINUED\n', text)

    def test_invalid_second_global_keeps_first_cell(self):
        vm = self.make(PROBE, headers=GLOBAL_HEADER)
        vm.saves.format = 'emuera-text'
        raw = (
            '0\r\n0\r\n50\r\nBAD\r\n__FINISHED\r\n'
            'BUILTIN0\r\nBUILTIN1\r\n__FINISHED\r\n'
        )
        (vm.data.root / 'global.sav').write_bytes(raw.encode('ascii'))

        vm.run()

        text = self.output.getvalue()
        self.assertIn('CORRUPT_RESULT=0\n', text)
        self.assertIn('CORRUPT_GLOBAL0=50\n', text)
        self.assertIn('CORRUPT_GLOBAL1=901\n', text)
        self.assertIn('CORRUPT_GLOBALS0=[SENTINEL0]\n', text)
        self.assertIn('CORRUPT_USER0=901\n', text)
        self.assertIn('CORRUPT_LOAD_CONTINUED\n', text)

    def test_invalid_json_global_stays_unchanged(self):
        vm = self.make(PROBE, headers=GLOBAL_HEADER)
        path = vm.saves.path('global')
        path.parent.mkdir(parents=True)
        path.write_text('{"format":"PyEmuera-JSON-1"', encoding='utf-8')

        vm.run()

        text = self.output.getvalue()
        self.assertIn('CORRUPT_RESULT=0\n', text)
        self.assertIn('CORRUPT_GLOBAL0=900\n', text)
        self.assertIn('CORRUPT_GLOBAL1=901\n', text)
        self.assertIn('CORRUPT_GLOBALS0=[SENTINEL0]\n', text)
        self.assertIn('CORRUPT_USER0=901\n', text)

    def test_missing_loaddata_stops_before_continuation(self):
        vm = self.make(
            '@SYSTEM_TITLE\n'
            'PRINTL BEFORE\n'
            'LOADDATA 0\n'
            'PRINTL AFTER\n'
            'QUIT\n'
        )

        with self.assertRaises(EraError) as caught:
            vm.run()

        self.assertEqual(caught.exception.code, 'E_SAVE')
        self.assertEqual(caught.exception.message, '不正なデータをロードしようとしました')
        self.assertIn('BEFORE\n', self.output.getvalue())
        self.assertNotIn('AFTER', self.output.getvalue())

    def test_chkdata_numeric_gap_uses_native_message_for_both_forms(self):
        source = (
            '@SYSTEM_TITLE\n'
            'D:0=CHKDATA(0)\n'
            'PRINTFORML EXPR={D:0}/%RESULTS%/\n'
            'RESULTS \'= "SENTINEL"\n'
            'CHKDATA 0\n'
            'PRINTFORML METHOD={RESULT}/%RESULTS%/\n'
            'QUIT\n'
        )
        vm = self.make(source)
        vm.saves.format = 'emuera-text'
        (vm.data.root / 'save00.sav').write_bytes(b'0\r\n')

        vm.run()

        text = self.output.getvalue()
        self.assertIn('EXPR=4/読み取るべき数値がありません/\n', text)
        self.assertIn('METHOD=4/読み取るべき数値がありません/\n', text)


if __name__ == '__main__':
    unittest.main()
