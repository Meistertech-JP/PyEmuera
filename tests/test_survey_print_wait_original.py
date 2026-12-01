"""Check the archived PRINTNORMAL240 waits, output, state and HTML."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera

FIXTURE = Path(__file__).parent / 'fixtures/survey-print-wait-original'


def wait_block(lines, stage, command, *, console):
    arm = f'ARM240 {stage} {command}'
    after = f'AFTER240 {stage} {command}'
    end = f'HTMLEND240 {stage}'
    start, = (i for i, line in enumerate(lines) if line == arm)
    stop, = (i for i, line in enumerate(lines) if line == end)
    block = lines[start:stop + 1]
    if console:
        prompt, = (i for i, line in enumerate(block) if line == f'> {after}')
        block[prompt] = after
    return [line for line in block if 'ログファイルをemuera.logに出力しました' not in line]


class SurveyPrintWaitOriginal(unittest.TestCase):
    def test_native_printnormal240_wait_and_continue(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        self.assertEqual(len(manifest['cases']), 6)
        self.assertEqual(len(manifest['native_arm_sequence']), 8)

        def asset(pin):
            data = (FIXTURE / 'objects' / pin).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), pin)
            return data

        native = asset(manifest['native_log_sha256']).decode('utf-16').splitlines()
        tape = bytes.fromhex(manifest['stdin_hex'])
        self.assertEqual(sha256(tape).hexdigest(), manifest['stdin_sha256'])
        self.assertEqual(tape, b'\n' * 8)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry:
            launcher = ['-I', str(entry)]
        else:
            source_entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
            launcher = ['-E', '-s', str(source_entry)]

        with TemporaryDirectory() as temporary:
            game = Path(temporary)
            (game / 'CSV').mkdir()
            for name, pin in manifest['inputs'].items():
                target = game / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(asset(pin))
            run = subprocess.run(
                [sys.executable, '-B', '-X', 'utf8', *launcher, '--debug', '.'],
                cwd=game, input=tape, capture_output=True, timeout=45,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            history = (game / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16').splitlines()
        console = run.stdout.decode('utf-8').splitlines()
        for lines in (native, history, console):
            self.assertEqual(lines.count('BEGIN240'), 1)
            self.assertEqual(lines.count('DONE240'), 1)
            self.assertEqual(
                [line for line in lines if line.startswith('ARM240 ')],
                manifest['native_arm_sequence'],
            )
        for case_id, condition in manifest['cases'].items():
            with self.subTest(case=case_id):
                stage, command = condition['stage'], condition['command']
                expected = wait_block(native, stage, command, console=False)
                self.assertEqual(len(expected), 7)
                self.assertEqual(expected[2], f'AFTER240 {stage} {command}')
                self.assertTrue(expected[3].startswith(f'STATE240 {stage} '))
                self.assertEqual(expected[4], f'HTMLBEGIN240 {stage}')
                self.assertEqual(wait_block(history, stage, command, console=False), expected)
                self.assertEqual(wait_block(console, stage, command, console=True), expected)

