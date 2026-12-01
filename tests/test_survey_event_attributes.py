"""Replay native event declarations, warning locations and dispatch order."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class EventAttributeSurvey(unittest.TestCase):
    def test_original_warning_and_order_logs(self):
        fixture = Path(__file__).parent / 'fixtures/survey-event-attributes'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']
        self.assertEqual({case['case_id'] for case in cases}, {
            'EVENT_BARE_ORDER_20261115',
            *(f'EVENT_{attr}_{context}_20261115' for attr in ('PRI', 'LATER')
              for context in ('NON_EVENT', 'DUPLICATE', 'METHOD_CONTEXT')),
        })

        def asset(digest):
            data = (fixture / 'objects' / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        engine = getattr(pyemuera.__loader__, 'archive', None)
        if engine is None:
            engine = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                native = asset(case['native_log_sha256'])
                previous = asset(case['public_log_sha256'])
                native_lines = native.decode('utf-16').splitlines()
                self.assertEqual(native_lines[-1], 'DONE')
                if case['warnings']:
                    self.assertEqual(native_lines[1:2], case['warnings'])
                    self.assertEqual(native_lines[:1] + native_lines[3:],
                                     previous.decode('utf-16').splitlines())
                else:
                    self.assertEqual(previous, native)
                game = Path(tmp)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                for name, digest in case['input_files'].items():
                    (game / name).write_bytes(asset(digest))
                run = subprocess.run([sys.executable, '-X', 'utf8', str(engine), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr.decode('utf8'))
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(), native)
