"""Replay Native-pinned numeric method and sprite cases."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera

FIXTURE = Path(__file__).parent/'fixtures/survey-archived-launch-original'


class ArchivedLaunchOriginal(unittest.TestCase):
    def test_native_numeric_and_sprite_batches(self):
        manifest = json.loads((FIXTURE/'manifest.json').read_bytes())
        batches = manifest['batches']
        cases = manifest['cases']
        self.assertEqual(len(cases), 15)
        self.assertEqual(len(batches), 3)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        entry = entry or Path(pyemuera.__file__).resolve().parents[1]/'run_pyemuera.py'

        def read_object(pin):
            raw = (FIXTURE/'objects'/pin).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), pin)
            return raw

        checked = set()
        for batch_id, batch in batches.items():
            with self.subTest(batch=batch_id), TemporaryDirectory() as temp:
                game = Path(temp)
                (game/'CSV').mkdir()
                for name, pin in batch['inputs'].items():
                    dest = game/name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(read_object(pin))
                native = read_object(batch['native_log_sha256']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable,'-X','utf8',str(entry),'.','--debug'],
                                     cwd=game,input=b'',capture_output=True,timeout=45)
                self.assertEqual(run.returncode, 0, run.stderr)
                stdout = run.stdout.decode('utf-8').splitlines()
                for cid, spec in cases.items():
                    if spec['batch'] != batch_id:
                        continue
                    with self.subTest(case=cid):
                        self.assertTrue(spec['markers'])
                        markers = set(spec['markers'])
                        expected = [line for line in native if line.split(' ',1)[0] in markers]
                        observed = [line for line in stdout if line.split(' ',1)[0] in markers]
                        self.assertEqual(len(expected),len(markers))
                        self.assertEqual(expected,spec['expected_lines'])
                        self.assertEqual(observed,expected)
                        checked.add(cid)
        self.assertEqual(checked,set(cases))
