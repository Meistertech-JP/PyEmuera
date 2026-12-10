"""Replay the original train fixtures and read expectations directly from native logs."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


FIXTURES = Path(__file__).parent / 'fixtures/survey-train-lifecycle'
MARKERS = ('T|', 'ORDINARY_', 'CASE220_', 'UNREACHED', 'GUARD', '＜コマンド連続実行', 'コマンドを実行できません')


def script_lines(text, *, native=False):
    lines = iter(line for line in text.splitlines() if line)
    result = []
    for line in lines:
        if line.startswith('T|') and native:
            # These PRINTFORML rows end at SRC. Native wraps them at screen width.
            while not re.search(r'\|SRC=-?\d+$', line):
                line += next(lines)
        if line.startswith(MARKERS) or 'TrainZero' in line or 'TrainOne' in line:
            result.append(line)
    return result


class TrainLifecycle(unittest.TestCase):
    def test_original_queue_and_dotrain_observations(self):
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for row in json.loads((FIXTURES / 'manifest.json').read_bytes())['cases']:
            source = FIXTURES / row['fixture']
            with self.subTest(case=row['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                for name, digest in row['inputs'].items():
                    self.assertEqual(hashlib.sha256((source / name).read_bytes()).hexdigest(), digest)
                    (game / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / name, game / name)
                native = (source / 'native.log').read_bytes()
                self.assertEqual(hashlib.sha256(native).hexdigest(), row['native_sha256'])
                observed = native.decode('utf-16')
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, row['exit'], run.stderr)
                self.assertEqual(script_lines(run.stdout.decode()), script_lines(observed, native=True))
                if row['exit']:
                    fatal, = [line for line in observed.splitlines() if line.startswith('System.')]
                    self.assertIn(fatal, run.stderr.decode())
