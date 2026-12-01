from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-noskip'
CASE_IDS = (
    'NOSKIPU01',
    'NOSKIPC01',
    'NOSKIP_NESTED_REJECTION_20261115',
    'ENDNOSKIP_ORPHAN_20261115',
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class SurveyNoSkipTests(unittest.TestCase):
    def setUp(self):
        self.manifest_bytes = (FIXTURES / 'manifest.json').read_bytes()
        self.manifest = json.loads(self.manifest_bytes.decode('utf-8'))

    def test_manifest_registers_the_four_historical_cases_and_evidence(self):
        self.assertEqual(self.manifest['schema'], 'pyemuera-survey-noskip-v2')
        self.assertEqual(
            tuple(case['case_id'] for case in self.manifest['cases']),
            CASE_IDS,
        )
        self.assertEqual(self.manifest['case_count'], 4)

        for case in self.manifest['cases']:
            with self.subTest(case_id=case['case_id']):
                self.assertTrue(case['native_evidence'])
                self.assertTrue(all(item.get('sha256') for item in case['native_evidence']))
                for item in case['native_evidence']:
                    if 'fixture_path' in item:
                        data = (FIXTURES / item['fixture_path']).read_bytes()
                        self.assertEqual(sha256(data), item['sha256'])
                    if item['kind'] == 'native_log':
                        native_log = data.decode('utf-16')
                        self.assertIn(case['expected']['load_warning'], native_log)
                        reached_error = case['expected']['reached_error']
                        if reached_error is not None:
                            self.assertIn(
                                'エラー内容：' + reached_error['message'],
                                native_log,
                            )
                        marker_positions = [
                            native_log.index(marker)
                            for marker in case['expected']['ordered_markers']
                        ]
                        self.assertEqual(marker_positions, sorted(marker_positions))
                        if reached_error is not None:
                            error_position = native_log.index(
                                f"{reached_error['line']}行目でエラー"
                            )
                            self.assertLess(marker_positions[-1], error_position)

        bundle = (FIXTURES / self.manifest['native_inputs']['path']).read_bytes()
        self.assertEqual(sha256(bundle), self.manifest['native_inputs']['sha256'])
        with zipfile.ZipFile(FIXTURES / self.manifest['native_inputs']['path']) as archive:
            for member, digest in self.manifest['native_inputs']['members'].items():
                self.assertEqual(sha256(archive.read(member)), digest, member)

    def test_selected_pyz_replays_original_fixtures_and_reached_boundaries(self):
        archive = getattr(pyemuera.__loader__, 'archive', None)
        entry = Path(archive).resolve() if archive else ROOT / 'run_pyemuera.py'
        self.assertTrue(entry.is_file(), entry)
        bundle_path = FIXTURES / self.manifest['native_inputs']['path']

        for case in self.manifest['cases']:
            with self.subTest(case_id=case['case_id']):
                result, stdout, stderr = self.run_case(entry, bundle_path, case)
                self.assertEqual(result.returncode, case['expected']['returncode'], stderr)
                warning = case['expected']['load_warning']
                self.assertIn('BEFORE', stdout)
                if warning is not None:
                    self.assertIn(warning, stdout)
                    self.assertLess(stdout.index(warning), stdout.index('BEFORE'))
                    self.assertEqual(
                        [line for line in stdout.splitlines() if line.startswith('警告Lv2:')],
                        [warning],
                    )

                for marker in case['expected']['ordered_markers']:
                    self.assertIn(marker, stdout)
                for earlier, later in zip(
                    case['expected']['ordered_markers'],
                    case['expected']['ordered_markers'][1:],
                ):
                    self.assertLess(stdout.index(earlier), stdout.index(later))

                reached_error = case['expected']['reached_error']
                if reached_error is None:
                    self.assertNotIn('E_SYNTAX', stdout + stderr)
                    self.assertNotIn('エラー内容', stdout + stderr)
                    followup = case['native_wait_followup']
                    raw = (FIXTURES / followup['path']).read_bytes()
                    self.assertEqual(len(raw), followup['size'])
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), followup['sha256'])
                    native = raw.decode('utf-16').splitlines()
                    self.assertEqual(native[-1], '@OUTPUT')
                    self.assertEqual(case['input_lines'], [str(followup['operator_input'])])
                    self.assertEqual(result.returncode, followup['exit_code_after_gui_acknowledgement'])
                    self.assertEqual(stdout.splitlines(), [*native[:-1], str(followup['operator_input'])])
                else:
                    evidence = next(item for item in case['native_evidence'] if item['kind'] == 'native_log')
                    native = (FIXTURES / evidence['fixture_path']).read_text('utf-16').splitlines()
                    location = f"{case['filename']}の{reached_error['line']}行目でエラーが発生しました"
                    stop = next(i for i, line in enumerate(native) if line.startswith(location))
                    self.assertEqual(stdout.splitlines(), native[:stop])
                    self.assertEqual(native[stop + 2], 'エラー内容：' + reached_error['message'])
                    self.assertEqual(stderr.splitlines()[0],
                                     f"ERB/{case['filename']}:{reached_error['line']}: E_SYNTAX: {reached_error['message']}")

    def run_case(self, entry, bundle_path, case):
        with zipfile.ZipFile(bundle_path) as archive:
            source = archive.read(case['fixture_member'])
            config = archive.read('emuera.config')
        if followup := case.get('native_wait_followup'):
            self.assertEqual(hashlib.sha256(source).hexdigest(), followup['original_erb_sha256'])
            self.assertEqual(hashlib.sha256(config).hexdigest(), followup['original_config_sha256'])

        with tempfile.TemporaryDirectory(prefix='pyemuera-survey-noskip-') as temporary:
            game = Path(temporary)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB' / case['filename']).write_bytes(source)
            (game / 'emuera.config').write_bytes(config)

            command = [
                sys.executable,
                *(['-I'] if entry.suffix == '.pyz' else []),
                '-X',
                'utf8',
                '-B',
                str(entry),
                '.',
                '--entry',
                'SYSTEM_TITLE',
                '--no-wait',
            ]
            if case['input_lines']:
                input_path = game / 'survey-input.txt'
                input_path.write_text('\n'.join(case['input_lines']) + '\n', encoding='utf-8')
                command.extend(['--inputs', str(input_path)])

            result = subprocess.run(
                command,
                cwd=game,
                input=b'',
                capture_output=True,
                timeout=45,
                check=False,
            )
            return (
                result,
                result.stdout.decode('utf-8'),
                result.stderr.decode('utf-8'),
            )
