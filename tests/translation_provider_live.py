"""Opt-in real acceptance on exactly three presets and synthetic inputs only.

From the source root: python -B -S tests/translation_provider_live.py local-plamo3
Substitute deepl-free or openai for the corresponding credential-backed check.
Set PYEMUERA_TEST_PYZ to verify a packaged runtime.
Only the live runner uses these fixed English/Japanese acceptance heuristics.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
backend = Path(os.environ.get("PYEMUERA_TEST_PYZ", ROOT)).resolve(strict=True)
sys.path.insert(0, str(backend))
import pyemuera
if backend.is_file() and not Path(pyemuera.__file__).is_relative_to(backend):
    raise RuntimeError("Selected translation module did not load from the requested pyz")
from pyemuera.translation.profiles import ProviderError, parse_profile
from pyemuera.translation.providers import probe, translate

SAMPLES = (("ja", "en", "青い箱には42個の石があります。", "42"),
           ("en", "ja", "The red box contains 17 keys.", "17"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=("deepl-free","openai","local-plamo3"))
    route = parser.parse_args().route
    config = json.loads((ROOT/"examples/translation"/(route+".json")).read_bytes())
    record = {"route":route, "model":config.get("model"), "max_attempts":1, "samples":[]}
    key = config.get("api_key_env")
    try:
        if key and not os.environ.get(key):
            record.update(status="BLOCKED_EXTERNAL", missing_environment_variable=key)
        else:
            status = probe(parse_profile(config))
            if route == "deepl-free":
                record["language_pair_available"] = (
                    {"ja","en"} <= {s.lower() for s in status["source_languages"]} and
                    {"en-us","ja"} <= {s.lower() for s in status["target_languages"]})
                if not record["language_pair_available"]:
                    raise ProviderError("unsupported_language")
            else:
                record["readiness"] = status
                if not status.get("model_available"):
                    raise ProviderError("model_unavailable")
            for src,dst,text,token in SAMPLES:
                target = "en-US" if route=="deepl-free" and dst=="en" else dst
                p=parse_profile(dict(config, source_lang=src, target_lang=target, max_attempts=1))
                output, = translate(p,[text])
                if dst=="en":
                    terms=(r"\bblue\b",r"\bbox\b",r"\b(stones?|rocks?|pebbles?)\b")
                    language_ok=re.search(r"[a-z]",output,re.I) and not re.search(r"[ぁ-ヿ一-龯]",output)
                else:
                    terms=("赤","箱","[鍵カキ]")
                    language_ok=re.search(r"[ぁ-ヿ一-龯]",output)
                ok=bool(token in output and language_ok and all(re.search(t,output,re.I) for t in terms)
                        and "<|plamo:" not in output and text not in output)
                record["samples"].append(dict(source=text, target_lang=target, translation=output, accepted=ok))
            record["status"] = "PASS" if all(r["accepted"] for r in record["samples"]) else "FAIL"
    except ProviderError as exc:
        record.update(status=("BLOCKED_EXTERNAL" if exc.code in (
            "auth","connection","model_unavailable","unsupported_model","quota","rate_limit","timeout",
            "service_unavailable","deadline") else "FAIL"), error=exc.code, http_status=exc.status)
    print(json.dumps(record, ensure_ascii=True, indent=2))
    return {"PASS":0, "FAIL":1, "BLOCKED_EXTERNAL":2}[record["status"]]


if __name__=="__main__":
    raise SystemExit(main())
