"""Replay the retained PRINT_RECT evaluation-order mismatch through the CLI."""

import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/survey-print-rect-order"


def windows_stream_sha256(data):
    # The frozen transcripts use Windows line endings.
    return hashlib.sha256(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")).hexdigest()


class SurveyPrintRectOrder(unittest.TestCase):
    def checked_bytes(self, member, digest):
        data = (FIXTURES / member).read_bytes()
        if member.endswith(".gz"):
            data = gzip.decompress(data)
        self.assertEqual(hashlib.sha256(data).hexdigest(), digest, member)
        return data

    def run_cli(self, source, config):
        with tempfile.TemporaryDirectory(prefix="print-rect-order-") as temporary:
            game = Path(temporary)
            (game / "ERB").mkdir()
            (game / "CSV").mkdir()
            (game / "ERB/SEARCHBOUND01.ERB").write_bytes(source)
            (game / "emuera.config").write_bytes(config)
            archive = getattr(pyemuera.__loader__, "archive", None) or ROOT / "PyEmuera.pyz"
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-X",
                    "utf8",
                    "-B",
                    str(archive),
                    ".",
                    "--no-wait",
                ],
                cwd=game,
                input=b"",
                capture_output=True,
                timeout=45,
            )
            return result

    def test_native_validates_each_rect_operand_before_evaluating_the_next(self):
        manifest = json.loads((FIXTURES / "manifest.json").read_bytes())
        config = self.checked_bytes(
            manifest["fixtures"]["config"], manifest["fixtures"]["config_sha256"]
        )
        original = self.checked_bytes(
            manifest["fixtures"]["full"], manifest["fixtures"]["full_sha256"]
        )
        minimal = self.checked_bytes(
            manifest["fixtures"]["minimal"], manifest["fixtures"]["minimal_sha256"]
        )
        skip = self.checked_bytes(
            manifest["fixtures"]["skip"], manifest["fixtures"]["skip_sha256"]
        )

        comparison_bytes = self.checked_bytes(
            manifest["comparison_member"], manifest["comparison_sha256"]
        )
        comparison = json.loads(comparison_bytes.decode("utf-8-sig"))
        rows = {row["condition"]["id"]: row for row in comparison["rows"]}
        native = self.checked_bytes(
            "pinned-native-01.log", manifest["native_observations"]["full_sha256"]
        ).decode("utf-16")
        native_second = self.checked_bytes(
            "pinned-native-02.log", manifest["native_observations"]["full_sha256"]
        ).decode("utf-16")
        self.assertEqual(native, native_second)
        self.assertIn(
            "SEARCHBOUND01.ERBの8行目でエラーが発生しました", native
        )
        self.assertIn(manifest["native_observations"]["full_error"], native)
        minimal_native = self.checked_bytes(
            "pinned-minimal-native-01.log",
            manifest["native_observations"]["minimal_sha256"],
        ).decode("utf-16")
        minimal_native_second = self.checked_bytes(
            "pinned-minimal-native-02.log",
            manifest["native_observations"]["minimal_sha256"],
        ).decode("utf-16")
        self.assertEqual(minimal_native, minimal_native_second)
        self.assertIn("SEARCHBOUND01.ERBの4行目でエラーが発生しました", minimal_native)
        self.assertIn(manifest["native_observations"]["full_error"], minimal_native)
        skip_native = self.checked_bytes(
            manifest["native_observations"]["skip_member"],
            manifest["native_observations"]["skip_sha256"],
        ).decode("utf-16")
        self.assertIn("DONE229", skip_native)

        full_row = rows["rect_first_invalid"]
        self.assertEqual(full_row["native_log_sha256"], manifest["native_observations"]["full_sha256"])
        self.assertEqual(
            full_row["public_stderr_sha256"],
            manifest["published_pyemuera_observations"]["full_stderr_sha256"],
        )
        self.assertIn("line8", full_row["scope"])
        self.assertIn("line30", full_row["scope"])
        minimal_row = rows["minimal-order"]
        self.assertEqual(
            minimal_row["native_log_sha256"],
            manifest["native_observations"]["minimal_sha256"],
        )
        self.assertEqual(
            minimal_row["public_stderr_sha256"],
            manifest["published_pyemuera_observations"]["minimal_stderr_sha256"],
        )
        self.assertIn("line4", minimal_row["scope"])
        skip_row = rows["skip_all"]
        self.assertEqual(
            skip_row["native_log_sha256"],
            manifest["native_observations"]["skip_sha256"],
        )
        self.assertEqual(
            skip_row["public_stderr_sha256"],
            manifest["published_pyemuera_observations"]["skip_stderr_sha256"],
        )

        baseline_stderr = self.checked_bytes(
            manifest["clone_494ec76_before"]["stderr_member"],
            manifest["clone_494ec76_before"]["stderr_sha256"],
        ).decode("utf-8")
        self.assertIn(":30: E_ARITH:", baseline_stderr)
        self.assertIn("@ZZ229FAULT", baseline_stderr)
        baseline_minimal_stderr = self.checked_bytes(
            manifest["clone_494ec76_before"]["minimal_stderr_member"],
            manifest["clone_494ec76_before"]["minimal_stderr_sha256"],
        ).decode("utf-8")
        self.assertIn(":4: E_ARITH:", baseline_minimal_stderr)

        high = b"@SYSTEM_TITLE\nPRINT_RECT 2147483648,1/(A-A),100,100\nQUIT\n"
        invalid_first_arguments = (
            (
                manifest["cases"][0],
                original,
                8,
                "PRINT_RECTの第1引数に負の値(-1)が指定されました",
            ),
            (
                manifest["cases"][1],
                minimal,
                4,
                "PRINT_RECTの第1引数に負の値(-1)が指定されました",
            ),
        )
        for case, source, line, expected_error in invalid_first_arguments:
            with self.subTest(case=case["case_id"]):
                run = self.run_cli(source, config)
                stderr = run.stderr.decode("utf-8")
                self.assertEqual(run.returncode, 1, stderr)
                self.assertEqual(
                    windows_stream_sha256(run.stdout),
                    case["after_stdout_sha256"],
                )
                self.assertEqual(
                    windows_stream_sha256(run.stderr),
                    case["after_stderr_sha256"],
                )
                self.assertIn(f"ERB/SEARCHBOUND01.ERB:{line}: E_ARGUMENT:", stderr)
                self.assertIn(expected_error, stderr)
                self.assertNotIn("E_ARITH", stderr)
                self.assertNotIn("ZZ229FAULT", stderr)

        high = b"@SYSTEM_TITLE\nPRINT_RECT 2147483648,1/(A-A),100,100\nQUIT\n"
        with self.subTest(source_line=2, bound="Int32 maximum"):
            run = self.run_cli(high, config)
            stderr = run.stderr.decode("utf-8")
            self.assertEqual(run.returncode, 1, stderr)
            self.assertIn("ERB/SEARCHBOUND01.ERB:2: E_ARGUMENT:", stderr)
            self.assertIn(
                "PRINT_RECTの第1引数の値(2147483648)が大きすぎます", stderr
            )
            self.assertNotIn("E_ARITH", stderr)

        skip_run = self.run_cli(skip, config)
        self.assertEqual(skip_run.returncode, 0, skip_run.stderr.decode("utf-8"))
        notice = "※※※ログファイルをemuera.logに出力しました※※※".encode("utf-8")
        archived_notice = "※ ※ ※ ログファイルをemuera.logに出力しました※ ※ ※ ".encode("utf-8")
        stdout = skip_run.stdout.replace(b"\r\n", b"\n")
        self.assertEqual(stdout.split(b"\n").count(notice), 1)
        # The saved fingerprint includes the then-current terminal padding.
        historical_stdout = stdout.replace(b"\n" + notice + b"\n", b"\n" + archived_notice + b"\n", 1)
        self.assertEqual(
            windows_stream_sha256(historical_stdout),
            manifest["clone_494ec76_after"]["skip_stdout_sha256"],
        )
        self.assertEqual(
            windows_stream_sha256(skip_run.stderr),
            manifest["clone_494ec76_after"]["skip_stderr_sha256"],
        )
        self.assertIn(manifest["clone_494ec76_after"]["skip_done_marker"].encode(), skip_run.stdout)
        self.assertNotIn(b"E_ARITH", skip_run.stderr)

        import_index = json.loads((ROOT / "dev/SURVEY_REGRESSION_IMPORT.json").read_bytes())
        status = json.loads((ROOT / "dev/COMPATIBILITY_3_1_STATUS.json").read_bytes())
        group = import_index["groups"]["print-rect-order"]
        manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
        self.assertEqual(group["manifest_sha256"], manifest_hash)
        self.assertEqual(group["manifest"], "tests/fixtures/survey-print-rect-order/manifest.json")
        self.assertEqual(group["case_count"], 2)
        self.assertEqual(group["historical_differences"], 2)
        self.assertEqual(
            group["implementation_or_replay_commit"], manifest["implementation_commit"]
        )
        status_by_id = {case["case_id"]: case for case in status["cases"]}
        self.assertEqual(status["mapped_cases"], sum(
            row["case_regression"] == "imported" for row in status["cases"]
        ))
        self.assertEqual(status["historical_cases"], 1071)
        for index, case in enumerate(manifest["cases"]):
            case_id = case["case_id"]
            with self.subTest(ledger_case=case_id):
                self.assertEqual(
                    import_index["cases"][case_id],
                    {"group": "print-rect-order", "pointer": f"/cases/{index}"},
                )
                row = status_by_id[case_id]
                self.assertEqual(row["case_regression"], "imported")
                self.assertEqual(row["regression_group"], "print-rect-order")
                self.assertEqual(row["fix_commit"], manifest["implementation_commit"])
                self.assertEqual(row["resolution"]["status"], "fixed_scoped")
                self.assertEqual(
                    row["resolution"]["verified_commit"], manifest["implementation_commit"]
                )
                self.assertEqual(
                    row["resolution"]["native_log_sha256"], case["native_log_sha256"]
                )
                self.assertEqual(
                    row["resolution"]["fixture_sha256"], case["input_sha256"]
                )
                self.assertEqual(
                    row["resolution"]["after_pyz_sha256"],
                    manifest["clone_494ec76_after"]["pyz_sha256"],
                )
        public_ids = json.loads(
            (ROOT / "tests/fixtures/public_suite/expected-3678-ids.json").read_bytes()
        )
        self.assertIn(self.id(), public_ids)
        scope = json.loads(
            (ROOT / "tests/fixtures/public_suite/test-scope-native56-v2.json").read_bytes()
        )
        self.assertIn(self.id(), scope["release_ids"])
        self.assertEqual(scope["all_count"], len(public_ids))
        self.assertEqual(
            hashlib.sha256(
                (ROOT / "tests/fixtures/public_suite/expected-3678-ids.json").read_bytes()
            ).hexdigest(),
            scope["all_inventory_sha256"],
        )
        self.assertEqual(scope["release_count"], len(scope["release_ids"]))


if __name__ == "__main__":
    unittest.main()
