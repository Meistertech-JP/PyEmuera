"""Compare saved range and character-match observations in source and zipapp modes."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "survey-inrange-count"
EXPECTED_CASE_IDS = {
    "IRCCASE02",
    "INRANGEARRAYBASE01",
    "ARRAYRANGEINVOKE_INRANGEARRAYEXPR",
    "ARRAYRANGEINVOKE_INRANGEARRAYCMD",
    "CHARARRAYINVOKE_INRANGECARRAYEXPR",
    "CHARARRAYINVOKE_INRANGECARRAYCMD",
    "CHARARRAYINVOKE_CMATCHEXPR",
    "CHARARRAYINVOKE_CMATCHCMD",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def select_lines(lines, selector):
    prefixes = selector["prefixes"]
    exact = set(selector["exact"])
    return [
        line
        for line in lines
        if line in exact or any(line.startswith(prefix) for prefix in prefixes)
    ]


def native_selector(native):
    if "select" in native:
        return native["select"]
    return {"prefixes": native["prefixes"], "exact": native["exact"]}


def marker_line(lines, marker):
    if marker.startswith(("ARRAY", "CHARARRAY")):
        prefix = marker + " "
    else:
        prefix = marker + "="
    matches = [line for line in lines if line.startswith(prefix)]
    if len(matches) != 1:
        raise AssertionError(f"expected one {marker} observation, got {matches}")
    return matches[0]


def observed_integer(line):
    match = re.search(r"(?:RESULT|EXPLICIT|DEFAULT)=(-?\d+)|\bINT=(-?\d+)", line)
    if match is None:
        raise AssertionError(f"no integer result in {line!r}")
    return int(match.group(1) or match.group(2))


def packaged_pyz():
    archive = getattr(pyemuera.__loader__, "archive", None)
    if archive is not None:
        return Path(archive).resolve()
    return ROOT / "PyEmuera.pyz"


class SurveyInRangeCount(unittest.TestCase):
    def test_native_readback_in_source_and_pyz_modes(self):
        manifest = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["case_ids"]), EXPECTED_CASE_IDS)
        self.assertEqual(
            {case["case_id"] for case in manifest["cases"]}, EXPECTED_CASE_IDS
        )

        objects = {}
        for name, record in manifest["assets"].items():
            raw = (FIXTURE / record["object"]).read_bytes()
            self.assertEqual(len(raw), record["size"], name)
            self.assertEqual(sha256(raw), record["sha256"], name)
            objects[name] = raw

        expected_objects = {record["object"].split("/", 1)[1] for record in manifest["assets"].values()}
        actual_objects = {path.name for path in (FIXTURE / "objects").iterdir() if path.is_file()}
        self.assertEqual(actual_objects, expected_objects)

        modes = {
            "pyz": (packaged_pyz(), True),
            "source": (ROOT / "run_pyemuera.py", False),
        }
        for mode, (entry, isolated) in modes.items():
            self.assertTrue(entry.is_file(), entry)
            for group_id, group in manifest["run_groups"].items():
                with self.subTest(mode=mode, run_group=group_id):
                    output = self._run_group(group, objects, entry, isolated)
                    native_lines = self._native_lines(group, manifest, objects)
                    self.assertTrue(native_lines, group_id)
                    self.assertEqual(output, native_lines)

                    for case in manifest["cases"]:
                        if case["run_group"] != group_id:
                            continue
                        with self.subTest(mode=mode, case_id=case["case_id"]):
                            current_case = select_lines(output, case["select"])
                            native_case = select_lines(native_lines, case["select"])
                            self.assertTrue(native_case, case["case_id"])
                            self.assertEqual(current_case, native_case)
                            self._check_historical_difference(
                                case, native_case, objects
                            )

    def _run_group(self, group, objects, entry, isolated):
        with tempfile.TemporaryDirectory(prefix="pyemuera-inrange-count-") as temporary:
            game = Path(temporary)
            for directory in group["create_empty_directories"]:
                (game / directory).mkdir(parents=True, exist_ok=True)

            for relative_path, asset_name in group["input_files"].items():
                destination = game / relative_path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(objects[asset_name])

            command = [sys.executable]
            if isolated:
                command.append("-I")
            command.extend(
                ["-B", "-X", "utf8", str(entry), ".", "--debug", "--no-wait"]
            )
            result = subprocess.run(
                command,
                cwd=game,
                input=b"0\n",
                capture_output=True,
                timeout=90,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
            stdout = result.stdout.decode("utf-8", errors="replace").splitlines()
            return select_lines(stdout, native_selector(group["native"]))

    def _native_lines(self, group, manifest, objects):
        native = group["native"]
        if "lines" in native:
            return native["lines"]
        raw = objects[native["asset"]]
        lines = raw.decode(native["encoding"]).splitlines()
        return select_lines(lines, native_selector(native))

    def _check_historical_difference(self, case, native_lines, objects):
        historical = case["historical_pyemuera_3_0"]
        old_lines = objects[historical["asset"]].decode(historical["encoding"]).splitlines()
        old_case = select_lines(old_lines, case["select"])
        self.assertEqual(len(old_case), len(native_lines), case["case_id"])
        difference_count = sum(old != native for old, native in zip(old_case, native_lines))
        self.assertEqual(difference_count, historical["different_line_count"])
        self.assertGreater(difference_count, 0, case["case_id"])

        for mismatch in historical["value_mismatches"]:
            marker = mismatch["marker"]
            native_value = observed_integer(marker_line(native_lines, marker))
            old_value = observed_integer(marker_line(old_case, marker))
            self.assertEqual(native_value, mismatch["native"], case["case_id"])
            self.assertEqual(old_value, mismatch["pyemuera_3_0"], case["case_id"])
            self.assertNotEqual(native_value, old_value, case["case_id"])

        order = historical.get("helper_order")
        if order is not None:
            self.assertTrue(all(f"ORDER={order['native']}" in line for line in native_lines))
            self.assertTrue(all(f"ORDER={order['pyemuera_3_0']}" in line for line in old_case))


if __name__ == "__main__":
    unittest.main()
