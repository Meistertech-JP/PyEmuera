"""Compare string method commands with the retained native console transcripts."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyStringMethods(unittest.TestCase):
    def test_results_helper_order_and_first_stop(self):
        root = Path(__file__).parent / "fixtures/survey-string-method-next"
        batches = json.loads((root / "manifest.json").read_bytes())["families"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def original(digest):
            data = (root / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        for name, batch in batches.items():
            with self.subTest(batch=name), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for path, digest in batch["inputs"].items():
                    dest = game / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(original(digest))
                native = original(batch["native_sha256"]).decode("utf-16")
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."],
                                     cwd=game, input=b"", capture_output=True, timeout=30)
                for case in batch["cases"]:
                    with self.subTest(case=case["case_id"]):
                        expected = ["".join(native[a:b].splitlines()) for a, b in case["spans"]]
                        self.assertTrue(expected)
                        observed = []
                        for line in run.stdout.decode("utf8").splitlines():
                            fields = line.split(" ", 2)
                            if len(fields) > 1 and fields[0] in ("BEFORE", "TRACE", "AFTER") and fields[1] == case["marker"]:
                                observed.append(line)
                        self.assertEqual(observed, expected)
                        self.assertEqual(run.returncode, case["exit"])
                        if case["diagnostic"]:
                            msg = case["diagnostic"]
                            where = case["line"]
                            self.assertIn("エラー内容：" + msg, native.splitlines())
                            self.assertIn(f"MAIN.ERBの{where}行目でエラー", native)
                            errors = run.stderr.decode("utf8").splitlines()
                            self.assertTrue(any(s.startswith(f"ERB/MAIN.ERB:{where}: ") and
                                                s.endswith(": " + msg) for s in errors), errors)
