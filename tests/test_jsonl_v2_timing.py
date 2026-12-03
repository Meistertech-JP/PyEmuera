"""The v24 input timer starts after the first paint; retries share one wait."""
import time
import unittest

from test_jsonl_v2_process import Peer


class TimedPresentation(unittest.TestCase):
    def test_full_interval_after_a_slow_first_paint(self):
        p = Peer(self, "REDRAW 0\nTINPUT 200,7,0\nA=RESULT\nINPUT\nQUIT", ack=False)
        p.attach()
        wait = p.event("input.requested")
        frame = next(m for m in reversed(p.seen) if m.get("event") == "frame.present")
        # A frontend may still be downloading or painting an already published frame.
        time.sleep(.35)
        state = p.call("get_state")["result"]
        self.assertEqual(state["input"], {k:wait[k] for k in ("input_id","kind","default")})
        self.assertTrue(p.call("frame.ack", {"frame_id":frame["frame_id"]})["ok"])
        time.sleep(.04)
        response = p.call("input.submit", {"input_id":wait["input_id"], "value":{"type":"integer","value":"19"}})
        self.assertTrue(response["result"]["accepted"])
        p.event("input.requested")
        self.assertEqual(p.call("get_variable", {"name":"A"})["result"]["variable"]["value"], "19")

    def test_empty_timed_integer_keeps_its_id_row_and_deadline(self):
        p = Peer(self, 'TINPUT 650,17,1,"Long timeout message"\nA=RESULT\nINPUT\nQUIT', width=20)
        p.attach()
        first = p.event("input.requested")
        start = time.monotonic()
        for delay in (.12, .28):
            time.sleep(delay)
            reply = p.call("input.submit", {"input_id":first["input_id"], "value":{"type":"integer","value":""}})
            self.assertFalse(reply["result"]["accepted"])
            self.assertEqual(p.call("get_state")["result"]["input"]["input_id"], first["input_id"])
            lines = p.call("display.history")["result"]["lines"]
            remaining = [line for line in lines if line.startswith("残り ")]
            self.assertEqual(len(remaining), 1, lines)
            self.assertRegex(remaining[0], r"^残り 0(?:\.[0-9])?$")
        self.assertEqual(p.event("input.expired")["input_id"], first["input_id"])
        self.assertLess(time.monotonic() - start, .96, "Empty Enter restarted the 650 ms deadline")
        p.event("input.requested")
        self.assertEqual(p.call("get_variable", {"name":"A"})["result"]["variable"]["value"], "17")
        history = p.call("display.history")["result"]["lines"]
        self.assertEqual(history.count("Long timeout message"), 1, history)
        self.assertFalse(any(line.startswith("残り ") for line in history))
        self.assertFalse(any(m.get("event") == "input.accepted" and m.get("input_id") == first["input_id"]
                             for m in p.seen))

    def test_later_slow_countdown_paint_cannot_block_expiry(self):
        p = Peer(self, 'TINPUT 450,17,1\nA=RESULT\nQUIT', ack=False)
        p.attach()
        wait = p.event("input.requested")
        first = next(m for m in reversed(p.seen) if m.get("event") == "frame.present")
        self.assertTrue(p.call("frame.ack", {"frame_id":first["frame_id"]})["ok"])
        p.event("frame.present")
        # Continue servicing host measurements while the next frame is still painting.
        limit = time.monotonic() + .75
        while time.monotonic() < limit:
            p.call("get_state")
            if any(m.get("event") == "input.expired" for m in p.seen):
                break
            time.sleep(.02)
        self.assertTrue(any(m.get("event") == "input.expired" and m["input_id"] == wait["input_id"]
                            for m in p.seen), "A subsequent unacknowledged frame stalled the timer")
