#!/usr/bin/env python3
"""Verify imported SAVE/LOAD inputs and replay an available case with this checkout.

The survey observation file is read only to report retained evidence. It never
supplies fixture bytes or makes a case replayable.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid


ROOT = Path(__file__).resolve().parents[1]
LEDGER_PATH = ROOT / "dev" / "save-load-difference-ledger.json"
INPUT_ROOT = ROOT / "tests" / "fixtures" / "survey-save-load" / "inputs"
INPUT_MANIFEST_PATH = INPUT_ROOT / "manifest.json"
OBSERVATIONS_PATH = (
    ROOT / "tests" / "fixtures" / "survey-save-load" / "observations.json"
)
CURRENT_RUNNER = ROOT / "run_pyemuera.py"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def is_reparse_point(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & 0x400)


def safe_relative_path(value: str) -> Path:
    relative = PurePosixPath(value)
    if (
        relative.is_absolute()
        or not relative.parts
        or ".." in relative.parts
        or "\\" in value
        or ":" in value
    ):
        raise ValueError(f"unsafe fixture path: {value}")
    return Path(*relative.parts)


def ledger_case_ids() -> list[str]:
    ledger = read_json(LEDGER_PATH)
    cases = ledger.get("cases")
    if not isinstance(cases, list) or ledger.get("case_count") != len(cases):
        raise ValueError("ledger case count is inconsistent")
    ids = [row.get("case_id") for row in cases]
    if any(
        not isinstance(case_id, str)
        or re.fullmatch(r"[A-Za-z0-9_]+", case_id) is None
        for case_id in ids
    ):
        raise ValueError("ledger contains an invalid case name")
    if len(set(ids)) != len(ids):
        raise ValueError("ledger contains duplicate case names")
    return ids


def load_inventory() -> tuple[list[str], dict[str, dict], dict[str, dict]]:
    case_ids = ledger_case_ids()
    manifest = read_json(INPUT_MANIFEST_PATH)
    if manifest.get("schema") != "survey-save-load-inputs.v1":
        raise ValueError("unsupported input manifest schema")
    if manifest.get("case_count") != len(case_ids):
        raise ValueError("input manifest case count does not match the ledger")

    rows = manifest.get("cases")
    if not isinstance(rows, list):
        raise ValueError("input manifest has no case list")
    by_id = {row.get("case_id"): row for row in rows}
    if len(by_id) != len(rows) or list(by_id) != case_ids:
        raise ValueError("input manifest names or order do not match the ledger")

    evidence_by_id: dict[str, dict] = {}
    if OBSERVATIONS_PATH.is_file():
        observations = read_json(OBSERVATIONS_PATH)
        for row in observations.get("cases", []):
            if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
                continue
            saved_observation = row.get("saved_observation")
            excerpts = (
                saved_observation.get("excerpts", [])
                if isinstance(saved_observation, dict)
                else []
            )
            evidence_by_id[row["case_id"]] = {
                "verdict": row.get("survey_verdict"),
                "saved_excerpt_count": len(excerpts) if isinstance(excerpts, list) else 0,
                "has_saved_observation": isinstance(saved_observation, dict),
            }

    for case_id in case_ids:
        row = by_id[case_id]
        if row.get("status") in {"published_fixture_candidate", "recovered_input"}:
            verify_case_files(row)
        elif row.get("status") != "unverified_original_missing":
            raise ValueError(f"{case_id}: unsupported input status")
    return case_ids, by_id, evidence_by_id


def verify_case_files(row: dict) -> list[dict]:
    case_id = row["case_id"]
    case_dir = INPUT_ROOT / case_id
    fixture_dir = case_dir / "fixture"
    for directory in (INPUT_ROOT, case_dir, fixture_dir):
        if is_reparse_point(directory):
            raise ValueError(f"{case_id}: fixture path contains a link")
    if not fixture_dir.is_dir():
        raise ValueError(f"{case_id}: published fixture directory is missing")

    files = row.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError(f"{case_id}: no fixture files are recorded")
    expected: dict[str, dict] = {}
    for item in files:
        relative = item.get("path")
        if not isinstance(relative, str):
            raise ValueError(f"{case_id}: invalid fixture file path")
        safe_relative_path(relative)
        if relative in expected:
            raise ValueError(f"{case_id}: duplicate fixture path {relative}")
        expected[relative] = item

    actual: set[str] = set()
    for path in fixture_dir.rglob("*"):
        if is_reparse_point(path):
            raise ValueError(f"{case_id}: fixture contains a link: {path}")
        if path.is_file():
            actual.add(path.relative_to(fixture_dir).as_posix())
    if actual != set(expected):
        raise ValueError(f"{case_id}: fixture file set differs from manifest")

    verified = []
    for relative, item in expected.items():
        path = fixture_dir / safe_relative_path(relative)
        actual_size = path.stat().st_size
        actual_hash = sha256_file(path)
        if actual_size != item.get("size") or actual_hash != item.get("sha256"):
            raise ValueError(f"{case_id}: fixture hash mismatch: {relative}")
        verified.append(
            {"path": relative, "size": actual_size, "sha256": actual_hash}
        )
    return verified


def print_inventory(
    case_ids: list[str], rows: dict, evidence_by_id: dict[str, dict]
) -> None:
    available = 0
    recovered = 0
    for case_id in case_ids:
        row = rows[case_id]
        evidence = evidence_by_id.get(case_id)
        if row["status"] == "published_fixture_candidate":
            available += 1
            status = "PUBLISHED FIXTURE CANDIDATE"
        elif row["status"] == "recovered_input":
            recovered += 1
            status = "RECOVERED INPUT"
        else:
            status = "ORIGINAL INPUT UNVERIFIED / MISSING"
        if evidence is None:
            evidence_label = "no separate evidence record"
        else:
            excerpts = evidence["saved_excerpt_count"]
            observation_label = (
                "saved observation present"
                if evidence["has_saved_observation"]
                else "case record only"
            )
            evidence_label = (
                f"evidence record present, verdict={evidence['verdict']}, "
                f"{observation_label}, excerpts={excerpts}"
            )
        print(f"{case_id}\t{status}\t{evidence_label}")
    evidence_count = len(evidence_by_id)
    print("Evidence records are informational and never supply replay inputs.")
    print(
        f"TOTAL {len(case_ids)} cases, {available} published fixture candidate(s), "
        f"{recovered} recovered input set(s), "
        f"{len(case_ids) - available - recovered} original input(s) unavailable or unverified, "
        f"{evidence_count} separate evidence record(s)."
    )


def make_output_root(value: Path | None) -> Path:
    path = value or (Path(tempfile.gettempdir()) / "pyemuera-survey-save-load")
    path = path.expanduser().absolute()
    for parent in (path, *path.parents):
        if parent.exists() and is_reparse_point(parent):
            raise ValueError("output path contains a link or junction")
    resolved = path.resolve()
    repo = ROOT.resolve()
    if resolved.is_relative_to(repo) or repo.is_relative_to(resolved):
        raise ValueError("output root must be outside the repository")
    path.mkdir(parents=True, exist_ok=True)
    resolved = path.resolve()
    if resolved.is_relative_to(repo) or repo.is_relative_to(resolved):
        raise ValueError("output root must be outside the repository")
    return resolved


def copy_fixture_to_run(case_id: str, run_dir: Path, row: dict, save_format: str = "json") -> dict:
    verified = verify_case_files(row)
    fixture_source = INPUT_ROOT / case_id / "fixture"
    preserved_fixture = run_dir / "source-fixture"
    shutil.copytree(fixture_source, preserved_fixture)

    game_dir = run_dir / "variant"
    game_dir.mkdir()
    public_save_destination = None
    staged_files = []
    for item in verified:
        relative = safe_relative_path(item["path"])
        if relative.parts[0].lower() in {"erb", "csv"} or relative.as_posix() == "emuera.config":
            target = game_dir / relative
        elif relative.as_posix() == "public/global.json":
            if save_format != "json":
                continue
            public_save_destination = ".pyemuera/saves/global.json"
            target = game_dir / public_save_destination
        elif relative.parts[:2] in {("public", "saves"), ("public", "character-data")}:
            if save_format != "json":
                continue
            target = (game_dir / ".pyemuera").joinpath(*relative.parts[1:])
        elif relative.parts[0] == "native":
            if save_format != "emuera-text":
                continue
            target = game_dir.joinpath(*relative.parts[1:])
        else:
            raise ValueError(f"{case_id}: unknown fixture role: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(preserved_fixture / relative, target)
        if sha256_file(target) != item["sha256"]:
            raise ValueError(f"{case_id}: staged fixture changed: {relative}")
        staged_files.append({
            "source": relative.as_posix(),
            "destination": target.relative_to(game_dir).as_posix(),
            "sha256": item["sha256"],
        })
    empty_csv = not any(path.name.upper() == "CSV" for path in game_dir.iterdir())
    if empty_csv:
        (game_dir / "CSV").mkdir()
    collision = row.get("replay", {}).get("occupied_slot")
    if collision is not None:
        if type(collision) is not int or collision < 0:
            raise ValueError(f"{case_id}: invalid occupied slot")
        (game_dir / ".pyemuera" / "saves" / f"{collision}.json").mkdir(parents=True)
    return {
        "source_fixture": str(preserved_fixture),
        "variant": str(game_dir),
        "files": verified,
        "staged_files_before_launch": staged_files,
        "empty_csv_directory_created_from_recorded_condition": empty_csv,
        "public_save_destination": public_save_destination,
        "slot_path_occupied_by_directory": collision,
        "native_save_retained_in_source_fixture_only": (preserved_fixture / "native").exists() and save_format != "emuera-text",
    }


def run_case(case_id: str, row: dict, output_root: Path, timeout: int,
             save_format: str = "json", runner: Path = CURRENT_RUNNER) -> int:
    if not runner.is_file():
        raise ValueError(f"missing engine: {runner}")
    run_dir = output_root / (
        case_id
        + "-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    run_dir.mkdir()
    prepared = copy_fixture_to_run(case_id, run_dir, row, save_format)
    oracle = row.get("replay")
    command = [
        sys.executable,
        "-X",
        "utf8",
        "-B",
        str(runner),
        str(run_dir / "variant"),
        "--no-wait",
        "--save-format",
        save_format,
    ]
    if oracle and oracle.get("kind") == "analysis":
        game = run_dir / "variant"
        source = game / safe_relative_path(oracle["analysis_input"])
        command = [sys.executable, "-X", "utf8", "-B", str(runner),
                   "--analysis", str(source), "--analysis-root", str(game),
                   "--report", str(run_dir / "analysis.json")]
    environment = os.environ.copy()
    if runner.suffix.lower() == ".pyz":
        command.insert(1, "-I")
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    started = datetime.now(timezone.utc).isoformat()
    outcome = "exited"
    returncode = None
    try:
        process = subprocess.run(
            command,
            cwd=run_dir / "variant",
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=environment,
            check=False,
        )
        stdout = process.stdout
        stderr = process.stderr
        returncode = process.returncode
    except subprocess.TimeoutExpired as exc:
        outcome = "timeout"
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""

    finished = datetime.now(timezone.utc).isoformat()
    (run_dir / "stdout.bin").write_bytes(stdout)
    (run_dir / "stderr.bin").write_bytes(stderr)
    result = {
        "schema": "survey-save-load-current-source-replay.v1",
        "case_id": case_id,
        "run_kind": "new_current_checkout_replay",
        "historical_observation_reproduced": False,
        "native_engine_run": False,
        "source_case_status": row["status"],
        "source_provenance": row["source"],
        "input_preparation": prepared,
        "engine_entrypoint": str(runner),
        "entrypoint_sha256": sha256_file(runner),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "command": command,
        "working_directory": str(run_dir / "variant"),
        "started_utc": started,
        "finished_utc": finished,
        "outcome": outcome,
        "returncode": returncode,
        "timeout_seconds": timeout,
        "stdout": {
            "path": "stdout.bin",
            "size": len(stdout),
            "sha256": sha256_bytes(stdout),
        },
        "stderr": {
            "path": "stderr.bin",
            "size": len(stderr),
            "sha256": sha256_bytes(stderr),
        },
        "interpretation": (
            "This is a new run of the current checkout with the retained public "
            "fixture. It is not a historical replay or a Native comparison."
        ),
    }
    accepted = outcome == "exited" and returncode == 0
    if oracle and oracle.get("kind") == "analysis":
        log = run_dir / "variant" / "Analysis.log"
        report_path = run_dir / "analysis.json"
        report = read_json(report_path) if report_path.is_file() else {}
        transcript = log.read_bytes().decode("utf-16") if log.is_file() else ""
        checks = {
            "normal_exit": outcome == "exited" and returncode == 0,
            "complete_transcript": transcript.replace(str(source), "{ERB}").splitlines() == oracle["lines"],
            "analysis_only": report.get("analysis_complete") is True and
                report.get("game_flow_executed") is False and report.get("vm_steps") == 0,
        }
        result["comparison"] = {"native_log_sha256": oracle["native_log_sha256"], "checks": checks}
        result["interpretation"] = "Explicit analysis transcript; only the absolute ERB filename is substituted."
        accepted = all(checks.values())
    elif oracle and oracle.get("kind") in {"outputlog", "format_outputlog"}:
        log_path = run_dir / "variant" / ".pyemuera" / "logs" / "emuera.log"
        actual = sha256_file(log_path) if log_path.is_file() else None
        if oracle["kind"] == "format_outputlog":
            reference = oracle["formats"][save_format]
        else:
            reference = {"engine": "Emuera1824+v24", "log_sha256": oracle["native_log_sha256"]}
        checks = {
            "normal_exit": outcome == "exited" and returncode == 0,
            "complete_log_bytes": actual == reference["log_sha256"],
        }
        result["interpretation"] = "Comparison with the complete stored OUTPUTLOG of " + reference["engine"]
        result["comparison"] = {
            "reference": reference,
            "actual_log_sha256": actual,
            "checks": checks,
        }
        accepted = all(checks.values())
    elif oracle and oracle.get("kind") == "visual_transcript":
        checks = {
            "normal_exit": outcome == "exited" and returncode == 0,
            "visible_lines": stdout.decode("utf-8").splitlines() == oracle["lines"],
            "no_cli_warning": not stderr,
        }
        result["interpretation"] = "CLI lines compared with a transcription of the retained Native screen crop; CLI stderr checked separately."
        result["comparison"] = {"native_image_sha256": oracle["image_sha256"], "checks": checks}
        accepted = all(checks.values())
    elif oracle and oracle.get("kind") == "output_section":
        log_path = run_dir / "variant" / ".pyemuera" / "logs" / "emuera.log"
        lines = log_path.read_bytes().decode("utf-16").splitlines() if log_path.is_file() else []
        reference = oracle["formats"][save_format]
        expected = reference["lines"]
        starts = [i for i, line in enumerate(lines) if line == expected[0]]
        checks = {
            "normal_exit": outcome == "exited" and returncode == 0,
            "ordered_section": len(starts) == 1 and lines[starts[0]:starts[0]+len(expected)] == expected,
        }
        result["interpretation"] = "Ordered section of the stored OUTPUTLOG from " + reference["engine"]
        result["comparison"] = {
            "reference": {"engine": reference["engine"], "log_sha256": reference["log_sha256"]},
            "checks": checks,
        }
        accepted = all(checks.values())
    elif oracle and oracle.get("kind") == "io_warning":
        markers = (oracle["before"], oracle["after"])
        observed = [line for line in stdout.decode("utf-8").splitlines() if line in markers]
        checks = {
            "normal_exit": outcome == "exited" and returncode == 0,
            "continued_after_save": observed == list(markers),
            "warning": stderr.decode("utf-8").splitlines().count(
                "[PyEmuera warning] " + oracle["diagnostic"]
            ) == 1,
            "occupied_slot_preserved": (
                run_dir / "variant" / ".pyemuera" / "saves" / f"{oracle['occupied_slot']}.json"
            ).is_dir(),
        }
        result["interpretation"] = "Compared the Native warning and continuation markers across the CLI output streams."
        result["comparison"] = {"native_log_sha256": oracle["native_log_sha256"], "checks": checks}
        accepted = all(checks.values())
    elif oracle:
        lines = stdout.decode("utf-8").splitlines()
        errors = stderr.decode("utf-8").splitlines()
        position = f"{oracle['file']}:{oracle['line']}: "
        checks = {
            "stop_location_and_diagnostic": any(
                position in line and line.endswith(": " + oracle["diagnostic"])
                for line in errors
            ),
            "pyemuera_error_exit": outcome == "exited" and returncode == 1,
        }
        if oracle.get("kind") == "declaration":
            checks["body_markers_absent"] = all(marker not in lines for marker in oracle["unreached_markers"])
        else:
            checks["before_marker"] = oracle["before"] in lines
            checks["continuation_absent"] = oracle["after"] not in lines
        result["interpretation"] = "Comparison of this replay with the recorded Native diagnostic, location and execution markers."
        result["comparison"] = {"native_log_sha256": oracle["native_log_sha256"], "checks": checks}
        accepted = all(checks.values())
    (run_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"OUTCOME {outcome} returncode={returncode}")
    if oracle:
        print("Stored observation comparison:", "PASS" if accepted else "FAIL")
    print(f"OUTPUT {run_dir}")
    return 0 if accepted else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--case", help="case_id from dev/save-load-difference-ledger.json")
    selection.add_argument("--all", action="store_true", help="select every ledger case")
    parser.add_argument("--run", action="store_true", help="run an available case")
    parser.add_argument("--pyz", type=Path, help="use the specified zipapp in isolated Python")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.run and not (args.case or args.all):
        parser.error("--run requires --case or --all")

    try:
        case_ids, rows, evidence_by_id = load_inventory()
        if not args.case and not (args.run and args.all):
            print_inventory(case_ids, rows, evidence_by_id)
            return 0
        if args.case and args.case not in rows:
            raise ValueError(f"unknown case_id: {args.case}")
        if args.run:
            runner = args.pyz.resolve() if args.pyz else CURRENT_RUNNER
            if args.pyz and (runner.suffix.lower() != ".pyz" or not runner.is_file()):
                raise ValueError("--pyz requires an existing .pyz file")
            output_root = make_output_root(args.output_root)
            outcomes = []
            for case_id in case_ids if args.all else [args.case]:
                row = rows[case_id]
                oracle = row.get("replay")
                if not oracle:
                    print(case_id, "has no comparison expectation")
                    outcomes.append(2)
                    continue
                for fmt in oracle.get("formats", [oracle.get("save_format", "json")]):
                    outcomes.append(run_case(case_id, row, output_root, args.timeout, fmt, runner))
            return max(outcomes)
        row = rows[args.case]
        if row["status"] == "unverified_original_missing":
            print(f"{args.case}\tORIGINAL INPUT UNVERIFIED / MISSING")
            print(row.get("missing_reason", "No verified raw input is imported."))
            return 2
        files = verify_case_files(row)
        print(
            f"{args.case}\t{row['status']}\t"
            f"{len(files)} hash-verified input files"
        )
        if row["status"] == "recovered_input":
            print("Source archive SHA-256:", row["source"]["archive_sha256"])
        else:
            print("Published fixture identity:", row["historical_original_identity"])
        if row.get("replay"):
            print("Pass --run to replay with the current checkout.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
