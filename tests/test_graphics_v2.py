"""A05/A06 graphical VM fixtures and pinned v24 ColorMatrix observations."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import struct

from pyemuera.errors import EraError
from pyemuera.graphics_file import encode_png
from pyemuera.graphics_memory import Bitmap
from pyemuera.graphics_scene import hit_test
from pyemuera.v2_assets import AssetStore, CHUNK_BYTES, PixelUpload
from test_core import Harness


class GraphicsV2(Harness):
    def game(self, body=''):
        vm = self.make('@MAIN\n' + body + '\nRETURN\n')
        vm.graphics_enabled = True
        vm.call('MAIN')
        return vm

    def test_native_bicubic_exact_step(self):
        from pyemuera.graphics_draw import draw, draw_portable

        # These hashes cover row-major uint32 values read by GGETCOLOR in
        # Emuera 1.824+v24, including the unchanged clipped destination pixel.
        cases = (
            (15, 16, 0, '6285236438259f6c8179045400d9ff645ea886b6760d61a005517a53ed1d625f'),
            (15, 16, -1, '892eab2c5b49cf2893d488cee53c2fd84de37473edf01c8bd4febae7b4d13fc3'),
            (13, 2, 0, 'aee21da75ff8c9059dc0b866fe9e4bdec76c1057d9baad2960504d542ec7e709'),
        )
        for operation in (draw, draw_portable):
            for sw, dw, dx, expected in cases:
                with self.subTest(backend=operation.__name__, src=sw, dest=dw, offset=dx):
                    source = Bitmap(sw, 2)
                    for y in range(2):
                        for x in range(sw):
                            r = (x * 67 + y * 13 + 7) % 256
                            g = (x * 13 + y * 121 + 8) % 256
                            b = (x * 91 + y * 15 + 64) % 256
                            source.set_color(x, y, 0xff000000 | (r << 16) | (g << 8) | b)
                    dest = Bitmap(dw, 2, background=0xff643314)
                    operation(dest, source, (dx, 0, dw, 2), (0, 0, sw, 2))
                    pixels = [dest.color(x, y) for y in range(2) for x in range(dw)]
                    self.assertEqual(sha256(struct.pack(f'<{len(pixels)}I', *pixels)).hexdigest(), expected)

    def test_native_bicubic_clip_and_prefilter(self):
        from unittest.mock import patch
        from pyemuera import graphics_draw

        fixtures = Path(__file__).parent / 'fixtures'
        # Native captures from Emuera 1.824+v24. Hash the coordinates and
        # GGETCOLOR values together with the GDRAWG returns.
        expected = (
            ('draw-bicubic-geometry.ERB', 203,
             '01e8809cf0b0f95492238bf4f32ff6db1226194f9c4e2c5b8ba21d93da256b3a'),
            ('draw-bicubic-geometry-edges.ERB', 16,
             '20f63a96dfb0d140eff5a31525e9e4ff146105c4d6662a4b5af3c0a7f8da0636'),
        )
        for filename, count, digest in expected:
            script = (fixtures / filename).read_text('ascii')
            for operation in (graphics_draw.draw, graphics_draw.draw_portable):
                with self.subTest(backend=operation.__name__, fixture=filename):
                    vm = self.make(script)
                    vm.graphics_enabled = True
                    with patch('pyemuera.graphics_draw.draw', operation):
                        vm.run('SYSTEM_TITLE')
                    lines = self.output.getvalue().splitlines()
                    self.assertIn('GEOMETRY_DONE', lines)
                    observed = [line for line in lines if line.startswith(('PX', 'DRAW'))]
                    self.assertEqual(len(observed), count)
                    self.assertEqual(sha256(('\n'.join(observed) + '\n').encode()).hexdigest(), digest)

    def test_native_bicubic_half_gdraw_pixels(self):
        from pyemuera.graphics_draw import draw, draw_portable

        for operation in (draw, draw_portable):
            with self.subTest(backend=operation.__name__):
                source = Bitmap(2, 2)
                source.set_color(0, 0, 0xff000064)
                source.set_color(1, 0, 0xff460064)
                source.set_color(0, 1, 0xff007864)
                source.set_color(1, 1, 0xff467864)
                expanded = Bitmap(4, 2, background=0xff643314)
                operation(expanded, source, (0, 0, 4, 2), (0, 0, 2, 2))
                self.assertEqual([expanded.color(x, y) for y in range(2) for x in range(4)], [
                    0xff140a53, 0xff0f006d, 0xff3c006d, 0xff500a53,
                    0xff146953, 0xff0f836d, 0xff3c836d, 0xff506953,
                ])

                source = Bitmap(4, 2)
                for y in range(2):
                    for x in range(4):
                        source.set_color(x, y, 0xff000064 | ((x * 70) << 16) | ((y * 120) << 8))
                shrunk = Bitmap(2, 2, background=0xff643314)
                operation(shrunk, source, (0, 0, 2, 2), (0, 0, 4, 2))
                self.assertEqual([shrunk.color(x, y) for y in range(2) for x in range(2)], [
                    0xff1e006a, 0xffc0006a, 0xff1e7f6a, 0xffc07f6a,
                ])

    def test_native_matrix_fixtures(self):
        fixture = json.loads((Path(__file__).parent / 'fixtures/graphics_v2_matrix.json').read_bytes())
        self.assertEqual(len(fixture['cases']), 15)
        for key, case in fixture['cases'].items():
            with self.subTest(key=key):
                vm = self.make(case['source'], headers=case.get('header',''), config=fixture['config'])
                vm.graphics_enabled = True
                if 'diagnostic' in case:
                    with self.assertRaises(EraError) as caught:
                        vm.run('MATRIX_AUDIT')
                    self.assertEqual(caught.exception.location.line, case['line'])
                    self.assertIn(case['diagnostic'], str(caught.exception))
                else:
                    vm.run('MATRIX_AUDIT')
                    lines = self.output.getvalue().splitlines()
                    self.assertEqual([x for x in lines if x.startswith('OBSERVED,')], case['values'])
                    self.assertIn('PROBE_COMPLETED', lines)

    def test_portable_matrix_against_the_same_native_oracle(self):
        from unittest.mock import patch
        from pyemuera.graphics_draw import draw_portable
        with patch('pyemuera.graphics_draw.draw', draw_portable):
            self.test_native_matrix_fixtures()

    def test_portable_opaque_copy_uses_the_original_overlapping_pixels(self):
        from pyemuera.graphics_draw import draw, draw_portable

        for operation in (draw, draw_portable):
            with self.subTest(backend=operation.__name__):
                bitmap = Bitmap(4, 3, background=0xff000000)
                for y in range(3):
                    for x in range(4):
                        bitmap.set_color(x, y, 0xff000000 | (y * 4 + x))
                revision = bitmap.revision
                operation(bitmap, bitmap, (-1, 1, 4, 2), (0, 0, 4, 2))
                self.assertEqual(bitmap.revision, revision + 1)
                self.assertEqual([bitmap.color(x, y) & 255 for y in range(3) for x in range(4)],
                                 [0, 1, 2, 3, 1, 2, 3, 7, 5, 6, 7, 11])

    def test_creation_crop_alpha_mask_and_slot_reuse(self):
        vm = self.game()
        for expr in ['GCREATE(1,2,1)', 'GCREATE(2,2,1)', 'GCREATE(3,2,1)',
                     'GSETCOLOR(1,0x80ff0000,1,0)', 'GCLEAR(2,0xff0000ff)',
                     'SPRITECREATE("cut",1,1,0,1,1)', 'GDRAWSPRITE(2,"cut",1,0)']:
            self.assertEqual(vm.eval(expr), 1, expr)
        pixel = vm.eval('GGETCOLOR(2,1,0)')
        self.assertEqual(pixel, 0xff80007f)
        self.assertEqual(vm.eval('GGETCOLOR(2,0,0)'), 0xff0000ff)
        self.assertEqual(vm.eval('GSETCOLOR(3,0x000000ff,1,0)'),1)
        self.assertEqual(vm.eval('GDRAWGWITHMASK(2,1,3,0,0)'),1)
        self.assertEqual(vm.eval('GGETCOLOR(2,1,0)'),0x80ff0000)
        store = AssetStore()
        first = store.capture(vm)
        desc = next(a for a in first['assets'] if a['asset_id']=='g:2')
        rev = desc['asset_revision']
        store.pin('1',first['assets'])
        self.assertEqual(store.capture(vm), first)
        self.assertEqual(base64.b64decode(store.read('g:2',rev,4,4)['data']), bytes((255,0,0,128)))
        self.assertEqual(vm.eval('GDISPOSE(2)'),1)
        self.assertNotIn('g:2',[a['asset_id'] for a in store.capture(vm)['assets']])
        self.assertEqual(vm.eval('GCREATE(2,2,1)'),1)
        store.capture(vm)
        self.assertNotEqual(store.describe('g:2')['asset_revision'],rev)
        self.assertEqual(store.describe('g:2',rev),desc)
        store.ack('1')
        with self.assertRaises(EraError):
            store.read('g:2',rev,0,4)
        current = store.describe('g:2')['asset_revision']
        for offset, length in ((True,2),(-1,2),(0,CHUNK_BYTES+1)):
            with self.assertRaises(EraError):
                store.read('g:2',current,offset,length)

    def test_lower_left_map_layer_order_selection_and_animation(self):
        vm = self.game()
        for expr in ['GCREATE(1,2,1)', 'GCLEAR(1,0xff00002a)', 'GCREATE(2,2,1)',
                     'SPRITECREATE("normal",1)', 'SPRITECREATE("selected",2)',
                     'CBGSETG(2,0,0,4)', 'CBGSETG(1,1,0,4)', 'CBGSETBMAPG(1)',
                     'CBGSETBUTTONSPRITE(42,"normal","selected",0,0,-2,"tip")',
                     'SPRITEANIMECREATE("anim",2,1)', 'SPRITEANIMEADDFRAME("anim",1,0,0,2,1,0,0,25)',
                     'SPRITEANIMEADDFRAME("anim",2,0,0,2,1,0,0,75)',
                     'CBGSETSPRITE("anim",0,0,2)', 'SETANIMETIMER(16)']:
            self.assertEqual(vm.eval(expr),1,expr)
        self.assertEqual(hit_test(vm,1,4,5),42)
        self.assertEqual(hit_test(vm,1,3,5),-1)
        self.assertEqual(vm.eval('GSETCOLOR(1,0xfe00002a,1,0)'),1)
        self.assertEqual(hit_test(vm,1,4,5),-1)
        store = AssetStore()
        vm.graphics_clock_ms = lambda: 100
        first = store.capture(vm)
        self.assertEqual([r['depth'] for r in first['layers']], [4,4,2,-2])
        button = first['layers'][-1]
        self.assertEqual((button['button'],button['normal']['asset_id'],button['selected']['asset_id'],
                          button['tooltip']), (42,'g:1','g:2','tip'))
        anime = first['layers'][2]['normal']
        self.assertEqual([f['duration_ms'] for f in anime['frames']], [25,75])
        self.assertEqual(anime['current_frame'],0)
        vm.graphics_clock_ms = lambda: 126
        self.assertEqual(store.capture(vm)['layers'][2]['normal']['current_frame'],1)
        self.assertEqual(first['animation_timer_ms'],16)
        self.assertEqual(vm.eval('CBGCLEARBUTTON()'),1)
        self.assertIsNone(store.capture(vm)['button_map'])
        self.assertEqual(vm.eval('CBGREMOVERANGE(2,4)'),1)
        self.assertEqual(store.capture(vm)['layers'],[])
        self.assertEqual(vm.eval('CBGREMOVEBMAP()'),1)
        self.assertIsNone(store.capture(vm)['button_map'])

    def test_brush_pen_font_and_updated_region(self):
        vm = self.game()
        for expr in ('GCREATE(3,3,2)', 'GSETFONT(3,"Arial",16)',
                     'GSETBRUSH(3,0xff112233)', 'GFILLRECTANGLE(3,1,0,2,1)'):
            self.assertEqual(vm.eval(expr), 1, expr)
        with self.assertRaises(EraError) as caught:
            vm.eval('GSETPEN(3,0xff123456)')
        self.assertEqual(caught.exception.code, 'E_INTERNAL')
        self.assertEqual(
            caught.exception.as_dict()['diagnostic_message'],
            'System.IndexOutOfRangeException:インデックスが配列の境界外です。',
        )
        self.assertEqual(vm.eval('GSETFONT(3,"Arial",0)'), 0)
        self.assertEqual(vm.eval('GGETCOLOR(3,1,0)'), 0xff112233)
        self.assertEqual(vm.eval('GGETCOLOR(3,0,0)'), 0)
        store = AssetStore()
        first = store.capture(vm)['assets'][0]
        self.assertEqual(first['updated_rect'], [0,0,3,2])
        self.assertEqual(vm.eval('GSETCOLOR(3,0xffffffff,2,1)'), 1)
        second = store.capture(vm)['assets'][0]
        self.assertEqual(second['updated_rect'], [2,1,1,1])
        self.assertNotEqual(second['asset_revision'], first['asset_revision'])

    def test_resource_png_html_and_shared_pixels(self):
        vm = self.game()
        res = vm.root / 'resources'
        res.mkdir()
        (res / 'sprite.csv').write_text('ART,s.png,1,0,1,1\n',encoding='utf-8-sig')
        image = Bitmap(2,1)
        image.set_color(1,0,0xffff2345)
        (res / 's.png').write_bytes(encode_png(image))
        store = AssetStore()
        vm.data.config['フォントサイズ'] = '16'
        node = store.resolve_element(vm,'img',{'src':'Art','height':150,'srcb':'ART'}, {'size_px':16})
        self.assertEqual((node['advance'],node['geometry'],node['crop']), (24,[0,0,24,24],[1,0,1,1]))
        self.assertEqual((node['visual_width'],node['visual_height'],node['width'],node['height']), (24,24,1,1))
        self.assertEqual(node['asset_revision'],node['selected']['asset_revision'])
        scene = store.capture(vm)
        self.assertEqual(len(scene['assets']),1)
        self.assertEqual(base64.b64decode(store.read(node['asset_id'],node['asset_revision'],4,4)['data']),
                         bytes((255,35,69,255)))
        self.assertEqual(vm.eval('GCREATE(1,1,1)'),1)
        self.assertEqual(vm.eval('GDRAWSPRITE(1,"ART")'),1)
        self.assertEqual(vm.eval('GGETCOLOR(1,0,0)'),0xffff2345)

    def test_gdi_decoder_shares_gif_pixels_with_file_and_sprite_readers(self):
        import os
        if os.name != 'nt':
            self.skipTest('Windows system GIF codec')
        vm = self.game()
        root = vm.root / 'resources'
        root.mkdir()
        # A GIF89a palette with a single opaque red pixel.
        (root / 'red.gif').write_bytes(bytes.fromhex(
            '47494638396101000100800000000000ff00002c00000000010001000002024c01003b'))
        (root / 'art.csv').write_text('red,red.gif', encoding='utf-8-sig')
        self.assertEqual(vm.eval('GCREATEFROMFILE(8,"red.gif")'), 1)
        self.assertEqual(vm.eval('GGETCOLOR(8,0,0)'), 0xffff0000)
        store = AssetStore()
        result = store.capture(vm, ['red'])
        self.assertEqual(len(result['assets']), 2)
        for desc in result['assets']:
            self.assertEqual(desc['source_format'], 'gif')
            rgba = store.read(desc['asset_id'], desc['asset_revision'], 0, 4)
            self.assertEqual(base64.b64decode(rgba['data']), bytes.fromhex('ff0000ff'))

    def test_metafile_assets_preserve_source_format_and_pixels(self):
        from hashlib import sha256
        from test_image_metafile import GDI_PLUS_CANVASES, HOLDOUTS

        for name in ('emf-overlap-clip', 'wmf-object-reuse'):
            with self.subTest(name=name):
                fmt = name[:3]
                vm = self.game()
                root = vm.root / 'resources'
                root.mkdir()
                path = root / f'pic.{fmt}'
                path.write_bytes(HOLDOUTS[name])
                (root / 'art.csv').write_text(f'pic,{path.name}', encoding='utf-8-sig')
                self.assertEqual(vm.eval(f'GCREATEFROMFILE(8,"{path.name}")'), 1)
                store = AssetStore()
                assets = store.capture(vm, ['pic'])['assets']
                self.assertEqual(len(assets), 2)
                width, height, digest = GDI_PLUS_CANVASES[name]
                for asset in assets:
                    self.assertEqual(asset['source_format'], fmt)
                    self.assertEqual((asset['width'], asset['height'], asset['format']),
                                     (width, height, 'RGBA8'))
                    data = store.read(asset['asset_id'], asset['asset_revision'], 0, asset['total_bytes'])
                    self.assertEqual(sha256(base64.b64decode(data['data'])).hexdigest(), digest)

    def test_reused_slot_stays_readable_until_both_old_frames_are_acked(self):
        vm = self.game()
        store = AssetStore(limit_bytes=8)
        self.assertEqual(vm.eval('GCREATE(1,2,1)'), 1)
        self.assertEqual(vm.eval('GCLEAR(1,0xff223344)'), 1)
        assets = store.capture(vm)['assets']
        for frame in ('first', 'second'):
            store.pin(frame, assets)
        old_rev = assets[0]['asset_revision']
        for expr in ('GDISPOSE(1)', 'GCREATE(1,1,1)', 'GCREATE(2,1,1)'):
            self.assertEqual(vm.eval(expr), 1)
        acks = iter(('first', 'second'))

        def pump(_timeout):
            old = store.read('g:1', old_rev, 0, 4)
            self.assertEqual(base64.b64decode(old['data']), bytes.fromhex('223344ff'))
            store.ack(next(acks))

        dest, src = store.draw_descriptors(vm, 2, 1, pump)
        self.assertEqual((dest['total_bytes'], src['total_bytes']), (4, 4))
        self.assertNotEqual(src['asset_revision'], old_rev)
        with self.assertRaises(EraError) as caught:
            store.describe('g:1', old_rev)
        self.assertEqual(caught.exception.code, 'E_STALE_ASSET')

    def test_bounded_host_chunks_are_atomic_with_a_live_destination(self):
        bitmap = Bitmap(2,1,background=0xff123456)
        old = bitmap.bytes_rgba()
        def upload():
            return PixelUpload('request','1','g:5','73',2,1,8)
        def put(item, offset, data):
            return item.put('request','1',offset,base64.b64encode(data).decode('ascii'))

        item = upload()
        put(item,4,b'efgh')
        self.assertEqual(put(item,2,b'cdef'),6)
        self.assertEqual(put(item,4,b'efgh'),6)
        self.assertEqual(put(item,0,b'ab'),8)
        self.assertEqual(bitmap.bytes_rgba(),old)
        bitmap.replace_rgba(item.commit('request','1','g:5','73'))
        self.assertEqual(bitmap.bytes_rgba(),b'abcdefgh')
        for fault in ('missing','conflict','cancel','generation','epoch'):
            with self.subTest(fault=fault):
                item = upload()
                put(item,0,b'abcd')
                with self.assertRaises(EraError):
                    if fault == 'conflict':
                        put(item,2,b'ZZ')
                    elif fault == 'cancel':
                        item.cancel()
                    elif fault in ('generation','epoch'):
                        put(item,4,b'efgh')
                    bitmap.replace_rgba(item.commit('request','2' if fault=='epoch' else '1',
                                                    'g:5','74' if fault=='generation' else '73'))
                self.assertEqual(bitmap.bytes_rgba(),b'abcdefgh')
        with self.assertRaises(EraError):
            PixelUpload('r','1','g:5','7',8192,8192,8192*8192*4,limit_bytes=1024)
        with self.assertRaises(EraError):
            upload().put('request','1',0,'!')

    def test_portable_crop_alpha_and_png_without_windows_codecs(self):
        from pyemuera.graphics_draw import draw_portable
        from pyemuera.raster_stdlib import decode_png
        dest = Bitmap(2,1,background=0xff0000ff)
        src = Bitmap(3,1)
        src.set_color(1,0,0x80ff0000)
        src.set_color(2,0,0xff444444)
        draw_portable(dest,src,(0,0,2,1),(1,0,2,1))
        self.assertEqual([dest.color(i,0) for i in (0,1)],[0xff80007f,0xff444444])
        self.assertEqual(decode_png(encode_png(dest)).rgba_bytes(),dest.bytes_rgba())

    def test_primitive_input_and_coordinates_reach_the_real_commands(self):
        from types import SimpleNamespace
        vm = self.make('@MAIN\nINPUTMOUSEKEY 4294967297\nA=MOUSEX()\nB=MOUSEY()\nC=RESULT\nRETURN')
        vm.graphics_enabled = True
        seen = []
        def mousekey(interval):
            seen.append(interval)
            return (1,1048576,7,-8,42)
        vm.console.gui_mousekey = mousekey
        vm.host_adapter = SimpleNamespace(mouse_position=lambda:(7,-8))
        vm.run('MAIN')
        self.assertEqual(seen,[1])
        self.assertEqual([vm.get('C')] + [vm.get(f'RESULT:{n}') for n in range(1,5)],[1,1048576,7,-8,42])
        self.assertEqual([vm.get('A'),vm.get('B')],[7,-8])
