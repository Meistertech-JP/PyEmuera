"""Opt-in JSONL viewport scope. Neutral ERB only, with tiny pixel budgets."""
import base64
import unittest

from pyemuera.errors import EraError
from pyemuera.v2_assets import AssetStore
from test_core import Harness
from test_jsonl_v2_process import CAPS, Peer


def ids(scene):
    return {a["asset_id"] for a in scene["assets"]}


class ViewportBudget(Harness):
    def setUp(self):
        self.vm = self.make()
        self.vm.graphics_enabled = True
        for gid in (1, 2, 3, 4, 5):
            self.op(f"GCREATE({gid},4,4)")
            self.op(f"GCLEAR({gid},{0xff000000 + gid})")

    def op(self, expr):
        self.assertEqual(self.vm.eval(expr), 1, expr)

    def test_scope_switch_and_required_live_bytes(self):
        vm = self.vm
        self.op("CBGSETG(1,0,0,-1)")
        self.op("CBGSETBMAPG(2)")
        self.assertEqual(len(AssetStore().capture(vm)["assets"]), 5)
        with self.assertRaises(EraError) as err:
            AssetStore(128).capture(vm)
        self.assertEqual(err.exception.code, "E_ASSET_LIMIT")
        store = AssetStore(128, viewport_only=True)
        first = store.capture(vm)
        self.assertEqual(ids(first), {"g:1", "g:2"})
        store.pin("1", first["assets"])
        self.op("CBGCLEAR()")
        self.op("CBGSETG(3,0,0,-1)")
        self.op("CBGSETBMAPG(4)")
        with self.assertRaises(EraError) as err:
            store.capture(vm)
        self.assertEqual(err.exception.code, "E_ASSET_LIMIT")
        meta = first["assets"][0]
        raw = store.read(meta["asset_id"], meta["asset_revision"], 0, 4)
        self.assertEqual(base64.b64decode(raw["data"]), bytes((0,0,1,255)))
        store.ack("1")
        self.assertEqual(ids(store.capture(vm)), {"g:3","g:4"})
        self.op("CBGSETG(5,0,0,-2)")
        with self.assertRaises(EraError) as err:
            store.capture(vm)
        self.assertEqual(err.exception.code, "E_ASSET_LIMIT")

    def test_draw_operands_and_shared_animation_generations(self):
        vm = self.vm
        store = AssetStore(128, viewport_only=True)
        self.op('SPRITEANIMECREATE("anim",4,4)')
        for gid in (1,2):
            self.op(f'SPRITEANIMEADDFRAME("anim",{gid},0,0,4,4,0,0,20)')
        self.op('CBGSETBUTTONSPRITE(9,"anim","anim",0,0,-1)')
        scene = store.capture(vm)
        self.assertEqual(ids(scene), {"g:1","g:2"})
        for kind in ("normal","selected"):
            frames = scene["layers"][0][kind]["frames"]
            self.assertEqual([f["asset_id"] for f in frames], ["g:1","g:2"])
        store.pin("a", scene["assets"])
        pumps = []
        def ack(timeout):
            pumps.append(timeout)
            store.ack("a")
        dst, src = store.draw_descriptors(vm, 3, 4, ack)
        self.assertEqual(len(pumps), 1)
        self.assertEqual([dst["asset_id"], src["asset_id"]], ["g:3","g:4"])
        for meta, gid in ((dst,3),(src,4)):
            raw = store.read(meta["asset_id"], meta["asset_revision"], 0, 4)
            self.assertEqual(base64.b64decode(raw["data"]), bytes((0,0,gid,255)))
        self.assertEqual(ids(store.capture(vm)), {"g:1","g:2"})
        with self.assertRaises(EraError) as err:
            AssetStore(64, viewport_only=True).draw_descriptors(vm,3,4,self.fail)
        self.assertEqual(err.exception.code, "E_ASSET_LIMIT")


