"""Verify the 3.1.0 survey requirement trace against shipped regression inputs."""
import argparse
from collections import Counter
from functools import cache
from hashlib import file_digest, sha256
import json
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / "dev/SURVEY_REGRESSION_REQUIREMENT_TRACE.json"
REQUIREMENTS = "evidence/694-target-trace-20261117/requirements/requirements.jsonl"
SURVEY_COMMIT = "dcad6d8c5587b0e4c2574c16aa717d432c6997fc"
SURVEY_SHA256 = "61edf167686950760c7da8695df05d0495950170a55b0f8d0daecc6b902ba86e"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_bytes(raw, sha, name):
    require(sha256(raw).hexdigest() == sha, f"SHA-256 mismatch: {name}")
    return raw


@cache
def read_manifest(name, sha):
    path = (ROOT / name).resolve()
    require(path.is_relative_to(ROOT / "tests/fixtures"), f"Invalid fixture path: {name}")
    return json.loads(verify_bytes(path.read_bytes(), sha, name))


def selected(document, pointer):
    require(not pointer or pointer.startswith("/"), f"Invalid JSON pointer: {pointer}")
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        document = document[int(token)] if isinstance(document, list) else document[token]
    return document


def verify_local(trace):
    imports = json.loads((ROOT / "dev/SURVEY_REGRESSION_IMPORT.json").read_bytes())
    counts = Counter()
    dedicated = Counter()
    require(len(trace["cases"]) == 953, "Expected 953 historical cases")
    for case_id, row in trace["cases"].items():
        binding = row["fixture_or_condition"]
        entry = imports["cases"][case_id]
        group = imports["groups"][entry["group"]]
        require(entry["pointer"] == binding["pointer"], f"Import pointer mismatch: {case_id}")
        require(group["manifest"] == binding["manifest"] and
                group["manifest_sha256"] == binding["manifest_sha256"],
                f"Import manifest mismatch: {case_id}")
        manifest = read_manifest(binding["manifest"], binding["manifest_sha256"])
        if "case_map" in binding:
            manifest = read_manifest(binding["case_map"], binding["case_map_sha256"])
        condition = selected(manifest, binding["pointer"])
        raw = json.dumps(condition, sort_keys=True, ensure_ascii=False).encode("utf-8")
        verify_bytes(raw, binding["condition_sha256"], case_id)
        original, added = row["original_typed_requirement_ids"], row["additional_witnesses"]
        require(bool(original) != bool(added), f"Ambiguous witness binding: {case_id}")
        require(all(w["receipt"] in trace["receipt_files"] and w["requirement_ids"] for w in added),
                f"Missing witness receipt: {case_id}")
        if not row["formal_test_ids"]:
            replay_tool = {"save-load": "replay_survey_save_load.py",
                           "width-analysis": "replay_width_analysis.py"}.get(entry["group"])
            require(row["regression_evidence_type"] == "dedicated_replay" and replay_tool is not None
                    and group["replay"].split()[3] == f"tools/{replay_tool}"
                    and (ROOT / "tools" / replay_tool).is_file(), f"Missing replay entry: {case_id}")
            dedicated[entry["group"]] += 1
        counts["original_typed_target_links" if original else "additional_scoped_witnesses"] += 1
    require(dict(counts) == trace["counts"], "Case totals disagree with trace")
    require(dedicated == {"save-load": 36, "width-analysis": 8}, "Dedicated replay totals disagree")
    return dict(dedicated)


def verify_survey(trace, path):
    require(trace["survey_zip_sha256"] == SURVEY_SHA256, "Survey release pin changed")
    with path.open("rb") as stream:
        allowed = {SURVEY_SHA256, *trace.get("verified_catalog_compatible_zip_sha256", [])}
        require(file_digest(stream, "sha256").hexdigest() in allowed, "Survey ZIP SHA-256 mismatch")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            catalog = json.loads(verify_bytes(archive.read("results/survey.json"),
                                 trace["survey_catalog_sha256"], "survey catalog"))
            raw = verify_bytes(archive.read(REQUIREMENTS), trace["requirements_sha256"], "survey requirements")
    scenarios = {row["case_id"]: row for row in catalog["main_scenarios"]}
    requirements = {row["requirement_id"]: row["typed_key"] for row in map(json.loads, raw.splitlines())}
    require(len(scenarios) == 2898 and len(requirements) == 3359, "Unexpected survey inventory")
    for case_id, row in trace["cases"].items():
        scenario = scenarios[case_id]
        require(scenario["scenario_verdict"] == row["historical_verdict"],
                f"Historical verdict mismatch: {case_id}")
        ids = set(row["original_typed_requirement_ids"])
        for witness in row["additional_witnesses"]:
            ids.update(witness["requirement_ids"])
            for related in witness["related_structural_requirements"]:
                require(requirements[related]["kind"] == "structural_syntax",
                        f"Invalid related structural requirement: {case_id} {related}")
        require(all(requirements[req] in scenario["targets"] for req in ids),
                f"Typed requirement mismatch: {case_id}")


def verify_run(trace, path, pyz):
    run = json.loads(path.read_bytes())
    require(run["suite"] == "release" and run["successful"], "Expected a successful release run")
    expected_pyz = trace["product_pyz_sha256"]
    if pyz is not None:
        require(pyz.is_file() and pyz.suffix.lower() == ".pyz", "--pyz must select an existing pyz file")
        with pyz.open("rb") as stream:
            expected_pyz = file_digest(stream, "sha256").hexdigest()
    require(run["pyz_sha256"] == expected_pyz, "Release result uses a different pyz")
    for case_id, row in trace["cases"].items():
        for test in row["formal_test_ids"]:
            result = run["results"][test]
            if result["outcome"] == "PASS":
                continue
            require(any(item["case_id"] == case_id and item["test_id"] == test
                        and item["outcome"] == result["outcome"] and item["reason"] == result.get("reason")
                        for item in trace["platform_skips"]), f"Unexpected test outcome: {case_id} {test}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--survey-zip", type=Path, help=f"optional survey candidate at {SURVEY_COMMIT}")
    parser.add_argument("--release-result", type=Path, help="optional formal runner result for the pinned pyz")
    parser.add_argument("--pyz", type=Path, help="bind --release-result to the SHA-256 of this pyz")
    args = parser.parse_args()
    if args.pyz is not None and args.release_result is None:
        parser.error("--pyz requires --release-result")
    trace = json.loads(TRACE.read_bytes())
    require(trace["survey_zip_sha256"] == SURVEY_SHA256, "Survey release pin changed")
    dedicated = verify_local(trace)
    if args.survey_zip:
        verify_survey(trace, args.survey_zip)
    if args.release_result:
        verify_run(trace, args.release_result, args.pyz)
    print(json.dumps({"local_cases": len(trace["cases"]), **trace["counts"],
                      "dedicated_replay_cases": dedicated, "survey_commit": SURVEY_COMMIT,
                      "survey_zip_checked": bool(args.survey_zip),
                      "formal_result_checked": bool(args.release_result)}))


if __name__ == "__main__":
    main()
