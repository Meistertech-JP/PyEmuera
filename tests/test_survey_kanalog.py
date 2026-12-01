"""Replay the KANALOG01/02 survey fixtures against the selected PyEmuera pyz."""

import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "survey-kanalog"
EXPECTED_CASE_IDS = {"KANALOG01", "KANALOG02"}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected_pyz():
    archive = getattr(pyemuera.__loader__, "archive", None)
    if archive:
        return Path(archive).resolve()
    return (ROOT / "PyEmuera.pyz").resolve()


class KanalogSurvey(unittest.TestCase):
    def checked_bytes(self, member, digest):
        data = (FIXTURES / member).read_bytes()
        self.assertEqual(sha256(data), digest, member)
        return data

    def run_cli(self, pyz, case, source, config, stdin):
        with tempfile.TemporaryDirectory(prefix="pyemuera-survey-kanalog-") as temporary:
            game = Path(temporary)
            (game / "ERB").mkdir()
            (game / "CSV").mkdir()
            (game / "ERB" / f"{case['case_id']}.ERB").write_bytes(source)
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
                input=stdin,
                capture_output=True,
                timeout=45,
                check=False,
            )
            log_dir = game / ".pyemuera" / "logs"
            game_log = log_dir / "emuera.log"
            self.assertTrue(game_log.is_file(), result.stderr.decode("utf-8", errors="replace"))
            output_logs = sorted(log_dir.glob("output-*.txt"))
            return result, game_log.read_bytes(), [path.read_bytes() for path in output_logs]

    def test_kanalog01_02_match_native_pre_outputlog_logs(self):
        manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
        manifest_text = manifest_bytes.decode("utf-8")
        manifest = json.loads(manifest_text)
        self.assertEqual(manifest["schema"], "pyemuera-survey-kanalog-v1")
        self.assertEqual(manifest["case_count"], 2)
        self.assertEqual(manifest["replay"]["test_id"], self.id())
        self.assertEqual(manifest["replay"]["stdin"], "0\n")
        self.assertNotRegex(manifest_text, r"(?i)[A-Z]:[\\/]")

        expected_files = manifest["files"]
        actual_files = {
            path.relative_to(FIXTURES).as_posix()
            for path in FIXTURES.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        self.assertEqual(actual_files, set(expected_files))
        for member, metadata in expected_files.items():
            self.assertFalse(PurePosixPath(member).is_absolute(), member)
            windows_path = PureWindowsPath(member)
            self.assertFalse(windows_path.drive or windows_path.root, member)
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
            paired_by_case.setdefault(row["case"], {})[row["engine"]] = row
        self.assertEqual(set(paired_by_case), EXPECTED_CASE_IDS)

        config = self.checked_bytes(
            manifest["config"]["member"], manifest["config"]["sha256"]
        )
        stdin = manifest["replay"]["stdin"].encode("utf-8")
        pyz = selected_pyz()
        self.assertTrue(pyz.is_file(), pyz)
        cases = manifest["cases"]
        self.assertEqual({case["case_id"] for case in cases}, EXPECTED_CASE_IDS)

        for case in cases:
            with self.subTest(case_id=case["case_id"]):
                fixture = self.checked_bytes(case["fixture"]["member"], case["fixture"]["sha256"])
                self.assertEqual(case["config_sha256"], manifest["config"]["sha256"])

                native_runs = case["native_runs"]
                self.assertEqual(len(native_runs), 1)
                native_logs = [
                    self.checked_bytes(run["member"], run["sha256"])
                    for run in native_runs
                ]
                self.assertEqual(sha256(native_logs[0]), case["native_log_sha256"])
                native_lines = native_logs[0].decode("utf-16").splitlines()
                self.assertEqual(native_lines, case["pre_outputlog_logical_lines"])
                self.assertNotIn(case["after_marker"], native_lines)
                self.assertFalse(case["after_in_native_original_log"])

                script_lines = fixture.decode("cp932").splitlines()
                outputlog_positions = [
                    index
                    for index, line in enumerate(script_lines, start=1)
                    if line.strip().upper() == "OUTPUTLOG"
                ]
                self.assertEqual(outputlog_positions, [case["outputlog"]["erb_line"]])
                self.assertEqual(
                    script_lines[outputlog_positions[0]],
                    f"PRINTL {case['after_marker']}",
                )

                paired_rows = paired_by_case[case["case_id"]]
                self.assertEqual(set(paired_rows), {"public", "candidate"})
                self.assertEqual(paired_rows["public"]["native"], native_lines)
                self.assertEqual(paired_rows["candidate"]["native"], native_lines)
                self.assertEqual(paired_rows["candidate"]["fixture_sha256"], case["fixture"]["sha256"])
                self.assertEqual(paired_rows["public"]["fixture_sha256"], case["fixture"]["sha256"])
                self.assertEqual(paired_rows["candidate"]["config_sha256"], manifest["config"]["sha256"])
                self.assertEqual(paired_rows["public"]["config_sha256"], manifest["config"]["sha256"])

                for engine in ("public", "candidate"):
                    evidence = case[f"{engine}_engine_log"]
                    engine_log = self.checked_bytes(evidence["member"], evidence["sha256"])
                    engine_lines = engine_log.decode("utf-16").splitlines()
                    self.assertEqual(engine_lines, paired_rows[engine]["actual"])
                    self.assertEqual(paired_rows[engine]["native_log_sha256"], case["native_log_sha256"])

                self.assertFalse(paired_rows["public"]["matches_native"])
                self.assertTrue(paired_rows["candidate"]["matches_native"])
                self.assertNotEqual(
                    case["public_engine_log"]["sha256"], case["native_log_sha256"]
                )
                self.assertEqual(
                    case["candidate_engine_log"]["sha256"], case["native_log_sha256"]
                )

                independent = case["independent_replay_log"]
                independent_log = self.checked_bytes(independent["member"], independent["sha256"])
                self.assertEqual(independent_log, self.checked_bytes(
                    case["public_engine_log"]["member"],
                    case["public_engine_log"]["sha256"],
                ))

                result, game_log, output_logs = self.run_cli(pyz, case, fixture, config, stdin)
                self.assertEqual(
                    result.returncode,
                    0,
                    result.stderr.decode("utf-8", errors="replace"),
                )
                stdout_lines = result.stdout.decode("utf-8", errors="replace").splitlines()
                self.assertIn(case["after_marker"], stdout_lines)
                game_log_lines = game_log.decode("utf-16").splitlines()
                self.assertEqual(game_log_lines[:len(native_lines)], native_lines)
                self.assertEqual(len(output_logs), 1)
                snapshot_lines = output_logs[0].decode("utf-8-sig").splitlines()
                self.assertEqual(
                    snapshot_lines[:len(native_lines)],
                    native_lines,
                )
                self.assertEqual(
                    snapshot_lines[len(native_lines)],
                    case["outputlog"]["footer_line"],
                )
                self.assertFalse(case["outputlog"]["after_in_snapshot"])
                self.assertNotIn(case["after_marker"], snapshot_lines)


if __name__ == "__main__":
    unittest.main()
