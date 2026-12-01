"""Replay the exact COPYCHARA and DELALLCHARA observations from the survey."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "survey-roster-readback"


class SurveyRosterReadback(unittest.TestCase):
    def run_case(self, case_id):
        cases = {row["case_id"]: row for row in json.loads((FIXTURES / "manifest.json").read_bytes())["cases"]}
        case = cases[case_id]
        engine = Path(getattr(pyemuera.__loader__, "archive", ROOT / "run_pyemuera.py")).resolve()
        command = [sys.executable, "-X", "utf8", "-B"]
        if engine.suffix == ".pyz":
            command.append("-I")
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            (game / "csv").mkdir()
            for name, pin in case["inputs"].items():
                raw = (FIXTURES / case_id / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin, name)
                destination = game / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(raw)
            native = (FIXTURES / case_id / "native.log").read_bytes()
            self.assertEqual(sha256(native).hexdigest(), case["native_log_sha256"])
            process = subprocess.run(
                [*command, str(engine), ".", "--no-wait", "--renderer", "stream", "--layout", "raw"],
                cwd=game, input=b"", capture_output=True, timeout=45,
            )
            self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8"))
            self.assertEqual(process.stderr.decode("utf-8").splitlines(), [
                "[PyEmuera warning] OUTPUTLOG writes the bounded text history under "
                ".pyemuera/logs; review it before sharing.",
            ])
            actual = (game / ".pyemuera" / "logs" / "emuera.log").read_bytes()
            self.assertEqual(actual, native)
            selected = tuple(case["marker_prefixes"])
            shown = [line for line in process.stdout.decode("utf-8").splitlines()
                     if line.startswith(selected)]
            self.assertEqual(shown, case["selected_lines"])

    def test_copychara_keeps_destination_cflag_after_source_mutation(self):
        self.run_case("CHARLIFE183_COPYCHARA")

    def test_delallchara_second_clear_preserves_indices_and_result(self):
        self.run_case("DELALLCHARA_EMPTY_SECOND_CLEAR_PARENT_20261116")
