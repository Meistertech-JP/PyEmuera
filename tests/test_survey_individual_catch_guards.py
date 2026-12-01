"""Exercise each individually observed missing-ENDCATCH command."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera

FIXTURES = Path(__file__).parent / 'fixtures/survey-individual-catch-guards'
MARKERS = {'BEFORE_MISSING_ENDCATCH', 'AFTER_TRY',
           'MISSING_CLOSER_CATCH_BODY', 'AFTER_BODY_WITHOUT_CLOSER'}
EXPECT = ['BEFORE_MISSING_ENDCATCH', 'MISSING_CLOSER_CATCH_BODY', 'AFTER_BODY_WITHOUT_CLOSER']
WARNING = '警告Lv2:CASE.ERB:6行目:CATCHに対応するENDCATCHが見つかりません'


def observed(lines):
    return ([line for line in lines if line in MARKERS],
            [line for line in lines if line.startswith('警告') and 'ENDCATCH' in line])


class IndividualCatchGuards(unittest.TestCase):
    def test_each_named_missing_endcatch_form(self):
        manifest = json.loads((FIXTURES / 'manifest.json').read_bytes())
        self.assertEqual({row['command'] for row in manifest['cases'].values()},
                         {'TRYCCALLFORM', 'TRYCJUMP', 'TRYCJUMPFORM'})

        def asset(pin):
            data = (FIXTURES / 'objects' / pin).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), pin)
            return data

        archive = getattr(pyemuera.__loader__, 'archive', None)
        if archive:
            launcher = ['-I', str(archive)]
        else:
            script = Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
            launcher = ['-E', '-s', str(script)]
        for cid, case in manifest['cases'].items():
            with self.subTest(case=cid), TemporaryDirectory(prefix='pyemuera-guard-') as temporary:
                root = Path(temporary)
                (root / 'CSV').mkdir()
                objective = asset(case['native_log_sha256']).decode('utf-16').splitlines()
                expected = observed(objective)
                self.assertEqual(expected, (EXPECT, [WARNING]))
                for filename, pin in case['inputs'].items():
                    dest = root / filename
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    raw = asset(pin)
                    if filename == 'ERB/CASE.ERB':
                        self.assertIn((case['command'] + ' MISSING_INNER').encode('ascii'), raw)
                    dest.write_bytes(raw)
                run = subprocess.run([sys.executable, '-B', '-X', 'utf8', *launcher, '--debug', '--no-wait', '.'],
                                     cwd=root, input=b'', capture_output=True, timeout=20)
                self.assertEqual(run.returncode, 0, run.stderr)
                stdout = run.stdout.decode('utf-8').splitlines()
                self.assertEqual(observed(stdout), expected)
                history = (root / '.pyemuera/logs/emuera.log').read_bytes().decode('utf-16').splitlines()
                self.assertEqual(observed(history)[0], expected[0])
