"""Replay the saved CONST-boundary inputs through the selected PyEmuera."""

import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.errors import EraError
from pyemuera.program import Program
from pyemuera.runtime import VM

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "survey-const-boundaries"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class SurveyConstBoundaries(unittest.TestCase):
    def test_all_saved_inputs_match_the_validated_outcomes(self):
        manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        cases = manifest["cases"]
        self.assertEqual(len(cases), 16)
        entry = getattr(pyemuera.__loader__, "archive", None) or ROOT / "run_pyemuera.py"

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

        for case in cases:
            with self.subTest(case_id=case["case_id"]):
                with TemporaryDirectory(prefix="pyemuera-const-boundary-") as temporary:
                    game = Path(temporary)
                    for fixture_member in case["inputs"]:
                        relative_input = Path(*Path(fixture_member).parts[2:])
                        target = game / relative_input
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(FIXTURES / fixture_member, target)
                    (game / "CSV").mkdir(exist_ok=True)
                    result = subprocess.run(
                        [
                            sys.executable,
                            "-X",
                            "utf8",
                            str(entry),
                            ".",
                            "--no-wait",
                        ],
                        cwd=game,
                        input=b"0\n",
                        capture_output=True,
                        timeout=90,
                        check=False,
                    )

                expected = case["validated"]
                self.assertEqual(result.returncode, expected["exit"])
                stdout = result.stdout.decode("utf-8").splitlines()
                stderr = result.stderr.decode("utf-8").splitlines()
                native = (FIXTURES / case["native_log"]).read_bytes().decode("utf-16").splitlines()
                self.assertEqual(stderr, expected["stderr"])
                if expected["exit"] == 0:
                    # OUTPUTLOG captures the game history before its console acknowledgement.
                    self.assertEqual(expected["stdout"], [
                        *native, "※ ※ ※ ログファイルをemuera.logに出力しました※ ※ ※ ",
                    ])
                    self.assertEqual(stdout, [*native, "※※※ログファイルをemuera.logに出力しました※※※"])
                    continue

                self.assertEqual(stdout, expected["stdout"])
                stop = next(i for i, line in enumerate(native) if line.startswith("警告Lv")
                            or "行目でエラーが発生しました:" in line)
                self.assertEqual(stdout, native[:stop])
                warning = re.fullmatch(r"警告Lv\d+:(.+):(\d+)行目:(.*)", native[stop])
                if warning:
                    name, line, message = warning.groups()
                else:
                    name, line = re.fullmatch(r"(.+)の(\d+)行目でエラーが発生しました:.*", native[stop]).groups()
                    message, = (text.removeprefix("エラー内容：") for text in native if text.startswith("エラー内容："))
                self.assertRegex(stderr[0], rf"^ERB/{re.escape(name)}:{line}: E_[A-Z_]+: {re.escape(message)}$")


    def test_failed_const_assignment_preserves_value_seen_in_native_debugger(self):
        manifest = json.loads((FIXTURES / "manifest.json").read_bytes())
        cases = [case for case in manifest["cases"] if "native_post_error_debugger" in case]
        self.assertEqual({case["case_id"] for case in cases}, {
            "CONST_DECL16_NUMERIC_WRITE_20261115", "CONST_DIMS_STRING_WRITE_20261115",
        })
        for case in cases:
            with self.subTest(case_id=case["case_id"]), TemporaryDirectory() as temporary:
                game = Path(temporary)
                (game / "CSV").mkdir()
                for member in case["inputs"]:
                    raw = (FIXTURES / member).read_bytes()
                    self.assertEqual(sha256(raw), manifest["files"][member]["sha256"])
                    target = game / Path(*Path(member).parts[2:])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
                observation = case["native_post_error_debugger"]
                raw = (FIXTURES / observation["path"]).read_bytes()
                self.assertEqual(sha256(raw), observation["sha256"])
                prefixes = ("OBS31A N=", "OBS31B N=")
                values = [line for line in raw.decode("utf-8").splitlines() if line.startswith(prefixes)]
                vm = VM(Program(game), GameData(game), Console([], io.StringIO(), no_wait=True))
                with self.assertRaises(EraError) as caught:
                    vm.call("SYSTEM_TITLE")
                self.assertEqual(caught.exception.code, "E_TYPE")
                self.assertEqual(caught.exception.location.line, observation["fatal_line"])
                self.assertEqual(Path(caught.exception.location.path).name, "SEARCHBOUND01.ERB")
                value = vm.eval(observation["expression"])
                self.assertEqual(values, [f"{prefix}{value}" for prefix in prefixes])


if __name__ == "__main__":
    unittest.main()
