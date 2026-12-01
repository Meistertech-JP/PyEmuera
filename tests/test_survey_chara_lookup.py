"""Replay the four character-lookup invocation ledgers through the selected pyz."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "survey-chara-lookup"
CASE_IDS = (
    "CHARLOOKUPINVOKE_GETCHARAEXPR",
    "CHARLOOKUPINVOKE_GETCHARACMD",
    "CHARLOOKUPINVOKE_FINDLASTCHARAEXPR",
    "CHARLOOKUPINVOKE_FINDLASTCHARACMD",
)
OBSERVATION_LINE = re.compile(
    r"^(LOOKUP\d+) INT=(-?\d+) STR=\[([^]]*)\] "
    r"COUNT=(\d+) ORDER=(\d+) CHARS=(\d+)$"
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected_pyz():
    archive = getattr(pyemuera.__loader__, "archive", None)
    if archive:
        return Path(archive).resolve()
    return (ROOT / "PyEmuera.pyz").resolve()


class CharaLookupInvocationSurvey(unittest.TestCase):
    def test_all_observations_match_the_native_log_through_selected_pyz(self):
        manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        self.assertEqual(
            tuple(case["case_id"] for case in manifest["cases"]), CASE_IDS
        )
        self.assertEqual(manifest["observation_count"], 22)
        self.assertEqual(manifest["helper_call_count"], 52)
        self.assertEqual(
            manifest["reference_runner_verification"]["matched_observations"], 22
        )
        self.assertEqual(
            manifest["reference_runner_verification"]["public_matched_observations"], 6
        )
        self.assertEqual(
            manifest["reference_runner_verification"]["pre_fix_current_matched_observations"],
            16,
        )
        manifest_text = manifest_bytes.decode("utf-8")
        self.assertNotRegex(manifest_text, r"(?:[A-Za-z]:[\\/]|\\\\)")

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

        first_log = (FIXTURES / manifest["source"]["native_runs"]["native-01"]["log"]).read_bytes()
        second_log = (FIXTURES / manifest["source"]["native_runs"]["native-02"]["log"]).read_bytes()
        self.assertEqual(first_log, second_log)
        self.assertTrue(manifest["native_logs_byte_identical"])
        self.assertEqual(sha256(first_log), manifest["native_log_sha256"])
        for case in manifest["cases"]:
            self.assertEqual(case["native_log_sha256"], manifest["native_log_sha256"])
            self.assertEqual(case["native_log"], "native-01.log")

        pyz = selected_pyz()
        self.assertTrue(pyz.is_file(), pyz)
        with TemporaryDirectory(prefix="pyemuera-chara-lookup-") as temporary:
            game = Path(temporary)
            for game_member, fixture_member in manifest["inputs"].items():
                target = game / game_member
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(FIXTURES / fixture_member, target)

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
                timeout=90,
                check=False,
            )
            self.assertEqual(
                result.returncode,
                0,
                result.stderr.decode("utf-8", errors="replace"),
            )
            game_log = game / ".pyemuera" / "logs" / "emuera.log"
            self.assertTrue(
                game_log.is_file(), result.stderr.decode("utf-8", errors="replace")
            )
            generated_log = game_log.read_bytes()

        self.assertEqual(generated_log, first_log)
        self.assertEqual(sha256(generated_log), manifest["native_log_sha256"])

        full_log_lines = generated_log.decode("utf-16").splitlines()
        marker_lines = [line for line in full_log_lines if line.startswith("LOOKUP")]
        markers = [line.partition(" ")[0] for line in marker_lines]
        self.assertEqual(markers, manifest["execution_marker_order"])
        self.assertEqual(len(markers), 22)
        line_by_marker = dict(zip(markers, marker_lines))

        observed_call_total = 0
        for case in manifest["cases"]:
            with self.subTest(case_id=case["case_id"]):
                observations = case["observations"]
                case_markers = [row["marker"] for row in observations]
                self.assertEqual(case["markers"], case_markers)
                self.assertEqual(case["observation_count"], len(observations))
                self.assertEqual(
                    case["expected_helper_call_count"],
                    sum(row["helper_call_count"] for row in observations),
                )
                self.assertEqual(
                    [marker for marker in markers if marker in set(case["markers"])],
                    case["markers"],
                )
                for observation in observations:
                    line = line_by_marker[observation["marker"]]
                    self.assertEqual(line, observation["native_log_line"])
                    parsed = OBSERVATION_LINE.fullmatch(line)
                    self.assertIsNotNone(parsed, line)
                    self.assertEqual(int(parsed.group(2)), observation["return_value"])
                    self.assertEqual(parsed.group(3), observation["string_value"])
                    self.assertEqual(int(parsed.group(4)), observation["helper_call_count"])
                    self.assertEqual(parsed.group(5), observation["helper_call_order"])
                    self.assertEqual(int(parsed.group(6)), observation["character_count"])
                observed_call_total += sum(
                    int(OBSERVATION_LINE.fullmatch(line_by_marker[marker]).group(4))
                    for marker in case["markers"]
                )
        self.assertEqual(observed_call_total, manifest["helper_call_count"])


if __name__ == "__main__":
    unittest.main()
