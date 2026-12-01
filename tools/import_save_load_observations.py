"""Reproduce or verify the selected SAVE/LOAD observations from the survey release."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "tests/fixtures/survey-save-load/observations.json"
ARCHIVE_SHA = "50d3f67a817a02dc9d35ac7ca42f6f5a57767f35e5010fe3cf2e80c09c9c0cd1"
COMMIT = "1306dcfe74a1b4fb0b6f42e08c8683b377cbf415"


def extract(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Unexpected survey release SHA-256")
    ledger = json.loads((ROOT / "dev/save-load-difference-ledger.json").read_text("utf-8"))
    with ZipFile(archive) as source:
        def read(path):
            return source.read("candidate/" + path)

        register = {r["case_id"]: r for r in map(json.loads, read(
            "evidence/case-register-2898-20261117/cases.jsonl").splitlines())}
        observed = {r["id"]: r for r in json.loads(read(
            "evidence/saved-case-observations/observations.json"))["records"]}
        decision = json.loads(read("evidence/legacy226-restored/assets/U0024.json"))
        rows = []
        for case in ledger["cases"]:
            key = case["case_id"]
            entry = register[key]
            if entry["scenario_verdict"] != case["survey_verdict"]:
                raise ValueError(key)
            row = {"case_id": key, "invocation": entry["fields"]["invocation"],
                   "survey_verdict": entry["scenario_verdict"]}
            if key in observed:
                row["saved_observation"] = observed[key]
            elif key == "LOADGLOBAL_CORRUPT_TRUNCATION_20261115" and key in decision["case_ids"]:
                row["joint_adjudication"] = {k: decision[k] for k in (
                    "case_ids", "accepted_scope", "out_of_scope_limits")}
            else:
                raise ValueError(f"No source for {key}")
            rows.append(row)
    if len({r["case_id"] for r in rows}) != 36 or len(rows) != 36:
        raise ValueError("Unexpected case inventory")
    result = {"repository": "Meistertech-JP/Emuera-Compatibility-Survey", "commit": COMMIT,
              "archive_sha256": ARCHIVE_SHA, "cases": rows}
    return (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    expected = extract(args.archive)
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_bytes(expected)
    if expected != OUTPUT.read_bytes():
        raise SystemExit("Survey projection differs")
    print("36 cases verified", hashlib.sha256(expected).hexdigest())
