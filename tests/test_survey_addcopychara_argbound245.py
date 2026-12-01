"""Replay the six recorded ADDCOPYCHARA inputs against the selected engine."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/survey-addcopychara-argbound245"
MARKERS = ("BEGIN245 ", "BEFORE245 ", "AFTER245 ", "FIRST245 ", "LAST245 ", "DONE245")


class AddCopyCharaArgbound245(unittest.TestCase):
    def checked_bytes(self, member, digest):
        data = (FIXTURES / member).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), digest, member)
        return data

    def test_six_cases_match_native_observations(self):
        manifest = json.loads((FIXTURES / "manifest.json").read_bytes())
        config = self.checked_bytes("emuera.config", manifest["fixture_config_sha256"])
        historical = json.loads(self.checked_bytes(manifest["corrected_observations_member"],
                                                   manifest["corrected_observations_sha256"]))
        self.assertEqual(len(historical), 6)
        self.assertEqual(set(historical), {case["name"] for case in manifest["cases"]})
        archive = getattr(pyemuera.__loader__, "archive", None) or ROOT / "PyEmuera.pyz"
        for case in manifest["cases"]:
            name = case["name"]
            with self.subTest(case=case["case_id"]), TemporaryDirectory() as temp:
                log = self.checked_bytes(f"native/{name}.native-01.log", case["native_log_sha256"])
                second = self.checked_bytes(f"native/{name}.native-02.log", case["native02_log_sha256"])
                self.assertEqual(log, second)
                native = log.decode("utf-16").splitlines()
                markers = [line for line in native if line.startswith(MARKERS)]
                self.assertEqual(markers, case["critical_native_lines"])
                errors = [line.removeprefix("エラー内容：") for line in native if line.startswith("エラー内容：")]
                self.assertEqual(errors, [case["native_error_body"]] if case["expected_error_code"] else [])
                for stream in ("stdout", "stderr"):
                    data = self.checked_bytes(case[f"public_{stream}_member"], case[f"public_{stream}_sha256"])
                    self.assertEqual(data.decode("cp932").splitlines(), historical[name]["public"][stream])

                game = Path(temp)
                (game / "ERB").mkdir()
                (game / "CSV").mkdir()
                (game / "emuera.config").write_bytes(config)
                (game / "ERB/SEARCHBOUND01.ERB").write_bytes(
                    self.checked_bytes(case["fixture_main_member"], case["fixture_main_sha256"]))
                run = subprocess.run([sys.executable, "-I", "-X", "utf8", archive, ".", "--no-wait"],
                                     cwd=game, input=b"", capture_output=True, timeout=45)
                stdout = run.stdout.decode("utf-8").splitlines()
                stderr = run.stderr.decode("utf-8").splitlines()
                self.assertEqual([line for line in stdout if line.startswith(MARKERS)], markers)
                self.assertEqual(run.returncode, case["expected_cli_exit"], stderr)
                if errors:
                    line = case["native_stop_line"]
                    self.assertTrue(any(s.startswith(f"SEARCHBOUND01.ERBの{line}行目でエラー")
                                        for s in native))
                    self.assertIn(f"ERB/SEARCHBOUND01.ERB:{line}: {case['expected_error_code']}: {errors[0]}",
                                  stderr)
