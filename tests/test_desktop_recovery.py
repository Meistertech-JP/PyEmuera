"""Window coordinates and diagnostics on a disconnected monitor."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


class DesktopRecovery(unittest.TestCase):
    def test_keep_negative_monitor_coordinates_and_recover_removed_screen(self):
        from tools.reference_gui.menus import visible_origin
        screens = [(-1920, 0, 0, 1080), (0, 0, 1280, 720)]
        self.assertEqual(visible_origin(-1500, 40, screens), "+-1500+40")
        self.assertEqual(visible_origin(-1500, 40, screens[1:]), "+8+8")
        self.assertEqual(visible_origin(30, -950, screens), "+8+8")
        self.assertEqual(visible_origin(2560, 30, screens), "+8+8")
        self.assertEqual(visible_origin(40, 52, screens), "+40+52")

    def test_headless_diagnose_has_no_game_or_translation_request(self):
        engine = os.environ.get("PYEMUERA_TEST_PYZ", str(Path(__file__).resolve().parents[1] / "run_pyemuera.py"))
        result = subprocess.run([sys.executable, "-B", "-S", engine, "--diagnose"],
                                capture_output=True, check=True, timeout=30,
                                env={**os.environ, "DISPLAY": "", "OPENAI_API_KEY": "canary-never-reveal"})
        self.assertNotIn(b"canary-never-reveal", result.stdout + result.stderr)
        report = json.loads(result.stdout)["items"]
        self.assertEqual(report["product"], "3.6.0")
        self.assertEqual(report["drawing"]["bitmap_route"], "GDI+" if os.name == "nt" else "portable")
        self.assertFalse(report["file"]["save_write_tested"])
        self.assertNotIn(str(Path.home()), str(report))
