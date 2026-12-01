"""Native MATCH/CMATCH argument-order and range contracts."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyemuera
from pyemuera.errors import EraError
from test_core import Harness


FIXTURES = Path(__file__).parent / "fixtures" / "match-cmatch-order"
FIXTURE_CASES = json.loads((FIXTURES / "manifest.json").read_bytes())["cases"]
CONFIG_SHA256 = "f08f478f133fa2b1b0887d3a48934138860f3b13be623ecbba453ed85e9a11cc"


def _cli_entrypoint():
    return getattr(pyemuera.__loader__, "archive", None) or (
        Path(__file__).resolve().parents[1] / "run_pyemuera.py"
    )


class MatchOrderCLI(unittest.TestCase):
    def test_cli_uses_loaded_archive_as_entrypoint(self):
        archive = Path("immutable-runner.pyz")
        with patch.object(pyemuera, "__loader__", SimpleNamespace(archive=archive)):
            self.assertEqual(_cli_entrypoint(), archive)

    def test_authentic_order_fixtures_with_input_for_final_input(self):
        config = (FIXTURES / "emuera.config").read_bytes()
        self.assertEqual(hashlib.sha256(config).hexdigest(), CONFIG_SHA256)
        entry = _cli_entrypoint()

        for case_id, expected in FIXTURE_CASES.items():
            with self.subTest(case=case_id), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "ERB").mkdir()
                (game / "CSV").mkdir()
                fixture = FIXTURES / (case_id + ".ERB")
                raw = fixture.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected["sha256"])
                shutil.copyfile(fixture, game / "ERB" / fixture.name)
                shutil.copyfile(FIXTURES / "emuera.config", game / "emuera.config")
                inputs = game / "final-input.txt"
                inputs.write_bytes(b"0\n")

                run = subprocess.run(
                    [
                        sys.executable,
                        "-X",
                        "utf8",
                        str(entry),
                        ".",
                        "--debug",
                        "--no-wait",
                        "--inputs",
                        str(inputs),
                    ],
                    cwd=game,
                    capture_output=True,
                    timeout=45,
                )
                stdout = run.stdout.decode("utf-8", errors="replace")
                stderr = run.stderr.decode("utf-8", errors="replace")
                markers = [
                    line.strip()
                    for line in stdout.splitlines()
                    if line.strip() in {"BEFORE", "AFTER", "VALUE_EVAL"}
                    or line.strip().startswith("RESULT=")
                ]
                self.assertEqual(run.returncode, expected["exit"], stderr)
                for marker in expected["markers"]:
                    self.assertIn(marker, markers)
                for marker in expected.get("absent", []):
                    self.assertNotIn(marker, markers)
                if "diagnostic" in expected:
                    self.assertIn(expected["diagnostic"], stderr)
                self.assertNotIn("E_INPUT_EOF", stderr)


class MatchRangeContracts(Harness):
    def test_match_accepts_inverted_and_empty_ranges_with_valid_bounds(self):
        vm = self.script(
            "FLAG:0=1\n"
            "A=MATCH(FLAG,1,4,3)\n"
            "B=MATCH(FLAG,1,4,4)"
        )
        self.assertEqual((vm.get("A"), vm.get("B")), (0, 0))

    def test_match_start_equal_to_length_is_valid_and_target_runs(self):
        vm = self.make("@MAIN\nRETURN\n")
        size = vm.lookup("FLAG").dims[-1]
        vm = self.make(
            "@MAIN\n"
            f"A=MATCH(FLAG,TARGET_VALUE(),{size},{size})\n"
            "RETURN\n"
            "@TARGET_VALUE\n"
            "#FUNCTION\n"
            "B++\n"
            "RETURNF 0"
        )
        vm.call("MAIN")
        self.assertEqual((vm.get("A"), vm.get("B")), (0, 1))

    def test_cmatch_default_end_tracks_character_count_after_start(self):
        vm = self.script(
            "ADDVOIDCHARA\n"
            "CFLAG:0:0=0\n"
            "A=CMATCH(CFLAG:0,0,ADD_VOID_AND_LAST())\n"
            "B=CMATCH(CFLAG:0,0)\n"
            "C=CMATCH(CFLAG:0,0,1,0)\n"
            "RETURN\n"
            "@ADD_VOID_AND_LAST\n"
            "#FUNCTION\n"
            "ADDVOIDCHARA\n"
            "RETURNF CHARANUM-1"
        )
        self.assertEqual(vm.data.character_count, 2)
        self.assertEqual((vm.get("A"), vm.get("B"), vm.get("C")), (1, 2, 0))

    def test_cmatch_start_at_character_count_is_out_of_range(self):
        vm = self.make(
            "@MAIN\n"
            "ADDVOIDCHARA\n"
            "A=CMATCH(CFLAG:0,0,1,1)\n"
            "RETURN\n"
        )
        with self.assertRaises(EraError) as caught:
            vm.call("MAIN")
        self.assertEqual(caught.exception.code, "E_INDEX")
        self.assertEqual(
            caught.exception.message,
            "CMATCH関数の範囲指定がキャラクタ配列の範囲を超えています(1～1)",
        )

    def test_match_evaluates_bounds_then_reference_then_validates_before_target(self):
        vm = self.make(
            "@MAIN\n"
            "A=0\n"
            "R=MATCH(FLAG:REF_INDEX(),TARGET_VALUE(),START_VALUE(),2)\n"
            "RETURN\n"
            "@START_VALUE\n"
            "#FUNCTION\n"
            "PRINTL START_EVAL\n"
            "RETURNF -1\n"
            "@REF_INDEX\n"
            "#FUNCTION\n"
            "PRINTL REF_EVAL\n"
            "A++\n"
            "RETURNF 0\n"
            "@TARGET_VALUE\n"
            "#FUNCTION\n"
            "PRINTL TARGET_EVAL\n"
            "RETURNF 0"
        )
        with self.assertRaises(EraError) as caught:
            vm.call("MAIN")
        self.assertEqual(caught.exception.code, "E_INDEX")
        self.assertEqual(
            caught.exception.message,
            "MATCH命令の第3引数(-1)は配列FLAGの範囲外です",
        )
        self.assertEqual(self.output.getvalue().splitlines(), ["START_EVAL", "REF_EVAL"])
        self.assertEqual(vm.get("A"), 1)

