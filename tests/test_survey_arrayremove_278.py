"""Replay numeric ARRAYREMOVE boundaries against the two matching v24 runs."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


class ArrayRemoveBoundaries(unittest.TestCase):
    def test_native_markers_and_diagnostic(self):
        fixtures = Path(__file__).parent / "fixtures/survey-arrayremove-278"
        entry = getattr(pyemuera.__loader__, "archive", None)
        if entry is None:
            entry = Path(pyemuera.__file__).resolve().parents[1] / "run_pyemuera.py"
        entry = Path(entry).resolve()
        for name in ("END_ONE", "END_ZERO", "NEG_COUNT", "NEG_START"):
            case = fixtures / name
            native = (case / "emuera.log").read_text(encoding="utf-16").splitlines()
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / "CSV").mkdir()
                (game / "ERB").mkdir()
                for script in ("ZZ278.ERB", "ZZ278.ERH"):
                    shutil.copyfile(case / script, game / "ERB" / script)
                shutil.copyfile(case / "emuera.config", game / "emuera.config")
                run = subprocess.run([sys.executable, "-X", "utf8", str(entry), "."],
                                     cwd=game, input=b"", capture_output=True, timeout=30)
                markers = [line for line in native if line.startswith("C278 ")]
                self.assertTrue(markers)
                self.assertEqual([line for line in run.stdout.decode().splitlines()
                                  if line.startswith("C278 ")], markers)
                if name == "END_ZERO":
                    self.assertEqual(run.returncode, 0)
                    self.assertIn("C278 END_ZERO AFTER", markers)
                else:
                    self.assertEqual(run.returncode, 1)
                    message, = [line.removeprefix("エラー内容：") for line in native
                                if line.startswith("エラー内容：")]
                    stop, = [m[1] for line in native
                             if (m := re.match(r"ZZ278\.ERBの(\d+)行目でエラー", line))]
                    self.assertIn(f"ERB/ZZ278.ERB:{stop}: E_INDEX: {message}",
                                  run.stderr.decode().splitlines())
