"""Wire-level and byte-exact tests for optional viewport transfers."""
import base64
import unittest
from types import SimpleNamespace

from pyemuera.graphics_memory import Bitmap
from pyemuera.v2_assets import AssetStore, DELTA_BYTES, pixel_delta
from tools.reference_gui.chunks import restore_delta
from test_jsonl_v2_process import CAPS, Peer


class AssetDelta(unittest.TestCase):
    def setUp(self):
        self.old = bytes(range(256)) * 512
        self.meta = dict(asset_id="g:1", asset_revision="2", width=256, height=128,
                         stride=1024, format="RGBA8", alpha="straight", total_bytes=len(self.old))
        self.assets = {("g:1", "1"): (dict(self.meta, asset_revision="1"), self.old)}

    def delta(self, new):
        return dict(pixel_delta(self.old, new, DELTA_BYTES), base_revision="1", asset_revision="2")

    def test_sparse_alpha_block_edges_and_noop_keep_prior_pixels(self):
        pixels = bytearray(self.old)
        for i in (0, 127, 128, 16383, 16384, len(pixels)-1):
            pixels[i] ^= 255
        for target in (bytes(pixels), self.old):
            restored = restore_delta(self.meta, self.delta(target), self.assets)
            self.assertIsInstance(restored, bytes)
            self.assertEqual(restored, target)
        self.assertEqual(self.assets["g:1", "1"][1], self.old)

    def test_corrupt_stale_or_misdimensioned_patch_requires_full_read(self):
        delta = self.delta(b"X" + self.old[1:])
        for bad in (dict(base_revision="3"), dict(asset_revision="4"), dict(crc32=-1),
                    dict(data="!"), dict(data=""), dict(spans=[[0, 64], [60, 64]]),
                    dict(spans=[[1, 128]]), dict(spans=[[len(self.old), 128]]),
                    dict(spans=[[-4, 128]]), dict(spans=None), dict(spans=[[0, 128, 0]])):
            self.assertIsNone(restore_delta(self.meta, dict(delta, **bad), self.assets), bad)
        self.assertIsNone(restore_delta(self.meta, delta, {}))
        self.assertIsNone(restore_delta(dict(self.meta, width=128, height=256), delta, self.assets))

    def test_dense_changed_size_and_budget_fallback(self):
        self.assertIsNone(pixel_delta(self.old, bytes(len(self.old)), DELTA_BYTES))
        self.assertIsNone(pixel_delta(self.old, self.old[:-4], DELTA_BYTES))
        self.assertIsNone(pixel_delta(self.old, self.old, 0))

    def test_solid_clear_uses_converted_pixel_and_validates_reconstruction(self):
        bitmap = Bitmap(256, 128)
        vm = SimpleNamespace(graphics_bitmaps={1: bitmap})
        store = AssetStore(viewport_only=True)
        bitmap.replace_rgba(self.old)
        base = store.bitmap_descriptor(vm, 1)
        store.begin_deltas()
        bitmap.clear(0x517E1234)
        current = store.bitmap_descriptor(vm, 1)
        patch = store.take_deltas()["g:1"]
        self.assertIs(patch["solid"], True)
        cache = {("g:1", base["asset_revision"]): (base, self.old)}
        self.assertEqual(restore_delta(current, patch, cache), bitmap.bytes_rgba())
        for bad in (dict(data=""), dict(data="AAAAAAAA"), dict(crc32=-1),
                    dict(spans=[[0, 4]]), dict(solid=1)):
            self.assertIsNone(restore_delta(current, dict(patch, **bad), cache))
        bitmap.set_color(5, 2, 0xFF010203)
        self.assertFalse(bitmap.is_uniform_background())

    def test_replacement_and_pinned_revisions(self):
        bmp = Bitmap(256, 128)
        vm = SimpleNamespace(graphics_bitmaps={1: bmp})
        store = AssetStore(viewport_only=True)
        first = store.bitmap_descriptor(vm, 1)
        store.pin("f", [first])
        store.begin_deltas()
        bmp.replace_rgba(self.old)
        store.bitmap_descriptor(vm, 1)
        self.assertFalse(store.take_deltas())
        store.begin_deltas()
        bmp.replace_rgba(b"X" + self.old[1:])
        current = store.bitmap_descriptor(vm, 1)
        self.assertEqual(store.take_deltas()["g:1"]["asset_revision"], current["asset_revision"])
        self.assertEqual(store.read("g:1", first["asset_revision"], 0, 4)["data"], "AAAAAA==")
        store.ack("f")
        store.begin_deltas()
        vm.graphics_bitmaps[1] = Bitmap(256, 128)
        store.bitmap_descriptor(vm, 1)
        self.assertFalse(store.take_deltas())

    def test_negotiated_peer_and_legacy_observe_same_frame_and_button_map(self):
        program = """REDRAW 0
A = GCREATE(1,256,128)
A = GCLEAR(1,0xFF010203)
A = CBGSETG(1,0,0,1)
A = CBGSETBMAPG(1)
PRINTL TEST
REDRAW 2
REDRAW 0
A = GSETBRUSH(1,0xFF112233)
A = GFILLRECTANGLE(1,30,15,8,8)
REDRAW 2
INPUT"""
        results = []
        for enabled in (False, True):
            p = Peer(self, program, ack=False)
            caps = CAPS + (["asset.delta"] if enabled else [])
            self.assertTrue(p.call("client.attach", dict(host_capabilities=caps, asset_scope="viewport",
                                                        display_patch_view=True))["ok"])
            versions = []
            while len(versions) < 2:
                frame = p.event("frame.present")
                scene = frame["scene"]
                if not scene["assets"]:
                    p.send("frame.ack", {"frame_id": frame["frame_id"]})
                    continue
                patch = next(x for x in reversed(p.seen) if x.get("event") == "display.patch")
                meta = scene["assets"][0]
                self.assertEqual(scene["button_map"]["asset_revision"], meta["asset_revision"])
                versions.append((frame, patch, meta))
            raw = []
            for frame, patch, meta in versions:
                reply = p.call("asset.read", dict(asset_id=meta["asset_id"],
                               asset_revision=meta["asset_revision"], offset=0, length=meta["total_bytes"]))
                raw.append(base64.b64decode(reply["result"]["data"]))
                self.assertTrue(p.call("frame.ack", dict(frame_id=frame["frame_id"]))["ok"])
            self.assertNotEqual(raw[0], raw[1])
            first, last = versions
            if enabled:
                self.assertEqual(last[1]["base_frame_id"], first[0]["frame_id"])
                patch = last[1]["asset_deltas"]["g:1"]
                base = {("g:1", first[2]["asset_revision"]): (first[2], raw[0])}
                self.assertEqual(restore_delta(last[2], patch, base), raw[1])
            else:
                self.assertNotIn("asset_deltas", last[1])
            results.append((raw, [v[0]["scene"] for v in versions]))
        self.assertEqual(*results)
