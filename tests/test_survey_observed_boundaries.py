"""Replay finite Native observations with the standalone engine or source checkout."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import pyemuera
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM


class ObservedBoundaries(unittest.TestCase):
    def test_native_markers_values_and_stops(self):
        folder = Path(__file__).parent / 'fixtures/survey-observed-boundaries'
        data = json.loads((folder / 'manifest.json').read_bytes())
        config = (folder / 'emuera.config').read_bytes()
        self.assertEqual(hashlib.sha256(config).hexdigest(), data['config_sha256'])
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in data['cases']:
            for condition in case['conditions']:
                with self.subTest(case=case['case_id'], condition=condition['condition']), tempfile.TemporaryDirectory() as tmp:
                    game = Path(tmp)
                    (game / 'ERB').mkdir()
                    (game / 'CSV').mkdir()
                    case_config = config
                    if 'config' in condition:
                        override = condition['config']
                        case_config = (folder / override['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(case_config).hexdigest(), override['sha256'])
                    (game / 'emuera.config').write_bytes(case_config)
                    source = folder / condition['fixture']
                    raw = source.read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), condition['sha256'])
                    (game / 'ERB' / source.name).write_bytes(raw)
                    if 'header' in condition:
                        header = condition['header']
                        path = folder / header['path']
                        data_bytes = path.read_bytes()
                        self.assertEqual(hashlib.sha256(data_bytes).hexdigest(), header['sha256'])
                        (game / 'ERB' / path.name).write_bytes(data_bytes)
                    characters = condition.get('characters', [])
                    if 'chara' in condition:
                        characters = [condition['chara'], *characters]
                    for chara in [*characters, *condition.get('csv_files', [])]:
                        path = folder / chara['path']
                        data_bytes = path.read_bytes()
                        self.assertEqual(hashlib.sha256(data_bytes).hexdigest(), chara['sha256'])
                        (game / 'CSV' / path.name).write_bytes(data_bytes)
                    cmd = [sys.executable, '-X', 'utf8', str(entry), '.']
                    if condition.get('debug', True):
                        cmd.append('--debug')
                    cmd.append('--wait' if condition.get('wait') else '--no-wait')
                    if 'input_tape' in condition:
                        tape = condition['input_tape']
                        raw_tape = (folder / tape['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw_tape).hexdigest(), tape['sha256'])
                        (game / 'inputs.txt').write_bytes(raw_tape)
                        cmd.extend(['--inputs', 'inputs.txt'])
                    elif condition['input_lines'] is not None:
                        tape = '\n'.join(condition['input_lines']) + '\n'
                        if 'input_sha256' in condition:
                            tape_bytes = tape.encode('utf-8')
                            self.assertEqual(hashlib.sha256(tape_bytes).hexdigest(),
                                             condition['input_sha256'])
                            (game / 'inputs.txt').write_bytes(tape_bytes)
                        else:
                            (game / 'inputs.txt').write_text(tape, encoding='utf-8')
                        cmd.extend(['--inputs', 'inputs.txt'])
                    for crop in condition.get('native_crops', []):
                        raw = (folder / crop['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), crop['sha256'])
                    if collision := condition.get('outputlog_collision'):
                        initial = (folder / collision['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(initial).hexdigest(), collision['sha256'])
                        target = game / '.pyemuera/logs/emuera.log/SENTINEL.txt'
                        target.parent.mkdir(parents=True)
                        target.write_bytes(initial)
                    if save := condition.get('character_data_input'):
                        path = folder / save['path']
                        initial_save = path.read_bytes()
                        self.assertEqual(hashlib.sha256(initial_save).hexdigest(), save['sha256'])
                        save_folder = 'dat' if save.get('original') else '.pyemuera/character-data'
                        saved_file = game / save_folder / path.name
                        saved_file.parent.mkdir(parents=True)
                        saved_file.write_bytes(initial_save)
                    if destination := condition.get('character_data_collision_dir'):
                        self.assertEqual(Path(destination).name, destination)
                        blocked_save = game / '.pyemuera/character-data' / destination
                        blocked_save.mkdir(parents=True)
                    proc = subprocess.run(cmd, cwd=game, input=b'', capture_output=True, timeout=30)
                    if save:
                        self.assertEqual(saved_file.read_bytes(), initial_save)
                    if destination:
                        self.assertTrue(blocked_save.is_dir())
                        self.assertEqual(list(blocked_save.parent.rglob('*')), [blocked_save])
                    lines = proc.stdout.decode('utf-8').splitlines()
                    if 'character_data_files' in condition:
                        saved = game / '.pyemuera/character-data'
                        self.assertEqual(sorted(p.name for p in saved.glob('*')),
                                         condition['character_data_files'])
                    if collision:
                        self.assertEqual(target.read_bytes(), initial)
                        self.assertEqual(set(target.parent.parent.rglob('*')), {target.parent, target})
                        self.assertEqual(lines, ['Now Loading...', *condition['expected_lines']])
                        self.assertEqual(proc.stderr.decode('utf-8').splitlines(), collision['stderr'])
                    if 'native_structure_log' in condition:
                        capture = condition['native_structure_log']
                        raw = (folder / capture['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), capture['sha256'])
                        native = raw.decode(capture['encoding']).splitlines()
                        warnings = [s for s in native if s.startswith('警告Lv2:')]
                        self.assertEqual(warnings, condition['expected_lines'])
                        self.assertEqual([s for s in lines if s.startswith('警告Lv2:')], warnings)
                        trace = [s for s in native if s.startswith('TRACE_')]
                        stderr = proc.stderr.decode('utf-8').splitlines()
                        self.assertEqual([s for s in stderr if s.startswith('TRACE_')], trace)
                        line, message = condition['diagnostic']
                        self.assertIn(f'{source.name}の{line}行目でエラーが発生しました:Emuera1824+v24', native)
                        self.assertIn('エラー内容：' + message, native)
                        self.assertFalse(any(s.startswith(('ITER=', 'AFTER=', 'AFTER_NEXT=')) for s in lines))
                    if 'native_terminal_output' in condition:
                        capture = condition['native_terminal_output']
                        raw = (folder / capture['path']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), capture['sha256'])
                        native = raw.decode('utf-16').splitlines()
                        self.assertEqual(proc.returncode, 1)
                        self.assertEqual(lines, native[:-2])
                        self.assertEqual(proc.stderr.decode('utf-8').splitlines(), native[-2:])
                        continue
                    if 'native_transcript_prefixes' in condition:
                        prefixes = tuple(condition['native_transcript_prefixes'])
                        raw = (folder / condition['native_log']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), condition['native_log_sha256'])
                        native = raw.decode('utf-16').splitlines()
                        observed = lines + proc.stderr.decode('utf-8').splitlines()
                        self.assertEqual([s for s in observed if s.startswith(prefixes)],
                                         [s for s in native if s.startswith(prefixes)])
                        self.assertEqual(proc.returncode, condition['return_code'], proc.stderr)
                        continue
                    if 'debug_trace' in condition:
                        trace = condition['debug_trace']
                        raw_log = (folder / trace['file']).read_bytes()
                        self.assertEqual(hashlib.sha256(raw_log).hexdigest(), trace['sha256'])
                        native = raw_log.decode('cp932').splitlines()
                        stderr = proc.stderr.decode('utf-8').splitlines()
                        self.assertEqual([s for s in native if s.startswith('TRACE_')], trace['markers'])
                        self.assertEqual([s for s in stderr if s.startswith('TRACE_')], trace['markers'])
                        self.assertIn('エラー内容：' + condition['diagnostic'][1], native)
                        line, message = condition['diagnostic']
                        error_line = f"ERB/{source.name}:{line}: {condition['error_code']}: {message}"
                        self.assertLess(stderr.index(trace['markers'][-1]), stderr.index(error_line))
                    expected = condition['expected_lines']
                    if condition.get('verify_output_log'):
                        native_log = (folder / condition['native_log']).read_bytes()
                        if 'native_log_sha256' in condition:
                            self.assertEqual(hashlib.sha256(native_log).hexdigest(),
                                             condition['native_log_sha256'])
                        self.assertEqual(
                            (game / '.pyemuera/logs/emuera.log').read_bytes(), native_log
                        )
                    if debug_logs := condition.get('debug_output_comparison'):
                        outputs = {}
                        for key, evidence in debug_logs.items():
                            raw = (folder / evidence['path']).read_bytes()
                            self.assertEqual(hashlib.sha256(raw).hexdigest(), evidence['sha256'])
                            outputs[key] = raw.replace(b'\r\n', b'\n')
                        stderr = proc.stderr.replace(b'\r\n', b'\n')
                        self.assertEqual(stderr, outputs['historical_cli_stderr'])
                        native_debug = outputs['native_debug']
                        self.assertGreater(stderr.index(native_debug), 0)
                        self.assertNotIn(b'PRE_RAW=', native_debug)
                    if segment := condition.get('output_log_segment'):
                        native_log = (folder / condition['native_log']).read_bytes()
                        self.assertEqual(hashlib.sha256(native_log).hexdigest(),
                                         condition['native_log_sha256'])
                        actual_log = (game / '.pyemuera/logs/emuera.log').read_bytes()
                        slices = []
                        for log in (native_log, actual_log):
                            log_lines = log.decode('utf-16').splitlines()
                            start = log_lines.index(segment['begin'])
                            end = log_lines.index(segment['end'], start)
                            rows = log_lines[start + 1:end]
                            slices.append(''.join(rows) if segment.get('join_display_rows') else rows)
                        self.assertEqual(slices[1], slices[0])
                    if 'trace_prefixes' in condition:
                        prefixes = tuple(condition['trace_prefixes'])
                        log = (folder / condition['native_log']).read_bytes()
                        self.assertEqual(hashlib.sha256(log).hexdigest(), condition['native_log_sha256'])
                        native_lines = log.decode('utf-16').splitlines()
                        for diagnostic_line in condition.get('native_diagnostic_lines', []):
                            self.assertIn(diagnostic_line, native_lines)
                        if 'native_error_header' in condition:
                            end = native_lines.index(condition['native_error_header'])
                            native_lines = native_lines[:end]
                        if row := condition.get('empty_display_row'):
                            for output in (native_lines, lines):
                                start = output.index(row['begin'])
                                end = output.index(row['end'], start + 1)
                                self.assertEqual(output[start + 1:end], [' '])
                        wraps = condition.get('wrapped_lines', [])
                        if 'wrapped_line' in condition:
                            wraps = [condition['wrapped_line'], *wraps]
                        for first, rest in wraps:
                            start = native_lines.index(first)
                            self.assertEqual(native_lines[start + 1], rest)
                            native_lines[start:start + 2] = [first + rest]
                        self.assertEqual([s for s in native_lines if s.startswith(prefixes)], expected)
                        self.assertEqual([s for s in lines if s.startswith(prefixes)], expected)
                        if 'archived_public_log' in condition:
                            previous = (folder / condition['archived_public_log']).read_bytes()
                            self.assertEqual(hashlib.sha256(previous).hexdigest(),
                                             condition['archived_public_log_sha256'])
                            old_lines = previous.decode('utf-16').splitlines()
                            self.assertNotEqual([s for s in old_lines if s.startswith(prefixes)],
                                                expected)
                    self.assertEqual([line for line in lines if line in expected], expected)
                    if 'visible_prefixes' in condition:
                        prefixes = tuple(condition['visible_prefixes'])
                        self.assertEqual([line for line in lines if line.startswith(prefixes)],
                                         expected)
                    for unwanted in condition['absent_lines']:
                        self.assertNotIn(unwanted, lines)
                    diagnostic = condition['diagnostic']
                    self.assertEqual(proc.returncode, int(diagnostic is not None), proc.stderr)
                    if diagnostic:
                        line, message = diagnostic
                        file = condition.get('diagnostic_file', source.name)
                        if 'archived_public_stderr' in condition:
                            previous = (folder / condition['archived_public_stderr']).read_bytes()
                            self.assertEqual(hashlib.sha256(previous).hexdigest(),
                                             condition['archived_public_stderr_sha256'])
                            previous_lines = previous.decode('utf-8').splitlines()
                            self.assertIn(condition['archived_public_diagnostic'], previous_lines)
                            self.assertFalse(any(message in line for line in previous_lines))
                        if 'native_warning' in condition:
                            self.assertIn(condition['native_warning'], native_lines)
                        location = re.escape(f'ERB/{file}:{line}')
                        code = condition.get('error_code')
                        code_pattern = re.escape(code) if code else r'E_[A-Z_]+'
                        self.assertRegex(proc.stderr.decode('utf-8'), location + ': ' + code_pattern + ': ' + re.escape(message))

                    if 'stack' in condition:
                        self.assertEqual(
                            [line.strip() for line in proc.stderr.decode('utf-8').splitlines()
                             if line.strip().startswith('at @')],
                            condition['stack'],
                        )

    def test_tryjump_argument_fault_state_matches_native_debugger(self):
        folder = Path(__file__).parent / 'fixtures/survey-observed-boundaries'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        fields = {
            'NAME': 'TG_NAMECOUNT', 'ARG': 'TG_ARGCOUNT', 'ORDER': 'TG_ORDER',
            'BODY': 'TG_BODYCOUNT', 'CATCH': 'TG_CATCHCOUNT', 'A': 'A',
            'RESULT': 'RESULT', 'RESULTS': 'RESULTS',
        }
        cases = [
            (case['case_id'], condition)
            for case in manifest['cases'] for condition in case['conditions']
            if 'native_post_error_debugger' in condition
        ]
        self.assertEqual({key for key, _ in cases}, {
            'TRYJUMP_TCJ_ARGUMENT_FAULT_20261116', 'TRYJUMP_TCJF_ARGUMENT_FAULT_20261116',
        })
        for case_id, condition in cases:
            with self.subTest(case=case_id), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                inputs = {
                    'emuera.config': ('emuera.config', manifest['config_sha256']),
                    'ERB/CASE.ERB': (condition['fixture'], condition['sha256']),
                    'ERB/Header.ERH': (condition['header']['path'], condition['header']['sha256']),
                }
                for target, (source, sha) in inputs.items():
                    raw = (folder / source).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                    (game / target).write_bytes(raw)
                capture = condition['native_post_error_debugger']
                raw = (folder / capture['path']).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), capture['sha256'])
                prefixes = ('OBS31A N=', 'OBS31B N=')
                reads = [line for line in raw.decode('utf-8').splitlines() if line.startswith(prefixes)]
                self.assertEqual(len(reads), 2)
                vm = VM(Program(game), GameData(game), Console([], io.StringIO(), no_wait=True))
                with self.assertRaises(EraError) as error:
                    vm.call('SYSTEM_TITLE')
                self.assertEqual(error.exception.code, condition['error_code'])
                self.assertEqual(error.exception.location.line, 20)
                self.assertEqual(Path(error.exception.location.path).name, 'CASE.ERB')
                observed = '|'.join(f'{label}={vm.eval(expression)}' for label, expression in fields.items())
                self.assertEqual(reads, [prefix + observed for prefix in prefixes])
