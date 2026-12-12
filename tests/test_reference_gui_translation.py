"""Translation results stay attached to all contributing runtime nodes."""
import queue
from types import SimpleNamespace
import unittest

from reference_gui_support import create_tk_root


class TranslationDisplayTest(unittest.TestCase):
    def setUp(self):
        root = create_tk_root(self)
        root.withdraw()
        from tools.reference_gui.client import Client

        peer = SimpleNamespace(send=lambda message: None, incoming=queue.Queue(), error=None)
        self.app = Client(root, peer, translation=peer)
        self.app.session, self.app.epoch, self.app.translation_generation = "game", "1", "1"

    def render(self, frame, right_revision="1"):
        nodes = [
            {"node_id": "a", "node_revision": "1", "text": "Open "},
            {"node_id": "c", "node_revision": "1", "text": "Menu", "title": "Choices"},
        ]
        if right_revision is not None:
            text = "door" if right_revision == "1" else "window"
            nodes.insert(1, {"node_id": "b", "node_revision": right_revision, "text": text})
        fragments = []
        for i, node in enumerate(nodes):
            node.update(type="text", style={"color": "#ffffff"},
                        logical_line_id="8" if node["node_id"] in ("a", "b") else "9")
            fragments.append({"node_id": node["node_id"], "start": 0, "end": len(node["text"]),
                              "x": 40 * i, "y": 0, "width": 40, "height": 16})
        self.app.render({"frame_id": frame, "layout_revision": frame},
                        {"nodes": nodes, "rows": [{"row_id": "1", "fragments": fragments}], "width": 160,
                         "height": 50, "background": "#000000", "content_height": 50})

    def result(self, *fields):
        refs = [{"node_id": node, "node_revision": revision} for node, revision, _, _ in fields]
        return {"event": "translation.result", "profile_generation": "1",
                "target": dict(session="game", epoch="1", **refs[0]), "source_refs": refs,
                "overlays": [dict(ref, field=field, text=text)
                             for ref, (_, _, field, text) in zip(refs, fields)]}

    def test_edit_or_remove_one_contributor_invalidates_the_entire_displayed_result(self):
        app = self.app
        for revision in ("2", None):
            with self.subTest(revision=revision):
                self.render("1")
                old = self.result(("a", "1", "text", "扉を"), ("b", "1", "text", "開く"))
                app.on_translation(old)
                app.on_translation(self.result(("c", "1", "title", "選択肢")))
                self.render("2")
                self.assertEqual(app.transcript.get(), "扉を\n開く\n選択肢")

                self.render("3", right_revision=revision)
                self.assertEqual(app.transcript.get(), "選択肢")
                app.on_translation(old)
                self.assertEqual(app.transcript.get(), "選択肢")

                if revision:
                    app.on_translation(self.result(("a", "1", "text", "窓を"), ("b", revision, "text", "開く")))
                    self.assertEqual(app.transcript.get(), "窓を\n開く\n選択肢")

    def test_all_declared_refs_checked_even_when_only_one_field_is_returned(self):
        self.render("1")
        event = self.result(("a", "1", "text", "扉を"))
        event["source_refs"].append({"node_id": "b", "node_revision": "1"})
        self.app.on_translation(event)
        self.assertEqual(self.app.transcript.get(), "扉を")
        self.render("2", right_revision="2")
        self.app.on_translation(event)
        self.assertEqual(self.app.transcript.get(), "")

    def test_replacement_retires_overlapping_unit_but_preserves_independent_fields(self):
        self.render("1")
        self.app.on_translation(self.result(("a", "1", "text", "扉を"), ("b", "1", "text", "開く")))
        self.app.on_translation(self.result(("c", "1", "text", "メニュー")))
        self.app.on_translation(self.result(("c", "1", "title", "選択肢")))
        self.app.on_translation(self.result(("a", "1", "text", "開く")))
        self.assertEqual(self.app.transcript.get(), "開く\nメニュー\n選択肢")
        self.render("2", right_revision=None)
        self.assertEqual(self.app.transcript.get(), "開く\nメニュー\n選択肢")
