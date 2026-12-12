"""Observe ordinary bindings and the exceptional cases at the same AST."""
from types import SimpleNamespace
import unittest

from pyemuera.data import Ref, Variable
from pyemuera.errors import EraError, Unsupported
from pyemuera.expr import parse
from pyemuera.runtime import VM


class ScopeRead(unittest.TestCase):
    def setUp(self):
        self.vm = VM.__new__(VM)
        self.vm.data = SimpleNamespace(variables={})
        self.vm.active_init = {}
        self.vm.legacy = {}
        self.scope = {"TEMP": Variable("TEMP", (2,), values={(0,): 10, (1,): 11})}
        self.vm.frames = [SimpleNamespace(scope=self.scope)]

    def test_same_ast_sees_rebinding_initialization_and_live_limits(self):
        node = parse("temp:1")
        read = self.vm.read_node
        self.assertEqual(read(node), 11)
        self.vm.active_init["TEMP"] = Variable("TEMP", (2,), default=21)
        self.assertEqual(read(node), 21)
        self.vm.active_init.clear()
        self.scope["TEMP"] = Variable("TEMP", (2,), default=31)
        self.assertEqual(read(node), 31)
        self.scope["TEMP"].dims = (1,)
        with self.assertRaises(EraError) as caught:
            read(node)
        self.assertEqual(caught.exception.code, "E_INDEX")
        self.scope["TEMP"].forbidden = True
        with self.assertRaises(EraError) as caught:
            read(node)
        self.assertEqual(caught.exception.code, "E_VARIABLE_FORBIDDEN")

    def test_alias_and_qualified_lookup_are_live(self):
        node = parse("TEMP")
        var = self.scope["TEMP"]
        self.assertEqual(self.vm.read_node(node), 10)
        self.scope["TEMP"] = None
        with self.assertRaises(EraError) as caught:
            self.vm.read_node(node)
        self.assertEqual(caught.exception.code, "E_REFERENCE")
        self.scope["TEMP"] = Ref(var, (1,))
        with self.assertRaises(Unsupported):
            self.vm.read_node(node)
        self.scope["TEMP"] = Ref(var, (0,))
        self.assertEqual(self.vm.read_node(node), 10)
        self.vm.legacy["F"] = {"LOCAL": var}
        self.scope["LOCAL@F"] = Variable("OTHER", default=99)
        self.assertEqual(self.vm.read_node(parse("local@f")), 10)

    def test_frame_transition_and_return(self):
        node = parse("TEMP")
        frame = SimpleNamespace(scope={"TEMP": Variable("TEMP", default=51)})
        self.vm.frames.append(frame)
        self.assertEqual(self.vm.read_node(node), 51)
        self.vm.frames.pop()
        self.assertEqual(self.vm.read_node(node), 10)
