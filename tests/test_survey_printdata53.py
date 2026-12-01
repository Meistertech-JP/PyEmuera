"""Replay the PRINTDATA survey cases against the selected test pyz."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ARCHIVE = ROOT / 'tests/fixtures/printdata53.zip'
CASE_INDEX_PATH = ROOT / 'tests/fixtures/printdata53-case-index.json'
FIXTURE_ARCHIVE_SHA256 = '32981f83bf190cd6502a570aa38dba0e663c0dd111de6aa48f197313de7fbae3'
CASE_INDEX_SHA256 = '5fec62eff882383f4078d7c1f9a53b489e674b6accbb3a8b6d566d4c99b9b932'
SOURCE_SURVEY_ARCHIVE_SHA256 = '50d3f67a817a02dc9d35ac7ca42f6f5a57767f35e5010fe3cf2e80c09c9c0cd1'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected_pyz():
    origin = str(pyemuera.__file__).replace('\\', '/')
    marker = '.pyz/'
    if marker in origin:
        return Path(origin.split(marker, 1)[0] + '.pyz').resolve()
    return (ROOT / 'PyEmuera.pyz').resolve()


class PrintdataSurvey53(unittest.TestCase):
    def test_53_survey_cases_match_markers_diagnostics_and_stop_lines(self):
        archive_bytes = FIXTURE_ARCHIVE.read_bytes()
        self.assertEqual(sha256(archive_bytes), FIXTURE_ARCHIVE_SHA256)
        case_index_bytes = CASE_INDEX_PATH.read_bytes()
        self.assertEqual(sha256(case_index_bytes), CASE_INDEX_SHA256)
        pyz = selected_pyz()
        self.assertTrue(pyz.is_file(), pyz)

        with tempfile.TemporaryDirectory(prefix='pyemuera-printdata53-') as temporary:
            data_root = Path(temporary)
            with zipfile.ZipFile(FIXTURE_ARCHIVE) as archive:
                self.assertIsNone(archive.testzip())
                manifest = json.loads(archive.read('MANIFEST.json'))
                self.assertEqual(set(archive.namelist()) - {'MANIFEST.json'}, set(manifest['members']))
                for name, expected in manifest['members'].items():
                    payload = archive.read(name)
                    self.assertEqual(len(payload), expected['size'], name)
                    self.assertEqual(sha256(payload), expected['sha256'], name)

                archive.extractall(data_root)

            index = json.loads(case_index_bytes)
            cases = index['cases']
            self.assertEqual(index['case_count'], 53)
            self.assertEqual(index['historical_1071_matches'], 34)
            self.assertEqual(index['new_survey_cases'], 19)
            self.assertEqual(index['source_archive']['sha256'], SOURCE_SURVEY_ARCHIVE_SHA256)
            self.assertEqual(index['fixture_archive_sha256'], FIXTURE_ARCHIVE_SHA256)
            self.assertEqual(index['test_id'], self.id())
            self.assertEqual(index['exact_duplicate_release_test_ids'], [])
            self.assertEqual(index['compatibility_resolution_counts'], {
                'fixed': 22,
                'baseline_matching_scoped': 9,
                'presentation_difference_retained': 3,
                'new_to_1071': 19,
            })
            self.assertEqual(len({case['survey_case_id'] for case in cases}), 53)
            self.assertEqual(len({case['case_id'] for case in cases}), 53)
            self.assertEqual(sum(case['historical_1071_case_id'] is not None for case in cases), 34)

            historical_status = json.loads(
                (ROOT / 'dev/COMPATIBILITY_3_1_STATUS.json').read_text(encoding='utf-8')
            )
            historical_cases = {row['case_id']: row for row in historical_status['cases']}
            self.assertEqual(historical_status['historical_cases'], 1071)
            import_index = json.loads((ROOT / 'dev/SURVEY_REGRESSION_IMPORT.json').read_bytes())
            for position, case in enumerate(cases):
                self.assertEqual(import_index['cases'][case['survey_case_id']],
                                 {'group': 'printdata-53', 'pointer': f'/cases/{position}'})
                historical_case_id = case['historical_1071_case_id']
                if historical_case_id is None:
                    self.assertNotIn(case['survey_case_id'], historical_cases)
                    continue
                row = historical_cases.get(historical_case_id)
                self.assertIsNotNone(row, historical_case_id)
                self.assertEqual(row['case_regression'], 'imported', historical_case_id)
                self.assertEqual(row['regression_group'], 'printdata-53', historical_case_id)
                self.assertEqual(row['resolution']['status'], case['compatibility_resolution'], historical_case_id)
                self.assertEqual(row['resolution']['after_error_code'], case['expected_error_code'])
                self.assertEqual(row['resolution']['after_diagnostic_body'], case['native_error_body'])
                self.assertEqual(row['resolution']['after_stop_line'], case['native_stop_line'])

            scope = json.loads(
                (ROOT / 'tests/fixtures/public_suite/test-scope-native56-v2.json')
                .read_text(encoding='utf-8')
            )
            self.assertIn(self.id(), scope['release_ids'])

            replay_rows = []
            for case in cases:
                case_id = case['case_id']
                with self.subTest(case_id=case_id):
                    main = data_root / case['fixture_main_member']
                    config = data_root / case['fixture_config_member']
                    self.assertEqual(sha256(main.read_bytes()), case['fixture_main_sha256'])
                    self.assertEqual(sha256(config.read_bytes()), case['fixture_config_sha256'])

                    with tempfile.TemporaryDirectory(prefix='pyemuera-printdata53-case-') as case_temp:
                        case_root = Path(case_temp)
                        game = case_root / 'game'
                        (game / 'ERB').mkdir(parents=True)
                        (game / 'CSV').mkdir()
                        shutil.copyfile(main, game / 'ERB/MAIN.ERB')
                        shutil.copyfile(config, game / 'emuera.config')

                        command = [sys.executable, '-B', str(pyz), '.']
                        if case['wait_after_target']:
                            inputs = case_root / 'one-enter.txt'
                            inputs.write_bytes(b'\r\n')
                            command.extend(['--inputs', str(inputs)])
                        environment = os.environ.copy()
                        environment['PYTHONUTF8'] = '1'
                        environment['PYTHONNOUSERSITE'] = '1'
                        result = subprocess.run(
                            command,
                            cwd=game,
                            env=environment,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            timeout=45,
                            check=False,
                        )

                    stdout = result.stdout.decode('utf-8', errors='replace')
                    stderr = result.stderr.decode('utf-8', errors='replace')
                    for marker, expected in case['native_markers'].items():
                        token = f'{marker} {case_id}'
                        if expected:
                            self.assertIn(token, stdout)
                        else:
                            self.assertNotIn(token, stdout)
                    cursor = 0
                    for line in case['critical_native_lines']:
                        position = stdout.find(line, cursor)
                        self.assertGreaterEqual(position, 0, line)
                        cursor = position + len(line)

                    if case['expected_error_code'] is None:
                        self.assertTrue(case['native_phase']['AFTER'])
                        self.assertEqual(result.returncode, 0, stderr)
                        self.assertIsNone(case['native_error_body'])
                    else:
                        self.assertFalse(case['native_phase']['AFTER'])
                        self.assertEqual(result.returncode, 1, stderr)
                        self.assertIn(
                            f"{case['expected_error_code']}: {case['native_error_body']}",
                            stderr,
                        )
                        location = re.compile(
                            rf'(?:^|[/\\])MAIN\.ERB:{case["native_stop_line"]}: '
                            rf'{case["expected_error_code"]}:',
                            re.MULTILINE,
                        )
                        self.assertRegex(stderr, location)

                    replay_rows.append({
                        'survey_case_id': case['survey_case_id'],
                        'case_id': case_id,
                        'historical_1071_case_id': case['historical_1071_case_id'],
                        'compatibility_resolution': case['compatibility_resolution'],
                        'native_phase': case['native_phase'],
                        'native_markers': case['native_markers'],
                        'critical_native_lines_checked': len(case['critical_native_lines']),
                        'expected_error_code': case['expected_error_code'],
                        'expected_diagnostic_body': case['native_error_body'],
                        'native_stop_line': case['native_stop_line'],
                        'observed_returncode': result.returncode,
                        'stdout_sha256': sha256(result.stdout),
                        'stderr_sha256': sha256(result.stderr),
                        'outcome': 'PASS',
                    })

            self.assertEqual(len(replay_rows), 53)
            report_name = os.environ.get('PYEMUERA_PRINTDATA53_REPORT')
            if report_name:
                report_path = Path(report_name).resolve()
                self.assertFalse(report_path.is_relative_to(ROOT), report_path)
                self.assertFalse(report_path.exists(), f'refusing to overwrite {report_path}')
                report_path.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    'schema': 'pyemuera-printdata53-pyz-replay-v1',
                    'commit': os.environ.get('PYEMUERA_PRINTDATA53_COMMIT'),
                    'pyz_sha256': sha256(pyz.read_bytes()),
                    'fixture_archive_sha256': FIXTURE_ARCHIVE_SHA256,
                    'case_count': len(replay_rows),
                    'historical_1071_matches': 34,
                    'new_survey_cases': 19,
                    'compatibility_resolution_counts': index['compatibility_resolution_counts'],
                    'outcome_counts': {'PASS': len(replay_rows), 'FAIL': 0},
                    'cases': replay_rows,
                }
                with report_path.open('x', encoding='utf-8', newline='\n') as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2)
                    stream.write('\n')


if __name__ == '__main__':
    unittest.main()
