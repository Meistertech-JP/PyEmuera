"""Replay timed-input fixtures against the native Emuera logs."""
import hashlib
import json
from pathlib import Path
import pyemuera
import shutil
import subprocess
import sys
import tempfile
import unittest


FIXTURE_DIR = Path(__file__).parent / 'fixtures' / 'survey-timed-input'
REPLAY_MARKER = '__TIMED_INPUT_REPLAY__='


HOST_READ_BOOTSTRAP = r"""
import json
import runpy
import sys
from pathlib import Path

runner = Path(sys.argv[1]).resolve()
actions = json.loads(sys.argv[2])
sys.path.insert(0, str(runner))

from pyemuera.console import Console

consumed = []

def consume(method):
    if len(consumed) >= len(actions):
        raise RuntimeError(f'unexpected extra timed host read: {method}')
    value = actions[len(consumed)]
    consumed.append({'method': method, 'value': value})
    return value

def timed_read(self, seconds):
    return consume('_timed_read')

def timed_key(self, seconds=None, *, any_key=False):
    return consume('_read_key')

Console._timed_read = timed_read
Console._read_key = timed_key
entrypoint = runner if runner.is_file() else runner / 'run_pyemuera.py'
sys.argv = [str(entrypoint), '.', '--no-wait']
status = 0
try:
    runpy.run_path(str(entrypoint), run_name='__main__')
except SystemExit as signal:
    if isinstance(signal.code, int):
        status = signal.code
    elif signal.code is not None:
        status = 1
finally:
    print('__TIMED_INPUT_REPLAY__=' + json.dumps(consumed, ensure_ascii=False))
raise SystemExit(status)
"""


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runner_import_location():
    archive = getattr(getattr(pyemuera, '__loader__', None), 'archive', None)
    if archive:
        return Path(archive).resolve()
    return Path(__file__).resolve().parents[1]


class SurveyTimedInput(unittest.TestCase):
    def test_replays_all_native_cases(self):
        manifest = json.loads((FIXTURE_DIR / 'manifest.json').read_text(encoding='utf-8'))
        cases = manifest['cases']
        self.assertEqual(len(cases), 7)
        case_ids = [case['case_id'] for case in cases]
        self.assertEqual(len(case_ids), len(set(case_ids)))
        self.assertEqual(len(manifest['files']), 21)
        self.assertEqual(
            manifest['source']['case_order_sha256'],
            hashlib.sha256('\n'.join(case_ids).encode('utf-8')).hexdigest(),
        )
        for relative_path, expected_hash in manifest['files'].items():
            self.assertEqual(sha256(FIXTURE_DIR / relative_path), expected_hash, relative_path)

        runner = runner_import_location()
        self.assertTrue(runner.exists(), runner)
        allowed_methods = {
            name.rsplit('.', 1)[1]
            for name in manifest['replay']['injected_host_methods']
        }
        for case in cases:
            with self.subTest(case_id=case['case_id']), tempfile.TemporaryDirectory() as temporary:
                game = Path(temporary)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                shutil.copyfile(FIXTURE_DIR / case['script'], game / 'ERB' / Path(case['script']).name)
                shutil.copyfile(FIXTURE_DIR / case['config'], game / 'emuera.config')

                native_runs = case['native_run_evidence']
                for run_name in ('run01', 'run02'):
                    evidence = native_runs[run_name]
                    self.assertEqual(evidence['probe_mode'], 'native', case['case_id'])
                    self.assertTrue(evidence['process_created'], case['case_id'])
                    self.assertTrue(evidence['probe_closed'], case['case_id'])
                    self.assertEqual(evidence['config_sha256'], case['config_sha256'], case['case_id'])
                    self.assertEqual(evidence['log_sha256'], case['native_log_sha256'], case['case_id'])
                self.assertTrue(case['native_run01_run02_logs_byte_identical'], case['case_id'])
                self.assertTrue(case['native_run01_run02_configs_byte_identical'], case['case_id'])

                completed = subprocess.run(
                    [
                        sys.executable,
                        '-B',
                        '-I',
                        '-X',
                        'utf8',
                        '-c',
                        HOST_READ_BOOTSTRAP,
                        str(runner),
                        json.dumps(case['host_returns'], ensure_ascii=False),
                    ],
                    cwd=game,
                    capture_output=True,
                    input='0\n',
                    text=True,
                    encoding='utf-8',
                    timeout=60,
                    check=False,
                )
                self.assertEqual(
                    completed.returncode,
                    0,
                    f"{case['case_id']} failed\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}",
                )
                replay_lines = [
                    line[len(REPLAY_MARKER):]
                    for line in completed.stdout.splitlines()
                    if line.startswith(REPLAY_MARKER)
                ]
                self.assertEqual(len(replay_lines), 1, completed.stdout)
                consumed = json.loads(replay_lines[0])
                self.assertEqual(
                    [action['value'] for action in consumed],
                    case['host_returns'],
                    case['case_id'],
                )
                self.assertEqual(len(consumed), len(case['host_returns']), case['case_id'])
                self.assertTrue(
                    all(action['method'] in allowed_methods for action in consumed),
                    case['case_id'],
                )

                generated_log = game / '.pyemuera' / 'logs' / 'emuera.log'
                expected_log = FIXTURE_DIR / case['native_log']
                self.assertTrue(generated_log.is_file(), case['case_id'])
                self.assertEqual(
                    generated_log.read_bytes(),
                    expected_log.read_bytes(),
                    f"{case['case_id']} full native log differs",
                )
