"""Replay recorded MONEYSTR format faults through the selected CLI engine."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyMoneyFormat(unittest.TestCase):
    def test_helper_order_and_format_fault(self):
        fixtures = Path(__file__).parent / 'fixtures'
        directory = fixtures / 'survey-money-format'
        manifest = json.loads((directory / 'manifest.json').read_bytes())
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = archive or Path(pyemuera.__file__).resolve().parents[1] / 'run_pyemuera.py'
        for case in manifest['cases']:
            with self.subTest(case=case['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                inputs = {target: directory / path for target, path in case['fixture'].items()}
                inputs['emuera.config'] = fixtures / manifest['config']
                for target, source in inputs.items():
                    body = source.read_bytes()
                    self.assertEqual(hashlib.sha256(body).hexdigest(), case['input_sha256'][target])
                    output = game / target
                    output.parent.mkdir(exist_ok=True)
                    output.write_bytes(body)
                run = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '.'],
                                     cwd=game, input=b'', capture_output=True, timeout=30)
                lines = run.stdout.decode('utf-8').splitlines()
                self.assertEqual(run.returncode, 1)
                self.assertIn('CONFIG LABEL=[CR]', lines)
                start = lines.index('BEFORE ' + case['case_id'].split('_')[-1])
                self.assertEqual([s for s in lines if s.startswith('ARG ')], case['trace'])
                self.assertEqual(lines[start:][-2:], case['trace'])
                self.assertFalse(any(s.startswith(('AFTER ', 'DONE ')) for s in lines))
                err = run.stderr.decode('utf-8').splitlines()
                location = f"ERB/MAIN.ERB:{case['stop_line']}"
                self.assertEqual(err[-2:], [f"{location}: E_ARGUMENT: {case['diagnostic']}",
                                            f"  at @SYSTEM_TITLE {location}"])
                # The saved 3.0.0 console streams use CP932 and Windows line endings.
                # Reconstruct their old padding only for the verified OUTPUTLOG notice.
                notice = '※※※ログファイルをemuera.logに出力しました※※※'
                archived_notice = '※ ※ ※ ログファイルをemuera.logに出力しました※ ※ ※ '
                self.assertEqual(lines.count(notice), 2)
                for stream, key in ((run.stdout, 'public_stdout'), (run.stderr, 'public_stderr')):
                    text = stream.decode('utf-8').replace('\r\n', '\n')
                    if key == 'public_stdout':
                        text = '\n'.join(archived_notice if line == notice else line for line in text.split('\n'))
                    historical_bytes = text.replace('\n', '\r\n').encode('cp932')
                    self.assertEqual(hashlib.sha256(historical_bytes).hexdigest(), case[key])
