"""Replay roster growth and failure order against both saved native runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera

FIXTURE = Path(__file__).parent / 'fixtures' / 'survey-addcopychara-boundary241-244'
MARKERS = ('OBS241 ', 'DONE241', 'BEFORE244 ', 'AFTER244 ')
DIAGNOSTIC = 'コピー元のキャラクタが存在しません'


class AddCopyCharaBoundary(unittest.TestCase):
    def test_native_roster_markers_and_invalid_source_diagnostic(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_bytes())
        entry = Path(getattr(pyemuera.__loader__, 'archive',
                             FIXTURE.parents[2] / 'run_pyemuera.py')).resolve()
        self.assertEqual(len(manifest['cases']), 4)
        for case in manifest['cases']:
            name = case['case_id']
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'CSV').mkdir()
                for item in case['files']:
                    data = (FIXTURE / name / item['path']).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), item['sha256'])
                    target = game / item['path']
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                logs = []
                for record in case['native_repeats']:
                    data = (FIXTURE / record['member']).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), record['sha256'])
                    logs.append(data)
                self.assertEqual(len(logs), 2)
                self.assertEqual(logs[0], logs[1])
                native = logs[0].decode('utf-16').splitlines()
                expected = [line for line in native if line.startswith(MARKERS)]
                self.assertTrue(expected)
                failed = f'エラー内容：{DIAGNOSTIC}' in native
                command = [sys.executable, '-X', 'utf8', '-B']
                if entry.suffix == '.pyz':
                    command.append('-I')
                result = subprocess.run([*command, str(entry), '.', '--no-wait'],
                                        cwd=game, input=b'', capture_output=True, timeout=45)
                actual = result.stdout.decode('utf-8').splitlines()
                self.assertEqual([line for line in actual if line.startswith(MARKERS)], expected)
                self.assertEqual(result.returncode, int(failed))
                if failed:
                    self.assertTrue(any(line.startswith('SEARCHBOUND01.ERBの23行目でエラー') for line in native))
                    error = result.stderr.decode('utf-8')
                    self.assertIn(DIAGNOSTIC, error)
                    self.assertIn('E_CHARACTER', error)
                    self.assertIn('SEARCHBOUND01.ERB:23', error)
