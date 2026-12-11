"""Photo lifetime checks with real Tk images in a withdrawn window."""
import queue
import unittest
from types import SimpleNamespace

from reference_gui_support import create_tk_root
from tools.reference_gui.client import Client
from tools.reference_gui.pictures import PhotoCache, Pictures, key
from tools.reference_gui.wire import PROTOCOL


class PhotoRetentionTest(unittest.TestCase):
    def setUp(self):
        self.root = create_tk_root(self)
        self.root.withdraw()

    def names(self):
        return set(self.root.tk.call("image", "names"))

    def test_dynamic_revisions_stay_bounded_through_client_commits_and_rollback(self):
        sent = []
        peer = SimpleNamespace(send=sent.append, incoming=queue.Queue(), error=None)
        app = Client(self.root, peer)
        app.session, app.epoch = "fixture", "1"
        canvas = app.canvas
        baseline = self.names()

        def render(revision, frame_id, *, width=2, fail=False):
            ref = {"asset_id": "dynamic:stable", "asset_revision": str(revision)}
            selected = dict(ref, asset_id="dynamic:selected")
            raw = {key(ref): (dict(ref, width=2, height=1),
                             bytes((revision % 256, 0, 0, 255, 0, 0, 80, 255))),
                   key(selected): (dict(selected, width=2, height=1), bytes((0, 70, 0, 255))*2)}
            node = dict(ref, type="image", node_id="stable", selected=selected)
            fragment = dict(node_id="stable", x=0, y=0, width=width, height=1)
            nodes, fragments = [node], [fragment]
            if fail:
                nodes = nodes + [dict(node_id="invalid", type="invalid")]
                fragments = fragments + [dict(fragment, node_id="invalid")]
            view = dict(nodes=nodes, rows=[dict(row_id="1", fragments=fragments)],
                        background="#000000", content_height=10, width=10, height=10)
            app.render(dict(frame_id=str(frame_id)), view, raw)
            item, = canvas.find_withtag("displayed")
            return item, canvas.itemcget(item, "image"), canvas.itemcget(item, "activeimage")

        for revision in range(1, 301):
            current = render(revision, revision)
            self.assertEqual(self.names() - baseline, set(current[1:]))
            self.assertEqual(len(app.photo_cache.owned), 2)
            self.assertFalse(app.photo_cache.items)
        self.assertEqual(self.root.tk.call(current[1], "get", 0, 0), (44, 0, 0))
        self.assertEqual(render(300, 301), current)
        with self.assertRaisesRegex(ValueError, "Unsupported display node"):
            render(301, 302, fail=True)
        self.assertFalse(canvas.find_withtag("staged"))
        self.assertEqual(canvas.find_withtag("displayed"), (current[0],))
        self.assertEqual(self.names() - baseline, set(current[1:]))
        self.assertEqual(sent[-1]["params"]["frame_id"], "301")
        resized = render(300, 303, width=-4)
        self.assertEqual(self.names() - baseline, set(resized[1:]))
        self.assertEqual(self.root.tk.call(resized[1], "get", 0, 0), (0, 0, 80))
        self.assertEqual(self.root.tk.call(resized[2], "get", 0, 0), (0, 70, 0))
        app.handle(dict(protocol=PROTOCOL, type="result", session="fixture", epoch="2", id="0", ok=True))
        self.assertFalse(canvas.find_withtag("displayed"))
        self.assertFalse(app.photo_cache.owned)
        self.assertEqual(self.names(), baseline)

    def test_layer_hover_and_scroll_keep_current_frame_images(self):
        import tkinter
        canvas = tkinter.Canvas(self.root)
        cache = PhotoCache(64)
        baseline = self.names()

        def ref(name):
            return dict(asset_id="dynamic:" + name, asset_revision="1")

        normal, selected, button_map = map(ref, ("normal", "selected", "map"))
        raw = {key(r): (dict(r, width=1, height=1), bytes((0, 0, color, 255)))
               for r, color in [(normal, 9), (selected, 12), (button_map, 7)]}
        pictures = Pictures(canvas, raw, cache)
        pictures.map = button_map
        item = pictures.layer(dict(normal=normal, selected=selected, button=7, x=2, y=-1), 10, 0)
        normal_name = canvas.itemcget(item, "image")
        pictures.hover(0, 9, 10)
        selected_name = canvas.itemcget(item, "image")
        self.assertNotEqual(selected_name, normal_name)
        self.assertEqual(self.root.tk.call(selected_name, "get", 0, 0), (0, 0, 12))
        pictures.reposition(5)
        self.assertEqual(canvas.coords(item), [2.0, 13.0])
        pictures.hover(1, 9, 10)
        self.assertEqual(canvas.itemcget(item, "image"), normal_name)
        cache.release_unused(pictures.images.values())
        self.assertEqual(self.names() - baseline, {normal_name, selected_name})
        canvas.delete(item)
        pictures.release()
        cache.release_unused()
        self.assertEqual(self.names(), baseline)

    def test_file_cache_applies_both_limits_and_protects_evicted_display_images(self):
        cache = PhotoCache(12, max_entries=2)
        baseline = self.names()

        def picture(digest, *, revision="1", width=1):
            ref = dict(asset_id="resource:file", asset_revision=revision)
            asset = dict(ref, source_sha256=digest, width=1, height=1)
            return Pictures(self.root, {key(ref): (asset, b"\x09\x00\x00\xff")}, cache).photo(ref, width, 1)

        first = picture("a")
        second = picture("b")
        self.assertIs(picture("a", revision="2"), first)
        third = picture("c")
        self.assertEqual(len(cache.items), 2)
        self.assertEqual(cache.bytes, 8)
        cache.release_unused([second])
        self.assertEqual(self.names() - baseline, {str(first), str(second), str(third)})
        wide = picture("d", width=3)
        self.assertEqual(len(cache.items), 1)
        self.assertEqual(cache.bytes, 12)
        oversized = picture("e", width=4)
        self.assertEqual(cache.bytes, 12)
        cache.release_unused([oversized])
        self.assertEqual(self.names() - baseline, {str(wide), str(oversized)})
        cache.clear()
        self.assertEqual(self.names(), baseline)
