"""Native display-guard traces, including early return and a tail jump."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyDisplayGuards(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "requires the Windows installed font collection")
    def test_chkfont_expression_and_command_match_native_arial_fixture(self):
        from pyemuera.windows_fonts import installed_family_names

        names = installed_family_names()
        if "Arial" not in names or "__PyEmuera_C223_no_font_7eac019b__" in names:
            self.skipTest("installed font set differs from the native fixture")
        root = Path(__file__).parent / "fixtures/survey-chkfont223"
        cases = json.loads((root / "manifest.json").read_bytes())["cases"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"
        for name, case in cases.items():
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for relative, digest in case["files"].items():
                    raw = (root / name / relative).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
                    if relative == "native.log":
                        native = raw
                    else:
                        target = game / relative.removeprefix("fixture/")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(raw)
                run = subprocess.run(
                    [sys.executable, "-X", "utf8", str(entry), "--debug", "."],
                    cwd=game, input=b"", capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual((game / ".pyemuera/logs/emuera.log").read_bytes(), native)

    def test_currentredraw_reports_the_enable_bit_in_both_forms(self):
        root = Path(__file__).parent / "fixtures/survey-redraw"
        files = json.loads((root / "manifest.json").read_bytes())["files"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / "CSV").mkdir()
            for relative, digest in files.items():
                data = (root / relative).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                if relative != "emuera.log":
                    path = game / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
            run = subprocess.run(
                [sys.executable, "-X", "utf8", str(entry), "--debug", "."],
                cwd=game, input=b"", capture_output=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual((game / ".pyemuera/logs/emuera.log").read_bytes(),
                             (root / "emuera.log").read_bytes())

    def test_original_setfont_reset_and_requested_font(self):
        root = Path(__file__).parent / "fixtures/survey-setfont250"
        cases = json.loads((root / "manifest.json").read_bytes())["cases"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def read_object(digest):
            data = (root / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        for case in cases.values():
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for name, digest in case["inputs"].items():
                    path = game / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(read_object(digest))
                run = subprocess.run(
                    [sys.executable, "-X", "utf8", str(entry), "--debug", "."],
                    cwd=game, input=b"", capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                actual = (game / ".pyemuera/logs/emuera.log").read_bytes()
                native = read_object(case["native_log_sha256"])
                if not case["native_wraps"]:
                    self.assertEqual(actual, native)
                    continue
                expected = []
                folds = 0
                for line in native.decode("utf-16").splitlines():
                    if line == "Now Loading..." or line.startswith(("BEGIN250_", "C250 ", "DONE250_")):
                        expected.append(line)
                        continue
                    self.assertTrue(expected[-1].startswith("C250 "))
                    self.assertFalse(expected[-1].endswith("]"))
                    expected[-1] += line
                    folds += 1
                self.assertEqual(folds, case["native_wraps"])
                self.assertEqual(actual.decode("utf-16").splitlines(), expected)

    def test_guard_traces(self):
        root = Path(__file__).parent / "fixtures/survey-display-guards"
        cases = json.loads((root / "manifest.json").read_bytes())["cases"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def read_original(digest):
            data = (root / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        for case in cases:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for name, digest in case["inputs"].items():
                    dest = game / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(read_original(digest))
                native = read_original(case["native_log_sha256"]).decode("utf-16").splitlines()
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."],
                                     cwd=game, input=b"", capture_output=True, timeout=30)
                stdout = run.stdout.decode("utf8").splitlines()
                stderr = run.stderr.decode("utf8").splitlines()
                if case["kind"] == "bar":
                    markers = ("BEGIN ", "BEFORE ", "ARG ", "AFTER ", "DONE ")
                    self.assertEqual(run.returncode, 1)
                    message, = [s.removeprefix("エラー内容：") for s in native if s.startswith("エラー内容：")]
                    self.assertTrue(any(s.startswith("MAIN.ERBの12行目でエラー") for s in native))
                    self.assertIn(f"ERB/MAIN.ERB:12: E_ARGUMENT: {message}", stderr)
                elif case["kind"] == "skip":
                    self.assertEqual(run.returncode, 0, stderr)
                    markers = ("BEFORE_", "INNER_", "OUTER_", "HIDDEN_", "SNAP_", "HELP_", "SENT_", "AFTER_", "DONE_")
                    if "BYPASS" in case["case_id"]:
                        i = native.index("RESULTS]")
                        self.assertTrue(native[i-1].endswith("RS=[OWN_BYPASS_"))
                        native[i-1] += native.pop(i)
                else:
                    self.assertEqual(run.returncode, 0, stderr)
                    markers = ("RETURNED_SKIP=",)
                expected = [s for s in native if s.startswith(markers)]
                self.assertTrue(expected)
                self.assertEqual([s for s in stdout if s.startswith(markers)], expected)
