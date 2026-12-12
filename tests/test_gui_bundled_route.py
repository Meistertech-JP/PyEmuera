"""Short A12 route through the bundled game, via the same public v2 input as a GUI."""
import unittest

from test_jsonl_v2_process import Peer, ROOT


class BundledGameRoute(unittest.TestCase):
    def test_zork_title_new_game_look_and_quit(self):
        game = Peer(self, ROOT / "examples/zorkerb/ZORKERB-I", width=1000)
        self.assertTrue(game.attach()["ok"])

        def history():
            return game.call("display.history", {"limit": 100})["result"]["lines"]

        def submit(wait, kind, text):
            self.assertEqual(wait["kind"], kind)
            result = game.call("input.submit", {
                "input_id": wait["input_id"], "value": {"type": kind, "value": text}})
            self.assertTrue(result["ok"], result)

        start = game.event("input.requested")
        self.assertIn("ZORK I: The Great Underground Empire", history())
        submit(start, "integer", "0")
        prompt = game.event("input.requested")
        self.assertEqual(history().count("West of House"), 1)
        submit(prompt, "string", "look")
        prompt = game.event("input.requested")
        self.assertEqual(history().count("West of House"), 2)
        submit(prompt, "string", "quit")
        confirm = game.event("input.requested")
        submit(confirm, "string", "y")
        self.assertEqual(game.event("session.ended")["reason"], "normal")
