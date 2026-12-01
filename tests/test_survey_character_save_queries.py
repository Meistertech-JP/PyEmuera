"""Character-save query statements in the original eleven-condition survey fixture."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class CharacterSaveQueries(unittest.TestCase):
    def test_results_and_character_state(self):
        folder = Path(__file__).parent / 'fixtures/survey-character-save-queries'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        native = (folder / 'native.log').read_bytes()
        self.assertEqual(hashlib.sha256(native).hexdigest(), manifest['native_log_sha256'])
        labels = {label for case in manifest['cases'] for label in case.get('row_labels', ())}
        self.assertEqual(len(labels), 44)
        labels.update(('DONE226', 'L00'))

        def rows(text):
            return [line for line in text.splitlines() if line.partition('=')[0] in labels]

        expected = rows(native.decode('utf-16'))
        self.assertEqual(len(expected), len(labels))
        self.assertEqual({line.partition('=')[0] for line in expected}, labels)
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            for name, digest in manifest['inputs'].items():
                self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), digest)
                (game / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / name, game / name)
            run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                 cwd=game, input=b'', capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(rows(run.stdout.decode('utf-8')), expected)

    def test_corrupt_character_file(self):
        folder = Path(__file__).parent / 'fixtures/survey-character-save-queries'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with tempfile.TemporaryDirectory() as tmp:
            for stage in ('SEED', 'CHK', 'FIND'):
                with self.subTest(stage=stage):
                    game = Path(tmp) / stage
                    assets = manifest['corrupt_fixture'][stage]
                    for name, (source, digest) in assets.items():
                        data = (folder / source).read_bytes()
                        self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                        if name == 'native.log':
                            native = data.decode('utf-16').splitlines()
                        else:
                            path = game / name
                            path.parent.mkdir(parents=True, exist_ok=True)
                            path.write_bytes(data)
                    if stage != 'SEED':
                        seed = Path(tmp) / 'SEED'
                        saved, = (seed / '.pyemuera').rglob('*.dat')
                        self.assertGreater(saved.stat().st_size, 0)
                        corrupt = game / saved.relative_to(seed)
                        corrupt.parent.mkdir(parents=True)
                        shutil.copyfile(saved, corrupt)
                        corrupt.write_bytes(b'')
                    run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.', '--debug', '--no-wait'],
                                         cwd=game, input=b'', capture_output=True, timeout=30)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    # These two native rows wrap once on screen. The ORDER field is
                    # the last field printed by the corresponding fixture instruction.
                    expected = []
                    for line in native:
                        if expected and expected[-1].startswith(('BEFORE ', 'STATE ')) and ' ORDER=' not in expected[-1]:
                            expected[-1] += line
                        elif line.startswith(('SEED_', 'BEGIN ', 'BEFORE ', 'HELPER ', 'AFTER ', 'STATE ', 'DONE ')):
                            expected.append(line)
                    actual = [line for line in run.stdout.decode('utf-8').splitlines()
                              if line != 'Now Loading...' and 'ログファイルをemuera.logに出力しました' not in line]
                    self.assertEqual(len(expected), 3 if stage == 'SEED' else 6)
                    self.assertEqual(actual, expected)

    def test_corrupt_character_file_expression(self):
        folder = Path(__file__).parent / 'fixtures/survey-character-save-queries'
        manifest = json.loads((folder / 'manifest.json').read_bytes())
        case = next(row for row in manifest['cases']
                    if row['case_id'] == 'DATA_QUERY_BOUNDARY_20261116_CHKCHARA_EXPR_CORRUPT')
        native = (folder / 'expression/native.log').read_bytes()
        self.assertEqual(hashlib.sha256(native).hexdigest(), case['native_log_sha256'])
        entry = getattr(pyemuera.__loader__, 'archive', None) or (
            Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        )
        def observed(text):
            return [line for line in text.splitlines() if 'CHKCHARA_EXPR_CORRUPT' in line
                    or line.startswith('HELP ZZFILENAME') or line == 'DONE CORRUPT']
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            for stage in ('SEED', 'CORRUPT'):
                for name, (source, digest) in case['inputs'][stage].items():
                    data = (folder / source).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                    dest = game / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                if stage == 'CORRUPT':
                    for name in ('saves/71.json', 'character-data/chara_dqb_corrupt_20261116.dat'):
                        dest = game / '.pyemuera' / name
                        self.assertGreater(dest.stat().st_size, 0)
                        dest.write_bytes(b'')
                result = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'],
                                        cwd=game, input=b'', capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
            expected = observed(native.decode('utf-16'))
            self.assertEqual(len(expected), 15)
            self.assertEqual(observed(result.stdout.decode('utf-8')), expected)
