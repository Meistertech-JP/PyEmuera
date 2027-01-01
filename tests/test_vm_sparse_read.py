"""Read-time invariants for scalar and array shortcuts."""
from types import SimpleNamespace
import unittest

from pyemuera.data import Ref, Variable
from pyemuera.errors import EraError
from pyemuera.expr import parse
from pyemuera.load_arguments import INT, STR, _DeclaredTypes
from pyemuera.reference_functions import function
from pyemuera.runtime import VM


class SparseRead(unittest.TestCase):
    def test_scalar_frame_replacement_and_global_precedence(self):
        vm = VM.__new__(VM)
        vm.active_init, vm.legacy = {}, {}
        vm.data = SimpleNamespace(variables={})
        vm.frames = [SimpleNamespace(scope={"X": Variable("X", default=1)})]
        node = parse("X")
        self.assertEqual(vm.read_node(node), 1)
        vm.frames.append(SimpleNamespace(scope={"X": Variable("X", default=2)}))
        self.assertEqual(vm.read_node(node), 2)
        vm.data.variables["X"] = Variable("X", default=3)
        self.assertEqual(vm.read_node(node), 3)
        vm.data.variables["X"].forbidden = True
        with self.assertRaises(EraError) as e:
            vm.read_node(node)
        self.assertEqual(e.exception.code, "E_VARIABLE_FORBIDDEN")
        vm.data.variables.clear()
        vm.frames.pop()
        self.assertEqual(vm.read_node(node), 1)

    def test_type_lookup_does_not_shadow_local_or_invent_unknown_names(self):
        types = _DeclaredTypes({"X": Variable("X"), "S": Variable("S", string=True)})
        self.assertIn("X", types)
        self.assertEqual((types["X"], types["S"]), (INT, STR))
        types.update(X=STR)
        self.assertEqual(types["X"], STR)
        self.assertNotIn("Y", types)
        with self.assertRaises(KeyError):
            _ = types["Y"]

    def test_default_values_offsets_overflow_and_empty_seed(self):
        var = Variable("X", (6,), default=7, values={(1,): 3, (3,): 5, (0,): 2**63 - 1})
        ref = Ref(var, (0,))
        self.assertEqual(function(None, "SUMARRAY", [ref, 1, 5]), 22)
        self.assertEqual(function(None, "SUMARRAY", [ref, 0, 2]), -(2**63) + 2)
        self.assertEqual(function(None, "FINDELEMENT", [ref, 7, 1, 5]), 2)
        self.assertEqual(function(None, "FINDLASTELEMENT", [ref, 7, 1, 5]), 4)
        self.assertEqual(function(None, "MINARRAY", [ref, 3, 3]), 5)
        self.assertEqual(function(None, "INRANGEARRAY", [ref, 3, 7, 1, 5]), 2)

    def test_validate_before_reads_and_keep_order_through_first_match(self):
        var = Variable("X", (3,))
        calls = []
        var.validate = calls.append
        ref = Ref(var, (0,))
        with self.assertRaises(EraError):
            function(None, "SUMARRAY", [ref, 1, 4])
        self.assertEqual(calls, [])
        self.assertEqual(function(None, "FINDELEMENT", [ref, 0, 0, 3]), 0)
        self.assertEqual(calls, [(0,), (1,), (2,)])
