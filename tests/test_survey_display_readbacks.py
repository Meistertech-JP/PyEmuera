"""Case-bound Emuera observations for display history and its ERB-visible effects."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import pyemuera


ARCHIVE = Path(__file__).parent / 'fixtures/survey-display-readbacks-v69.zip'
ARCHIVE_SHA256 = 'c1abf8b16123555d1afc35ece003ede176e93dfedfc14a2fd3cff57a906d7cff'


class DisplayReadbackSurvey(unittest.TestCase):
    def test_native_display_observations(self):
        self.assertEqual(sha256(ARCHIVE.read_bytes()).hexdigest(), ARCHIVE_SHA256)
        entry = getattr(pyemuera.__loader__, 'archive', None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        with ZipFile(ARCHIVE) as fixtures:
            self.assertIsNone(fixtures.testzip())
            groups = json.loads(fixtures.read('index.json'))['groups']
            ids = [cid for group in groups.values() for cid in group['case_ids']]
            self.assertEqual(len(ids), 20)
            self.assertEqual(len(set(ids)), 20)
            self.assertEqual(len(groups), 13)
            files = [ref['member'] for group in groups.values() for ref in group['inputs'].values()]
            self.assertEqual(len(set(files)), len(files))
            self.assertCountEqual(fixtures.namelist(), [*files, 'index.json'])
            for name, observation in groups.items():
                with self.subTest(group=name), TemporaryDirectory() as directory:
                    game = Path(directory)
                    (game / 'CSV').mkdir()
                    for pathname, ref in observation['inputs'].items():
                        relative = PurePosixPath(pathname)
                        self.assertFalse(relative.is_absolute())
                        self.assertNotIn('..', relative.parts)
                        raw = fixtures.read(ref['member'])
                        self.assertEqual(sha256(raw).hexdigest(), ref['sha256'])
                        target = game.joinpath(*relative.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(raw)
                    command = [sys.executable, '-X', 'utf8', str(entry), '.', *observation['options']]
                    child = subprocess.run(command, cwd=game, input=b'', capture_output=True, timeout=30)
                    self.assertEqual(child.returncode, observation['exit_code'], child.stderr)
                    # Split LF only. A raw CR in a content row must never create a
                    # new line in this observer or hide an extra marker.
                    stdout = child.stdout.decode('utf-8').replace('\r\n', '\n')
                    prefixes = tuple(observation['marker_prefixes'])
                    actual = [line for line in stdout.split('\n') if line.startswith(prefixes)]
                    if observation.get('ignore_wrapped_read_display_suffix'):
                        actual = [line.partition(' READ=')[0] if line.startswith('FORM121 ') else line for line in actual]
                    self.assertEqual(actual, observation['expected_markers'])
                    stderr = child.stderr.decode('utf-8')
                    for marker in observation['stderr_contains']:
                        self.assertEqual(stderr.count(marker), 1)
                    sentinel = '.pyemuera/logs/emuera.log/SENTINEL.txt'
                    if sentinel in observation['inputs']:
                        expected = observation['inputs'][sentinel]['sha256']
                        self.assertEqual(sha256((game / sentinel).read_bytes()).hexdigest(), expected)
