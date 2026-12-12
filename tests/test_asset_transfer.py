"""Regression checks for lossless image transport and Tk staging."""
import base64
import random
import unittest
import zlib

from pyemuera.raster_stdlib import decode_png
from pyemuera.v2_assets import AssetStore, CHUNK_BYTES, DELTA_BYTES, pixel_delta
from reference_gui_support import create_tk_root
from test_jsonl_v2_process import CAPS, Peer
from tools.reference_gui.chunks import fetch_known_size, restore_delta


class AssetTransfer(unittest.TestCase):
    def test_host_opt_in_preserves_legacy_data_and_raw_lengths(self):
        program = """REDRAW 0
A = GCREATE(1,256,128)
A = GCLEAR(1,0xFF010203)
A = CBGSETG(1,0,0,1)
PRINTL TEST
REDRAW 2
INPUT"""
        for offered in (False, True):
            peer = Peer(self, program, ack=False)
            caps = CAPS + (["asset.zlib"] if offered else [])
            self.assertTrue(peer.call("client.attach", dict(host_capabilities=caps, asset_scope="viewport"))["ok"])
            while True:
                frame = peer.event("frame.present")
                if frame["scene"]["assets"]:
                    break
                peer.send("frame.ack", {"frame_id": frame["frame_id"]})
            meta = frame["scene"]["assets"][0]
            raw = b"\x01\x02\x03\xff" * (256 * 128)
            result = peer.call("asset.read", dict(asset_id=meta["asset_id"], asset_revision=meta["asset_revision"],
                                                  offset=0, length=CHUNK_BYTES))["result"]
            self.assertEqual(result["encoding"], "zlib+base64" if offered else "base64")
            self.assertEqual(result["length"], len(raw))
            data = base64.b64decode(result["data"], validate=True)
            self.assertEqual(zlib.decompress(data) if offered else data, raw)
            self.assertTrue(peer.call("frame.ack", {"frame_id": frame["frame_id"]})["ok"])

    def transfer(self, size, answer, method="asset.read"):
        pending, images, errors = [], [], []

        def request(name, params, done, failed):
            pending.append((params, done))
            self.assertLessEqual(len(pending), 4)

        fetch_known_size(request, method, dict(asset_id="g:1", asset_revision="1"),
                         size, size, images.append, failed=errors.append)
        while pending:
            params, done = pending.pop()
            done(answer(params))
        return images, errors

    def test_mixed_chunks_out_of_order(self):
        payload = bytes(4 * CHUNK_BYTES) + random.Random(5).randbytes(CHUNK_BYTES) + b"tail"
        store = AssetStore()
        store._versions["g:1", "1"] = payload
        encodings = set()

        def supply(params):
            part = store.read(**params, compress=True)
            encodings.add(part["encoding"])
            return part

        self.assertEqual(self.transfer(len(payload), supply), ([payload], []))
        self.assertEqual(encodings, {"base64", "zlib+base64"})

    def test_reject_invalid_streams_and_non_asset_compression(self):
        size = CHUNK_BYTES * 2
        good = zlib.compress(bytes(CHUNK_BYTES))
        for body in (good[:-1], good + b"x", good + good, zlib.compress(bytes(size)), zlib.compress(b"x"), b"bad", good):
            method = "display.snapshot" if body == good else "asset.read"
            images, errors = self.transfer(size, lambda q: dict(q, total_bytes=size, encoding="zlib+base64",
                                                               data=base64.b64encode(body).decode()), method)
            self.assertFalse(images)
            self.assertEqual(len(errors), 1)

    def test_tk_replacement_matches_full_draw_and_keeps_old_pixels(self):
        from tools.reference_gui.pictures import FrameAssets, Pictures, rgba_image

        def pixels(photo):
            return decode_png(photo.tk.call(photo, "data", "-format", "png")).rgba_bytes()

        root = create_tk_root(self)
        root.withdraw()
        w, h = 256, 128
        old = b"\x12\x34\x56\xff" * (w * h)
        meta = dict(width=w, height=h, total_bytes=len(old), stride=w*4, alpha="straight", format="RGBA8",
                    asset_id="g:1", asset_revision="1")
        assets = {("g:1", "1"): (meta, old)}
        first = Pictures(root, assets)
        base = first.photo(meta)
        nxt = dict(meta, asset_revision="2")
        for pos, color in [(0, b"\x01\x02\x03\x00"), (w*65+1, b"\x41\x23\x11\x71"),
                           (w*h-1, b"\x23\x12\x10\xff"), (0, old[:4])]:
            i = 4 * pos
            new = old[:i] + color + old[i+4:]
            delta = dict(pixel_delta(old, new, DELTA_BYTES), base_revision="1", asset_revision="2")
            raw = FrameAssets()
            raw["g:1", "2"] = nxt, restore_delta(nxt, delta, assets)
            raw.updates["g:1", "2"] = delta
            view = Pictures(root, raw, previous_images=first.images)
            out = view.photo(nxt)
            self.assertEqual(pixels(out), pixels(rgba_image(root, w, h, new)))
            self.assertEqual(out is base, new == old)
            self.assertEqual(pixels(base), old)

    def test_tk_solid_and_dense_fallback(self):
        from tools.reference_gui.pictures import rgba_image, stage_update

        root = create_tk_root(self)
        root.withdraw()
        w = h = 128
        base = rgba_image(root, w, h, bytes(w*h*4))
        data = b"\x12\x34\x56\xff" * (w*h)
        solid = dict(solid=True, spans=[])
        photo = stage_update(root, base, w, h, solid, data)
        self.assertEqual(decode_png(photo.tk.call(photo, "data", "-format", "png")).rgba_bytes(), data)
        self.assertIsNone(stage_update(root, base, w, h, solid, bytes(w*h*4)))
        self.assertIsNone(stage_update(root, base, w, h, dict(spans=[[0, 4], [len(data)-4, 4]]), data))

    def test_separated_bands_and_failed_staging_preserve_visible_pixels(self):
        from unittest.mock import patch
        from tools.reference_gui import pictures

        root = create_tk_root(self)
        root.withdraw()
        w, h = 320, 256
        raw = b"\x64\x78\x90\xff" * (w * h)
        visible = pictures.rgba_image(root, w, h, raw)
        changed = bytearray(raw)
        changed[:8] = b"\0" * 8
        changed[-8:] = b"\x12\x23\x34\x80" * 2
        data = bytes(changed)
        spans = [[0, 8], [len(raw) - 8, 8]]

        def stage():
            return pictures.stage_update(root, visible, w, h, dict(spans=spans), data)

        def readback(photo):
            return decode_png(photo.tk.call(photo, "data", "-format", "png")).rgba_bytes()

        self.assertEqual(readback(stage()), readback(pictures.rgba_image(root, w, h, data)))
        self.assertEqual(readback(visible), raw)
        with patch.object(pictures, "rgba_image", side_effect=[
                pictures.rgba_image(root, w, 1, data[:w*4]), ValueError("second band")]):
            with self.assertRaisesRegex(ValueError, "second band"):
                stage()
        self.assertEqual(readback(visible), raw)
        spans.insert(1, [len(raw)//2, 32])
        self.assertIsNone(stage())
        self.assertEqual(readback(visible), raw)

    def test_incompressible_payload_with_uniform_margins(self):
        from unittest.mock import patch
        import zlib
        from pyemuera import v2_assets

        content = bytearray(random.Random(13).randbytes(CHUNK_BYTES))
        for index in (0, len(content)//2, len(content)-2048):
            content[index:index+2048] = bytes(2048)
        store = AssetStore()
        store._versions["g:1", "1"] = bytes(content)
        with patch.object(v2_assets.zlib, "compress", wraps=zlib.compress) as encode:
            result = store.read("g:1", "1", 0, len(content), compress=True)
        self.assertEqual(result["encoding"], "base64")
        self.assertEqual(base64.b64decode(result["data"]), content)
        self.assertEqual(encode.call_count, 1)
        self.assertEqual(len(encode.call_args.args[0]), 4096)
