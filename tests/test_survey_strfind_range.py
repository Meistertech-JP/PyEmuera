"""Replay the four STRFIND range cases against the selected PyEmuera pyz."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "survey-strfind-range"
EXPECTED_CASE_IDS = {
    "SEARCHRANGE_FNEG",
    "SEARCHRANGE_FOVER",
    "SEARCHRANGE_UNEG",
    "SEARCHRANGE_UOVER",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected_pyz():
    archive = getattr(pyemuera.__loader__, "archive", None)
    if archive:
        return Path(archive).resolve()
    return (ROOT / "PyEmuera.pyz").resolve()


class StrfindRangeSurvey(unittest.TestCase):
    def checked_bytes(self, member, digest):
        data = (FIXTURES / member).read_bytes()
        self.assertEqual(sha256(data), digest, member)
        return data

    def run_cli(self, pyz, source, config):
        with tempfile.TemporaryDirectory(prefix="pyemuera-strfind-range-") as temporary:
            game = Path(temporary)
            (game / "ERB").mkdir()
            (game / "CSV").mkdir()
            (game / "ERB" / "SEARCHBOUND01.ERB").write_bytes(source)
            (game / "emuera.config").write_bytes(config)
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-X",
                    "utf8",
                    "-B",
                    str(pyz),
                    ".",
                    "--no-wait",
                ],
                cwd=game,
                input=b"",
                capture_output=True,
                timeout=45,
                check=False,
            )
            game_log = game / ".pyemuera" / "logs" / "emuera.log"
            self.assertTrue(
                game_log.is_file(), result.stderr.decode("utf-8", errors="replace")
            )
            return result, game_log.read_bytes()

    def test_four_cases_match_both_native_runs_through_the_selected_pyz(self):
        manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        self.assertEqual(manifest["case_count"], 4)
        self.assertEqual(len(manifest["cases"]), 4)
        self.assertEqual(
            {case["case_id"] for case in manifest["cases"]}, EXPECTED_CASE_IDS
        )
        self.assertEqual(
            manifest["native_observations"]["natural_exit_observed"], False
        )

        expected_files = manifest["files"]
        actual_files = {
            path.relative_to(FIXTURES).as_posix()
            for path in FIXTURES.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        self.assertEqual(actual_files, set(expected_files))
        for member, metadata in expected_files.items():
            data = (FIXTURES / member).read_bytes()
            self.assertEqual(len(data), metadata["size"], member)
            self.assertEqual(sha256(data), metadata["sha256"], member)

        paired = json.loads(
            self.checked_bytes(
                manifest["paired_evidence"]["member"],
                manifest["paired_evidence"]["sha256"],
            ).decode("utf-8")
        )
        paired_by_case = {}
        for row in paired:
            paired_by_case.setdefault(row["case"], []).append(row)
        self.assertEqual(
            set(paired_by_case), {case["case_key"] for case in manifest["cases"]}
        )

        config = self.checked_bytes(
            manifest["config"]["member"], manifest["config"]["sha256"]
        )
        pyz = selected_pyz()
        self.assertTrue(pyz.is_file(), pyz)

        for case in manifest["cases"]:
            with self.subTest(case_id=case["case_id"]):
                comparison = json.loads(
                    self.checked_bytes(
                        case["comparison"]["member"],
                        case["comparison"]["sha256"],
                    ).decode("utf-8")
                )
                self.assertEqual(comparison["case_id"], case["case_id"])
                self.assertEqual(comparison["target"]["name"], case["function"])

                source = self.checked_bytes(
                    case["fixture"]["member"], case["fixture"]["sha256"]
                )
                self.assertEqual(
                    case["fixture"]["sha256"], comparison["fixture_sha256"]
                )

                native_runs = case["native_runs"]
                self.assertEqual(len(native_runs), 2)
                native_logs = [
                    self.checked_bytes(run["member"], run["sha256"])
                    for run in native_runs
                ]
                self.assertEqual(native_logs[0], native_logs[1])
                self.assertEqual(sha256(native_logs[0]), case["native_log_sha256"])
                self.assertEqual(
                    comparison["native_log_sha256s"],
                    [case["native_log_sha256"], case["native_log_sha256"]],
                )

                native_text = native_logs[0].decode("utf-16")
                native_lines = native_text.splitlines()
                self.assertEqual(native_text, comparison["native_result"])
                rows = paired_by_case[case["case_key"]]
                self.assertEqual(len(rows), 2)
                self.assertEqual({row["engine"] for row in rows}, {"public", "candidate"})
                for row in rows:
                    self.assertEqual(row["fixture_sha256"], case["fixture"]["sha256"])
                    self.assertEqual(row["native_sha256"], case["native_log_sha256"])
                    self.assertEqual(row["native"], native_lines)

                candidate = next(row for row in rows if row["engine"] == "candidate")
                self.assertTrue(candidate["matches_native"])
                self.assertEqual(candidate["actual"], native_lines)
                self.assertEqual(candidate["exit"], 0)

                result, game_log = self.run_cli(pyz, source, config)
                self.assertEqual(result.returncode, candidate["exit"],
                                 result.stderr.decode("utf-8", errors="replace"))
                self.assertEqual(game_log, native_logs[0])
                self.assertEqual(sha256(game_log), case["native_log_sha256"])


if __name__ == "__main__":
    unittest.main()
