"""A06 native redraw matrix, observed with GetPixel on the mapped Tk canvas."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from reference_gui_support import create_tk_root
from test_reference_gui_product import WORK, backend_path
from tools.reference_gui.wire import Pipe


@unittest.skipUnless(os.name == "nt", "Reads the Windows Tk client surface")
class AnimationPresentation(unittest.TestCase):
    def test_ordinary_hidden_and_shown_countdown_in_both_redraw_modes(self):
        root = create_tk_root(self)
        import ctypes
        from ctypes import wintypes as wt
        from tools.reference_gui.client import Client

        # Native EmueraConsole.tickRedrawTimer bypasses REDRAW for ordinary waits.
        # tickTimer updates a displayed countdown via changeLastLine/RefreshStrings.
        cases = [(mode, command, expected) for mode in (1, 0) for command, expected in (
            ("INPUT", True), ("TINPUT 2200,0,0", False), ("TINPUT 2200,0,1", bool(mode)))]
        setup = [
            "@MAIN","A=GCREATE(1,6,6)","A=GCLEAR(1,0xff00ffff)",
            "A=GCREATE(2,6,6)","A=GCLEAR(2,0xffffff00)",'A=SPRITEANIMECREATE("a",6,6)',
            'A=SPRITEANIMEADDFRAME("a",1,0,0,6,6,0,0,130)',
            'A=SPRITEANIMEADDFRAME("a",2,0,0,6,6,0,0,130)',
            'A=CBGSETSPRITE("a",213,-60,-1)', "A=SETANIMETIMER(35)"]
        for i,(mode,command,_) in enumerate(cases):
            setup.extend([f"REDRAW {mode}", f"PRINTL stage {i}", command])
        setup.append("QUIT")
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            game = Path(tmp)
            (game/"CSV").mkdir()
            (game/"ERB").mkdir()
            (game/"ERB/Main.ERB").write_text("\n".join(setup), encoding="utf-8-sig")
            root.geometry("420x240")
            pipe = Pipe([sys.executable, "-B", "-S", str(backend_path()), str(game), "--entry", "MAIN",
                         "--jsonl-api", "--jsonl-version", "2"])
            self.addCleanup(pipe.close)
            app = Client(root, pipe)
            def wait(check):
                end = time.monotonic() + 5
                while time.monotonic() < end:
                    root.update()
                    if check():
                        return
                    time.sleep(.004)
                self.fail(f"Missing GUI checkpoint: {app.status.get()}")

            user = ctypes.WinDLL("user32")
            gdi = ctypes.WinDLL("gdi32")
            user.GetDC.argtypes, user.GetDC.restype = [wt.HWND], wt.HDC
            user.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
            gdi.GetPixel.argtypes, gdi.GetPixel.restype = [wt.HDC, ctypes.c_int, ctypes.c_int], wt.DWORD
            hwnd = app.canvas.winfo_id()
            dc = user.GetDC(hwnd)
            self.assertTrue(dc)
            self.addCleanup(user.ReleaseDC, hwnd, dc)
            observations = []
            for i, (mode,command,expected) in enumerate(cases):
                wait(lambda: app.input and app.input["input_id"] == str(i+1)
                     and any(n.get("text") == f"stage {i}" for n in app.nodes.values()))
                samples = []
                end = time.monotonic() + .60
                while time.monotonic() < end:
                    root.update()
                    color = gdi.GetPixel(dc, 215, app.canvas.winfo_height()-63)
                    samples.append((app.frame["frame_id"], color))
                    time.sleep(.012)
                observations.append({"redraw":mode,"wait":command,"samples":samples})
                app.submit(value={"type":"integer","value":"0"})
            app.request("shutdown")
            wait(lambda: pipe.proc.poll() is not None)
            self.assertEqual(pipe.proc.returncode, 0)
            name = "pyz" if os.environ.get("PYEMUERA_TEST_PYZ") else "source"
            (WORK/f"a06-tk-{name}.json").write_text(json.dumps(observations), encoding="utf-8")
            for (mode,command,expected), observation in zip(cases,observations):
                with self.subTest(redraw=mode, wait=command):
                    samples = observation["samples"]
                    colors = {c for _, c in samples}
                    self.assertLessEqual(colors, {0x00ffff,0xffff00})
                    self.assertEqual(len(colors), 2 if expected else 1)
                    for (fid, color), (next_id, next_color) in zip(samples, samples[1:]):
                        if color != next_color:
                            self.assertNotEqual(fid, next_id)
