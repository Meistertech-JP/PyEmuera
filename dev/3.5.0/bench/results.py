"""Validate P0 correlations and render medians, retaining every raw sample."""
from pathlib import Path
import json
from statistics import median
import hashlib

root=Path('results')
assets=hashlib.sha256((root/'assets.json').read_bytes()).hexdigest()
base='091f916d89ed7ba1d401739bf7c0fee962a1a17103fcac8c8f9c2f42a24018f0'
def read(d,n):
    data=json.loads((root/d/(n+'.json')).read_bytes())
    if 'env' in data:
        assert data['env']['assets']==assets and data['env']['engine']==base
    return data

def mid(items):
    return f'{median(items):.3f}'

def spread(items):
    return f'{mid(items)} ({min(items):.3f}–{max(items):.3f})'

rows=[]
frames=[]
states={}
for machine,label in [('win-cp','Windows CPython'),('win-pp','Windows PyPy'),
                      ('linux-cp','Linux CPython'),('linux-pp','Linux PyPy')]:
    data=read(machine,'baseline')
    for key,name in [('z1','ZORK I'),('mix','合成'),('raster','RASTERB')]:
        series=data['series'][key]
        direct=series['direct']
        runs=series['runs']
        obs=series['observation']
        assert len(runs)==len(direct)==4
        assert [r['i'] for r in runs]==[r['i'] for r in direct]==list(range(4))
        assert {r['steps'] for r in runs}=={obs['steps']}
        assert len({r['stdout'] for r in runs+direct})==1
        point=(runs[0]['stdout'],obs['mutable_state_sha256'],obs['rng_state_sha256'],
               obs['steps'],obs['outcome'],obs['input_responses'],obs['wait_instructions'])
        assert point==states.setdefault(key,point)
        warm=runs[1:]
        rows.append('| '+' | '.join([label,name,str(obs['steps']),
                     spread([r['wall'] for r in direct[1:]]),mid([r['cli'] for r in warm]),
                     mid([r['cli_cpu'] for r in warm]),mid([runs[0]['vm']]),
                     spread([r['vm'] for r in warm]),mid([r['vm_cpu'] for r in warm]),
                     f"{max(r['peak'] for r in runs)/1048576:.1f}"])+' |')
    gui=read('linux-pp-tk' if machine=='linux-pp' else machine,'gui')
    assert len(gui['runs'])==4
    for item in gui['runs']:
        assert item['inputs']==13 and item['mapped'] and item['rgba']==2995200
        assert item['sent']==item['received']==len(item['asset_ms'])==26
        assert item['acks']==[x['frame'] for x in item['steps']] and len(item['acks'])==14
    g=gui['runs'][1:]
    frames.append('| '+' | '.join([label,gui['tk'],spread([r['wall'] for r in g]),
                     mid([r['client_cpu'] for r in g]),
                     mid([sum(x['s'] for x in r['steps'])*1000 for r in g]),
                     mid([median(r['asset_ms']) for r in g]),
                     str(median(r['rx'] for r in g)), str(median(r['tx'] for r in g)),
                     f"{max(r['peak'] for r in gui['runs'])/1048576:.1f}"])+' |')

report=['# 公開版 3.2.0 の基準値','',
        '時間は秒。初回を除く3回の中央値、括弧内は最小–最大。VM初回は同一プロセス内の第1走。ピークはプロセスの最大常駐量（MiB）。[測定条件](PERFORMANCE_ja.md) と [原票](results/) を併読する。','',
        '| 環境 | 経路 | 命令 | 新規プロセス | CLI内部 | CLI CPU | VM初回 | VM | VM CPU | ピーク |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']+rows+[
        '','## 参照GUI','',
        '1走あたり画像 2,995,200 B、チャンク26応答、描画後 ACK 14回。描画は render 内の合計。往復は各走のチャンク時間の中央値をさらに3走で集計。送受信は JSONL の再符号化長。','',
        '| 環境 | Tk | 起動から終了通知まで（秒） | GUI CPU（秒） | 描画（ms） | 往復（ms） | 受信 B | 送信 B | GUIピーク MiB |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|']+frames
Path('MEASUREMENTS_ja.md').write_bytes(('\n'.join(report)+'\n').encode())
