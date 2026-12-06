"""Source-backed replay of the 16 previously unmapped UCUNIT observations."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TASK_ROOT = ROOT.parent
FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "survey-ucunit"
MANIFEST = json.loads((FIXTURE_ROOT / "manifest.json").read_bytes())
OBJECTS = FIXTURE_ROOT / "objects"
MARKER_PREFIXES = ("BEFORE ", "ARG ", "AFTER ", "UNITS ", "RAW ", "FOLLOW ", "DONE ")


def read_object(digest):
    data = (OBJECTS / digest).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise AssertionError(f"fixture object SHA-256 mismatch for {digest}")
    return data


def decode_log(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="strict")
    return data.decode("utf-8", errors="strict")


def physical_lines(text):
    return text.replace("\r\n", "\n").split("\n")


def rows_for(lines, marker_id):
    return [
        line for line in lines
        if any(line.startswith(prefix + marker_id) for prefix in MARKER_PREFIXES)
    ]


class SurveyUCUnit(unittest.TestCase):
    def test_fixture_and_native_replicate_index(self):
        self.assertEqual(MANIFEST["schema"], "survey-ucunit-replay.v1")
        self.assertEqual(MANIFEST["base_commit"], "d028364f9a34e4a4f05a17efead7b5da83fa6b94")
        self.assertEqual(MANIFEST["target_case_count"], 16)
        self.assertEqual(len(MANIFEST["cases"]), 16)
        self.assertEqual(len(set(MANIFEST["target_case_ids"])), 16)
        for fixture in MANIFEST["fixtures"]:
            with self.subTest(fixture=fixture["key"]):
                self.assertEqual(fixture["native02_sha256"], fixture["native_log_sha256"])
                for digest in [fixture["native_log_sha256"], *fixture["inputs"].values()]:
                    read_object(digest)
        for case in MANIFEST["cases"]:
            with self.subTest(case=case["case_id"]):
                self.assertEqual(case["native02_sha256"], case["native_log_sha256"])
                self.assertIn(case["fixture"], {f["key"] for f in MANIFEST["fixtures"]})
        for fixture in MANIFEST["supporting_cr_readbacks"]:
            with self.subTest(support=fixture["key"]):
                self.assertEqual(fixture["native02_sha256"], fixture["native_log_sha256"])

    def test_all_sixteen_cases_are_indexed_with_scoped_status(self):
        status = json.loads((ROOT / "dev/COMPATIBILITY_3_1_STATUS.json").read_bytes())
        import_index = json.loads((ROOT / "dev/SURVEY_REGRESSION_IMPORT.json").read_bytes())
        group = import_index["groups"]["unicode-codeunit"]
        self.assertEqual(group["case_count"], 16)
        self.assertEqual(group["historical_differences"], 16)
        self.assertEqual(
            group["manifest_sha256"],
            hashlib.sha256((FIXTURE_ROOT / "manifest.json").read_bytes()).hexdigest(),
        )
        self.assertEqual(set(MANIFEST["target_case_ids"]), {
            case_id for case_id, value in import_index["cases"].items()
            if value.get("group") == "unicode-codeunit"
        })
        status_by_id = {case["case_id"]: case for case in status["cases"]}
        self.assertEqual(MANIFEST["implementation_commit"], "0957f1f66057ba235c3890e84acf2525cdbbe3c8")
        for index, case_id in enumerate(MANIFEST["target_case_ids"]):
            with self.subTest(case=case_id):
                row = status_by_id[case_id]
                self.assertEqual(row["case_regression"], "imported")
                self.assertEqual(row["regression_group"], "unicode-codeunit")
                self.assertEqual(row["resolution"]["verified_commit"], MANIFEST["implementation_commit"])
                self.assertEqual(row["resolution"]["condition_pointer"], f"/cases/{index}")
                self.assertIn(row["resolution"]["status"], {
                    "fixed", "presentation_difference_retained", "diagnostic_stack_difference"
                })

    def test_native_emuera_outputlog_and_fault_replays(self):
        temp_root = TASK_ROOT / "test-tmp"
        temp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="ucunit-", dir=temp_root) as temporary:
            run_root = Path(temporary)
            case_by_id = {case["case_id"]: case for case in MANIFEST["cases"]}

            for fixture in MANIFEST["fixtures"]:
                with self.subTest(fixture=fixture["key"]):
                    game = run_root / fixture["key"]
                    game.mkdir()
                    for relative, digest in fixture["inputs"].items():
                        destination = game / Path(relative)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        destination.write_bytes(read_object(digest))
                    # The preserved native launch has an empty csv directory.
                    (game / "csv").mkdir(exist_ok=True)

                    process = subprocess.run(
                        [
                            sys.executable,
                            "-I", "-X", "utf8", "-B",
                            str(ROOT / "PyEmuera.pyz"),
                            "--debug", ".",
                        ],
                        cwd=game,
                        input=b"",
                        capture_output=True,
                        timeout=90,
                    )
                    stdout = process.stdout.decode("utf-8", errors="replace")
                    stderr = process.stderr.decode("utf-8", errors="replace")
                    stdout_lines = physical_lines(stdout)
                    native = read_object(fixture["native_log_sha256"]).decode("utf-16", errors="strict")
                    native_lines = physical_lines(native)
                    fixture_cases = [case_by_id[cid] for cid in fixture["case_ids"]]
                    unicodebyte_fault = "System.ArgumentOutOfRangeException" in native
                    native_fault = (
                        "行目でエラーが発生しました" in native
                        or "行目で予期しないエラーが発生しました" in native
                        or unicodebyte_fault
                    )

                    if native_fault:
                        self.assertNotEqual(process.returncode, 0, stderr)
                    else:
                        self.assertEqual(process.returncode, 0, stderr)

                    current_log_path = game / ".pyemuera" / "logs" / "emuera.log"
                    current_log = decode_log(current_log_path.read_bytes()) if current_log_path.exists() else ""
                    current_log_lines = physical_lines(current_log)

                    for case in fixture_cases:
                        marker_id = case.get("native_marker_id")
                        if marker_id:
                            expected = rows_for(native_lines, marker_id)
                            current = rows_for(
                                stdout_lines if native_fault else current_log_lines,
                                marker_id,
                            )
                            with self.subTest(case=case["case_id"], check="native marker rows"):
                                self.assertTrue(expected, f"no native marker rows for {marker_id}")
                                self.assertEqual(current, expected)

                            expected_args = [line for line in expected if line.startswith("ARG ")]
                            if case.get("helper_trace"):
                                with self.subTest(case=case["case_id"], check="helper order"):
                                    self.assertEqual(expected_args, case["helper_trace"])
                        elif native_fault:
                            native_context = [
                                line for line in native_lines
                                if line.startswith(("Now Loading", "CASE ", "BEFORE", "HELPER"))
                            ]
                            current_context = [
                                line for line in stdout_lines
                                if line.startswith(("Now Loading", "CASE ", "BEFORE", "HELPER"))
                            ]
                            with self.subTest(case=case["case_id"], check="pre-fault context"):
                                self.assertEqual(current_context, native_context)
                        else:
                            with self.subTest(case=case["case_id"], check="complete output log"):
                                self.assertEqual(current_log, native)

                        if native_fault:
                            native_line = re.search(
                                r"(?:MAIN|SEARCHBOUND01)\.ERBの(\d+)行目で(?:予期しない)?エラーが発生しました",
                                native,
                            )
                            location_pattern = (
                                r"[^\n]+\.ERBの(\d+)行目で予期しないエラーが発生しました"
                                if unicodebyte_fault else r"ERB/[^:]+:(\d+):"
                            )
                            current_line = re.search(location_pattern, stderr)
                            with self.subTest(case=case["case_id"], check="fault line"):
                                self.assertIsNotNone(native_line, native)
                                self.assertIsNotNone(current_line, stderr)
                                self.assertEqual(current_line.group(1), native_line.group(1))

                            native_message = next(
                                (line.split("エラー内容：", 1)[1]
                                 for line in native_lines if "エラー内容：" in line),
                                None,
                            )
                            if native_message is not None:
                                with self.subTest(case=case["case_id"], check="fault message"):
                                    self.assertIn(native_message, stderr)
                            elif unicodebyte_fault:
                                header = next(i for i, line in enumerate(native_lines)
                                              if "予期しないエラーが発生しました" in line)
                                diagnostic = native_lines[header:header + 3]
                                with self.subTest(case=case["case_id"], check="empty UNICODEBYTE diagnostic"):
                                    self.assertIn("\n".join(diagnostic), "\n".join(physical_lines(stderr)))

            for fixture in MANIFEST["supporting_cr_readbacks"]:
                with self.subTest(support=fixture["key"]):
                    game = run_root / fixture["key"]
                    game.mkdir()
                    for relative, digest in fixture["inputs"].items():
                        destination = game / Path(relative)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        destination.write_bytes(read_object(digest))
                    (game / "csv").mkdir(exist_ok=True)
                    process = subprocess.run(
                        [
                            sys.executable,
                            "-I", "-X", "utf8", "-B",
                            str(ROOT / "PyEmuera.pyz"),
                            "--debug", ".",
                        ],
                        cwd=game, input=b"", capture_output=True, timeout=90,
                    )
                    self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", errors="replace"))
                    current_log = decode_log((game / ".pyemuera" / "logs" / "emuera.log").read_bytes())
                    native = read_object(fixture["native_log_sha256"]).decode("utf-16", errors="strict")
                    self.assertIn("CR_VALUE BYTE=13 LEN=1", native)
                    self.assertEqual(current_log, native)


if __name__ == "__main__":
    unittest.main()
