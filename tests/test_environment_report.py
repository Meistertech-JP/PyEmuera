"""Focused tests for the privacy-limited environment report."""
import json
import os
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tools.reference_gui import environment_report


class Host:
    def font_report(self):
        return {"requested": "Noto Sans", "selected": "Noto Sans JP",
                "resolved": "Noto Sans JP", "reason": "system match", "language": "ja",
                "extra": "must not pass"}


class App:
    host = Host()
    capabilities = {"client.attach", "get_state", "display.subscribe", "secret-value"}
    build_identifier = "build-abc"

    class Root:
        def winfo_exists(self):
            return True

        class Tcl:
            calls = []

            def call(self, *args):
                self.calls.append(args)
                return "8.6.15"

        tk = Tcl()

    root = Root()


class EnvironmentReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_report_has_observations_and_explicit_unknowns(self):
        data = environment_report.collect(App())
        items = data["items"]
        self.assertEqual(data["schema"], "pyemuera-environment-report-v1")
        self.assertEqual(items["product"], "3.6.0")
        self.assertEqual(items["build"], "build-abc")
        self.assertTrue("CPython" in items["python"] or "PyPy" in items["python"])
        self.assertEqual(items["communication"]["jsonl_v2"], "確認済 / Available")
        self.assertEqual(items["communication"]["receive_notifications"], "未確認 / Not verified")
        self.assertEqual(items["tcl_tk"], {"available": True, "tcl": "8.6.15", "tk": "8.6.15"})
        self.assertEqual(items["gui"], "Tk GUI active / Tk GUI稼働中")
        self.assertEqual(items["drawing"]["display"], "Tk PhotoImage (built-in PPM/PNG)")
        self.assertEqual(items["translation"]["enabled"], "未確認 / Not verified")
        self.assertEqual(items["font"], {"requested": "Noto Sans", "selected": "Noto Sans JP",
                                          "resolved": "Noto Sans JP", "reason": "system match",
                                          "language": "ja"})
        self.assertNotIn(("package", "require", "Tk"), App.Root.Tcl.calls)
        self.assertNotIn("secret-value", json.dumps(data, ensure_ascii=False))

    def test_private_font_values_are_omitted(self):
        class PrivateHost:
            def font_report(self):
                return {"requested": "https://example.invalid/?key=secret",
                        "selected": r"C:\Users\private\font.ttf", "resolved": "Safe Font"}

        class PrivateApp:
            host = PrivateHost()
            capabilities = ()

        result = environment_report.collect(PrivateApp())
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("example.invalid", encoded)
        self.assertNotIn("secret", encoded)
        self.assertEqual(result["items"]["font"], {"resolved": "Safe Font"})

    def test_import_does_not_import_tkinter(self):
        source_root = Path(__file__).resolve().parents[1]
        code = (
            "import sys; sys.path.insert(0, " + repr(str(source_root)) + "); "
            "import tools.reference_gui.environment_report; "
            "assert 'tkinter' not in sys.modules"
        )
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": "",
               "SystemRoot": os.environ.get("SystemRoot", ""), "PYTHONDONTWRITEBYTECODE": "1"}
        completed = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(self.folder),
                                   env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_preview_text_is_bilingual_and_report_does_not_expose_paths(self):
        report = environment_report.collect()
        ja = environment_report._display_lines(report, "ja")
        en = environment_report._display_lines(report, "en")
        self.assertNotIn(str(Path(__file__).resolve()), ja + en)
        self.assertIn("Python:", ja)
        self.assertIn("Python:", en)
        self.assertIn("SHA-256", ja)
        self.assertIn("SHA-256", en)
        self.assertIn("個人設定", ja)
        self.assertIn("personal settings", en)

    def test_tcl_probe_does_not_load_tk_without_existing_root(self):
        result = environment_report._tk_version()
        self.assertTrue(result["available"])
        self.assertTrue(result["tcl"])
        self.assertEqual(result["tk"], "未確認 / Not verified")

    def test_missing_zlib_is_reported_without_failing_collection(self):
        original_import = __import__

        def without_zlib(name, *args, **kwargs):
            if name == "zlib":
                raise ImportError("unavailable")
            return original_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=without_zlib):
            result = environment_report._compression_report()
        self.assertEqual(result["zlib"], "利用不可 / Unavailable")

    def test_running_pyz_hash_contains_no_path(self):
        payload = b"small test pyz fixture"
        with tempfile.NamedTemporaryFile(dir=self.folder, suffix=".pyz", delete=False) as stream:
            stream.write(payload)
            stream.flush()
            candidate = Path(stream.name)
        try:
            with mock.patch.object(sys, "argv", [stream.name]):
                digest = environment_report._pyz_digest()
        finally:
            candidate.unlink()
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertNotIn(str(self.folder), digest)
