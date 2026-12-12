"""Reference Tk wait routing with real widgets and a JSONL v2 session."""
import queue
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pyemuera.jsonl_v2 import Session
from pyemuera.jsonl_v2_input import HostInput
from reference_gui_support import create_tk_root
from tools.reference_gui.client import Client


class WaitInputTest(unittest.TestCase):
    def setUp(self):
        self.root = create_tk_root(self)
        self.root.withdraw()
        self.requests = []
        self.replies = []
        peer = SimpleNamespace(send=self.requests.append, incoming=queue.Queue(), error=None)
        self.client = Client(self.root, peer)
        self.server = Session(None, SimpleNamespace(send=self.replies.append))
        self.server.attached = self.client.attached = True
        self.client.session, self.client.epoch = self.server.session, self.server.epoch
        self.server.vm = SimpleNamespace(host_adapter=HostInput(self.server))

    def begin_wait(self, kind):
        self.requests.clear()
        self.replies.clear()
        self.server.wait = self.client.input = dict(input_id="1", kind=kind, default=None)
        self.server.phase = "input"
        self.server.delivery = None
        self.server.deadline = time.monotonic() + 8 if kind == "timed_wait" else None

    def key(self, keysym, vk=13, down=True):
        # Call the binding handler directly. No foreground or OS key injection.
        return self.client.key(SimpleNamespace(keysym=keysym, keycode=vk, state=0), down)

    def deliver_requests(self):
        for request in self.requests:
            self.server.handle(request)
        results = [m for m in self.replies if m["type"] in ("result", "error")]
        self.assertTrue(all(m["ok"] for m in results), results)
        return [m["result"]["accepted"] for m in results]

    def test_typed_enter_uses_existing_value_submission(self):
        for kind, keysym, value in (
            ("wait", "Return", " ECHO_42 "),
            ("timed_wait", "KP_Enter", "日本語"),
        ):
            with self.subTest(kind=kind, keysym=keysym):
                self.begin_wait(kind)
                self.client.entry_text.set(value)
                self.client.frame = dict(frame_id="1", layout_revision="1")

                def check_scroll(*args):
                    self.assertEqual(args, ("moveto", 1))
                    self.assertEqual([r["method"] for r in self.requests], ["input.key"])

                with (
                    patch.object(self.client.canvas, "yview", return_value=(0.0, 0.5)),
                    patch.object(self.client, "scroll", side_effect=check_scroll) as scroll,
                    patch.object(self.client, "remember_input", wraps=self.client.remember_input) as remember,
                ):
                    self.assertEqual(self.key(keysym), "break")
                scroll.assert_called_once_with("moveto", 1)
                remember.assert_called_once_with(value)
                state, submit = self.requests
                self.assertEqual(state["method"], "input.key")
                self.assertEqual(state["params"]["keycode"], 13)
                self.assertNotIn("input_id", state["params"])
                self.assertEqual(submit["method"], "input.submit")
                self.assertEqual(submit["params"], dict(input_id="1", value=dict(type="string", value=value)))
                self.assertEqual(self.deliver_requests(), [False, True])
                self.assertEqual(self.server.delivery, value)

    def test_empty_escape_and_other_waits_keep_key_semantics(self):
        for kind, keysym, vk, value, skip in (
            ("wait", "Return", 13, "", False),
            ("wait", "Escape", 27, "pending", True),
            ("key_wait", "Return", 13, "pending", False),
            ("timed_wait", "Return", 13, "", False),
            ("timed_wait", "Escape", 27, "pending", True),
        ):
            with self.subTest(kind=kind, keysym=keysym):
                # Pre-existing entry text must not trigger TextChanged in key_wait.
                self.client.input = None
                self.client.entry_text.set(value)
                self.begin_wait(kind)
                self.assertEqual(self.key(keysym, vk), "break")
                request, = self.requests
                self.assertEqual(request["method"], "input.key")
                self.assertEqual(request["params"]["input_id"], "1")
                self.assertNotIn("value", request["params"])
                self.assertEqual(self.deliver_requests(), [True])
                self.assertEqual(self.server.delivery, "")
                self.assertIs(self.server.message_skip, skip)

    def test_release_is_state_only_and_click_submits_empty(self):
        self.begin_wait("wait")
        self.client.entry_text.set("pending")
        self.key("Return", down=False)
        self.assertEqual(self.deliver_requests(), [False])
        self.assertIsNone(self.server.delivery)

        self.begin_wait("wait")
        self.client.frame = dict(frame_id="1", layout_revision="1")
        self.assertEqual(self.client.pointer(SimpleNamespace(x=0, y=0)), "break")
        request, = self.requests
        self.assertEqual(request["method"], "input.submit")
        self.assertEqual(request["params"]["value"], dict(type="string", value=""))
        self.assertEqual(self.deliver_requests(), [True])
        self.assertEqual(self.server.delivery, "")
