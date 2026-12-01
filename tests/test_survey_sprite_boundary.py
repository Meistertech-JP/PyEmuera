"""Exercise the source-defined sprite name operations before GUI access."""

import json
from hashlib import sha256
import re

from pyemuera.errors import EraError, SpriteAnimationTargetError
from pyemuera.resources1824 import image_resource
from pyemuera.text import read_text
from test_core import Harness, ROOT


FIX = ROOT / 'tests' / 'fixtures' / 'survey-sprite-boundary'
LOOKUP_FIX = FIX.with_name('survey-sprite-lookup')


class SurveySpriteBoundary(Harness):
    def test_saved_sprite_operations_match_missing_and_validate_existing(self):
        cases = json.loads((LOOKUP_FIX / 'manifest.json').read_bytes())['cases']
        for name, case in cases.items():
            with self.subTest(case=name):
                material = {}
                for path, record in case['files'].items():
                    raw = (LOOKUP_FIX / name / path).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), record['sha256'])
                    material[path] = raw
                native = material['native.log'].decode('utf-16').splitlines()
                self.assertIn(case['marker'], native)
                self.assertIn(case['done'], native)
                config, _ = read_text(LOOKUP_FIX / name / 'emuera.config')
                fixture = material['ERB/SEARCHBOUND01.ERB'].decode('utf-8-sig')
                vm = self.make(fixture, config=config)
                for path, data in material.items():
                    if path.startswith('resources/'):
                        target = vm.root / path
                        target.parent.mkdir(exist_ok=True)
                        target.write_bytes(data)
                result = re.search(r'(?:RET|VALUE)=(-?\d+) (?:R|RESULT)=(-?\d+)', case['marker'])
                self.assertIsNotNone(result)
                if case['existing'] and name.startswith('SPRITEPOS221_'):
                    vm.run()
                    captured = [line for line in native if re.match(r'O0[1-3] ', line)]
                    output = self.output.getvalue().splitlines()
                    observed = [line for line in output if re.match(r'O0[1-3] ', line)]
                    self.assertEqual(len(captured), 3)
                    self.assertEqual(len(observed), len(captured))
                    for line, prefix in zip(observed, captured):
                        # Native OUTPUTLOG clips the right side at its configured width.
                        self.assertTrue(line.startswith(prefix), line)
                    end = (-16, 28) if 'spritesetpos' in name else (0, 0)
                    self.assertTrue(observed[-1].endswith(f'EXISTS=1 X={end[0]} Y={end[1]}'))
                    self.assertEqual(vm.get('A'), 123)
                    self.assertEqual((vm.get('B'), vm.get('RESULT')), tuple(map(int, result.groups())))
                    self.assertIn(case['done'], output)
                elif case['existing']:
                    self.assertTrue(name.startswith('GQUERY230_'))
                    expected = [line for line in native if line.startswith('OBS230 ')]
                    self.assertEqual(len(expected), 5)
                    vm.run()
                    output = self.output.getvalue().splitlines()
                    self.assertEqual([line for line in output if line.startswith('OBS230 ')], expected)
                    self.assertIn(case['done'], output)
                    self.assertEqual(vm.get('A'), 123)
                else:
                    vm.run()
                    self.assertEqual(vm.get('A'), 1)
                    self.assertEqual((vm.get('B'), vm.get('RESULT')), tuple(map(int, result.groups())))
                    if name.startswith('SPRITEPOS221_'):
                        self.assertEqual(tuple(vm.get(var) for var in ('C', 'D', 'E')), (0, 0, 0))
                    self.assertIn(case['done'], self.output.getvalue().splitlines())
                self.assertEqual(vm.get('RESULTS'), 'sentinel221' if name.startswith('SPRITEPOS221_') else 'sentinel230')

    def test_existing_sprite_reads_x_and_y_in_order_even_with_winapi(self):
        assets = LOOKUP_FIX / 'GQUERY230_sprite-expression-existing' / 'resources'
        for operation in ('SPRITEMOVE', 'SPRITESETPOS', 'SPRITEGETCOLOR'):
            for x, y, effects, ordinal, value in (
                (2147483648, 0, 12, 2, 2147483648),
                (0, -2147483649, 123, 3, -2147483649),
            ):
                with self.subTest(operation=operation, x=x, y=y):
                    body = (f'@SYSTEM_TITLE\nRESULT=701\n{operation} NAME(), MARK(2,{x}), MARK(3,{y})\nQUIT\n'
                            '@NAME\n#FUNCTIONS\nA=1\nRETURNF "ZZ230"\n'
                            '@MARK(ARG:0,ARG:1)\n#FUNCTION\nA=A*10+ARG:0\nRETURNF ARG:1')
                    vm = self.make(body, config='描画インターフェース:WINAPI\n')
                    target = vm.root / 'resources'
                    target.mkdir()
                    for asset in assets.iterdir():
                        (target / asset.name).write_bytes(asset.read_bytes())
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, 'E_ARGUMENT')
                    self.assertEqual(caught.exception.location.line, 3)
                    self.assertEqual(caught.exception.message,
                                     f'{operation}関数:第{ordinal}引数に不適切な値({value})が指定されました')
                    self.assertEqual(vm.get('A'), effects)
                    self.assertEqual(vm.get('RESULT'), 701)

    def test_bitmap_colors_match_native_shifts_and_clipping(self):
        folder = FIX.with_name('survey-sprite-color-bmp')
        pins = json.loads((folder / 'manifest.json').read_bytes())['files']
        files = {name: (folder / name).read_bytes() for name in pins}
        self.assertEqual({name: sha256(raw).hexdigest() for name, raw in files.items()}, pins)
        config, _ = read_text(folder / 'emuera.config')
        vm = self.make(files['ERB/SEARCHBOUND01.ERB'].decode('ascii'), config=config)
        resources = vm.root / 'resources'
        resources.mkdir()
        for name, data in files.items():
            if name.startswith('resources/'):
                (vm.root / name).write_bytes(data)
        vm.run()
        markers = ('BMP', 'CLIPPED ', 'OUTSIDE ', 'REMOVED ', 'MISSING ', 'DONE')
        native = files['native.log'].decode('utf-16').splitlines()
        expected = [line for line in native if line.startswith(markers)]
        self.assertEqual(len(expected), 9)
        self.assertEqual(expected[-1], 'DONE')
        self.assertEqual([line for line in self.output.getvalue().splitlines() if line.startswith(markers)], expected)

    def test_saved_empty_name_cases_and_lookup_boundary(self):
        cases = json.loads((FIX / 'manifest.json').read_bytes())['cases']
        cfg = FIX / 'emuera.config'
        config, _ = read_text(cfg)
        for case in cases.values():
            tag = case['condition']
            with self.subTest(condition=tag):
                native = (FIX / tag / 'native.log').read_bytes()
                program = (FIX / tag / 'SEARCHBOUND01.ERB').read_bytes()
                for key, raw in (('fixture', program), ('config', cfg.read_bytes()), ('native_log', native)):
                    self.assertEqual(sha256(raw).hexdigest(), case[key]['sha256'])
                native_lines = native.decode('utf-16').splitlines()
                body = program.decode('utf-8-sig')
                self.assertEqual(body.splitlines()[case['line'] - 1], case['call'])
                expected = case['native_saved_observation']
                self.assertTrue(all(s in native_lines for s in expected))
                vm = self.make(body, config=config)
                if case['host_independent_completion']:
                    vm.run()
                    current = self.output.getvalue().splitlines()
                    self.assertEqual([s for s in current if s.startswith(('B234', 'V=', 'R=', 'S=', 'E='))],
                                     expected)
                    self.assertIn('DONE234', current)
                else:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    error = caught.exception
                    self.assertEqual(error.location.line, case['line'])
                    if tag in ('addframe-expression-missing', 'addframe-method-missing'):
                        self.assertIsInstance(error, SpriteAnimationTargetError)
                        native_fault = [line for line in native_lines
                                        if '予期しないエラー' in line or line.startswith('System.NullReferenceException:')]
                        self.assertEqual(len(native_fault), 2)
                        native_fault[0] = native_fault[0].replace('SEARCHBOUND01.ERB', 'Main.ERB', 1)
                        self.assertEqual(error.as_dict()['diagnostic_presentation']['lines'], native_fault)
                    else:
                        self.assertEqual(error.code, 'E_UNSUPPORTED')
                    self.assertIn(expected[0], self.output.getvalue().splitlines())
                    self.assertNotIn('DONE234', self.output.getvalue().splitlines())
                    self.assertEqual(vm.get('RESULT'), 701)
                effects = 12 if tag.startswith('spritecreate-') else 1
                self.assertEqual(vm.get('A'), effects)

    def test_sprite_name_gates_and_create_count_precedence(self):
        controls = (
            ('TEXTRENDERER', 'SPRITECREATE QS(), QN()', None, 1),
            ('TEXTRENDERER', 'SPRITECREATE QS(), QN(),0,0,4,3', None, 1),
            ('TEXTRENDERER', 'SPRITEANIMECREATE QS(), QN(), QN()', None, 1),
            ('WINAPI', 'SPRITEANIMECREATE QS(), QN(), QN()', 'E_ARGUMENT', 0),
            ('WINAPI', 'SPRITEDISPOSE QS()', None, 1),
            ('TEXTRENDERER', 'SPRITECREATE 1,,0', 'E_ARGUMENT', 0),
            ('TEXTRENDERER', 'SPRITECREATE 1,2,0', 'E_TYPE', 0),
            ('TEXTRENDERER', 'SPRITECREATE QS(), QN(),0', 'E_ARGUMENT', 0),
        )
        for mode, call, error, count in controls:
            with self.subTest(mode=mode, call=call):
                body = ('@SYSTEM_TITLE\nRESULT=77\n'+call+'\nQUIT\n'
                        '@QS\n#FUNCTIONS\nA=A*10+1\nRETURNF ""\n'
                        '@QN\n#FUNCTION\nA=A*10+2\nRETURNF 234')
                vm = self.make(body, config='\u63cf\u753b\u30a4\u30f3\u30bf\u30fc\u30d5\u30a7\u30fc\u30b9:'+mode+'\n')
                if error:
                    with self.assertRaises(EraError) as caught:
                        vm.run()
                    self.assertEqual(caught.exception.code, error)
                    self.assertEqual(caught.exception.location.line, 3)
                    self.assertEqual(vm.get('RESULT'), 77)
                else:
                    vm.run()
                    self.assertEqual(vm.get('RESULT'), 0)
                self.assertEqual(vm.get('A'), count)
        self.assert_animation_metadata_boundaries()
        self.assert_sprite_position_arithmetic()
        self.assert_existing_sprite_dispose_updates_catalog()

    def assert_animation_metadata_boundaries(self):
        lifecycle = ('@SYSTEM_TITLE\n'
                     'SPRITEANIMECREATE "Walk",8192,3\n'
                     'A=RESULT\n'
                     'B=SPRITEWIDTH("walk")\n'
                     'C=SPRITEHEIGHT("WALK")\n'
                     'D=SPRITECREATE("wAlK",1/Z)\n'
                     'E=SPRITEDISPOSE("WALK")\n'
                     'F=SPRITECREATED("WALK")\n'
                     'QUIT\n')
        vm = self.make(lifecycle)
        vm.run()
        self.assertEqual(tuple(vm.get(name) for name in 'ABCDEF'), (1, 8192, 3, 0, 1, 0))

        dimensions = (
            (2147483648, 0, 2, '第2引数に不適切な値(2147483648)'),
            (0, -2147483649, 23, '第3引数に不適切な値(-2147483649)'),
            (0, 2, 23, 'GraphicsのWidthに0以下の値(0)'),
            (1, 8193, 23, 'GraphicsのHeightに8192以上の値(8193)'),
        )
        for width, height, trace, message in dimensions:
            with self.subTest(width=width, height=height):
                body = (f'@SYSTEM_TITLE\nRESULT=701\nSPRITEANIMECREATE "Walk",MARK(2,{width}),MARK(3,{height})\nQUIT\n'
                        '@MARK(ARG:0,ARG:1)\n#FUNCTION\nA=A*10+ARG:0\nRETURNF ARG:1\n')
                vm = self.make(body)
                with self.assertRaises(EraError) as caught:
                    vm.run()
                self.assertTrue(caught.exception.message.endswith(message + 'が指定されました'))
                self.assertEqual(caught.exception.location.line, 3)
                self.assertEqual(vm.get('A'), trace)
                self.assertEqual(vm.get('RESULT'), 701)
                self.assertIsNone(image_resource(vm, 'Walk'))

        body = ('@SYSTEM_TITLE\nSPRITEANIMECREATE "Walk",4,3\nRESULT=701\n'
                'SPRITEANIMEADDFRAME "walk",ID(),0,0,1,1,0,0,10\nQUIT\n'
                '@ID\n#FUNCTION\nA+=1\nRETURNF -2\n')
        vm = self.make(body)
        with self.assertRaises(EraError) as caught:
            vm.run()
        self.assertEqual(caught.exception.code, 'E_ARGUMENT')
        self.assertEqual(caught.exception.location.line, 4)
        self.assertTrue(caught.exception.message.endswith('GraphicsIDに負の値(-2)が指定されました'))
        self.assertEqual((vm.get('A'), vm.get('RESULT')), (1, 701))
        self.assertTrue(image_resource(vm, 'Walk')['animated'])

    def assert_sprite_position_arithmetic(self):
        body = ('@SYSTEM_TITLE\nSPRITEANIMECREATE "walk",4,3\n'
                'SPRITESETPOS "walk",2147483647,-2147483648\n'
                'SPRITEMOVE "WALK",1,-1\n'
                'A=SPRITEPOSX("walk")\nB=SPRITEPOSY("walk")\n'
                'SPRITEMOVE "walk",SHIFT(),-4\n'
                'C=SPRITEPOSX("walk")\nD=SPRITEPOSY("walk")\nQUIT\n'
                '@SHIFT\n#FUNCTION\nSPRITESETPOS "walk",30,40\nRETURNF 3\n')
        vm = self.make(body)
        vm.run()
        self.assertEqual(tuple(vm.get(name) for name in 'ABCD'), (-2147483648, 2147483647, 33, 36))

    def assert_existing_sprite_dispose_updates_catalog(self):
        body = ('@SYSTEM_TITLE\nRESULT=77\nSPRITEDISPOSE NAME()\nQUIT\n'
                '@NAME\n#FUNCTIONS\nA=A+1\nRETURNF "ZZ230"')
        vm = self.make(body, config='描画インターフェース:WINAPI\n')
        assets = LOOKUP_FIX / 'GQUERY230_sprite-expression-existing' / 'resources'
        target = vm.root / 'resources'
        target.mkdir()
        for asset in assets.iterdir():
            (target / asset.name).write_bytes(asset.read_bytes())
        vm.run()
        self.assertEqual(vm.get('A'), 1)
        self.assertEqual(vm.get('RESULT'), 1)
        self.assertIsNone(image_resource(vm, 'ZZ230'))

        with self.subTest(non_animation_target='ZZ230'):
            body = body.replace('SPRITEDISPOSE NAME()', 'SPRITEANIMEADDFRAME NAME(),1,0,0,1,1,0,0,10')
            vm = self.make(body)
            target = vm.root / 'resources'
            target.mkdir()
            for asset in assets.iterdir():
                (target / asset.name).write_bytes(asset.read_bytes())
            with self.assertRaises(SpriteAnimationTargetError):
                vm.run()
            self.assertEqual(vm.get('A'), 1)
            self.assertEqual(vm.get('RESULT'), 77)

