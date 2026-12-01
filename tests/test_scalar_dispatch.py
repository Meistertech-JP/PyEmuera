"""Contracts for moving scalar/bit operations across the dispatch boundary."""
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
from test_core import Harness
from pyemuera import builtins, commands, dispatcher
from pyemuera.errors import EraError
from pyemuera.registry import COMMAND_SPECS, FUNCTION_SPECS, validate_document
from pyemuera.scalar_numeric import FUNCTION_NAMES, COMMAND_NAMES

class ScalarDispatch(Harness):
    def test_registered_routes_are_closed(self):
        self.assertEqual({n for n,s in FUNCTION_SPECS.items() if s['handler']=='scalar_numeric'},FUNCTION_NAMES)
        self.assertEqual({n for n,s in COMMAND_SPECS.items() if s['family']=='scalar_numeric'},COMMAND_NAMES)
        for n in COMMAND_NAMES:self.assertEqual(dispatcher.DISPATCH[n][0].__module__,'pyemuera.scalar_numeric')

    def test_registry_rejects_arbitrary_family_binding(self):
        for kind,spec in [('commands',{'family':'scalar_numeric'}),('functions',{'handler':'scalar_numeric','min_args':1,'max_args':1,'reference_first':False})]:
            with self.subTest(kind=kind),self.assertRaises(EraError) as cm:
                validate_document({'schema_version':1,kind:{'INJECT':spec}},kind)
            self.assertEqual(cm.exception.code,'E_SPEC')

    def test_scalar_boundaries(self):
        vm=self.make()
        for expr,want in [('ABS(-7)',7),('SIGN(-7)',-1),('SIGN(0)',0),('MAX(-9,-1)',-1),('MIN(-9,-1)',-9),('LIMIT(9,2,5)',5),('INRANGE(5,2,5)',1),('GETBIT((-9223372036854775807-1),63)',1)]:
            with self.subTest(expr=expr):self.assertEqual(vm.eval(expr),want)

    def test_abs_overflow_remains_arithmetic_error(self):
        self.make();self.error('ABS((-9223372036854775807-1))','E_ARITH')
        fixture = Path(__file__).parent / 'fixtures/survey-abs-stopped'
        cases = json.loads((fixture / 'manifest.json').read_bytes())['cases']

        def read(name):
            data = (fixture / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), Path(name).stem)
            return data

        for case in cases:
            with self.subTest(case=case['case_id']):
                script = read(case['script']).decode('utf-8-sig')
                config = read(case['config']).decode('cp932')
                native = read(case['native_log']).decode('utf-16').splitlines()
                vm = self.make(script, config=config)
                if case['stop_line'] is None:
                    vm.run()
                    observed = self.output.getvalue().splitlines()
                    markers = [line for line in native if line.startswith('ABS_CONTROL_')]
                    self.assertEqual([line for line in observed if line.startswith('ABS_CONTROL_')], markers)
                else:
                    with self.assertRaises(EraError) as stopped:
                        vm.run()
                    message, = (line.removeprefix('エラー内容：') for line in native if line.startswith('エラー内容：'))
                    self.assertEqual(stopped.exception.diagnostic_message, message)
                    self.assertEqual(stopped.exception.code, 'E_ARITH')
                    self.assertEqual(stopped.exception.location.line, case['stop_line'])
                    self.assertNotIn('AFTER', self.output.getvalue().splitlines())
                self.assertEqual([vm.get('RESULT:0'), vm.get('RESULT:1'), vm.get('RESULTS:0')],
                                 case['native_selected_reads'][-1])

    def test_getbit_invalid_index_remains_index_error(self):
        self.make()
        for bit in [-1,64]:self.error('GETBIT(1,'+str(bit)+')','E_INDEX')
        for index, code, count in [('-1', 'E_ARITH', 1), ('64', 'E_INDEX', 0)]:
            with self.subTest(statement_index=index):
                vm = self.make('@MAIN\nRESULT = 7257\nGETBIT FIRSTFAULT(),' + index
                               + '\n@FIRSTFAULT\n#FUNCTION\nA += 1\nRETURNF 1 / (A - 1)\n')
                with self.assertRaises(EraError) as failure:
                    vm.call('MAIN')
                self.assertEqual(failure.exception.code, code)
                self.assertEqual(vm.get('A'), count)
                self.assertEqual(vm.get('RESULT'), 7257)

    def test_function_validation_precedes_evaluation(self):
        vm=self.make()
        with patch.object(builtins,'evaluate') as e:
            with self.assertRaises(EraError):builtins.call(vm,'ABS',[])
            e.assert_not_called()

    def test_function_arguments_evaluated_left_to_right_once(self):
        vm=self.make();seen=[];original=builtins.evaluate
        def watch(node,context):
            seen.append(node);return original(node,context)
        with patch.object(builtins,'evaluate',watch):self.assertEqual(vm.eval('LIMIT(9,2,5)'),5)
        self.assertEqual([n[1] for n in seen],[9,2,5])

    def test_no_random_result_cache(self):
        vm=self.make();state=vm.rng.getstate();values=[vm.eval('MAX(RAND(100000),RAND(100000))') for _ in range(4)]
        vm.rng.setstate(state);expected=[max(vm.rng.randrange(0,100000),vm.rng.randrange(0,100000)) for _ in range(4)]
        self.assertEqual(values,expected)

    def test_bit_commands_signed_duplicate_semantics(self):
        vm=self.script('A=0\nSETBIT A,0,63\nINVERTBIT A,0,0\nCLEARBIT A,0')
        self.assertEqual(vm.get('A'),-(1<<63))

    def test_later_bad_bit_preserves_destination(self):
        vm=self.make();vm.set('A',8)
        with self.assertRaises(EraError) as cm:dispatcher.execute(vm,'SETBIT','A,0,64')
        self.assertEqual(cm.exception.code,'E_INDEX');self.assertEqual(vm.get('A'),9)

    def test_bit_side_effect_order_and_atomic_commit(self):
        vm=self.make();vm.set('A',8);seen=[];original=vm.eval
        def evaluate(text):
            seen.append(text);vm.set('B',vm.get('B')+1)
            return original(text)
        with patch.object(vm,'eval',evaluate):
            with self.assertRaises(EraError):dispatcher.execute(vm,'SETBIT','A,0,64,1')
        self.assertEqual(seen,['0','64']);self.assertEqual(vm.get('B'),2);self.assertEqual(vm.get('A'),9)

    def test_direct_command_adapter_uses_same_contract(self):
        vm=self.make();commands.execute_command(vm,'SETBIT','A,2');self.assertEqual(vm.get('A'),4)

    def test_bit_destination_index_evaluated_once(self):
        vm=self.make();vm.set('A',3)
        with patch.object(vm, 'ref', wraps=vm.ref) as resolve:
            dispatcher.execute(vm, 'SETBIT', 'A:A,0,1')
        self.assertEqual(sum(call.args == ('A:A',) for call in resolve.call_args_list), 4)
        self.assertEqual(vm.get('A:3'),3);self.assertEqual(vm.get('A'),3)
