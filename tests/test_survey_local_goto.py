"""Replay the saved literal and dynamic local-label branch observations."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class LocalGoto(unittest.TestCase):
    def test_constant_missing_label_markers(self):
        fixtures = Path(__file__).parent / 'fixtures/survey-local-goto'
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        cases = json.loads((fixtures / 'historical.json').read_bytes())['cases']
        self.assertEqual({c['case_id'] for c in cases}, {'TRYCGOTO01', 'TRYCGOTOFORM01', 'TRYCGOTOFORM02'})
        for case in cases:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                erb = fixtures / (case['case_id'] + '.ERB')
                self.assertEqual(hashlib.sha256(erb.read_bytes()).hexdigest(), case['fixture_sha256'])
                shutil.copyfile(erb, game / 'ERB' / erb.name)
                debug = case['channel'] == 'stderr'
                args = [sys.executable, '-X', 'utf8', str(entry), str(game)]
                if debug:
                    args.append('--debug')
                run = subprocess.run(args, cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                if debug:
                    self.assertEqual(run.stderr.decode('utf8').splitlines(), case['markers'])
                else:
                    lines = run.stdout.decode('utf8').splitlines()
                    self.assertNotIn(case['excluded'], lines)
                    self.assertEqual([s for s in lines if s in case['markers']], case['markers'])

    def test_missing_and_nested_labels(self):
        fixtures = Path(__file__).parent / 'fixtures/survey-local-goto'
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        manifest = json.loads((fixtures / 'manifest.json').read_bytes())
        self.assertEqual(len(manifest['cases']), 4)
        for record in manifest['cases']:
            name = record['fixture']
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                (game / 'CSV').mkdir()
                (game / 'ERB').mkdir()
                case = fixtures / name
                for filename, digest in record['files'].items():
                    self.assertEqual(hashlib.sha256((case / filename).read_bytes()).hexdigest(), digest)
                expected = (case / 'expected.txt').read_text('utf8').splitlines()
                fault_line = record['fault_line']
                for native in record['native_runs']:
                    lines = (case / (native + '.bin')).read_text('utf16').splitlines()
                    markers = [line for line in lines if 'emuera.log' not in line]
                    if fault_line:
                        stop = markers.index(f'MAIN.ERBの{fault_line}行目でエラーが発生しました:Emuera1824+v24')
                        diagnostic = markers[stop + 2].removeprefix('エラー内容：')
                        self.assertEqual(diagnostic, '0による除算が行なわれました')
                        markers = markers[:stop]
                    self.assertEqual(markers, expected)
                shutil.copyfile(case / 'MAIN.ERB', game / 'ERB/MAIN.ERB')
                shutil.copyfile(case / 'emuera.config', game / 'emuera.config')
                run = subprocess.run(
                    [sys.executable, '-X', 'utf8', str(entry), str(game), '--no-wait'],
                    cwd=game, input=b'', capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 1 if fault_line else 0, run.stderr)
                if fault_line:
                    self.assertIn(f'ERB/MAIN.ERB:{fault_line}: E_ARITH: {diagnostic}',
                                  run.stderr.decode('utf8').splitlines())
                # OUTPUTLOG emits an engine-specific notification between markers.
                observed = [line for line in run.stdout.decode('utf8').splitlines()
                            if 'emuera.log' not in line]
                self.assertEqual(observed, expected)
