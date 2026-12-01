"""Release regressions for the 40 recorded CSVNUM native contracts."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = ROOT / "tests" / "fixtures" / "csvnum-native-contract"
IMPORT_INDEX_PATH = ROOT / "dev" / "SURVEY_REGRESSION_IMPORT.json"
IMPORT_INDEX = json.loads(IMPORT_INDEX_PATH.read_text(encoding="utf-8"))
CASE_MAP_PATH = FIXTURE_ROOT / "case-map.json"
CASE_MAP = json.loads(CASE_MAP_PATH.read_text(encoding="utf-8"))


def selected_engine_archive() -> Path:
    for parent in Path(pyemuera.__file__).parents:
        if parent.suffix.lower() == ".pyz" and parent.is_file():
            return parent.resolve()
    return (ROOT / "PyEmuera.pyz").resolve()


def normalize_terminal_newlines(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


ENGINE = selected_engine_archive()


class CsvnumNativeContractTests(unittest.TestCase):
    def test_fixture_manifest_and_regression_index_hashes(self):
        group = IMPORT_INDEX["groups"]["csvnum-native-contract"]
        manifest_path = ROOT / group["manifest"]
        manifest_bytes = manifest_path.read_bytes()
        self.assertEqual(
            hashlib.sha256(manifest_bytes).hexdigest(), group["manifest_sha256"]
        )
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        self.assertEqual(manifest["file_count"], len(manifest["files"]))

        expected = {row["path"]: row for row in manifest["files"]}
        actual = {
            path.relative_to(FIXTURE_ROOT).as_posix()
            for path in FIXTURE_ROOT.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        self.assertEqual(actual, set(expected))
        for relative, row in expected.items():
            data = (FIXTURE_ROOT / relative).read_bytes()
            self.assertEqual(len(data), row["size"], relative)
            self.assertEqual(
                hashlib.sha256(data).hexdigest(), row["sha256"], relative
            )

        case_map_bytes = CASE_MAP_PATH.read_bytes()
        self.assertEqual(
            hashlib.sha256(case_map_bytes).hexdigest(), group["case_map_sha256"]
        )
        self.assertEqual(CASE_MAP["case_count"], 40)
        self.assertEqual(len(CASE_MAP["cases"]), 40)
        case_map_text = case_map_bytes.decode("utf-8")
        self.assertNotIn("F:\\", case_map_text)
        self.assertNotIn("C:\\", case_map_text)
        self.assertTrue(ENGINE.is_file(), ENGINE)

        status = json.loads(
            (ROOT / "dev" / "COMPATIBILITY_3_1_STATUS.json").read_bytes()
        )
        resolutions = {
            row["case_id"]: row["resolution"]
            for row in status["cases"]
            if row.get("regression_group") == "csvnum-native-contract"
        }
        self.assertEqual(set(resolutions), {row["case_id"] for row in CASE_MAP["cases"]})
        self.assertEqual(ROOT / group["case_map"], CASE_MAP_PATH)
        for index, case in enumerate(CASE_MAP["cases"]):
            case_id = case["case_id"]
            with self.subTest(case_id=case_id):
                pointer = f"/cases/{index}"
                entry = IMPORT_INDEX["cases"][case_id]
                self.assertEqual(entry["group"], "csvnum-native-contract")
                self.assertEqual(entry["pointer"], pointer)
                resolution = resolutions[case_id]
                self.assertEqual(resolution["condition_pointer"], pointer)
                self.assertEqual(resolution["test_manifest_pointer"], pointer)
                self.assertEqual(resolution["test_manifest_path"], group["case_map"])
                self.assertEqual(
                    resolution["test_manifest_sha256"], group["case_map_sha256"]
                )
                self.assertEqual(resolution["fixture_inventory_path"], group["manifest"])
                self.assertEqual(
                    resolution["fixture_inventory_sha256"], group["manifest_sha256"]
                )

    def test_all_cases_match_saved_native_contract(self):
        self.assertEqual(len(CASE_MAP["cases"]), 40)
        for case_ref in CASE_MAP["cases"]:
            with self.subTest(case_id=case_ref["case_id"]):
                self._assert_case(case_ref)
        self._assert_successful_cases()

    def _assert_successful_cases(self):
        group_name = "csvnum-success-contract"
        group = IMPORT_INDEX["groups"][group_name]
        self.assertEqual(group["test_id"], self.id())
        manifest_bytes = (ROOT / group["manifest"]).read_bytes()
        archive_path = ROOT / group["input_archive"]
        self.assertEqual(hashlib.sha256(manifest_bytes).hexdigest(), group["manifest_sha256"])
        self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), group["input_archive_sha256"])
        manifest = json.loads(manifest_bytes)
        self.assertEqual(manifest["input_archive_sha256"], group["input_archive_sha256"])
        self.assertEqual(manifest["survey_commit"], group["survey_revision_commit"])
        self.assertEqual(manifest["survey_zip_sha256"], group["source_archive_sha256"])
        cases = manifest["cases"]
        self.assertEqual(len(cases), group["case_count"])
        self.assertEqual(len(cases), 5)
        accepted_inputs = {"ERB/MAIN.ERB", "csv/CHARA10.CSV", "csv/CHARA30.CSV", "emuera.config"}
        prefixes = ("BEFORE_", "HELPER_", "AFTER_", "DONE_")
        with ZipFile(archive_path) as archive:
            expected_members = {f"{case['case_id']}/{relative}" for case in cases for relative in case["input_sha256"]}
            self.assertEqual(sorted(archive.namelist()), sorted(expected_members))
            for index, case in enumerate(cases):
                case_id = case["case_id"]
                with self.subTest(case_id=case_id):
                    self.assertEqual(IMPORT_INDEX["cases"][case_id], {"group": group_name, "pointer": f"/cases/{index}"})
                    self.assertTrue(case["native_log_sha256"])
                    self.assertTrue(case["requirement_ids"])
                    with tempfile.TemporaryDirectory(prefix="pyemuera-csvnum-success-") as temp:
                        variant = Path(temp)
                        for relative, expected_hash in case["input_sha256"].items():
                            self.assertIn(relative, accepted_inputs)
                            data = archive.read(f"{case_id}/{relative}")
                            self.assertEqual(hashlib.sha256(data).hexdigest(), expected_hash)
                            destination = variant / relative
                            destination.parent.mkdir(parents=True, exist_ok=True)
                            destination.write_bytes(data)
                        flags = ["--debug"] if case["debug"] else []
                        result = subprocess.run(
                            [sys.executable, "-I", "-X", "utf8", "-B", str(ENGINE), *flags,
                             ".", "--no-wait", "--renderer", "stream", "--layout", "raw"],
                            cwd=variant, input=b"", capture_output=True, timeout=120, check=False,
                        )
                    self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
                    markers = [line for line in result.stdout.decode("utf-8").splitlines()
                               if line.startswith(prefixes)]
                    self.assertEqual(markers, case["native_markers"])

    def _assert_case(self, case_ref):
        case_path = FIXTURE_ROOT / case_ref["case_file"]
        case = json.loads(case_path.read_text(encoding="utf-8"))
        self.assertEqual(case["case_id"], case_ref["case_id"])
        self.assertEqual(case["historical_verdict"], "different_scoped")

        case_root = case_path.parent
        variant_source = case_root / "variant"
        for relative, expected_hash in case["input_sha256"].items():
            actual_hash = hashlib.sha256(
                (variant_source / relative).read_bytes()
            ).hexdigest()
            self.assertEqual(actual_hash, expected_hash, relative)

        expected_stdout = (case_root / "expected" / "public.stdout.txt").read_bytes()
        self.assertEqual(
            hashlib.sha256(expected_stdout).hexdigest(),
            case["expected_public_stdout_sha256"],
        )

        with tempfile.TemporaryDirectory(prefix="pyemuera-csvnum-") as temp:
            variant = Path(temp) / "variant"
            shutil.copytree(variant_source, variant)
            environment = os.environ.copy()
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            environment["PYTHONUTF8"] = "1"
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-X",
                    "utf8",
                    "-B",
                    str(ENGINE),
                    str(variant),
                    "--no-wait",
                    "--color",
                    "never",
                    "--renderer",
                    "stream",
                    "--layout",
                    "raw",
                ],
                cwd=variant,
                capture_output=True,
                timeout=120,
                env=environment,
                check=False,
            )

        stdout = result.stdout.decode("utf-8")
        stderr = result.stderr.decode("utf-8")
        self.assertEqual(result.returncode, case["expected_returncode"], stderr)
        self.assertEqual(
            normalize_terminal_newlines(result.stdout),
            normalize_terminal_newlines(expected_stdout),
        )
        if os.name == "nt":
            self.assertEqual(result.stdout, expected_stdout)

        cursor = 0
        for marker in case["stdout_markers"]:
            position = stdout.find(marker, cursor)
            self.assertGreaterEqual(position, 0, f"Missing or reordered {marker!r}")
            cursor = position + len(marker)
        for marker in case["stdout_must_not_emit"]:
            self.assertNotIn(marker, stdout)

        self.assertIn(f"ERB/MAIN.ERB:{case['native_stop_line']}:", stderr)
        self.assertIn(case["native_diagnostic"], stderr)
        self.assertEqual(
            len(case["native_warning_lines"]),
            len(case["native_warning_source_lines"]),
        )
        lines = stderr.splitlines()
        prefix = "[PyEmuera warning] "
        warnings = [
            (line.removeprefix(prefix), lines[i + 1] if i + 1 < len(lines) else None)
            for i, line in enumerate(lines) if line.startswith(prefix)
        ]
        self.assertEqual(warnings, list(zip(
            case["native_warning_lines"], case["native_warning_source_lines"]
        )))


if __name__ == "__main__":
    unittest.main()
