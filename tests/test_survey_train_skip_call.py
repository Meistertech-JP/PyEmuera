"""Run the four original training, character, display-skip, and call batches."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera

FIXTURE = Path(__file__).parent/'fixtures/survey-train-skip-call'
WRAPPED_O14 = (
    'O14 N=8 COUNT=1 ORDER=1 PRE=7 I=7 NO=10 NAME=[SPECIAL10] SP=1 F1=110 STR=[SPECIAL10_\r\nSTR]'
).encode('utf-16-le')
CONTINUOUS_O14 = WRAPPED_O14.replace('\r\n'.encode('utf-16-le'), b'', 1)


class TrainSkipCall(unittest.TestCase):
    def test_native_batches(self):
        manifest = json.loads((FIXTURE/'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__,'archive',None)
        entry = entry or Path(pyemuera.__file__).resolve().parents[1]/'run_pyemuera.py'
        checked = set()
        for name, batch in manifest['batches'].items():
            with self.subTest(batch=name), TemporaryDirectory() as temp:
                game = Path(temp)
                if not any(relative.lower().startswith('csv/') for relative in batch['inputs']):
                    (game/'CSV').mkdir()
                for relative, ref in batch['inputs'].items():
                    raw = (FIXTURE/name/relative).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(),ref['sha256'])
                    target = game/relative
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(raw)
                native = (FIXTURE/name/'native.log').read_bytes()
                self.assertEqual(sha256(native).hexdigest(),batch['native_sha256'])
                if name == 'addspchara-lifecycle-20261113-215':
                    self.assertEqual(native.count(WRAPPED_O14),1)
                    native = native.replace(WRAPPED_O14,CONTINUOUS_O14,1)
                run = subprocess.run(
                    [sys.executable,'-X','utf8',str(entry),'.','--debug'],
                    cwd=game,input=b'',capture_output=True,timeout=45,
                )
                self.assertEqual(run.returncode,0,run.stderr)
                output = (game/'.pyemuera/logs/emuera.log').read_bytes()
                self.assertEqual(output,native)
                observed = Counter(output.decode('utf-16').splitlines())
                for cid, case in manifest['cases'].items():
                    if case['batch'] == name:
                        with self.subTest(case=cid):
                            self.assertTrue(case['expected_lines'])
                            self.assertLessEqual(Counter(case['expected_lines']),observed)
                            checked.add(cid)
        self.assertEqual(checked,set(manifest['cases']))
        self.assertEqual(len(checked),53)
