"""Focused JSONL v2 checks of native input selection and load-time GUI state."""
import unittest

from test_jsonl_v2_process import Peer


class StartupButtons(unittest.TestCase):
    def value(self, peer, name):
        return peer.call("get_variable", {"name": name})["result"]["variable"]["value"]

    def pointer(self, peer, wait, snapshot, label):
        node = next(n for n in snapshot["nodes"] if n.get("src") == label or n["text"] == label)
        hit = next(h for h in snapshot["hit_regions"] if h["node_id"] == node["node_id"])
        reply = peer.call("input.pointer", {
            "input_id": wait["input_id"], "frame_id": snapshot["frame_id"],
            "layout_revision": snapshot["layout_revision"], "x": hit["x"],
            "y": hit["y"] - snapshot["scroll_y"], "action": "down", "button": 1,
        })
        self.assertTrue(reply["ok"], reply)
        return reply["result"]["accepted"]

    def test_html_and_printbutton_selection_by_wait(self):
        peer = Peer(self, """REDRAW 0
HTML_PRINT "<button value=' +00200 '>number</button>"
INPUT
A = RESULT
PRINTBUTTON "plain", "0034"
PRINTL
HTML_PRINT "<button value='9223372036854775808'>over</button><button value='go'>word</button><button value='-9223372036854775808'>min</button>"
INPUT
B = RESULT
HTML_PRINT "<button value=' +00200 '>repeat</button>"
INPUTS
STR:0 '= RESULTS
HTML_PRINT "<button value='go'>choose</button>"
INPUTS
QUIT""")
        peer.attach()
        wait = peer.event("input.requested")
        screen = peer.call("display.snapshot")["result"]
        self.assertTrue(self.pointer(peer, wait, screen, "number"))
        wait = peer.event("input.requested")
        self.assertEqual(self.value(peer, "A"), "200")
        screen = peer.call("display.snapshot")["result"]
        for label in ("plain", "over", "word"):
            self.assertFalse(self.pointer(peer, wait, screen, label), label)
        self.assertTrue(self.pointer(peer, wait, screen, "min"))
        wait = peer.event("input.requested")
        self.assertEqual(self.value(peer, "B"), "-9223372036854775808")
        self.assertTrue(self.pointer(peer, wait, peer.call("display.snapshot")["result"], "repeat"))
        wait = peer.event("input.requested")
        self.assertEqual(self.value(peer, "STR:0"), " +00200 ")
        self.assertTrue(self.pointer(peer, wait, peer.call("display.snapshot")["result"], "choose"))
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        self.assertEqual(self.value(peer, "RESULTS"), "go")

    def test_html_image_button_timed_integer(self):
        peer = Peer(self, """REDRAW 0
A = GCREATE(1,8,8)
A = SPRITECREATE("icon",1)
HTML_PRINT "<button value='-0007'><img src='icon'></button>"
TINPUT 10000, 19
QUIT""")
        peer.attach()
        wait = peer.event("input.requested")
        self.assertEqual(wait["kind"], "timed_integer")
        screen = peer.call("display.snapshot")["result"]
        self.assertTrue(any(n["type"] == "image" and n["value"] == "-0007" for n in screen["nodes"]))
        self.assertTrue(self.pointer(peer, wait, screen, "icon"))
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        self.assertEqual(self.value(peer, "RESULT"), "-7")

    def test_gamebase_caption_and_script_macro_at_first_input(self):
        peer = Peer(self, 'PRINTSL GAMEBASE_TITLE\nPRINTL [7] first\nINPUT\nQUIT')
        (peer.game / "CSV/GameBase.csv").write_text("タイトル,CSV title\nバージョン,1055\n", encoding="utf-8-sig")
        (peer.game / "ERB/macros.ERH").write_text('#DEFINE GAMEBASE_TITLE "script title"\n', encoding="utf-8-sig")
        peer.attach()
        wait = peer.event("input.requested")
        self.assertEqual(peer.call("app.state")["result"]["title"], "CSV title 1.055")
        self.assertIn("script title", peer.call("display.history")["result"]["lines"])
        self.assertTrue(self.pointer(peer, wait, peer.call("display.snapshot")["result"], "[7] first"))
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        self.assertEqual(self.value(peer, "RESULT"), "7")

    def test_image_map_masks_html_during_input_and_returns_mousekey_tuple(self):
        peer = Peer(self, """REDRAW 0
A = GCREATE(1,320,120)
A = GCLEAR(1,0xff00002a)
A = CBGSETBMAPG(1)
HTML_PRINT "<button value='7'>masked</button>"
INPUT
B = RESULT
INPUTMOUSEKEY
QUIT""")
        peer.attach()
        wait = peer.event("input.requested")
        screen = peer.call("display.snapshot")["result"]
        self.assertFalse(self.pointer(peer, wait, screen, "masked"))
        self.assertTrue(peer.call("input.submit", {
            "input_id": wait["input_id"], "value": {"type": "integer", "value": "11"}
        })["result"]["accepted"])
        wait = peer.event("input.requested")
        self.assertEqual(wait["kind"], "mousekey")
        screen = peer.call("display.snapshot")["result"]
        hit = next(h for h in screen["hit_regions"] if h["value"] == "7")
        self.assertTrue(self.pointer(peer, wait, screen, "masked"))
        self.assertEqual(peer.event("session.ended")["reason"], "normal")
        self.assertEqual(self.value(peer, "B"), "11")
        expected = [1, 1048576, hit["x"], hit["y"] - screen["scroll_y"] - screen["height"], 42]
        self.assertEqual([self.value(peer, f"RESULT:{i}") for i in range(5)], list(map(str, expected)))

    def test_getlinestr_uses_host_metrics_during_argument_loading(self):
        peer = Peer(self, 'A = STRLENS(GETLINESTR(" "))\nCUSTOMDRAWLINE ab\nINPUT\nQUIT', width=420)
        (peer.game / "emuera.config").write_text(
            "ロード時に引数を解析する:YES\nウィンドウ幅:420\nフォントサイズ:18\n", encoding="utf-8-sig")
        peer.attach()
        peer.event("input.requested")
        running = next(i for i, m in enumerate(peer.seen)
                       if m.get("event") == "state.changed" and m.get("phase") == "running")
        self.assertTrue(any(m.get("operation") == "font.measure" and m["params"]["text"] == " "
                            for m in peer.seen[:running]))
        # 420 px less the TextRenderer margin of 3 px, at 9 px per character.
        self.assertEqual(self.value(peer, "A"), "46")
        self.assertIn("ab" * 23, peer.call("display.history")["result"]["lines"])
