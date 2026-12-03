"""RC entry. Run from a source ZIP or checkout on an interactive Windows desktop.

Set SURVEY_REPO to the independent Survey checkout containing the fixed native archive.
    python -X utf8 -B -S tests/host_probe_a08_rc.py
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    if os.name != "nt":
        raise SystemExit("The A08 RC test requires Windows with Tk and WinForms.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pyz", type=Path, default=Path(os.environ.get("PYEMUERA_TEST_PYZ") or ROOT / "PyEmuera.pyz"))
    parser.add_argument("--sha256", help="Require this engine digest before and after acceptance")
    args = parser.parse_args()
    engine = args.pyz.resolve(strict=True)
    digest = hashlib.sha256(engine.read_bytes()).hexdigest()
    if args.sha256 and digest != args.sha256.lower():
        parser.error(f"Expected engine SHA-256 {args.sha256}, found {digest}")
    os.environ["PYEMUERA_TEST_PYZ"] = str(engine)
    sys.path.insert(0, str(engine))
    import pyemuera
    if Path(pyemuera.__loader__.archive).resolve() != engine:
        raise RuntimeError("Unit tests must import the selected zipapp")
    from host_probe_inventory import work_dir
    temp = work_dir()
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(temp)
    tempfile.tempdir = str(temp)
    from host_probe_a08_native import run as original, REPO
    from host_probe_a08_actions import run as native_actions
    from host_probe_a08_tk import run as reference
    from host_probe_a08_reload_edges import run as native_edges
    if not REPO.is_dir():
        raise SystemExit("Set SURVEY_REPO to a Survey checkout containing the pinned commit")
    suite = unittest.TestSuite()
    loader = unittest.defaultTestLoader
    for module in ("host_probe_inventory","host_probe_controls","host_probe_controls_process","test_v2_debug_commands"):
        suite.addTests(loader.loadTestsFromName(module))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful() or result.skipped:
        return 1
    native = original()
    actions = native_actions()
    edges = native_edges()
    gui = reference()
    assert gui["live_after_save"] == 760 and native["first_start"]["native_save_button"]
    assert f"A08_START width={gui['saved_width']} font=18" in native["second_start"]["log"]
    assert native["first_start"]["topmost"] == [True,False,True] and gui["modal_topmost_restored"]
    assert edges == {"top_only":0,"recursive":17,"timed_default":"expired","deadline_elapsed_while_modal":True}
    assert actions["save_reboot_width"] == gui["reboot_width"]
    assert actions["after_title_cancel"] == gui["cancelled_title_sum"]
    for name,item in actions["replacement_calls"].items():
        assert item["dynamic_sum"] == gui["reload_sums"][name]
        assert item["static_target"] == gui["static_targets"][name]
    if hashlib.sha256(engine.read_bytes()).hexdigest() != digest:
        raise RuntimeError("Engine bytes changed during A08 acceptance")
    print(json.dumps({"pyz_sha256":digest,"tests":result.testsRun,"native":native,"native_actions":actions,"native_edges":edges,"reference":gui},
                     ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
