"""Compare analysis-mode warning lines with the two saved v24 runs per case."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def checked_bytes(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"fixture hash mismatch: {path.name}")
    return data


def main():
    root = Path(__file__).resolve().parents[1]
    fixtures = root / "tests/fixtures/survey-width-analysis"
    manifest = json.loads((fixtures / "cases.json").read_bytes())
    config = checked_bytes(fixtures / "emuera.config", manifest["config_sha256"])
    original_ids = {row["analysis_case_id"]: row["case_id"] for row in manifest["historical_checks"]}
    for case in manifest["cases"]:
        script = checked_bytes(fixtures / case["fixture"], case["fixture_sha256"])
        with TemporaryDirectory() as temp:
            game = Path(temp)
            erb = game / "ERB"
            erb.mkdir()
            (game / "CSV").mkdir()
            path = erb / "SEARCHBOUND01.ERB"
            path.write_bytes(script)
            (game / "emuera.config").write_bytes(config)
            log = game / "Analysis.log"
            subprocess.run([sys.executable, "-I", "-X", "utf8", root / "PyEmuera.pyz",
                            "--analysis", erb, "--analysis-root", game, "--analysis-log", log],
                           cwd=game, check=True, capture_output=True, timeout=30)
            lines = log.read_text(encoding="utf-16").splitlines()
            warnings = [line for line in lines if line.startswith("警告")]
            if warnings != [f"警告Lv2:{path}:{case['warning']}"]:
                raise ValueError(f"{case['case_id']}: unexpected warnings: {warnings!r}")
            if lines[-1] != "ファイル解析終了：Analysis.logに出力します":
                raise ValueError(f"{case['case_id']}: missing analysis completion")
            print(case["case_id"], "PASS")
            report = game / "check.json"
            run = subprocess.run([sys.executable, "-I", "-X", "utf8", root / "PyEmuera.pyz",
                                  game, "--check", "--report", report], cwd=game,
                                 capture_output=True, timeout=30)
            issues = json.loads(report.read_bytes())["issues"]
            message = case["warning"].split("行目:", 1)[1]
            observed = [(issue["file"], issue["line"], issue["message"]) for issue in issues]
            if run.returncode != 2 or observed != [("ERB/SEARCHBOUND01.ERB", 2, message)]:
                raise ValueError(f"{original_ids[case['case_id']]}: unexpected check result {observed!r}")
            print(original_ids[case["case_id"]], "PASS")


if __name__ == "__main__":
    main()
