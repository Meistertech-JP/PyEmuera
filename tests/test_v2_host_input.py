"""A07 host queries evaluated by the VM; no desktop needed."""
from queue import Queue

from test_core import Harness

from pyemuera.errors import EraError
from pyemuera.jsonl_api import ProtocolError
from pyemuera.jsonl_v2 import Session
from pyemuera.jsonl_v2_input import HostInput


class Owner:
    set_viewport = Session.set_viewport
    publish_keyboard = Session.publish_keyboard

    def __init__(self, vm):
        self.vm = vm
        self.viewport = {}
        self.keyboard_state = None
        self.commands = Queue()
        self.frames = None
        self.calls = []
        self.replies = {}
        self.resize_pending = False

    def host_request(self, operation, params):
        self.calls.append((operation, params))
        return self.replies[operation]

    def pump(self, timeout):
        self.vm.host_adapter.key(self.commands.get(timeout=timeout))


class HostQueries(Harness):
    def setUp(self):
        super().setUp()
        self.vm = self.make()
        self.owner = Owner(self.vm)
        self.host = self.vm.host_adapter = HostInput(self.owner)
        self.vm.graphics_enabled = True
        self.owner.set_viewport(dict(width=320, height=220, dpi=96, focused=True))

    def test_each_key_query_updates_one_native_latch(self):
        self.owner.replies["key.state"] = {"state": 0}
        self.host.key(dict(keycode=65, down=True, state=-32768))
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 1)
        self.assertEqual(self.vm.eval("GETKEY(65)"), 1)
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 0)
        self.host.key(dict(keycode=65, down=False, state=1))
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 0)
        self.host.key(dict(keycode=65, down=True, state=-32767))
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 0)
        self.owner.set_viewport({"focused": False})
        self.assertEqual(self.vm.eval("GETKEY(A++)"), 0)
        self.assertEqual(self.vm.get("A"), 0)
        self.assertEqual(self.owner.calls, [])
        self.owner.set_viewport({"focused": True})
        self.assertEqual(self.vm.eval("GETKEY(65)"), 0)
        self.assertEqual(self.owner.calls[-1], ("key.state", {"keycode": 65}))
        self.owner.replies["key.state"] = {"state": -32767}
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 1)
        self.assertEqual(self.vm.eval("GETKEY(256)"), 0)
        self.assertEqual(len(self.owner.calls), 2)

    def test_keyboard_snapshot_is_stable_between_native_polls(self):
        pressed = bytearray(256)
        pressed[65] = 0x80
        pressed[0xa0] = 0x80
        released = bytes(256).hex()
        self.owner.set_viewport({"keyboard_state": pressed.hex()})
        self.assertEqual(self.vm.eval("GETKEY(65)"), 1)
        self.assertEqual(self.vm.eval("GETKEYTRIGGERED(65)"), 0)
        self.owner.commands.put({"keycode": 65, "down": False, "keyboard_state": released})
        self.owner.pump(0)
        self.assertEqual(self.vm.eval("GETKEY(65)"), 1)
        self.assertEqual(self.vm.eval("GETKEY(160)"), 1)
        self.owner.publish_keyboard(pump=True)
        self.assertEqual(self.vm.eval("GETKEY(65)"), 0)
        self.assertEqual(self.vm.eval("GETKEY(160)"), 0)
        with self.assertRaises(ProtocolError):
            self.host.key({"keycode": 65, "down": True, "keyboard_state": "02" * 256})
        self.owner.commands.put({"keycode": 65, "down": True, "keyboard_state": pressed.hex()})
        self.owner.publish_keyboard(pump=True)
        self.assertEqual(self.vm.eval("GETKEY(65)"), 1)
        self.owner.set_viewport({"focused": False})
        self.assertEqual(self.vm.eval("GETKEY(A++)"), 0)
        self.assertEqual(self.vm.get("A"), 0)
        self.assertEqual(self.owner.calls, [])

    def test_pointer_query_and_event_use_different_time_and_same_origin(self):
        self.owner.replies["pointer.position"] = {"x": 69, "y": 44}
        self.assertEqual((self.vm.eval("MOUSEX()"), self.vm.eval("MOUSEY()")), (69, -176))
        click = dict(action="down", button=1, x=69, y=44)
        self.assertEqual(self.host.primitive_pointer(click, 7), (1, 1048576, 69, -176, 7))
        self.owner.replies["pointer.position"] = {"x": -5, "y": 240}
        self.owner.set_viewport({"width": 460, "height": 230})
        self.assertEqual((self.vm.eval("CLIENTWIDTH()"), self.vm.eval("CLIENTHEIGHT()")), (460, 230))
        self.assertEqual((self.vm.eval("MOUSEX()"), self.vm.eval("MOUSEY()")), (-5, 10))
        self.assertEqual(self.host.primitive_pointer(dict(action="wheel", delta=-120, x=1, y=3), 7),
                         (2, -120, 1, -227, 0))
        self.assertEqual(len(self.owner.calls), 4)

    def test_input_edit_requires_confirmed_empty_text(self):
        self.owner.replies["input.edit"] = {"text": ""}
        self.host.clear_input()
        self.assertEqual(self.owner.calls, [("input.edit", {"text": ""})])
        self.owner.replies["input.edit"] = {}
        with self.assertRaises(EraError) as caught:
            self.host.clear_input()
        self.assertEqual(caught.exception.code, "E_HOST_REPLY")
