"""Delayed public replies must not discard drafts, overwrite files or close the game."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from reference_gui_support import create_tk_root


class DebugRepliesTest(unittest.TestCase):
    def setUp(self):
        root = create_tk_root(self)
        from tools.reference_gui.dialogs import DebugDialog

        root.withdraw()
        self.requests = []
        self.app = SimpleNamespace(root=root, input={"input_id": 1}, epoch=1,
                                   settings=Mock(), rpc=lambda *args: self.requests.append(args))
        self.dialog = self.app.debug_window = DebugDialog(self.app, {"topmost": False})
        self.dialog.withdraw()

    def pop(self, method, **params):
        actual, payload, done, failed = self.requests.pop(0)
        self.assertEqual((actual, payload), (method, params))
        return done, failed

    def ready(self):
        done, _ = self.pop("debug.inspect", kind="watch")
        done({"rows": [{"expression": "A", "value": "41"}]})
        self.assertTrue(self.dialog.can_edit())

    def test_close_before_initial_read_never_sets_an_empty_list(self):
        loaded, _ = self.pop("debug.inspect", kind="watch")
        self.dialog.close()
        done, _ = self.pop("debug.invoke", action="close")
        loaded({"rows": [{"expression": "A", "value": "41"}]})
        self.dialog.close()
        self.assertEqual(self.requests, [])
        done({"open": False})
        self.assertIsNone(self.app.debug_window)

    def test_wait_expires_between_reload_and_read(self):
        self.ready()
        self.dialog.reload_watch()
        done, _ = self.pop("debug.invoke", action="watch_load")
        self.app.input = None
        done({})
        self.assertFalse(self.dialog.can_edit())
        self.assertEqual(self.requests, [])
        self.app.input = {"input_id": 2}
        self.dialog.refresh()
        loaded, _ = self.pop("debug.inspect", kind="watch")
        loaded({"rows": [{"expression": "B", "value": "42"}]})
        self.assertEqual(self.dialog.expressions(), ["B"])
        self.assertEqual(self.requests, [])

    def test_late_reply_cannot_replace_edit_or_new_epoch(self):
        self.ready()
        d = self.dialog
        d.refresh()
        old, _ = self.pop("debug.inspect", kind="watch", expressions=["A"])
        d.pane.begin_edit()
        d.editor.insert("end", "+2")
        d.pane.accept()
        updated, _ = self.pop("debug.invoke", action="watch_set", expressions=["A+2"])
        updated({})
        loaded, _ = self.pop("debug.inspect", kind="watch", expressions=["A+2"])
        loaded({"rows": [{"expression": "A+2", "value": "43"}]})
        old({"rows": [{"expression": "A", "value": "41"}]})
        self.assertEqual(d.tree.set("0", "value"), "43")
        d.save_watch()
        updated, _ = self.pop("debug.invoke", action="watch_set", expressions=["A+2"])
        self.app.epoch = 2
        d.refresh()
        self.pop("debug.inspect", kind="watch", expressions=["A+2"])
        updated({})
        self.assertTrue(d.can_edit())
        self.assertEqual(self.requests, [])

    def test_no_commands_outside_input_and_history_stops_at_100(self):
        self.ready()
        d = self.dialog
        self.app.input = None
        d.command.insert(0, "A+")
        d.execute()
        d.recall(-1)
        d.set_language("en")
        self.assertEqual(d.command.get(), "A+")
        self.assertEqual(self.requests, [])
        self.app.input = {"input_id": 2}
        d.command.delete(0, "end")
        for number in range(101):
            d.command.insert(0, str(number))
            d.execute()
            self.pop("debug.invoke", action="command", erb_text=str(number))
        self.assertEqual(len(d.history), 100)
        self.assertEqual(d.history[0], "1")
        d.recall(-1)
        d.recall(-1)
        self.assertEqual(d.command.get(), "99")
        d.execute()
        self.pop("debug.invoke", action="command", erb_text="99")
        d.recall(-1)
        self.assertEqual(d.command.get(), "99")
        self.assertTrue(d.command.selection_present())

    def test_topmost_rejection_restores_check_and_late_callbacks_are_safe(self):
        self.ready()
        d = self.dialog
        d.buttons["top"].invoke()
        _, failed = self.pop("debug.invoke", action="topmost", value=True)
        failed("unavailable")
        self.assertFalse(d.top.get())
        self.assertTrue(d.buttons["top"].instate(["!disabled"]))
        d.refresh()
        loaded, _ = self.pop("debug.inspect", kind="watch", expressions=["A"])
        d.destroy()
        loaded({"rows": []})
        self.assertEqual(self.requests, [])
