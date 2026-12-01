"""Replay the GETCONFIG and GETCONFIGS fatal guards in both invocation forms."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class SurveyConfigGuards(unittest.TestCase):
    def test_observed_guard_failures(self):
        fixture = Path(__file__).parent / "fixtures/survey-config-guards"
        manifest = json.loads((fixture / "manifest.json").read_bytes())
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"
        for case in manifest["cases"]:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                (game / "ERB").mkdir()
                erb = (fixture / (case["fixture"] + ".ERB")).read_bytes()
                config = (fixture / "emuera.config").read_bytes()
                self.assertEqual(hashlib.sha256(erb).hexdigest(), case["original_inputs"]["ERB/CONFIGGUARD.ERB"])
                self.assertEqual(hashlib.sha256(config).hexdigest(), case["original_inputs"]["emuera.config"])
                (game / "ERB/CONFIGGUARD.ERB").write_bytes(erb)
                (game / "emuera.config").write_bytes(config)
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."],
                                     cwd=game, input=b"", capture_output=True, timeout=30)
                original = (fixture / (case["fixture"] + ".native.log")).read_bytes()
                self.assertEqual(hashlib.sha256(original).hexdigest(), case["native_log_sha256"])
                native = original.decode("utf-16").splitlines()
                self.assertIn("エラー内容：" + case["native_core"], native)
                self.assertIn(case["native_stop"], native)
                self.assertEqual(run.returncode, 1)
                stdout = run.stdout.decode("utf8").splitlines()
                markers = [s for s in stdout if s.startswith(("BEFORE TARGET", "HELPER COUNT", "AFTER"))]
                expected = [s for s in native if s.startswith(("BEFORE TARGET", "HELPER COUNT", "AFTER"))]
                self.assertEqual(expected, case["native_markers"])
                self.assertEqual(markers, expected)
                self.assertEqual(len(markers), 2)
                diag = run.stderr.decode("utf8").splitlines()
                self.assertIn(case["cli_diagnostic"], diag)
                self.assertTrue(case["cli_diagnostic"].endswith(": " + case["native_core"]))
                self.assertEqual(case["native_stop"], "CONFIGGUARD.ERBの13行目でエラーが発生しました:Emuera1824+v24")
                self.assertEqual(sum("OUTPUTLOG writes" in s for s in diag), 1)
