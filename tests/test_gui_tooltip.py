"""Exercise ERB tooltip settings over the wire and the mapped reference window."""
import tempfile
import time
import unittest
from pathlib import Path
import sys

from test_reference_gui_product import backend_path, WORK
from reference_gui_support import create_tk_root
from tools.reference_gui.wire import Pipe


class TooltipTest(unittest.TestCase):
    def test_erb_title_colors_delay_duration_and_leave(self):
        root = create_tk_root(self)
        from tools.reference_gui.client import Client

        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as folder:
            game = Path(folder)
            (game / "CSV").mkdir()
            (game / "ERB").mkdir()
            (game / "ERB/MAIN.ERB").write_text(
                '@MAIN\nTOOLTIP_SETDELAY 90\nTOOLTIP_SETDURATION 220\n'
                'TOOLTIP_SETCOLOR 0x123456,0xffedba\n'
                'A=GCREATE(1,8,8)\nA=GCLEAR(1,0xff000007)\n'
                'A=GSETCOLOR(1,0xff000000,2,6)\nA=GSETCOLOR(1,0x7f000007,3,6)\n'
                'A=GSETCOLOR(1,0xff000008,4,6)\nA=CBGSETBMAPG(1)\n'
                'A=CBGSETBUTTONSPRITE(7,"absent","absent",0,0,-1,"Map details")\n'
                'A=CBGSETBUTTONSPRITE(0,"absent","absent",0,0,-1,"Zero details")\n'
                'HTML_PRINT "<button value=\'7\' title=\'Seven details\'>Seven</button>"\n'
                'INPUT\nQUIT\n', encoding="utf-8-sig")
            pipe = Pipe([sys.executable, "-B", "-S", str(backend_path()), str(game),
                         "--entry", "MAIN", "--jsonl-api", "--jsonl-version", "2"])
            self.addCleanup(pipe.close)
            app = Client(root, pipe)

            def wait(predicate, timeout=4):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    root.update()
                    if predicate():
                        return
                    time.sleep(.005)
                self.fail(f"Tooltip checkpoint timed out ({app.status.get()})")

            wait(lambda: app.input and app.hover_regions)
            hit = next(r for r in app.hover_regions if r.get("title") == "Seven details")
            self.assertEqual(app.tooltip_settings, {
                "delay": 90, "duration": 220, "foreground": 0x123456, "background": 0xffedba})
            x = hit["x"] + 1
            y = round(hit["y"] - app.canvas.canvasy(0)) + 1

            def motion():
                app.canvas.event_generate("<Motion>", x=x, y=y)

            motion()
            self.assertIsNone(app.tooltip.window)
            app.canvas.event_generate("<Leave>")
            self.assertIsNone(app.tooltip.job)
            motion()
            wait(lambda: app.tooltip.window and app.tooltip.window.winfo_ismapped())
            label, = app.tooltip.window.winfo_children()
            self.assertEqual((label.cget("text"), label.cget("foreground"), label.cget("background")),
                             ("Seven details", "#123456", "#ffedba"))
            if sys.platform == "win32":
                from test_reference_gui_product import native_capture
                rgb, width, height = native_capture(label, game / "hint.png")
                colors = {rgb[i:i+3] for i in range(0, len(rgb), 3)}
                self.assertEqual(len(rgb), 3 * width * height)
                self.assertIn(bytes.fromhex("ffedba"), colors)
                self.assertIn(bytes.fromhex("123456"), colors)
            wait(lambda: app.tooltip.window is None)
            self.assertIsNotNone(app.tooltip.target)
            app.canvas.event_generate("<Leave>")
            self.assertIsNone(app.tooltip.target)
            map_y = app.canvas.winfo_height() - 2
            self.assertLessEqual(hit["y"], app.canvas.canvasy(map_y))
            self.assertLess(app.canvas.canvasy(map_y), hit["y"] + hit["height"])
            self.assertLessEqual(hit["x"], 1)
            self.assertLess(4, hit["x"] + hit["width"])
            app.canvas.event_generate("<Motion>", x=1, y=map_y)
            wait(lambda: app.tooltip.window and app.tooltip.window.winfo_ismapped())
            label, = app.tooltip.window.winfo_children()
            self.assertEqual(label.cget("text"), "Map details")
            app.canvas.event_generate("<Motion>", x=2, y=map_y)
            self.assertEqual(app.pictures.hovered, 0)
            self.assertIsNone(app.tooltip.target)
            self.assertIsNone(app.tooltip.window)
            app.canvas.event_generate("<Motion>", x=3, y=map_y)
            self.assertIsNone(app.pictures.hovered)
            wait(lambda: app.tooltip.window and app.tooltip.window.winfo_ismapped())
            label, = app.tooltip.window.winfo_children()
            self.assertEqual(label.cget("text"), "Seven details")
            app.canvas.event_generate("<Motion>", x=4, y=map_y)
            self.assertEqual(app.pictures.hovered, 8)
            self.assertIsNone(app.tooltip.target)
            self.assertIsNone(app.tooltip.job)
            app.submit(value={"type":"integer", "value":"7"})
            wait(lambda: app.status.get() == "exited")
            app.request("shutdown")
            wait(lambda: pipe.proc.poll() is not None)
            self.assertEqual(pipe.proc.returncode, 0)
