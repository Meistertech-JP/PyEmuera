"""Real Tk + stock runtime. No desktop keys, provider or VM access."""
import sys
import time
import json
import base64
from pathlib import Path
from measure import env, peak, clock, cpu, check

def main(dest):
    rootdir=Path(dest)
    rootdir.mkdir(exist_ok=True)
    stats=dict(env=env(),runs=[])
    target=rootdir/'gui.json'
    try:
        import tkinter as tk
        from reference_gui.menus import GameClient
        from reference_gui.wire import Pipe,encode
        from reference_gui.client import Client
    except ImportError as e:
        stats['unavailable']=str(e)
        target.write_text(json.dumps(stats))
        return
    check()
    class Meter(Pipe):
        def _log(self,direction,msg):
            records.append((direction,clock(),msg))
    class Window(GameClient):
        def render(self,frame,snapshot,raw=None):
            start=clock()
            super().render(frame,snapshot,raw)
            stages.append(dict(frame=frame['frame_id'],s=clock()-start,
                               images=len(raw or {}),nodes=len(snapshot['nodes'])))
    for i in range(4):
        root=tk.Tk()
        stats['tk']=str(root.tk.call('info','patchlevel'))
        stages,records,inputs=[],[],[]
        game=Path('canvas').resolve()
        pyz=Path('PyEmuera.pyz').resolve()
        a=clock(),cpu()
        peer=Meter([sys.executable,'-B',str(pyz),str(game),'--jsonl-api','--jsonl-version','2','--seed','350'])
        try:
            app=Window(root,peer,game=game,engine=pyz)
            while not app.diagnostics.ended:
                root.update()
                if app.runtime_failed or clock()-a[0]>35:
                    raise RuntimeError((str(app.input),app.status.get()[:100],len(inputs),len(stages)))
                if app.input and not app.frames and app.frame and app.input['input_id'] not in inputs:
                    if i==0 and not inputs and '--capture' in sys.argv:
                        import capture
                        root.update_idletasks()
                        capture.window(root.winfo_id(),rootdir/'tk.png')
                    inputs.append(app.input['input_id'])
                    app.entry_text.set('1')
                    app.submit()
                time.sleep(.001)
            root.update_idletasks()
            m=dict(i=i,wall=clock()-a[0],client_cpu=cpu()-a[1],peak=peak(),steps=stages,
                   inputs=len(inputs),geometry=root.winfo_geometry(),mapped=root.winfo_ismapped())
        finally:
            peer.close()
            root.destroy()
            del app,peer,root
            import gc
            gc.collect()
        requests={str(msg.get('id')):t for d,t,msg in records if d=='sent' and msg.get('method')=='asset.read'}
        acks=[msg['params']['frame_id'] for d,t,msg in records if d=='sent' and msg.get('method')=='frame.ack']
        replies=[(t,msg) for d,t,msg in records if d=='received' and str(msg.get('id')) in requests and 'result' in msg]
        m.update(sent=len(requests),received=len(replies),acks=acks,
                 rgba=sum(len(base64.b64decode(msg['result']['data'],validate=True)) for _,msg in replies),
                 rx=sum(len(encode(msg)) for d,t,msg in records if d=='received'),
                 tx=sum(len(encode(msg)) for d,t,msg in records if d=='sent'),
                 asset_ms=[1000*(t-requests[str(msg['id'])]) for t,msg in replies])
        print(i,m['inputs'],len(acks),m['rgba'],m['wall'],flush=True)
        assert m['inputs']==13 and m['rgba']>=13*320*180*4 and m['mapped']
        assert acks==[x['frame'] for x in stages] and len(acks)>=13 and len(requests)==len(replies)
        stats['runs'].append(m)
        target.write_text(json.dumps(stats,indent=2)+'\n')
    check()

if __name__=='__main__':
    main(sys.argv[1])
