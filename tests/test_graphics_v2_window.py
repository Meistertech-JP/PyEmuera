"""A05/A06: capture the real Tk canvas while a v2 child runs the ERB input waits."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from test_reference_gui_product import backend_path, native_capture
from tools.reference_gui.wire import Pipe


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / '.work/3.2.0/graphics-window'
# The click and colors are the Native graphics-interaction-20261126 observations.
GAME = """@MAIN
A=GCREATE(10,6,6)
A=GCLEAR(10,0xff0000ff)
A=GCREATE(11,2,1)
A=GSETCOLOR(11,0x80ff0000,1,0)
A=SPRITECREATE("cut",11,1,0,1,1)
A=GCREATE(12,1,1)
A=GCLEAR(12,0xff0000ff)
A=GDRAWSPRITE(12,"cut")
A=CBGSETG(10,80,-172,1)
A=CBGSETG(12,81,-175,-1)
A=GCREATE(1,6,6)
A=GCLEAR(1,0xff00ff00)
A=GCREATE(2,6,6)
A=GCLEAR(2,0xffff00ff)
A=GCREATE(3,70,176)
A=GSETCOLOR(3,0xff000007,69,0)
A=SPRITECREATE("normal",1)
A=SPRITECREATE("selected",2)
A=CBGSETBMAPG(3)
A=CBGSETBUTTONSPRITE(7,"normal","selected",67,-172,-1,"id 7")
INPUT
PRINTFORML BUTTON_RESULT={RESULT}
INPUTMOUSEKEY
PRINTFORML MOUSEKEY={RESULT:0},{RESULT:1},{RESULT:2},{RESULT:3},{RESULT:4}
A=CBGCLEAR()
A=GCLEAR(1,0xff00ffff)
A=GCLEAR(2,0xffffff00)
A=SPRITEANIMECREATE("cycle",6,6)
A=SPRITEANIMEADDFRAME("cycle",1,0,0,6,6,0,0,150)
A=SPRITEANIMEADDFRAME("cycle",2,0,0,6,6,0,0,150)
A=CBGSETSPRITE("cycle",67,-172,-1)
A=SETANIMETIMER(70)
INPUT
REDRAW 0
PRINTL TIMED_WINDOW
TINPUT 1500,0,0
QUIT
"""


@unittest.skipUnless(os.name == 'nt', 'Win32 client-surface capture')
class GraphicsWindow(unittest.TestCase):
    def test_hover_click_and_untimed_animation(self):
        import tkinter as tk
        from tools.reference_gui.client import Client

        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ARTIFACTS) as tmp:
            game = Path(tmp)
            (game / 'ERB').mkdir()
            (game / 'CSV').mkdir()
            (game / 'ERB/Main.ERB').write_text(GAME, encoding='utf-8-sig')
            root = tk.Tk()
            self.addCleanup(root.destroy)
            root.geometry('400x360')
            trace = (ARTIFACTS / 'a06.jsonl').open('wb')
            self.addCleanup(trace.close)
            pipe = Pipe([sys.executable, '-B', '-S', str(backend_path()), str(game),
                         '--entry', 'MAIN', '--jsonl-api', '--jsonl-version', '2'], trace)
            self.addCleanup(pipe.close)
            app = Client(root, pipe)

            def wait(check):
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    root.update()
                    if check():
                        return
                    self.assertFalse(app.status.get().startswith('Runtime error'), app.status.get())
                    time.sleep(.004)
                self.fail(f'GUI checkpoint timed out: {app.status.get()}, frame {app.frame.get("frame_id")}')

            def lines():
                return [n.get('text') for n in app.nodes.values()]

            def click(x, y):
                app.canvas.event_generate('<ButtonPress-1>', x=x, y=y)
                app.canvas.event_generate('<ButtonRelease-1>', x=x, y=y)

            def point_color(path):
                root.update_idletasks()
                rgb, width, height = native_capture(app.canvas, path)
                pos = 3 * ((height - 176) * width + 69)
                return rgb[pos:pos + 3]

            wait(lambda: app.input and app.pictures and app.pictures.map and not app.frames and app.viewport_size ==
                 (app.canvas.winfo_width(), app.canvas.winfo_height()))
            canvas = app.canvas
            y = canvas.winfo_height() - 176
            self.assertGreater(y, 0)
            rgb, width, _ = native_capture(canvas, ARTIFACTS/'composite.png')
            start = 3 * (y * width + 81)
            self.assertEqual(rgb[start:start + 6], bytes.fromhex('80007f0000ff'))
            canvas.event_generate('<Motion>', x=1, y=1)
            self.assertEqual(point_color(ARTIFACTS/'normal.png'), bytes.fromhex('00ff00'))
            canvas.event_generate('<Motion>', x=69, y=y)
            self.assertEqual(point_color(ARTIFACTS/'hover.png'), bytes.fromhex('ff00ff'))
            ordinary_id = app.input['input_id']
            click(69, y)
            # A subsequent state request is a barrier after the click response.
            state = []
            app.request('get_state', {}, state.append)
            wait(lambda: state)
            self.assertEqual((state[0]['phase'], app.input['input_id']), ('input', ordinary_id))
            app.entry.insert(0, '23')
            app.submit()
            wait(lambda: app.input and app.input['kind'] == 'mousekey' and 'BUTTON_RESULT=23' in lines())
            click(69, y)
            wait(lambda: app.input and app.input['kind'] == 'integer' and
                 'MOUSEKEY=1,1048576,69,-176,7' in lines())
            expected = {bytes.fromhex('00ffff'): 'cyan', bytes.fromhex('ffff00'): 'yellow'}
            wait_id = app.input['input_id']
            frames = set()
            colors = set()
            def saw_both():
                fid = app.frame['frame_id']
                if fid not in frames:
                    frames.add(fid)
                    path = ARTIFACTS/'frame.png'
                    pixel = point_color(path)
                    self.assertIn(pixel, expected)
                    path.replace(ARTIFACTS / (expected[pixel] + '.png'))
                    colors.add(pixel)
                return len(colors) == 2
            wait(saw_both)
            self.assertEqual(app.input['input_id'], wait_id)
            app.submit(value={'type':'integer', 'value':'0'})
            wait(lambda: app.input and app.input['input_id'] != wait_id and
                 'TIMED_WINDOW' in lines() and not app.frames)
            timed_frame = app.frame['frame_id']
            first = point_color(ARTIFACTS / 'timed.png')
            self.assertIn(first, expected)
            end = time.monotonic() + .45
            while time.monotonic() < end:
                root.update()
                self.assertEqual(app.frame['frame_id'], timed_frame)
                sample = ARTIFACTS / 'timed-sample.png'
                color = point_color(sample)
                if color != first:
                    sample.replace(ARTIFACTS / 'timed-changed.png')
                self.assertEqual(color, first, 'Timed wait repainted without a runtime frame')
                time.sleep(.02)
            app.request('shutdown')
            wait(lambda: pipe.proc.poll() is not None)
            self.assertEqual(pipe.proc.returncode, 0)
            pipe.close()
            records = [json.loads(row)['message'] for row in (ARTIFACTS/'a06.jsonl').read_bytes().splitlines()]
            reads = [(v['params']['asset_id'], v['params']['asset_revision'], v['params']['offset'])
                     for v in records if v.get('method') == 'asset.read']
            self.assertGreaterEqual(len(reads), 5)
            self.assertEqual(len(reads), len(set(reads)))
