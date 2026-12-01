import hashlib
import io
import json
from pathlib import Path
import tempfile

from test_core import Harness
from pyemuera.console import Console
from pyemuera.data import GameData
from pyemuera.program import Program
from pyemuera.runtime import VM
from pyemuera.errors import EraError
from pyemuera.text import read_text

class Host:
    def __init__(self):self.focus=True;self.key=-32768;self.queries=[];self.cleared=False
    def active(self):return self.focus
    def key_state(self,key):self.queries.append(key);return self.key
    pixels = (640, 480)
    def client_size(self):return self.pixels
    def clear_input(self):self.cleared=True

class PlatformA8(Harness):
    def test_saved_key_method_and_mouse_viewport_cases(self):
        fixtures = Path(__file__).parent / 'fixtures' / 'survey-platform-query'
        cases = json.loads((fixtures / 'manifest.json').read_bytes())['cases']
        for name, case in cases.items():
            with self.subTest(case=name):
                folder = fixtures / name
                material = {}
                for path, ref in case['files'].items():
                    raw = (folder / path).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), ref['sha256'])
                    material[path] = raw
                for i, expected in enumerate(case['observations'], 1):
                    native = material[f'native-{i:02d}.log'].decode('utf-16').splitlines()
                    self.assertEqual([line for line in native if line.startswith('OBS237 ')], expected)
                    self.assertIn('DONE237', native)
                config, _ = read_text(folder / 'emuera.config')
                script = material['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig')
                vm = self.make(script, config=config)
                adapter = Host()
                adapter.focus = False
                vm.host_adapter = adapter
                if not case['pointer_query']:
                    vm.run()
                    lines = self.output.getvalue().splitlines()
                    self.assertEqual([line for line in lines if line.startswith('OBS237 ')],
                                     case['observations'][0])
                    self.assertIn('DONE237', lines)
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, 'E_UNSUPPORTED')
                    self.assertEqual(caught.exception.location.line, case['line'])
                    self.assertIn('Emuera GUI viewport', caught.exception.message)
                    self.assertEqual(vm.get('RESULT'), 701)
                    self.assertNotIn('DONE237', self.output.getvalue().splitlines())
                self.assertEqual(vm.get('A'), 0)
                self.assertFalse(adapter.queries)

                if not case['pointer_query']:
                    redirected = self.make(script, config=config)
                    with self.assertRaises(EraError) as caught:
                        redirected.run()
                    self.assertEqual(caught.exception.code, 'E_PLATFORM')
                    self.assertEqual(caught.exception.location.line, case['line'])
                    self.assertEqual(redirected.get('RESULT'), 701)
                    self.assertEqual(redirected.get('A'), 0)

    def test_key_methods_share_focus_and_trigger_state_with_expressions(self):
        program = ('@MAIN\nISACTIVE\nA=RESULT\nGETKEY 65\nB=RESULT\n'
                   'C=GETKEYTRIGGERED(65)\nGETKEYTRIGGERED 66\nD=RESULT\nRETURN')
        vm = self.make(program)
        vm.host_adapter = Host()
        vm.run(entry='MAIN')
        self.assertEqual(tuple(vm.get(name) for name in ('A', 'B', 'C', 'D')), (1, 1, 0, 1))
        self.assertEqual(vm.host_adapter.queries, [65, 65, 66])

    def vm(self):
        v=self.make();v.host_adapter=Host();return v
    def test_active(self):
        v=self.vm();self.assertEqual(v.eval('ISACTIVE()'),1);v.host_adapter.focus=False;self.assertEqual(v.eval('ISACTIVE()'),0)
    def test_inactive_key_does_not_evaluate_arg(self):
        v=self.vm();v.host_adapter.focus=False;self.assertEqual(v.eval('GETKEY(A++)'),0);self.assertEqual(v.get('A'),0);self.assertFalse(v.host_adapter.queries)
    def test_key_high_bit(self):
        v=self.vm();self.assertEqual(v.eval('GETKEY(65)'),1);v.host_adapter.key=0;self.assertEqual(v.eval('GETKEY(65)'),0)
    def test_trigger_toggling_shared_between_functions(self):
        v=self.vm();self.assertEqual(v.eval('GETKEYTRIGGERED(65)'),1);self.assertEqual(v.eval('GETKEYTRIGGERED(65)'),0);v.host_adapter.key=-32767;self.assertEqual(v.eval('GETKEYTRIGGERED(65)'),1)
        v.host_adapter.key=-32768;v.eval('GETKEY(65)');self.assertEqual(v.eval('GETKEYTRIGGERED(65)'),0)
    def test_invalid_key_not_queried(self):
        v=self.vm();self.assertEqual(v.eval('GETKEY(256)'),0);self.assertEqual(v.eval('GETKEY(-1)'),0);self.assertFalse(v.host_adapter.queries)
    def test_client_pixels_not_columns(self):
        v=self.vm();self.assertEqual(v.eval('CLIENTWIDTH()'),640);self.assertEqual(v.eval('CLIENTHEIGHT()'),480)
        v = self.make('@MAIN\nCLIENTWIDTH\nA = RESULT\nCLIENTHEIGHT\nB = RESULT\nRETURN')
        v.host_adapter = Host()
        v.run(entry='MAIN')
        self.assertEqual((v.get('A'), v.get('B')), (640, 480))
        without_host = self.make('@MAIN\nRESULT = 123\nCLIENTWIDTH\nRETURN')
        with self.assertRaises(EraError) as fault:
            without_host.run(entry='MAIN')
        self.assertEqual(fault.exception.code, 'E_PLATFORM')
        self.assertEqual(without_host.get('RESULT'), 123)

        folder = Path(__file__).parent / 'fixtures/survey-client-pixels'
        cases = json.loads((folder / 'manifest.json').read_bytes())['cases']
        for condition in cases:
            with self.subTest(case=condition['case_id']), tempfile.TemporaryDirectory() as tmp:
                game = Path(tmp)
                (game / 'ERB').mkdir()
                (game / 'CSV').mkdir()
                pinned = {}
                for key in ('fixture', 'config', 'native_log'):
                    info = condition[key]
                    pinned[key] = (folder / info['path']).read_bytes()
                    self.assertEqual(hashlib.sha256(pinned[key]).hexdigest(), info['sha256'])
                fixture = Path(condition['fixture']['path']).name
                (game / 'ERB' / fixture).write_bytes(pinned['fixture'])
                (game / 'emuera.config').write_bytes(pinned['config'])
                console = Console(None, io.StringIO(), no_wait=True)
                vm = VM(Program(game, debug=True), GameData(game), console)
                host = Host()
                host.pixels = tuple(condition['host_pixels'])
                vm.host_adapter = host
                vm.run()
                self.assertEqual((game / '.pyemuera/logs/emuera.log').read_bytes(),
                                 pinned['native_log'])
    def test_unavailable_platform_explicit_error(self):
        v=self.make()
        with self.assertRaises(EraError) as cm:v.eval('GETKEY(65)')
        self.assertEqual(cm.exception.code,'E_PLATFORM')
    def test_clear_textbox_invokes_adapter_not_noop(self):
        v=self.make('@MAIN\nCLEARTEXTBOX\nRETURN');v.host_adapter=Host();v.call('MAIN');self.assertTrue(v.host_adapter.cleared)
    def test_print_space_quantizes_centiem(self):
        self.script('PRINT_SPACE 100\nPRINTL X');self.assertEqual(self.output.getvalue(),'  X\n')
    def test_print_space_fraction_accumulates(self):
        self.script('PRINT_SPACE 25\nPRINT_SPACE 25\nPRINTL X');self.assertEqual(self.output.getvalue(),' X\n')
    def test_print_space_negative_rejected(self):
        with self.assertRaises(EraError):self.script('PRINT_SPACE -1')
    def test_source_unimplemented_is_distinct(self):
        # Native SP_SAVEVAR rejects zero/invalid arguments at Builder time
        # (ArgumentBuilder.cs 1633-1681). Zero-arg SAVEVAR/LOADVAR therefore
        # raises E_ARGUMENT before the E_SOURCE_UNIMPLEMENTED boundary; valid
        # shapes still reach the NotImplCodeEE equivalent. REF/REFBYNAME
        # reject their required name argument as E_ARGUMENT.
        for name in ['REF','REFBYNAME','SAVEVAR','LOADVAR']:
            with self.subTest(name=name):
                with self.assertRaises(EraError) as cm:self.script(name)
                self.assertEqual(cm.exception.code,'E_ARGUMENT')
