"""Replay the grouped ARRAYMUTATION180_ARRAYSHIFT case from frozen inputs."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pyemuera


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "survey-arraymutation180-arrayshift"
SHIFT_MARKERS = tuple(
    f"MUT{index}" for index in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11)
)
NONSHIFT_MARKERS = tuple(
    f"MUT{index}" for index in (5, 6, 12, 13, 14, 15, 16, 17)
)
MUTATION_LINE = re.compile(r"^(MUT\d+) ")
ARRAY_OPERATION = re.compile(r"^\s*(ARRAYSHIFT|ARRAYREMOVE|ARRAYCOPY)\s+(.+)$", re.I)
MUTATION_PRINT = re.compile(r"^\s*PRINTFORML\s+(MUT\d+)\b", re.I)
FUNCTION_HEADER = re.compile(r"^@([A-Z0-9]+)\s*$", re.I)
RETURN_VALUE = re.compile(r"^\s*RETURNF\s+(.+?)\s*$", re.I)
HELPER_NAME = re.compile(r"(ZZH\d+X\d+)")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected_pyz():
    archive = getattr(pyemuera.__loader__, "archive", None)
    if archive:
        return Path(archive).resolve()
    return (ROOT / "PyEmuera.pyz").resolve()


def marker_lines(log_bytes):
    return [
        line
        for line in log_bytes.decode("utf-16").splitlines()
        if MUTATION_LINE.match(line)
    ]


def source_mutation_operations(source_text):
    lines = source_text.splitlines()
    operations = []
    for index, line in enumerate(lines):
        match = ARRAY_OPERATION.match(line)
        if match is None:
            continue
        self_case_marker = MUTATION_PRINT.match(lines[index + 1])
        if self_case_marker is None:
            continue
        operations.append(
            {
                "operation": match.group(1).upper(),
                "marker": self_case_marker.group(1),
                "source_line": index + 1,
                "arguments": [part.strip() for part in match.group(2).split(",")],
            }
        )
    return operations


def helper_return_values(source_text):
    values = {}
    active_function = None
    for line in source_text.splitlines():
        header = FUNCTION_HEADER.match(line.strip())
        if header is not None:
            active_function = header.group(1)
        returned = RETURN_VALUE.match(line)
        if active_function and returned is not None:
            raw_value = returned.group(1)
            if raw_value.startswith('"') and raw_value.endswith('"'):
                values[active_function] = raw_value[1:-1]
            else:
                values[active_function] = int(raw_value)
    return values


def expected_shift_writes(operations, helper_values, array_length):
    observed = []
    for operation in operations:
        if operation["operation"] != "ARRAYSHIFT":
            continue
        arguments = operation["arguments"]
        returned_values = []
        helper_names = []
        for argument in arguments:
            helper = HELPER_NAME.search(argument)
            if helper is None:
                raise AssertionError(f"Missing source helper in {operation['marker']}")
            helper_names.append(helper.group(1))
            returned_values.append(helper_values[helper.group(1)])

        reference_index, offset, fill_value, start, count = returned_values
        written_indices = []
        if offset != 0 and count != 0:
            written_indices = list(range(start, min(start + count, array_length)))
        if offset == 0:
            evaluated_order = [1, 2]
        elif count == 0:
            evaluated_order = [1, 2, 4, 5]
        else:
            evaluated_order = [1, 2, 4, 5, 3]
        observed.append(
            {
                "marker": operation["marker"],
                "source_line": operation["source_line"],
                "array": "ZZS" if "ZZS:" in arguments[0] else "ZZN",
                "argument_helpers": helper_names,
                "helper_returns": returned_values,
                "array_reference_index": reference_index,
                "offset": offset,
                "fill": fill_value,
                "start": start if offset != 0 else None,
                "count": count if offset != 0 else None,
                "evaluated_argument_order": evaluated_order,
                "native_count": len(evaluated_order),
                "native_order": "".join(str(index) for index in evaluated_order),
                "written_indices": written_indices,
                "written_slot_count": len(written_indices),
            }
        )
    return observed


class ArrayMutation180ArrayShiftSurvey(unittest.TestCase):
    def test_grouped_case_matches_native_and_counts_only_shift_indices(self):
        manifest_bytes = (FIXTURE / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        self.assertEqual(manifest["case_id"], "ARRAYMUTATION180_ARRAYSHIFT")
        self.assertEqual(manifest["case_count"], 1)
        self.assertEqual(manifest["scope"]["mutation_markers"], 18)
        self.assertIn("not the number of shifted array indices", manifest["scope"]["COUNT_field_definition"])

        expected_files = manifest["files"]
        actual_files = {
            path.relative_to(FIXTURE).as_posix()
            for path in FIXTURE.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        self.assertEqual(actual_files, set(expected_files))
        for member, metadata in expected_files.items():
            data = (FIXTURE / member).read_bytes()
            self.assertEqual(len(data), metadata["size"], member)
            self.assertEqual(sha256(data), metadata["sha256"], member)

        inputs = manifest["inputs"]
        for source_name, fixture_name in inputs.items():
            source_hash = manifest["provenance"]["native_receipt"]["input_hashes"][source_name]
            fixture_hash = expected_files[fixture_name]["sha256"]
            self.assertEqual(fixture_hash, source_hash, source_name)

        native_log = (FIXTURE / manifest["native_log"]).read_bytes()
        public_log = (FIXTURE / manifest["public_3_0_retained_log"]).read_bytes()
        self.assertEqual(sha256(native_log), manifest["provenance"]["native_log_sha256"])
        self.assertEqual(
            sha256(public_log), manifest["provenance"]["public_3_0_retained_log_sha256"]
        )

        native_by_marker = {
            line.partition(" ")[0]: line for line in marker_lines(native_log)
        }
        public_by_marker = {
            line.partition(" ")[0]: line for line in marker_lines(public_log)
        }
        expected_markers = tuple(f"MUT{index}" for index in range(18))
        self.assertEqual(tuple(native_by_marker), expected_markers)
        self.assertEqual(tuple(public_by_marker), expected_markers)
        self.assertEqual(tuple(manifest["scope"]["arrayshift_markers"]), SHIFT_MARKERS)
        self.assertEqual(tuple(manifest["scope"]["nonshift_markers"]), NONSHIFT_MARKERS)

        public_differences = tuple(
            marker for marker in expected_markers
            if native_by_marker[marker] != public_by_marker[marker]
        )
        self.assertEqual(public_differences, SHIFT_MARKERS)
        self.assertEqual(
            public_differences,
            tuple(manifest["scope"]["historical_public_difference_markers"]),
        )
        self.assertEqual(len(public_differences), 10)
        self.assertTrue(
            all(native_by_marker[marker] == public_by_marker[marker] for marker in NONSHIFT_MARKERS)
        )

        erb_path = FIXTURE / inputs["ERB/SEARCHBOUND01.ERB"]
        source_text = erb_path.read_text(encoding="utf-8-sig")
        operations = source_mutation_operations(source_text)
        operation_counts = {}
        for operation in operations:
            operation_counts[operation["operation"]] = (
                operation_counts.get(operation["operation"], 0) + 1
            )
        self.assertEqual(
            operation_counts,
            {"ARRAYSHIFT": 10, "ARRAYREMOVE": 4, "ARRAYCOPY": 4},
        )
        self.assertEqual(operation_counts["ARRAYSHIFT"], manifest["scope"]["arrayshift_invocations"])
        shift_operations = [op for op in operations if op["operation"] == "ARRAYSHIFT"]
        self.assertEqual(tuple(op["marker"] for op in shift_operations), SHIFT_MARKERS)

        observed_writes = expected_shift_writes(
            shift_operations,
            helper_return_values(source_text),
            manifest["array_length"],
        )
        self.assertEqual(observed_writes, manifest["shift_invocations"])
        self.assertEqual(sum(item["written_slot_count"] for item in observed_writes), 26)
        self.assertEqual(
            sum(item["written_slot_count"] for item in observed_writes),
            manifest["scope"]["effective_written_index_slots"],
        )
        self.assertEqual(
            sum(bool(item["written_indices"]) for item in observed_writes),
            manifest["scope"]["non_noop_arrayshift_invocations"],
        )
        self.assertEqual(
            tuple(item["marker"] for item in observed_writes if not item["written_indices"]),
            ("MUT2", "MUT3", "MUT9", "MUT10"),
        )

        pyz = selected_pyz()
        self.assertTrue(pyz.is_file(), pyz)
        with TemporaryDirectory(prefix="pyemuera-arraymutation180-") as temporary:
            game = Path(temporary)
            for game_member, fixture_member in inputs.items():
                target = game / game_member
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(FIXTURE / fixture_member, target)
            (game / "CSV").mkdir(exist_ok=True)

            result = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", "-B", str(pyz), ".", "--no-wait"],
                cwd=game,
                input=b"0\n",
                capture_output=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(
                result.returncode,
                manifest["verified_current_run"]["exit"],
                result.stderr.decode("utf-8", errors="replace"),
            )
            generated_log = (game / ".pyemuera" / "logs" / "emuera.log").read_bytes()

        self.assertEqual(generated_log, native_log)
        self.assertEqual(
            sha256(generated_log), manifest["provenance"]["native_log_sha256"]
        )


if __name__ == "__main__":
    unittest.main()
