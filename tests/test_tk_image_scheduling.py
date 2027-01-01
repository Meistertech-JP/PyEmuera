"""Scheduling must follow the lifetime of changed images, never the VM tick."""
import base64
import os
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from pyemuera import jsonl_v2 as api
from pyemuera.jsonl_v2_frames import FRAME_WINDOW, Frames
from test_jsonl_v2_process import Peer
from tools.reference_gui import wire


class ImageTurns(unittest.TestCase):
    def setUp(self):
        self.hint = {'PYEMUERA_TK_PARENT': '42'}
        self.python = NS(platform='linux', implementation=NS(name='pypy'),
                         getswitchinterval=lambda: .003, setswitchinterval=Mock())
        for obj, key, value in [(api, 'sys', self.python),
                                (api, 'os', NS(environ=self.hint, getppid=lambda: 42))]:
            m = patch.object(obj, key, value)
            m.start()
            self.addCleanup(m.stop)

    def session(self):
        session = api.Session(NS(debug=False), Mock())
        session.vm = Mock()
        session.frames = Frames(session, Mock(), Mock())
        session.frames.present = Mock()
        return session

    def changes(self):
        return [c.args[0] for c in self.python.setswitchinterval.call_args_list]

    def test_explicit_tk_child_only(self):
        for platform, impl, marker in [('win32', 'pypy', '42'), ('darwin', 'pypy', '42'),
                                        ('linux', 'cpython', '42'), ('linux', 'pypy', '41'),
                                        ('linux', 'pypy', None)]:
            self.python.platform = platform
            self.python.implementation.name = impl
            self.hint.clear()
            if marker:
                self.hint['PYEMUERA_TK_PARENT'] = marker
            self.assertIsNone(api._tk_image_interval())
        self.hint['PYEMUERA_TK_PARENT'] = '42'
        self.assertEqual(api._tk_image_interval(), .003)
        self.assertNotIn('PYEMUERA_TK_PARENT', self.hint)
        self.assertIsNone(api._tk_image_interval())

    def test_smaller_interval_and_unsupported_runtime_untouched(self):
        self.python.getswitchinterval = lambda: .0005
        self.assertIsNone(api._tk_image_interval())
        self.hint['PYEMUERA_TK_PARENT'] = '42'
        del self.python.setswitchinterval
        self.assertIsNone(api._tk_image_interval())

    def test_pipe_marks_only_the_tk_vm_without_mutating_environment(self):
        supplied = {'LANG': 'C'}
        with (patch.object(wire, 'sys', self.python),
              patch.object(wire.subprocess, 'Popen') as popen,
              patch.object(wire.threading, 'Thread')):
            for flag in (False, True, False):
                wire.Pipe(['child'], env=supplied, tk_runtime=flag)
                self.assertEqual(popen.call_args.kwargs['env'].get('PYEMUERA_TK_PARENT'),
                                 str(os.getpid()) if flag else None)
        self.assertEqual(supplied, {'LANG': 'C'})

    def test_text_and_reused_images_do_not_request_a_switch(self):
        s = self.session()
        s.frames.pending['1'] = NS(image_update=False)
        s.attached = True
        s.present()
        s.pump(0)
        s.dispatch('frame.ack', {'frame_id': '1'})
        self.assertEqual(self.changes(), [])

    def test_only_valid_ack_of_last_image_releases_interval(self):
        s = self.session()
        self.assertEqual(FRAME_WINDOW, 2)
        s.attached = True
        for fid in ('1', '2'):
            s.frames.pending[fid] = NS(image_update=True)
            s.present()
        with self.assertRaises(api.ProtocolError):
            s.dispatch('frame.ack', {'frame_id': 'stale'})
        s.dispatch('frame.ack', {'frame_id': '1'})
        self.assertEqual(self.changes(), [.001])
        s.frames.pending['3'] = NS(image_update=False)
        s.present()
        s.dispatch('frame.ack', {'frame_id': '2'})
        self.assertEqual(self.changes(), [.001, .003])
        self.assertEqual(list(s.frames.pending), ['3'])

    def test_epoch_reset_releases_unacknowledged_image(self):
        s = self.session()
        s.frames.pending['1'] = NS(image_update=True)
        s.present()
        s.begin_epoch('reload')
        self.assertEqual(self.changes(), [.001, .003])
        self.assertIsNone(s.frames)

    def test_disconnect_with_outstanding_image(self):
        s = self.session()
        s.frames.pending['1'] = NS(image_update=True)
        s.present()
        s.closing.set()
        s.run()
        self.assertEqual(self.changes(), [.001, .003])

    def test_consecutive_reads_and_stale_ack_in_child(self):
        script = """REDRAW 0
A=GCREATE(7,2,1)
A=GCLEAR(7,0xff112233)
A=CBGSETG(7,0,-1,1)
INPUT
QUIT"""
        with patch.dict(os.environ, PYEMUERA_TK_PARENT=str(os.getpid())):
            peer = Peer(self, script, ack=False)
        self.assertTrue(peer.attach()['ok'])
        wait = peer.event('input.requested')
        frame = next(m for m in reversed(peer.seen) if m.get('event') == 'frame.present')
        image = peer.call('display.snapshot', {'snapshot_id':frame['snapshot_id']})['result']['scene']['assets'][0]
        query = {k:image[k] for k in ('asset_id','asset_revision')}
        ids = [peer.send('asset.read', dict(query, offset=i, length=4)) for i in (0, 4)]
        for rid in ids:
            msg = peer.until(lambda m: m.get('id') in ids)
            self.assertEqual(msg['id'], rid)
            raw = base64.b64decode(msg['result']['data'])
            self.assertEqual(raw, bytes.fromhex('112233ff'))
        ack = {'frame_id':frame['frame_id']}
        self.assertTrue(peer.call('frame.ack', ack)['ok'])
        self.assertEqual(peer.call('frame.ack', ack)['error']['code'], 'stale_frame')
        self.assertEqual(peer.call('get_state')['result']['input']['input_id'], wait['input_id'])
        self.assertTrue(peer.call('shutdown')['ok'])
        self.assertEqual(peer.proc.wait(timeout=5), 0)
