"""Retain original parser-timing evidence and exercise the selected engine."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera
from pyemuera.errors import Location
from pyemuera.program import Compiler, Function, SourceLine


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/survey-parser-timing'
MANIFEST = json.loads((FIXTURES / 'manifest.json').read_text(encoding='utf-8'))
SELECTED_ENTRY = getattr(pyemuera.__loader__, 'archive', None)
if SELECTED_ENTRY is None:
    SELECTED_ENTRY = ROOT / 'run_pyemuera.py'
else:
    SELECTED_ENTRY = Path(SELECTED_ENTRY).resolve()


def read_asset(record):
    data = (FIXTURES / record['path']).read_bytes()
    if hashlib.sha256(data).hexdigest() != record['sha256']:
        raise AssertionError(f"SHA-256 mismatch for {record['path']}")
    if len(data) != record['size']:
        raise AssertionError(f"Size mismatch for {record['path']}")
    return data


class ParserTimingSurvey(unittest.TestCase):
    def run_case(self, case_id, *, input_asset=None):
        case_dir = FIXTURES / 'cases' / case_id
        case, = [item for item in MANIFEST['cases'] if item['case_id'] == case_id]
        with tempfile.TemporaryDirectory(prefix='pyemuera-parser-timing-') as temporary:
            game = Path(temporary) / case_id
            shutil.copytree(case_dir, game)
            (game / 'emuera.config').write_bytes(read_asset(case['native']['config']))
            command = [
                sys.executable,
                '-X', 'utf8',
                str(SELECTED_ENTRY),
                str(game),
                '--layout', 'raw',
                '--encoding', 'auto',
                '--color', 'never',
            ]
            if input_asset is not None:
                input_path = FIXTURES / MANIFEST['input_assets'][input_asset]['path']
                command.extend(['--inputs', str(input_path)])
            return subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding='utf-8',
                timeout=30,
                check=False,
            )

    def assert_original_case(self, case_id):
        case, = [item for item in MANIFEST['cases'] if item['case_id'] == case_id]
        erb = (FIXTURES / case['erb']).read_bytes()
        self.assertEqual(hashlib.sha256(erb).hexdigest(), case['erb_sha256'])
        for logs in case['baseline_logs'].values():
            for stream in ('result', 'stdout', 'stderr'):
                read_asset(logs[stream])
        return case

    def test_original_capture_manifest_and_available_native_logs(self):
        case_ids = [case['case_id'] for case in MANIFEST['cases']]
        self.assertEqual(case_ids, ['P38B', 'P38CALL01', 'P38UNUSED01', 'SIFEDGE02', 'PARFORCE01'])
        self.assertEqual(MANIFEST['schema_version'], 1)
        self.assertEqual(len(MANIFEST['baseline']['pyz']['sha256']), 64)
        selected_archive = getattr(pyemuera.__loader__, 'archive', None)
        if selected_archive is None:
            self.assertEqual(SELECTED_ENTRY, ROOT / 'run_pyemuera.py')
        else:
            self.assertEqual(SELECTED_ENTRY, Path(selected_archive).resolve())

        for case_id in case_ids:
            self.assert_original_case(case_id)
        read_asset(MANIFEST['input_assets']['input-zero.txt'])
        for case in MANIFEST['cases']:
            native = case['native']
            self.assertEqual(native['status'], 'observed')
            self.assertEqual(native['input_sha256'], case['erb_sha256'])
            read_asset(native['config'])
            self.assertEqual(native['config']['sha256'], native['config_sha256'])
            for capture in native['captures']:
                for name in ('log', 'crop'):
                    if name in capture:
                        read_asset(capture[name])

        p38b = MANIFEST['cases'][0]['native']
        native_log = read_asset(p38b['log']).decode('utf-16')
        self.assertIn('警告Lv2:P38B.ERB:3行目:IFに対応するENDIFが見つかりません', native_log)
        self.assertIn('BEFORE', native_log)
        self.assertIn('エラー内容：IFに対応するENDIFが見つかりません', native_log)

        index = json.loads((ROOT / 'dev/SURVEY_REGRESSION_IMPORT.json').read_bytes())
        status = json.loads((ROOT / 'dev/COMPATIBILITY_3_1_STATUS.json').read_bytes())
        alias = p38b['case_id']
        self.assertEqual(index['cases'][alias], {
            **index['cases']['P38B'], 'historical_alias_of': 'P38B',
        })
        row, = [case for case in status['cases'] if case['case_id'] == alias]
        self.assertEqual(row['regression_group'], 'parser-timing')
        self.assertEqual(row['resolution']['condition_pointer'], index['cases'][alias]['pointer'])
        self.assertEqual(row['resolution']['fixture_sha256'], p38b['input_sha256'])
        self.assertEqual(row['resolution']['native_log_sha256'], p38b['log']['sha256'])
        self.assertEqual(row['resolution']['status'], 'fixed_scoped')

        call_native = MANIFEST['cases'][1]['native']
        call_log = read_asset(call_native['artifacts']['log']).decode('utf-16')
        read_asset(call_native['artifacts']['crop'])
        self.assertIn('警告Lv2:P38CALL01.ERB:9行目:IFに対応するENDIFが見つかりません', call_log)
        self.assertIn('BEFORE', call_log)
        self.assertIn('現在の関数：@UNUSED_EDGE', call_log)
        self.assertIn('↑P38CALL01.ERBの3行目（関数@SYSTEM_TITLE内）', call_log)
        self.assertNotIn('BODY', call_log)

        unused_native = MANIFEST['cases'][2]['native']
        unused_crop = read_asset(unused_native['artifacts']['crop'])
        self.assertEqual(len(unused_native['run_ids']), 2)
        self.assertEqual(len(unused_native['crop_ids']), 2)
        self.assertIn('Both crops show Now Loading... and BEFORE.', unused_native['observations'][1])
        self.assertIn('BODY is not visible', unused_native['observations'][1])
        self.assertTrue(unused_crop)

        sif_native = MANIFEST['cases'][3]['native']
        sif_log = read_asset(sif_native['artifacts']['log']).decode('utf-16')
        read_asset(sif_native['artifacts']['crop'])
        self.assertIn('警告Lv2:SIFEDGE02.ERB:3行目:SIF文の次の行がありません', sif_log)
        self.assertIn('BEFORE', sif_log)
        self.assertIn('SIFEDGE02.ERBの3行目でエラー', sif_log)
        self.assertNotIn('AFTER', sif_log)

        parforce = MANIFEST['cases'][4]['native']
        parforce_log = read_asset(parforce['log']).decode('utf-16')
        self.assertIn('BEFORE', parforce_log)
        self.assertIn('PARFORCE01.ERBの3行目でエラー', parforce_log)
        self.assertNotIn('AFTER', parforce_log)
        self.assertTrue(all(case['native']['status'] == 'observed' for case in MANIFEST['cases']))

    def test_unclosed_if_in_reached_main_warns_at_opening_if_after_prefix(self):
        self.assert_original_case('P38B')
        result = self.run_case('P38B')

        self.assertEqual(result.returncode, 1)
        self.assertIn('警告Lv2:P38B.ERB:3行目:IFに対応するENDIFが見つかりません', result.stdout)
        self.assertIn('BEFORE', result.stdout)
        self.assertNotIn('BODY', result.stdout)
        self.assertIn('P38B.ERB:3: E_SYNTAX: IFに対応するENDIFが見つかりません', result.stderr)

    def test_unclosed_if_in_called_label_faults_at_callee_if_line(self):
        self.assert_original_case('P38CALL01')
        result = self.run_case('P38CALL01')

        self.assertEqual(result.returncode, 1)
        self.assertIn('警告Lv2:P38CALL01.ERB:9行目:IFに対応するENDIFが見つかりません', result.stdout)
        self.assertIn('BEFORE', result.stdout)
        self.assertNotIn('AFTER_CALL', result.stdout)
        self.assertNotIn('BODY', result.stdout)
        self.assertIn('P38CALL01.ERB:9: E_SYNTAX: IFに対応するENDIFが見つかりません', result.stderr)

    def test_unclosed_if_in_uncalled_label_remains_unreached(self):
        case = self.assert_original_case('P38UNUSED01')
        followup = case['native_wait_followup']
        self.assertEqual(followup['original_erb_sha256'], case['erb_sha256'])
        self.assertEqual(followup['original_config_sha256'], case['native']['config_sha256'])
        native = read_asset(followup).decode('utf-16').splitlines()
        self.assertEqual(native[-1], '@OUTPUT')
        self.assertEqual(read_asset(MANIFEST['input_assets']['input-zero.txt']).strip(),
                         str(followup['operator_input']).encode('ascii'))
        result = self.run_case('P38UNUSED01', input_asset='input-zero.txt')

        self.assertEqual(followup['exit_code_after_gui_acknowledgement'], 0)
        self.assertEqual(result.returncode, followup['exit_code_after_gui_acknowledgement'], result.stderr)
        # The Native export stops before input. The CLI also echoes the tape value.
        self.assertEqual(result.stdout.splitlines(), [*native[:-1], str(followup['operator_input'])])
        self.assertIn('BEFORE', result.stdout)
        self.assertNotIn('警告Lv2:P38UNUSED01.ERB:7行目', result.stdout)
        self.assertNotIn('P38UNUSED01.ERB:7:', result.stderr)
        self.assertNotIn('BODY', result.stdout)

    def test_sif_without_target_warns_then_faults_at_sif_after_prefix(self):
        self.assert_original_case('SIFEDGE02')
        result = self.run_case('SIFEDGE02')

        self.assertEqual(result.returncode, 1)
        self.assertIn('警告Lv2:SIFEDGE02.ERB:3行目:SIF文の次の行がありません', result.stdout)
        self.assertIn('BEFORE', result.stdout)
        self.assertNotIn('AFTER', result.stdout)
        self.assertIn('SIFEDGE02.ERB:3: E_SYNTAX: SIF文の次の行がありません', result.stderr)

    def test_negative_forcekana_preserves_reached_error_and_prefix(self):
        case = self.assert_original_case('PARFORCE01')
        result = self.run_case('PARFORCE01')

        self.assertEqual(result.returncode, 1)
        self.assertIn('BEFORE', result.stdout)
        self.assertNotIn('AFTER', result.stdout)
        native_log = read_asset(case['native']['log']).decode('utf-16')
        message, = [line.removeprefix('エラー内容：') for line in native_log.splitlines()
                    if line.startswith('エラー内容：')]
        self.assertIn('PARFORCE01.ERB:3: E_ARGUMENT: ' + message, result.stderr)
        self.assertNotIn('[PyEmuera warning]', result.stderr)

    def test_unclosed_if_chain_patches_exits_and_attaches_structure_error_to_if(self):
        function = Function('MAIN', [], Location('ERB/CHAIN.ERB', 1))
        lines = [
            'IF 1',
            'PRINTL FIRST',
            'ELSEIF 0',
            'PRINTL SECOND',
            'ELSEIF 1',
            'PRINTL THIRD',
        ]
        function.lines = [
            SourceLine(text, Location('ERB/CHAIN.ERB', index + 2))
            for index, text in enumerate(lines)
        ]
        compiler = Compiler(function)
        compiler.compile()

        exits = [index for index, instruction in enumerate(compiler.code) if instruction.op == '_JMP']
        self.assertEqual(len(exits), 2)
        self.assertEqual([compiler.code[index].jump for index in exits], [len(compiler.code)] * 2)
        self.assertEqual(compiler.func.structure_diagnostics, [
            (0, 2, 'IFに対応するENDIFが見つかりません'),
        ])
        self.assertEqual(compiler.code[0].location.line, 2)
        elseif_lines = [instruction.location.line for instruction in compiler.code if instruction.op == '_IF'][1:]
        self.assertEqual(elseif_lines, [4, 6])

    def test_unclosed_if_after_else_uses_opening_if_and_patches_else_exit(self):
        function = Function('MAIN', [], Location('ERB/IFELSE.ERB', 1))
        lines = [
            'PRINTL BEFORE',
            'IF 0',
            'PRINTL IF_BODY',
            'ELSEIF 1',
            'PRINTL ELSEIF_BODY',
            'ELSE',
            'PRINTL ELSE_BODY',
        ]
        function.lines = [
            SourceLine(text, Location('ERB/IFELSE.ERB', index + 2))
            for index, text in enumerate(lines)
        ]
        compiler = Compiler(function)
        compiler.compile()

        exits = [
            index for index, instruction in enumerate(compiler.code)
            if instruction.op == '_JMP'
        ]
        self.assertEqual([compiler.code[index].location.line for index in exits], [5, 7])
        self.assertEqual([compiler.code[index].jump for index in exits], [len(compiler.code)] * 2)
        self.assertEqual(compiler.code[1].jump, 4)
        self.assertEqual(compiler.code[4].jump, len(compiler.code))
        self.assertEqual(compiler.func.structure_diagnostics, [
            (1, 2, 'IFに対応するENDIFが見つかりません'),
        ])
        self.assertEqual(compiler.i, len(lines))


if __name__ == '__main__':
    unittest.main()
