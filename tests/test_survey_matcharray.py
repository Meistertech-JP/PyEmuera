"""Replay array search argument traces using original inputs and native console rows."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyMatchArray(unittest.TestCase):
    def test_original_argument_traces(self):
        self.check_batches("survey-matcharray")

    def test_numeric_find_argument_traces(self):
        self.check_batches("survey-find-numeric")

    def check_batches(self, name):
        fixture = Path(__file__).parent / "fixtures" / name
        families = json.loads((fixture / "manifest.json").read_bytes())["families"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def read_object(digest):
            data = (fixture / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        def markers(lines, case):
            key = case["marker"]
            prefixes = ("BEFORE", "ARG", "AFTER", "DATA", "DATASTR", "FOLLOW", "INIT", "EVAL", "ARRAY")
            result = []
            for line in lines:
                fields = line.split(" ", 2)
                if len(fields) >= 2 and fields[0] in prefixes and fields[1] == key:
                    result.append(line)
            return result

        for family, batch in families.items():
            with self.subTest(family=family), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                if not any(key.lower().startswith("csv/") for key in batch["inputs"]):
                    (game / "CSV").mkdir()
                for name, digest in batch["inputs"].items():
                    path = game / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(read_object(digest))
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "--debug", "."],
                                     cwd=game, input=b"", capture_output=True, timeout=60)
                stdout = run.stdout.decode("utf8").splitlines()
                stderr = run.stderr.decode("utf8").splitlines()
                native = read_object(batch["native_raw_sha256"]).decode("utf-16")
                native = native.replace("\r\n", "\n").split("\n")
                failed = False
                for case in batch["cases"]:
                    with self.subTest(case=case["case_id"]):
                        rows = native.copy()
                        for number in case["wrapped_lines"]:
                            index = number - 1
                            self.assertTrue(rows[index].startswith("AFTER " + case["marker"] + " "))
                            rows[index] += rows[index + 1]
                        expected = markers(rows, case)
                        self.assertTrue(expected)
                        self.assertEqual(markers(stdout, case), expected)
                        if case["outcome"] == "range_error":
                            failed = True
                            self.assertIn(case["diagnostic"], native)
                            line = case["line"]
                            self.assertTrue(any(row.startswith(f"MAIN.ERBの{line}行目でエラー") for row in native))
                            message = case["diagnostic"].removeprefix("エラー内容：")
                            self.assertIn(f"ERB/MAIN.ERB:{line}: E_INDEX: {message}", stderr)
                if failed:
                    self.assertNotEqual(run.returncode, 0)
                else:
                    self.assertEqual(run.returncode, 0, stderr)
