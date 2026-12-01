"""Replay empty and reversed aggregate ranges through the packaged or source CLI."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import json
import re

import pyemuera


class SurveyArrayRange(unittest.TestCase):
    def test_aggregate_endpoint_diagnostics(self):
        fixtures = Path(__file__).parent / "fixtures/survey-aggregate-endpoints"
        cases = json.loads((fixtures / "manifest.json").read_bytes())["cases"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def original(digest):
            raw = (fixtures / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            return raw

        for case in cases:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for name, digest in case["inputs"].items():
                    path = game / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(original(digest))
                native = original(case["native_log_sha256"]).decode("utf-16").splitlines()
                start = native.index("BEGIN")
                log_notice = next(i for i, s in enumerate(native) if "emuera.log" in s)
                # The long BEFORE snapshot can occupy two native display lines.
                before = "".join(native[start + 1:log_notice])
                self.assertTrue(before.startswith("BEFORE "))
                stop, = [m.groups() for s in native if (m := re.match(r"^(.+\.ERB)の(\d+)行目でエラー", s))]
                message, = [s.removeprefix("エラー内容：") for s in native if s.startswith("エラー内容：")]
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."], cwd=game,
                                     input=b"", capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 1)
                actual = [s for s in run.stdout.decode("utf8").splitlines()
                          if s.startswith(("BEGIN", "BEFORE ", "AFTER", "VALUE", "DONE"))]
                self.assertEqual(actual, ["BEGIN", before])
                self.assertIn(f"ERB/{stop[0]}:{stop[1]}: E_INDEX: {message}",
                              run.stderr.decode("utf8").splitlines())

    def test_inrange_endpoints_and_destination(self):
        fixtures = Path(__file__).parent / "fixtures" / "survey-inrange"
        cases = json.loads((fixtures / "manifest.json").read_bytes())["cases"]
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        def original(digest):
            data = (fixtures / "objects" / digest).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            return data

        markers = ("CHARS=", "PRE ", "TARGET_BEFORE ", "RETURN ", "TARGET_AFTER ", "AFTER ", "DONE ")
        for case in cases:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                for name, digest in case["inputs"].items():
                    path = game / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(original(digest))
                native = original(case["native_log_sha256"]).decode("utf-16").splitlines()
                expected = []
                for index, line in enumerate(native):
                    if not line.startswith(markers):
                        continue
                    # The GUI wraps four long array snapshots at the right edge.
                    if line.startswith(("PRE ", "AFTER ")) and index + 1 < len(native):
                        continuation = native[index + 1]
                        if re.fullmatch(r"[0-9,]+", continuation):
                            line += continuation
                    expected.append(line)
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."],
                                     cwd=game, input=b"", capture_output=True, timeout=30)
                self.assertTrue(expected)
                self.assertEqual([s for s in run.stdout.decode("utf8").splitlines()
                                  if s.startswith(markers)], expected)
                messages = [s.removeprefix("エラー内容：") for s in native if s.startswith("エラー内容：")]
                if messages:
                    message, = messages
                    line = case["target_line"]
                    self.assertTrue(any(s.startswith(f"INRANGEFOLLOWUP.ERBの{line}行目でエラー") for s in native))
                    self.assertIn(f"ERB/INRANGEFOLLOWUP.ERB:{line}: E_INDEX: {message}",
                                  run.stderr.decode("utf8").splitlines())
                self.assertEqual(run.returncode, int(bool(messages)), run.stderr)

    def test_empty_and_reversed_aggregate_ranges(self):
        fixtures = Path(__file__).parent / "fixtures" / "survey-array-range"
        manifest = json.loads((fixtures / "manifest.json").read_bytes())
        config = fixtures / "emuera.config"
        self.assertEqual(hashlib.sha256(config.read_bytes()).hexdigest(), manifest["config_sha256"])
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"

        for case in manifest["cases"]:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                (game / "ERB").mkdir()
                (game / "CSV").mkdir()
                erb = fixtures / (case["case_id"] + ".ERB")
                self.assertEqual(hashlib.sha256(erb.read_bytes()).hexdigest(), case["fixture_sha256"])
                shutil.copyfile(erb, game / "ERB" / erb.name)
                shutil.copyfile(config, game / config.name)
                run = subprocess.run(
                    [sys.executable, "-X", "utf8", str(entry), ".", "--debug", "--no-wait"],
                    cwd=game, input=b"0\n", capture_output=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                lines = run.stdout.decode("utf-8").splitlines()
                self.assertEqual([line for line in lines if line.startswith("VALUE=")], [case["expected"]])
                self.assertIn("DONE", lines)
                output_log = game / ".pyemuera" / "logs" / "emuera.log"
                self.assertEqual(hashlib.sha256(output_log.read_bytes()).hexdigest(), case["native_log_sha256"])
