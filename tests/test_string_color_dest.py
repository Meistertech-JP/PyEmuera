"""Live six-case STRING_COLOR_DEST regression against a built zipapp."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import pyemuera

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "string_color_dest"
LEDGER = json.loads((FIXTURES / "ledger.json").read_text(encoding="utf-8"))
INVENTORY = json.loads((FIXTURES / "run_inventory.json").read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StringColorDestinationRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive = getattr(pyemuera.__loader__, "archive", None)
        cls.loader_archive = Path(archive).resolve() if archive else ROOT / "PyEmuera.pyz"

    def test_fixture_hashes_and_exact_native_messages(self):
        for relative, expected_hash in LEDGER["fixture_files"].items():
            path = FIXTURES / relative
            with self.subTest(file=relative):
                self.assertEqual(sha256(path), expected_hash)
        for case in LEDGER["cases"]:
            with self.subTest(case=case["name"]):
                for relative, expected_hash in case["fixture_hashes"].items():
                    self.assertEqual(
                        sha256(FIXTURES / case["name"] / relative), expected_hash
                    )
                observations = case["native_primary"]
                self.assertEqual(len(observations), 2)
                for observation in observations:
                    native_log = FIXTURES / observation["raw_file"]
                    self.assertEqual(sha256(native_log), observation["raw_sha256"])
                expected = case["native_primary_diagnostic"]
                raw_log = FIXTURES / observations[0]["raw_file"]
                decoded = raw_log.read_bytes().decode("utf-16")
                actual = next(
                    line for line in decoded.splitlines()
                    if line.startswith("エラー内容：")
                )
                self.assertEqual(actual, expected["message"])
                self.assertEqual(sha256(raw_log), expected["native_log_sha256"])
                self.assertTrue(all(
                    item["primary_after_fatal_storage"] == "UNOBSERVED"
                    for item in case["primary_observations"]
                ))

    def test_six_cases_match_native_using_the_loader_archive(self):
        self.assertEqual(len(LEDGER["cases"]), 6)
        for case in LEDGER["cases"]:
            with self.subTest(case=case["name"]), tempfile.TemporaryDirectory() as temp:
                game = Path(temp) / case["name"]
                shutil.copytree(FIXTURES / case["name"], game)
                result = subprocess.run(
                    [sys.executable, "-X", "utf8", str(self.loader_archive), str(game)],
                    input=b"",
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                stdout = result.stdout.decode("utf-8").splitlines()
                stderr = result.stderr.decode("utf-8").splitlines()
                markers = [line for line in stdout if line.startswith(
                    ("BEGIN ", "BEFORE ", "TRACE ", "AFTER ", "FOLLOW ", "STATE ")
                )]
                self.assertEqual(markers, case["native_primary"][0]["markers"])
                expected = case["live_pyz_diagnostic"]
                self.assertEqual(expected["message"], case["native_primary_diagnostic"]["message"].removeprefix("エラー内容："))
                exact_diagnostic = (
                    f"{expected['file']}:{expected['line']}: "
                    f"{expected['code']}: {expected['message']}"
                )
                self.assertIn(exact_diagnostic, stderr)
                self.assertTrue(any(
                    line.strip() == f"at @SYSTEM_TITLE ERB/MAIN.ERB:{expected['line']}"
                    for line in stderr
                ), stderr)
                self.assertEqual(result.returncode, 1)

    def test_historical_run_and_package_inventories_are_complete(self):
        self.assertEqual(len(INVENTORY["runs"]), 12)
        grouped = {}
        for run in INVENTORY["runs"]:
            grouped.setdefault(run["case"], []).append(run)
        self.assertEqual(set(grouped), {case["name"] for case in LEDGER["cases"]})
        for case, runs in grouped.items():
            with self.subTest(case=case):
                self.assertEqual(len(runs), 2)
                self.assertEqual({run["version"] for run in runs}, {"3.0.0", "3.1.0"})
        for package in INVENTORY["packages"] + [INVENTORY["verified_candidate_pyz"]]:
            self.assertTrue(package["files"])
            self.assertEqual(len(package["files"]), len(set(package["files"])))
            self.assertEqual(len(package["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
