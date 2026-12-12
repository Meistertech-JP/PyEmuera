"""A05: observe a real ERB program only over JSONL, including old frame pins."""
import base64
import unittest

from test_jsonl_v2_process import CAPS, Peer


class GraphicsWire(unittest.TestCase):
    def test_rgba_reuse_html_layout_and_frame_ack(self):
        program = """
REDRAW 0
A=GCREATE(7,2,1)
A=GCLEAR(7,0xffff0000)
A=SPRITECREATE("icon",7,0,0,1,1)
HTML_PRINT "<img src='icon' height='100'>"
INPUT
A=GDISPOSE(7)
A=GCREATE(7,2,1)
A=GCLEAR(7,0xff0000ff)
INPUT
QUIT"""
        p = Peer(self, program, ack=False)
        self.assertTrue(p.attach()['ok'])
        first_input = p.event('input.requested')
        first = [event for event in p.seen if event.get('event') == 'frame.present'][-1]
        submitted = p.call('input.submit', {'input_id': first_input['input_id'],
                                            'value': {'type': 'integer', 'value': '1'}})
        self.assertTrue(submitted['result']['accepted'])
        p.event('input.requested')
        second = [event for event in p.seen if event.get('event') == 'frame.present'][-1]
        first = p.call('display.snapshot', {'snapshot_id':first['snapshot_id']})['result']
        second = p.call('display.snapshot', {'snapshot_id':second['snapshot_id']})['result']
        a = next(v for v in first['scene']['assets'] if v['asset_id']=='g:7')
        b = next(v for v in second['scene']['assets'] if v['asset_id']=='g:7')
        self.assertNotEqual(a['asset_revision'], b['asset_revision'])
        for desc, pixel in ((a,b'\xff\0\0\xff'),(b,b'\0\0\xff\xff')):
            query = {k:desc[k] for k in ('asset_id','asset_revision')}
            self.assertEqual(p.call('asset.describe',query)['result']['stride'],8)
            chunks = [p.call('asset.read',dict(query,offset=i,length=4))['result'] for i in (0,4)]
            self.assertEqual(b''.join(base64.b64decode(r['data']) for r in chunks),pixel*2)
        image = next(n for n in first['nodes'] if n['type']=='image')
        self.assertEqual((image['asset_revision'],image['crop']), (a['asset_revision'],[0,0,1,1]))
        self.assertTrue(p.call('frame.ack',{'frame_id':first['frame_id']})['ok'])
        stale = p.call('asset.read',dict(asset_id='g:7',asset_revision=a['asset_revision'],offset=0,length=4))
        self.assertEqual(stale['error']['code'],'E_STALE_ASSET')
        self.assertTrue(p.call('shutdown')['ok'])

    def start_host_draw(self, program):
        p = Peer(self, program)
        self.assertTrue(p.call('client.attach', {'host_capabilities': [*CAPS, 'image.draw']})['ok'])
        return p, self.next_host_draw(p)

    def next_host_draw(self, p):
        while True:
            event = p.lines.get(timeout=5)
            self.assertIsNotNone(event)
            self.assertNotEqual(event.get('event'), 'diagnostic', event)
            if event.get('event') != 'host.request':
                continue
            operation = event['operation']
            if operation == 'image.draw':
                return event
            if operation == 'viewport':
                result = dict(width=320, height=120, focused=True, dpi=96)
            elif operation == 'font.measure':
                result = dict(width=9 * len(event['params']['text']), height=19, ascent=15, descent=4)
            else:
                self.fail(f'Unexpected host operation {operation}')
            p.send('host.reply', {'request_id':event['request_id'], 'result':result})

    def test_host_draw_reads_sources_and_commits_before_erb_pixel_readback(self):
        # A real host could use its own image APIs. This fixture copies the
        # source pixels for the exact 1:1 source/target rectangles it receives.
        chunk = 192 * 1024
        total = 257 * 193 * 4
        program = """
A=GCREATE(1,257,193)
A=GCLEAR(1,0xff0000ff)
A=GCREATE(2,257,193)
A=GCLEAR(2,0xff123456)
A=GSETCOLOR(2,0xffabcdef,1,0)
A=GDRAWG(1,2,0,0,257,193,0,0,257,193)
B=GGETCOLOR(1,0,0)
C=GGETCOLOR(1,1,0)
INPUT
QUIT"""
        p, event = self.start_host_draw(program)
        params = event['params']
        self.assertEqual((params['crop'], params['target'], params['color_matrix']),
                         ([0,0,257,193], [0,0,257,193], None))
        def read(meta, offset, length):
            result = p.call('asset.read', {'asset_id':meta['asset_id'],
                            'asset_revision':meta['asset_revision'], 'offset':offset, 'length':length})['result']
            return base64.b64decode(result['data'])

        source, dest = params['source'], params['destination']
        query = {k:source[k] for k in ('asset_id','asset_revision')}
        self.assertFalse(p.call('asset.read', dict(query,offset=0,length=chunk+1))['ok'])
        pixels = read(source, 0, chunk) + read(source, chunk, total-chunk)
        old = read(dest, 0, 8)
        self.assertEqual(old, bytes.fromhex('0000ffff') * 2)
        self.assertEqual(pixels[:8], bytes.fromhex('123456ffabcdefff'))
        self.assertEqual(len(pixels), total)

        def reply(action, **values):
            message = {'request_id':event['request_id'], 'upload':dict(action=action, **values)}
            response = p.call('host.reply', message)
            self.assertTrue(response['ok'], response)
        reply('begin', **params['upload'])
        for offset in (chunk,0):
            reply('put', offset=offset, data=base64.b64encode(pixels[offset:offset+chunk]).decode('ascii'))
            self.assertEqual(read(dest, 0, 8), old)
        reply('commit')
        p.event('input.requested')
        for name, expected in (('A',1), ('B',0xff123456), ('C',0xffabcdef)):
            value = p.call('get_variable', {'name':name})['result']['variable']['value']
            self.assertEqual(value, str(expected))
        self.assertTrue(p.call('shutdown')['ok'])

    def draw_with_pinned_source(self):
        game = """REDRAW 0
A=GCREATE(1,4096,4096)
A=GCLEAR(1,0xff223344)
A=GCREATE(2,1,1)
AWAIT 0
B=GSETCOLOR(1,0xffef3a72,0,0)
A=GDRAWG(2,1,0,0,1,1,0,0,1,1)
C=GGETCOLOR(2,0,0)
INPUT
QUIT"""
        p = Peer(self, game, ack=False)
        self.assertTrue(p.call('client.attach', {'host_capabilities':[*CAPS,'image.draw']})['ok'])
        frame = p.event('frame.present')
        source = next(a for a in frame['scene']['assets'] if a['asset_id'] == 'g:1')
        query = dict(asset_id='g:1', asset_revision=source['asset_revision'], offset=0, length=4)
        # B is set after presenting the old source, before entering the host draw.
        self.assertEqual(p.call('get_variable', {'name':'B'})['result']['variable']['value'], '1')
        self.assertEqual(p.call('get_state')['result']['phase'], 'running')
        self.assertEqual(base64.b64decode(p.call('asset.read', query)['result']['data']),
                         bytes.fromhex('223344ff'))
        return p, frame['frame_id'], query

    def test_host_draw_resumes_after_ack_releases_source_revision(self):
        p, frame, query = self.draw_with_pinned_source()
        self.assertTrue(p.call('frame.ack', {'frame_id':frame})['ok'])
        event = self.next_host_draw(p)
        current = event['params']['source']['asset_revision']
        self.assertNotEqual(current, query['asset_revision'])
        self.assertEqual(p.call('asset.read', query)['error']['code'], 'E_STALE_ASSET')
        pixel = p.call('asset.read', dict(query, asset_revision=current))['result']['data']
        self.assertEqual(base64.b64decode(pixel), bytes.fromhex('ef3a72ff'))
        for upload in (dict(action='begin', **event['params']['upload']),
                       dict(action='put', offset=0, data=pixel), dict(action='commit')):
            self.assertTrue(p.call('host.reply', {'request_id':event['request_id'], 'upload':upload})['ok'])
        p.event('input.requested')
        self.assertEqual(p.call('get_variable', {'name':'C'})['result']['variable']['value'],
                         str(0xffef3a72))
        self.assertTrue(p.call('shutdown')['ok'])
        self.assertEqual(p.proc.wait(timeout=2), 0)

    def test_shutdown_during_host_draw_pin_pressure(self):
        p, _, _ = self.draw_with_pinned_source()
        self.assertTrue(p.call('shutdown')['ok'])
        self.assertEqual(p.proc.wait(timeout=2), 0)

    def test_host_draw_over_live_budget_fails_without_ack(self):
        # Both replacement operands fit individually. Together with g:3 their
        # live generations already exceed 128 MiB, even after every possible ACK.
        game = """REDRAW 0
A=GCREATE(2,4096,4096)
A=GCREATE(3,1,1)
AWAIT 0
A=GSETCOLOR(2,1,0,0)
A=GCREATE(1,4096,4096)
A=GDRAWG(2,1,0,0,1,1,0,0,1,1)
QUIT"""
        p = Peer(self, game, ack=False)
        self.assertTrue(p.call('client.attach', {'host_capabilities':[*CAPS,'image.draw']})['ok'])
        p.event('frame.present')
        self.assertEqual(p.event('diagnostic')['code'], 'E_ASSET_LIMIT')
        self.assertEqual(p.event('session.ended')['reason'], 'game_error')
        self.assertEqual(p.call('get_state')['result']['phase'], 'error')
        self.assertTrue(p.call('shutdown')['ok'])

    def test_redraw_timer_distinguishes_await_timed_and_untimed_input(self):
        p = Peer(self, 'REDRAW 0\nA=SETANIMETIMER(1)\nAWAIT 120\nTINPUT 160,55,0\nA=RESULT\nINPUT\nQUIT')
        p.attach()
        timed = p.event('input.requested')
        before = [m for m in p.seen if m.get('event') == 'frame.present']
        # AWAIT presents once, then TINPUT presents once. Running AWAIT does not animate.
        self.assertEqual(len(before), 2)
        self.assertEqual(before[-1]['scene']['animation_timer_ms'], 10)
        mark = len(p.seen)
        self.assertEqual(p.event('input.expired')['input_id'], timed['input_id'])
        self.assertFalse(any(m.get('event')=='frame.present' for m in p.seen[mark:]))
        untimed = p.event('input.requested')
        initial = [m for m in p.seen if m.get('event')=='frame.present'][-1]
        next_frame = p.event('frame.present')
        self.assertNotEqual(initial['frame_id'], next_frame['frame_id'])
        state = p.call('get_state')['result']
        self.assertEqual(state['phase'], 'input')
        value = p.call('get_variable', {'name':'A'})['result']['variable']['value']
        self.assertEqual(value, '55')
        self.assertTrue(p.call('input.submit', {'input_id':untimed['input_id'],
                        'value':{'type':'integer','value':'0'}})['ok'])
        self.assertEqual(p.event('session.ended')['reason'], 'normal')

    def test_created_changed_deleted_and_recreated_events(self):
        game = """A=GCREATE(5,3,3)
INPUT
A=GSETCOLOR(5,0xff123456,1,2)
INPUT
A=GDISPOSE(5)
INPUT
A=GCREATE(5,1,1)
INPUT
QUIT"""
        p = Peer(self, game)
        p.attach()
        changes = []
        for event in ('asset.created','asset.changed','asset.deleted','asset.created'):
            change = p.event(event)
            self.assertEqual(change['asset_id'], 'g:5')
            changes.append(change)
            wait = p.event('input.requested')
            self.assertTrue(p.call('input.submit', {'input_id':wait['input_id'],
                            'value':{'type':'integer','value':'1'}})['ok'])
        self.assertEqual(changes[1]['updated_rect'], [1,2,1,1])
        revisions = [change['asset_revision'] for change in changes]
        self.assertEqual(revisions[1], revisions[2])
        self.assertEqual(len(set(revisions)), 3)
        self.assertEqual(p.event('session.ended')['reason'], 'normal')

    def test_incomplete_upload_keeps_old_generation_and_pixels(self):
        game = """A=GCREATE(1,2,1)
A=GCLEAR(1,0xff334455)
A=GCREATE(2,2,1)
A=GDRAWG(1,2,0,0,2,1,0,0,2,1)
QUIT"""
        p, event = self.start_host_draw(game)
        decl = event['params']['upload']
        def reply(action, **values):
            return p.call('host.reply', {'request_id':event['request_id'],
                          'upload':dict(action=action, **values)})
        self.assertTrue(reply('begin', **decl)['ok'])
        self.assertTrue(reply('put', offset=0, data='AAAAAAAA')['ok'])
        self.assertEqual(reply('commit')['error']['code'], 'E_UPLOAD_INCOMPLETE')
        self.assertEqual(p.event('diagnostic')['code'], 'E_HOST_REPLY')
        self.assertEqual(p.event('session.ended')['reason'], 'game_error')
        dest = p.call('asset.describe', {'asset_id':'g:1'})['result']
        self.assertEqual(dest['asset_revision'], decl['asset_revision'])
        data = p.call('asset.read', {'asset_id':'g:1', 'asset_revision':dest['asset_revision'],
                      'offset':0, 'length':8})['result']['data']
        self.assertEqual(base64.b64decode(data), bytes.fromhex('334455ff') * 2)
        self.assertTrue(p.call('shutdown')['ok'])
