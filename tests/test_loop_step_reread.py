from test_core import Harness
from pyemuera.data import Variable


class LoopStepReread(Harness):
    def test_literal_indices_keep_a_live_counter(self):
        vm = self.script("FOR LOCAL:1,0,6\nC+=1\nLOCAL:1+=1\nNEXT\nRETURN")
        self.assertEqual(vm.get("C"), 3)
        self.assertEqual(vm.legacy["MAIN"]["LOCAL"].get((1,)), 6)

    def test_dynamic_index_changes_between_write_and_test(self):
        vm = self.script("FOR A:(LOCAL++),0,10\nC+=1\nA:3=10\nNEXT\nRETURN")
        self.assertEqual(vm.get("C"), 1)
        self.assertEqual(vm.legacy["MAIN"]["LOCAL"].get((0,)), 4)
        self.assertEqual((vm.get("A:2"), vm.get("A:3")), (1, 10))

    def test_write_observer_can_replace_the_counter_before_test(self):
        vm = self.make("@MAIN\nFOR A,0,4\nC+=1\nNEXT\nRETURN\n")
        old = vm.data.variables["A"]
        replacement = Variable("A", old.dims)
        replacement.set((0,), 9)

        def rebind(variable, key, previous, value):
            if value == 1:
                vm.data.variables["A"] = replacement

        old.write_observer = rebind
        vm.call("MAIN")
        self.assertEqual((old.get((0,)), vm.get("A"), vm.get("C")), (1, 9, 1))
