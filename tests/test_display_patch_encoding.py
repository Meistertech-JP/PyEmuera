"""The fast path must preserve JSON bytes, fallback boundaries and event ordering."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyemuera import jsonl_v2 as api
from pyemuera.jsonl_v2_frames import Frames, Presented
from pyemuera.jsonl_v2_transport import LINE, Writer, encode
from pyemuera.jsonl_api import ProtocolError


class PatchEncoding(unittest.TestCase):
    def setUp(self):
        self.writer = Mock(spec=Writer)
        self.session = api.Session(SimpleNamespace(debug=False), self.writer)

    def test_normal_patch_encoded_once_with_exact_wire_bytes(self):
        s = self.session
        s.seq = 99
        fields = dict(operation="patch", nodes={"upsert": [
            {"text": "回口\n\\\"🍎", "style": {"language": "JAPANESE"}}]})
        expected = encode(s.envelope("event", event="display.patch", seq="100", **fields))
        with patch.object(api, "encode", wraps=encode) as spy:
            self.assertTrue(s.try_display_patch(fields))
            self.assertEqual(spy.call_count, 1)
        self.writer.send_encoded.assert_called_once_with(expected)
        self.assertEqual(s.seq, 100)

    def test_limit_uses_utf8_payload_not_envelope_or_character_count(self):
        s = self.session
        fields = dict(operation="patch", text="口")
        fields["text"] += "a" * (LINE - 1025 - len(encode(fields)))
        self.assertTrue(s.try_display_patch(fields))
        self.assertGreater(len(self.writer.send_encoded.call_args.args[0]), LINE - 1024)
        fields["text"] += "b"
        self.assertFalse(s.try_display_patch(fields))
        self.assertEqual(s.seq, 1)
        self.assertEqual(self.writer.send_encoded.call_count, 1)

    def test_large_patch_retries_without_deltas_then_falls_back_in_order(self):
        s = self.session
        s.viewport = {"height": 50}
        assets = Mock()
        frames = Frames(s, assets, Mock())
        frames.patch_view = frames.asset_deltas = True

        def record(fid, text, revision):
            scene = {"assets": [dict(asset_id="x", asset_revision=revision)]}
            view = dict(frame_id=fid, snapshot_id=fid, document_revision=fid, layout_revision=fid,
                        nodes=[dict(node_id="1", text=text)], rows=[], scene=scene, scroll_y=0)
            return Presented(view, encode(view), (), 0, "", 0)

        frames.current = record("0", "", "0")
        assets.take_deltas.return_value = {"x": dict(base_revision="0", asset_revision="1", data="x" * LINE)}
        frames.build = lambda: record("1", "回", "1")
        frames.present()
        import json
        msg = json.loads(self.writer.send_encoded.call_args.args[0])
        self.assertEqual((msg["event"], msg["operation"], msg["seq"]), ("display.patch", "patch", "2"))
        self.assertNotIn("asset_deltas", msg)
        self.assertEqual(s.seq, 3)
        self.assertEqual(frames.ack({"frame_id": "1"}), {"frame_id": "1"})
        assets.take_deltas.return_value = {}
        frames.build = lambda: record("2", "x" * LINE, "1")
        frames.present()
        self.assertEqual(self.writer.send_encoded.call_count, 1)
        snapshot, present = [c.args[0] for c in self.writer.send.call_args_list[-2:]]
        self.assertEqual((snapshot["seq"], snapshot["operation"], snapshot["base_frame_id"]),
                         ("4", "snapshot", "1"))
        self.assertEqual((present["seq"], present["event"]), ("5", "frame.present"))

    def test_encoded_line_still_obeys_writer_limit(self):
        writer = Writer.__new__(Writer)
        with self.assertRaises(ProtocolError) as cm:
            writer.send_encoded(b"x" * (LINE + 1))
        self.assertEqual(cm.exception.code, "line_too_large")
