"""Replay index side effects and diagnostics against the retained native logs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class EncodeToUniExpression(unittest.TestCase):
    def test_index_evaluation_and_stop(self):
        folder = Path(__file__).parent / 'fixtures/survey-encodetouni-expression'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'

        def verified(name):
            data = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        markers = ('BEFORE', 'AFTER', 'SENTINEL_BEFORE', 'INDEX_HELPER_ENTRY', 'DONE')
        self.assertEqual(len(manifest['cases']), 7)
        for case in manifest['cases']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                (game / 'ERB' / case['name']).write_bytes(verified(case['script']))
                (game / 'emuera.config').write_bytes(verified(manifest['config']))
                native = verified(case['native_log']).decode('utf-16').splitlines()
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--no-wait'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                actual = run.stdout.decode('utf8').splitlines()
                expected = [line for line in native if line.startswith(markers)]
                self.assertTrue(expected)
                self.assertEqual([line for line in actual if line.startswith(markers)], expected)
                if case['name'] == 'MAIN.ERB':
                    diagnostic, = [line.removeprefix('エラー内容：') for line in native
                                   if line.startswith('エラー内容：')]
                    self.assertTrue(any(line.startswith('MAIN.ERBの8行目でエラー') for line in native))
                    self.assertIn('ERB/MAIN.ERB:8: E_INDEX: ' + diagnostic,
                                  run.stderr.decode('utf8').splitlines())
                    self.assertEqual(run.returncode, 1)
                else:
                    self.assertEqual(expected[-1], 'DONE')
                    self.assertEqual(run.returncode, 0, run.stderr)
