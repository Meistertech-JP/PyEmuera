"""Verify the common pre-lookup arguments of Native graphics methods."""

from hashlib import sha256
import json

from pyemuera.errors import EraError
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIXTURES = ROOT / 'tests' / 'fixtures' / 'survey-graphics-destination'
QUERY_FIXTURES = FIXTURES.with_name('survey-graphics-query')
MUTATION_FIXTURES = FIXTURES.with_name('survey-graphics-mutation')
FILE_FIXTURES = FIXTURES.with_name('survey-graphics-file-boundary')
BACKGROUND_FIXTURES = FIXTURES.with_name('survey-background-boundary')
CREATION_FIXTURES = FIXTURES.with_name('survey-graphics-creation-boundary')


class SurveyGraphicsDestination(Harness):
    def test_saved_graphics_creation_and_positive_file_cases_reach_lookup(self):
        cases = json.loads((CREATION_FIXTURES / 'manifest.json').read_bytes())['cases']
        for name, case in cases.items():
            with self.subTest(case=name):
                folder = CREATION_FIXTURES / name
                material = {}
                for path, record in case['files'].items():
                    raw = (folder / path).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), record['sha256'])
                    material[path] = raw
                native = material['native.log'].decode('utf-16').splitlines()
                self.assertIn(case['done'], native)
                self.assertTrue(all(marker in native for marker in case['native_observations']))
                config, _ = read_text(folder / 'emuera.config')
                fixture = material['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig')
                self.assertEqual(fixture.splitlines()[case['line'] - 1], case['first_call'])
                vm = self.make(fixture, config=config)
                for path, data in material.items():
                    if path.startswith('resources/'):
                        target = vm.root / path
                        target.parent.mkdir(exist_ok=True)
                        target.write_bytes(data)
                vm.run()
                lines = self.output.getvalue().splitlines()
                self.assertEqual([line for line in lines if line.startswith(('AFTER=', 'RET=', 'EVAL=', 'EXISTS=',
                    'W=', 'H=', 'P00=', 'P32=', 'R=', 'RS=', 'DONE'))],
                    [line for line in native if line.startswith(('AFTER=', 'RET=', 'EVAL=', 'EXISTS=', 'W=', 'H=',
                        'P00=', 'P32=', 'R=', 'RS=', 'DONE'))])
                self.assertIn(case['done'], lines)

    def test_graphics_creation_id_checks_precede_width_and_height(self):
        controls = (
            ('WINAPI', 'GCREATE N(-1), N(16), N(16)', 'E_ARGUMENT', 'WINAPI', 0),
            ('TEXTRENDERER', 'GCREATE N(-1), N(16), N(16)', 'E_ARGUMENT', 'GraphicsID', 1),
            ('TEXTRENDERER', 'GCREATE N(0), N(16), N(16)', None, '', 3),
            ('TEXTRENDERER', 'GCREATE N(0), N(0), N(16)', 'E_ARGUMENT', 'Widthに0以下', 3),
            ('TEXTRENDERER', 'GCREATE N(0), N(8193), N(16)', 'E_ARGUMENT', 'Widthに8192以上', 3),
            ('TEXTRENDERER', 'GCREATE N(0), N(2147483648), N(16)', 'E_ARGUMENT', '第2引数', 2),
            ('TEXTRENDERER', 'GCREATE N(0), N(0), N(2147483648)', 'E_ARGUMENT', '第3引数', 3),
            ('TEXTRENDERER', 'GLOAD N(0), N(-1)', None, '', 2),
            ('TEXTRENDERER', 'GLOAD N(0), N(2147483648)', None, '', 2),
            ('TEXTRENDERER', 'GCREATED N(2147483648)', 'E_ARGUMENT', '2147483648', 1),
            ('TEXTRENDERER', 'GCREATED N(0)', None, '', 1),
        )
        for mode, statement, code, message, effects in controls:
            with self.subTest(mode=mode, statement=statement):
                body = (f'@SYSTEM_TITLE\nRESULT=701\n{statement}\nQUIT\n'
                        '@N(ARG)\n#FUNCTION\nA+=1\nRETURNF ARG')
                vm = self.make(body, config='描画インターフェース:' + mode + '\n')
                if code is None:
                    vm.run()
                    self.assertEqual(vm.get('RESULT'), int(statement.startswith('GCREATE ')))
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, code)
                    self.assertEqual(caught.exception.location.line, 3)
                    self.assertIn(message, caught.exception.message)
                    self.assertEqual(vm.get('RESULT'), 701)
                self.assertEqual(vm.get('A'), effects)

        vm = self.make(
            '@SYSTEM_TITLE\nQUIT\n'
            '@REPLACEIMAGE\n#FUNCTION\nGDISPOSE 7\nGCREATE 7,1,1\nRETURNF 1\n'
            '@NOTEVALUATED\n#FUNCTION\nA+=1\nRETURNF 0',
            config='描画インターフェース:TEXTRENDERER\n',
        )
        self.assertEqual(vm.eval('GCREATE(7,3,2)'), 1)
        self.assertEqual(vm.eval('GCREATE(7,NOTEVALUATED(),NOTEVALUATED())'), 0)
        self.assertEqual(vm.eval('GWIDTH(7)'), 3)
        self.assertEqual(vm.eval('GHEIGHT(7)'), 2)
        self.assertEqual(vm.eval('GCLEAR(7,0xFF443322)'), 1)
        self.assertEqual(vm.eval('GSETCOLOR(7,0xFF112233,1,0)'), 1)
        self.assertEqual(vm.eval('GGETCOLOR(7,0,0)'), 0xFF443322)
        self.assertEqual(vm.eval('GGETCOLOR(7,1,0)'), 0xFF112233)
        self.assertEqual(vm.eval('GGETCOLOR(7,REPLACEIMAGE(),0)'), -1)
        self.assertEqual(vm.eval('GWIDTH(7)'), 1)
        self.assertEqual(vm.eval('GDISPOSE(7)'), 1)
        self.assertEqual(vm.eval('GGETCOLOR(7,NOTEVALUATED(),NOTEVALUATED())'), -1)
        self.assertEqual(vm.get('A'), 0)

    def test_saved_background_operations_match_short_circuits_and_host_boundary(self):
        cases = json.loads((BACKGROUND_FIXTURES / 'manifest.json').read_bytes())['cases']
        for name, case in cases.items():
            with self.subTest(case=name):
                folder = BACKGROUND_FIXTURES / name
                material = {}
                for path, record in case['files'].items():
                    raw = (folder / path).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), record['sha256'])
                    material[path] = raw
                native = material['native.log'].decode('utf-16').splitlines()
                self.assertIn(case['marker'], native)
                self.assertIn('DONE236', native)
                config, _ = read_text(folder / 'emuera.config')
                vm = self.make(material['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig'), config=config)
                if case['complete'] or case['condition'].startswith(('cbgremoverange-', 'cbgsetbuttonsprite-')):
                    vm.run()
                    lines = self.output.getvalue().splitlines()
                    self.assertIn(case['marker'], lines)
                    self.assertIn('DONE236', lines)
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, 'E_UNSUPPORTED')
                    self.assertEqual(caught.exception.location.line, case['line'])
                    self.assertEqual(vm.get('RESULT'), 701)
                    self.assertNotIn('DONE236', self.output.getvalue().splitlines())

    def test_background_argument_order_and_button_signature(self):
        controls = (
            ('CBGREMOVERANGE N(1,-2147483649), N(2,2147483648)', None, '', 12, 1),
            ('CBGSETG N(1,-1), N(2,1), N(3,2), N(4,3)', 'E_ARGUMENT', 'GraphicsID', 1, 701),
            ('CBGSETBMAPG N(1,2147483648)', 'E_ARGUMENT', '2147483648', 1, 701),
            ('CBGSETBUTTONSPRITE N(1,16777216), S(2), S(3), N(4,0), N(5,0), N(6,0), S(7)',
             None, '', 1, 0),
            ('CBGSETBUTTONSPRITE N(1,1), S(2), S(3), N(4,0), N(5,0), N(6,1)',
             None, '', 123456, 1),
            ('CBGSETBUTTONSPRITE N(1,1), S(2), S(3), N(4,0), N(5,0), N(6,1), S(7)',
             None, '', 1234567, 1),
            ('CBGSETBUTTONSPRITE N(1,1), S(2), S(3), N(4,0), N(5,0), N(6,0), S(7)',
             'E_ARGUMENT', '第6引数', 123456, 701),
        )
        for statement, code, message, effects, expected_result in controls:
            with self.subTest(statement=statement):
                body = (f'@SYSTEM_TITLE\nRESULT=701\n{statement}\nQUIT\n'
                        '@N(ARG:0,ARG:1)\n#FUNCTION\nA=A*10+ARG:0\nRETURNF ARG:1\n'
                        '@S(ARG)\n#FUNCTIONS\nA=A*10+ARG\nRETURNF "missing"')
                vm = self.make(body)
                if code is None:
                    vm.run()
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, code)
                    self.assertIn(message, caught.exception.message)
                self.assertEqual(vm.get('RESULT'), expected_result)
                self.assertEqual(vm.get('A'), effects)

        argument_errors = (
            ('1,"x","y",0,0', 'E_ARGUMENT', '少なくとも6個'),
            ('1,"x","y",0,0,1,"tip","extra"', 'E_ARGUMENT', '引数の数が多すぎます'),
            ('1,"x","y",0,0,1,42', 'E_TYPE', '第7引数の型'),
        )
        for args, code, message in argument_errors:
            with self.subTest(arguments=args):
                vm = self.make()
                with self.assertRaises(EraError) as caught:
                    vm.eval(f'CBGSETBUTTONSPRITE({args})')
                self.assertEqual(caught.exception.code, code)
                self.assertIn(message, caught.exception.message)

    def test_saved_graphics_file_calls_preserve_id_faults_and_lookup_order(self):
        cases = json.loads((FILE_FIXTURES / 'manifest.json').read_bytes())['cases']
        for name, case in cases.items():
            with self.subTest(case=name):
                folder = FILE_FIXTURES / name
                material = {}
                for path, record in case['files'].items():
                    raw = (folder / path).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), record['sha256'])
                    material[path] = raw
                native = material['native.log'].decode('utf-16').splitlines()
                config, _ = read_text(folder / 'emuera.config')
                vm = self.make(material['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig'), config=config)
                if not case['native_diagnostic']:
                    vm.run()
                    prefixes = ('OBS_DIRECT', 'RET=', 'R=', 'RS=', 'EVAL=', 'EXISTS=',
                                'W=', 'H=', 'P00=', 'P32=', 'END_DIRECT', 'DONE232')
                    self.assertEqual([s for s in self.output.getvalue().splitlines() if s.startswith(prefixes)],
                                     [s for s in native if s.startswith(prefixes)])
                    continue
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, case['code'])
                self.assertEqual(caught.exception.location.line, case['line'])
                self.assertEqual(vm.get('A'), 1)
                self.assertEqual(vm.get('RESULT'), 701)
                self.assertEqual(vm.get('RESULTS'), 'sentinel232')
                self.assertIn('エラー内容：' + case['native_diagnostic'], native)
                self.assertIn('SEARCHBOUND01.ERBの9行目でエラーが発生しました:Emuera1824+v24', native)
                self.assertEqual(caught.exception.message, case['native_diagnostic'])
                self.assertNotIn('DONE232', native)
                self.assertIn('ENTER_ERROR', self.output.getvalue().splitlines())
                self.assertNotIn('DONE232', self.output.getvalue().splitlines())
        self.assert_bitmap_file_location()

    def assert_bitmap_file_location(self):
        from pyemuera.graphics_file import encode_png
        from pyemuera.graphics_memory import Bitmap

        # Native uses Config.SavDir (root or sav) for imgNNNN.png.
        image = encode_png(Bitmap(2, 2, background=0xFF203040))
        for use_sav in ('YES', 'NO'):
            with self.subTest(use_sav=use_sav):
                body = ('@SYSTEM_TITLE\nRESULT=701\nGLOAD 0,232\nQUIT\n')
                config = 'セーブデータをsavフォルダ内に作成する:' + use_sav + '\n'
                vm = self.make(body, config=config)
                sav = vm.root / 'SaV'
                sav.mkdir(exist_ok=True)
                other_dir = vm.root if use_sav == 'YES' else sav
                (other_dir / 'img0232.png').write_bytes(image)
                vm.run()
                self.assertEqual(vm.get('RESULT'), 0)

                vm = self.make(body, config=config)
                directory = vm.root
                if use_sav == 'YES':
                    directory = vm.root / 'SaV'
                    directory.mkdir(exist_ok=True)
                original = directory / 'IMG0232.PNG'
                original.write_bytes(image)
                vm.run()
                self.assertEqual(vm.get('RESULT'), 1)
                self.assertEqual(vm.eval('GGETCOLOR(0,0,0)'), 0xFF203040)
                self.assertEqual(vm.eval('GSETCOLOR(0,0xFF405060,0,0)'), 1)
                self.assertEqual(vm.eval('GSAVE(0,232)'), 1)
                self.assertEqual(original.read_bytes(), image)
                new_vm = self.make(body, config=config)
                overlay = new_vm.root / '.pyemuera/native-saves'
                overlay.mkdir(parents=True)
                overlay.joinpath('img0232.png').write_bytes(
                    vm.root.joinpath('.pyemuera/native-saves/img0232.png').read_bytes())
                new_vm.run()
                self.assertEqual(new_vm.get('RESULT'), 1)
                self.assertEqual(new_vm.eval('GGETCOLOR(0,0,0)'), 0xFF405060)

    def test_saved_graphics_mutations_reach_the_host_boundary(self):
        cases = json.loads((MUTATION_FIXTURES / 'manifest.json').read_bytes())['cases']
        config_file = MUTATION_FIXTURES / 'emuera.config'
        config, _ = read_text(config_file)
        for case in cases.values():
            condition = case['condition']
            with self.subTest(condition=condition):
                folder = MUTATION_FIXTURES / condition
                fixture = (folder / 'GRAPHICS231.ERB').read_bytes()
                native = (folder / 'native.log').read_bytes()
                for role, raw in (('config', config_file.read_bytes()), ('fixture', fixture), ('native_log', native)):
                    self.assertEqual(sha256(raw).hexdigest(), case[role]['sha256'])
                native_lines = native.decode('utf-16').splitlines()
                self.assertEqual([line for line in native_lines if line.startswith('MISSING')],
                                 case['native_observations'])
                self.assertIn('DONE', native_lines)
                vm = self.make(fixture.decode('utf-8-sig'), config=config)
                vm.run()
                lines = self.output.getvalue().splitlines()
                self.assertEqual([line for line in lines if line.startswith('MISSING')], case['native_observations'])
                self.assertIn('DONE', lines)

    def test_gclear_reads_color_unconditionally_after_valid_graphics_id(self):
        cases = (
            ('GCLEAR MARK(1,1), MARK(2,4294967295)', None, '', 12),
            ('GCLEAR MARK(1,1), MARK(2,-1)', 'E_ARGUMENT', '0xFFFFFFFFFFFFFFFF', 12),
            ('GCLEAR MARK(1,1), MARK(2,4294967296)', 'E_ARGUMENT', '0x100000000', 12),
            ('GCLEAR MARK(1,-1), MARK(2,0)', 'E_ARGUMENT', 'GraphicsID', 1),
            ('GCLEAR MARK(1,1), 1/(B-B)', 'E_ARITH', '', 1),
            ('GSETCOLOR MARK(1,1), MARK(2,-1), MARK(3,0), MARK(4,0)', None, '', 1),
            ('GDISPOSE MARK(1,-1)', 'E_ARGUMENT', 'GraphicsID', 1),
        )
        for statement, code, message, effects in cases:
            with self.subTest(statement=statement):
                body = (f'@SYSTEM_TITLE\nRESULT=701\n{statement}\nQUIT\n'
                        '@MARK(ARG:0,ARG:1)\n#FUNCTION\nA=A*10+ARG:0\nRETURNF ARG:1')
                vm = self.make(body)
                if code is None:
                    vm.run()
                    self.assertEqual(vm.get('RESULT'), 0)
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, code)
                    self.assertIn(message, caught.exception.message)
                    self.assertEqual(caught.exception.location.line, 3)
                    self.assertEqual(vm.get('RESULT'), 701)
                self.assertEqual(vm.get('A'), effects)

    def test_saved_queries_read_graphics_id_before_host_lookup(self):
        cases = json.loads((QUERY_FIXTURES / 'manifest.json').read_bytes())['cases']
        cfg = QUERY_FIXTURES / 'emuera.config'
        config, _ = read_text(cfg)
        for case in cases.values():
            with self.subTest(condition=case['condition']):
                folder = QUERY_FIXTURES / case['condition']
                fixture = (folder / 'SEARCHBOUND01.ERB').read_bytes()
                native = (folder / 'native.log').read_bytes()
                for role, raw in (('config', cfg.read_bytes()), ('fixture', fixture), ('native_log', native)):
                    self.assertEqual(sha256(raw).hexdigest(), case[role]['sha256'])
                expected = native.decode('utf-16').splitlines()
                self.assertIn(case['native_observation'], expected)
                vm = self.make(fixture.decode('utf-8-sig'), config=config)
                vm.run()
                actual = self.output.getvalue().splitlines()
                self.assertEqual([s for s in actual if s.startswith('OBS230')],
                                 [s for s in expected if s.startswith('OBS230')])
                self.assertIn('DONE230', actual)

    def test_query_drawing_interface_and_graphics_id_fail_before_coordinates(self):
        cases = (
            ('WINAPI', 'QID(-1)', 'WINAPI', 0),
            ('TEXTRENDERER', 'QID(-1)', 'GraphicsID', 1),
            ('TEXTRENDERER', 'QID(2147483648)', '2147483648', 1),
            ('TEXTRENDERER', '1/(A-A)', '', 0),
        )
        for mode, arg, message, count in cases:
            with self.subTest(mode=mode, arg=arg):
                body = (f'@SYSTEM_TITLE\nRESULT=701\nGGETCOLOR {arg}, QID(1), QID(2)\nQUIT\n'
                        '@QID(ARG)\n#FUNCTION\nA+=1\nRETURNF ARG')
                vm = self.make(body, config='描画インターフェース:' + mode + '\n')
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, 'E_ARGUMENT' if message else 'E_ARITH')
                self.assertEqual(caught.exception.location.line, 3)
                self.assertIn(message, caught.exception.message)
                self.assertEqual(vm.get('A'), count)
                self.assertEqual(vm.get('RESULT'), 701)

    def test_eight_saved_cases_match_the_pre_lookup_operand_count(self):
        cases = json.loads((FIXTURES / 'manifest.json').read_bytes())['cases']
        cfg = FIXTURES / 'emuera.config'
        config, _ = read_text(cfg)
        for case in cases.values():
            name = case['condition']
            with self.subTest(condition=name):
                native = (FIXTURES / name / 'native.log').read_bytes()
                fixture = (FIXTURES / name / 'GRAPHICS233.ERB').read_bytes()
                for role, raw in (('config', cfg.read_bytes()), ('native_log', native), ('fixture', fixture)):
                    self.assertEqual(sha256(raw).hexdigest(), case[role]['sha256'])
                body = fixture.decode('utf-8-sig')
                self.assertEqual(body.splitlines()[8], case['statement_at_line_9'])
                lines = native.decode('utf-16').splitlines()
                marker = case['native_observation']
                self.assertIn(marker, lines)
                self.assertEqual(marker.rsplit('|', 1)[1], '1')
                vm = self.make(body, config=config)
                vm.run()
                output = self.output.getvalue().splitlines()
                self.assertEqual([s for s in output if s.startswith('OBS_')],
                                 [s for s in lines if s.startswith('OBS_')])
                self.assertIn('DONE', output)

    def test_interface_gate_then_id_operand_and_bounds(self):
        cases = (
            ('WINAPI', 'TOUCH(-1)', 'WINAPI', 0),
            ('TEXTRENDERER', 'TOUCH(-1)', 'GraphicsID', 1),
            ('TEXTRENDERER', 'TOUCH(2147483648)', '2147483648', 1),
            ('TEXTRENDERER', '1/(A-A)', '', 0),
        )
        for mode, arg, message, count in cases:
            with self.subTest(mode=mode, arg=arg):
                body = (f'@SYSTEM_TITLE\nRESULT=701\nGSETBRUSH {arg},TOUCH(1)\nQUIT\n'
                        '@TOUCH(ARG)\n#FUNCTION\nA+=1\nRETURNF ARG')
                vm = self.make(body, config='\u63cf\u753b\u30a4\u30f3\u30bf\u30fc\u30d5\u30a7\u30fc\u30b9:'+mode+'\n')
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertEqual(caught.exception.code, 'E_ARGUMENT' if message else 'E_ARITH')
                self.assertEqual(caught.exception.location.line, 3)
                self.assertIn(message, caught.exception.message)
                self.assertEqual(vm.get('A'), count)
                self.assertEqual(vm.get('RESULT'), 701)