class ViewportWire(unittest.TestCase):
    def attach(self, peer):
        result = peer.call("client.attach", {"host_capabilities":CAPS, "asset_scope":"viewport"})
        self.assertTrue(result["ok"], result)

    def snapshot(self, peer):
        return peer.call("display.snapshot")["result"]

    def test_attach_validation_and_pending_inline_revisions(self):
        game = """REDRAW 0
A=GCREATE(70,1,1)
A=GCREATE(71,1,1)
A=GCREATE(99,2,2)
A=SPRITECREATE("main",70)
A=SPRITECREATE("hover",71)
A=GCLEAR(70,0xff010203)
HTML_PRINT "<img src='main' srcb='hover'>",1
AWAIT 0
A=GDISPOSE(70)
A=GCREATE(70,1,1)
A=GCLEAR(70,0xff040506)
AWAIT 0
INPUT
QUIT"""
        p = Peer(self, game, ack=False)
        bad = p.call("client.attach", {"host_capabilities":CAPS, "asset_scope":[]})
        self.assertEqual(bad["error"]["code"], "invalid_params")
        self.attach(p)
        frames = [p.event("frame.present") for _ in range(2)]
        nodes = []
        for frame, expected in zip(frames, ("010203ff", "040506ff")):
            view = p.call("display.snapshot", {"snapshot_id":frame["frame_id"]})["result"]
            self.assertEqual(ids(view["scene"]), {"g:70","g:71"})
            node = next(n for n in view["nodes"] if n["type"] == "image")
            nodes.append(node)
            self.assertEqual(node["selected"]["asset_id"], "g:71")
            data = p.call("asset.read", dict(asset_id=node["asset_id"],
                          asset_revision=node["asset_revision"],offset=0,length=4))["result"]
            self.assertEqual(base64.b64decode(data["data"]).hex(), expected)
        self.assertEqual(nodes[0]["node_id"], nodes[1]["node_id"])
        self.assertNotEqual(nodes[0]["node_revision"], nodes[1]["node_revision"])
        self.assertTrue(p.call("frame.ack", {"frame_id":frames[0]["frame_id"]})["ok"])
        self.assertEqual(p.call("asset.describe", dict(asset_id="g:70",
                         asset_revision=nodes[0]["asset_revision"]))["error"]["code"],"E_STALE_ASSET")
        p.call("shutdown")

    def test_scrollback_and_reload_republish_only_visible_names(self):
        game = """REDRAW 0
A=GCREATE(7,2,2)
A=SPRITECREATE("icon",7)
A=GCREATE(8,2,2)
A=SPRITECREATE("focus",8)
A=GCREATE(99,2,2)
HTML_PRINT "<img src='icon' srcb='focus'>"
REPEAT 15
PRINTL plain
REND
INPUT
QUIT"""
        p = Peer(self, game)
        self.attach(p)
        p.event("input.requested")
        self.assertEqual(ids(self.snapshot(p)["scene"]), set())
        self.assertTrue(p.call("display.subscribe", {"scroll_y":0})["ok"])
        p.event("frame.present")
        shown = self.snapshot(p)
        self.assertEqual(ids(shown["scene"]), {"g:7","g:8"})
        node = next(n for n in shown["nodes"] if n["type"] == "image")
        self.assertEqual(node["selected"]["asset_id"], "g:8")
        self.assertTrue(p.call("display.subscribe", {"scroll_y":None})["ok"])
        p.event("frame.present")
        self.assertEqual(ids(self.snapshot(p)["scene"]), set())
        old_epoch = p.epoch
        reply = p.call("app.invoke", {"action":"reload_files", "paths":["ERB/MAIN.ERB"]})
        self.assertTrue(reply["ok"], reply)
        p.event("input.requested")
        self.assertNotEqual(old_epoch, p.epoch)
        self.assertEqual(ids(self.snapshot(p)["scene"]), set())
        stale = p.call("asset.read", {"asset_id":"g:7","asset_revision":node["asset_revision"],
                       "offset":0,"length":4}, epoch=old_epoch)
        self.assertEqual(stale["error"]["code"], "stale_epoch")
        p.call("shutdown")

    def test_disposed_inline_revisited_as_alt_text_in_both_scopes(self):
        game = """REDRAW 0
A=GCREATE(7,2,1)
A=GCREATE(8,2,1)
A=SPRITECREATE("icon",7)
A=SPRITECREATE("focus",8)
HTML_PRINT "<img src='icon' srcb='focus'>"
INPUT
A=GDISPOSE(8)
INPUT
A=GDISPOSE(7)
REPEAT 15
PRINTL plain
REND
INPUT
QUIT"""
        observations = []
        for scope in ("all", "viewport"):
            with self.subTest(scope=scope):
                p = Peer(self, game)
                reply = p.call("client.attach", {"host_capabilities":CAPS, "asset_scope":scope})
                self.assertTrue(reply["ok"])
                for selected in ("g:8", None):
                    wait = p.event("input.requested")
                    before = self.snapshot(p)
                    image = next(n for n in before["nodes"] if n["type"] == "image")
                    self.assertEqual((image["selected"] or {}).get("asset_id"), selected)
                    self.assertTrue(p.call("input.submit", {"input_id":wait["input_id"],
                                    "value":{"type":"integer","value":"1"}})["ok"])
                p.event("input.requested")
                self.assertTrue(p.call("display.subscribe", {"scroll_y":0})["ok"])
                p.event("frame.present")
                view = self.snapshot(p)
                alt = next(n for n in view["nodes"] if n["node_id"] == image["node_id"])
                self.assertEqual(alt["type"], "text")
                self.assertTrue(alt["unbreakable"])
                self.assertEqual(alt["text"], "<img src='icon' srcb='focus'>")
                self.assertFalse(ids(view["scene"]))
                fragments = [part for row in view["rows"] for part in row["fragments"]
                             if part["node_id"] == alt["node_id"]]
                observations.append((alt["text"], fragments))
                p.call("shutdown")
        self.assertEqual(observations[0], observations[1])
