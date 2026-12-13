"""Join the frozen inventory, pinned WinForms resources, and the release schema."""
import io
import json
import hashlib
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile
from collections import Counter

product, survey = map(Path,sys.argv[1:3])
fixed = product/'dev/3.2.0'
rows = [json.loads(l) for l in (fixed/'gui-inventory.jsonl').read_bytes().splitlines()]
with ZipFile(survey/'vendor/emuera/Emuera1824-v24-with-notices.zip') as z:
    raw = z.read('Emuera1824+v24.zip')
assert hashlib.sha256(raw).hexdigest() == rows[0]['inner_sha256']
native = ZipFile(io.BytesIO(raw))

def member(path):
    return native.read(next(n for n in native.namelist() if n.endswith('Emuera/'+path)))

def source(path):
    return member(path).decode('utf-8-sig').splitlines()

sys.path.insert(0,str(product/'PyEmuera.pyz'))
from pyemuera import v2_controls as schema
controls = {}
for line in source('Forms/ConfigDialog.Designer.cs'):
    m=re.search(r'this\.(\w+)\.Controls\.Add\(this\.(\w+)\)',line)
    if m:
        controls[m[2]]=m[1]
res = ET.fromstring(member('Forms/ConfigDialog.resx'))
labels = {n.get('name'):n.findtext('value') for n in res.findall('data')}
tabs = [labels[c+'.Text'] for c,parent in controls.items() if parent=='tabControl']
assert len(tabs)==8
combo = dict(FontName='comboBox2',EditorType='comboBox6',useLanguage='comboBox1',
             DisplayWarningLevel='comboBox5',FunctionNotFoundWarning='comboBox3',
             FunctionNotCalledWarning='comboBox4',TextDrawingMode='comboBoxTextDrawingMode',
             ReduceArgumentOnLoad='comboBoxReduceArgumentOnLoad')
groups = {name:[] for name in tabs+['デバッグ']}
mismatches=[]
for item in rows:
    if item['kind']!='setting':
        continue
    k=item['key']
    debug = item['contract']=='config.debug'
    _,title,kind,value = (schema.DEBUG if debug else schema.MAIN)[k]
    ctl = (combo.get(k) or re.search(r'(\w+)\.',item['write_expression'][0])[1])
    if debug:
        tab='デバッグ'
    else:
        owner=controls[ctl]
        while owner in controls and controls[owner]!='tabControl':
            owner=controls[owner]
        tab=labels[owner+'.Text']
    raw=item['native_default']
    default={'true':'YES','false':'NO'}.get(raw,raw.strip('"').split('.')[-1])
    if kind=='Color':
        default=','.join(re.findall(r'\d+',raw))
    domain=item['domain']
    if default!=value or title!=item['label'] or kind!=item['type']:
        mismatches.append((k,raw,value,title,item['label'],kind,item['type']))
    if k=='DisplayWarningLevel':
        assert list(range(schema.BOUNDS[k][0],schema.BOUNDS[k][1]+1))==domain
    if isinstance(domain,dict):
        bounds=(domain['initial_min'],domain['initial_max'])
        if bounds!=schema.BOUNDS[k]:
            mismatches.append((k,bounds,schema.BOUNDS[k]))
        domain='%s〜%s'%bounds
    elif kind=='bool':
        domain='YES / NO'
    elif isinstance(domain,list):
        domain=' / '.join(map(str,domain))
        if kind in schema.config1824.ENUMS:
            assert set(item['domain'])==set(schema.config1824.ENUMS[kind])
    else:
        domain={'Color':'RGB 各0〜255','FontName':'フォント名','TextEditor':'実行ファイル',
                'EditorArgument':'引数、空可'}.get(k, 'RGB 各0〜255' if kind=='Color' else domain)
    where,ln=item['source'].split(':')
    assert all('ConfigCode.'+k in source(where)[int(idx)-1] for idx in ln.split(',')), k
    groups[tab].append((title,k,value or '空文字',str(domain),ln))

assert set(schema.MAIN)|set(schema.DEBUG)=={r['key'] for r in rows if r['kind']=='setting'}
print('tabs', [(k,len(v)) for k,v in groups.items()])
assert not mismatches, mismatches
print('differences',mismatches)
print('file-only',sorted(schema.FILE_ONLY))
out=['# 本家の設定画面と 3.2.0 の対照','',
     'Emuera 1.824+v24 の ConfigDialog.Designer.cs と resx から所属タブを取得した。項目名、初期値、型、選択肢、数値範囲を保存済みインベントリと公開 pyz の設定定義に突き合わせた。数値は初期範囲で、保存済みの範囲外値を扱う制御は別途試験する。行番号は本家 Forms/ConfigDialog.cs、最後の表のみ Forms/DebugConfigDialog.cs。表示順は各タブ内の調査順。','',
     '本体64項目は emuera.config、デバッグ7項目は debug/debug.config。3.2.0 では同じ一覧編集画面を使う。通常の保存は次の起動、デバッグは次の設定読込で適用。取消では下書きを破棄する。詳細は [設計案](GUI_ja.md) を参照。','']
for tab,items in groups.items():
    out.extend(['## '+tab,'','| 項目 | キー | 初期値 | 入力 | 保存行 |','|---|---|---|---|---|'])
    out.extend('| '+' | '.join(v)+' |' for v in items)
    out.append('')
out.extend(['## ファイルのみの設定','', '、'.join(sorted(schema.FILE_ONLY))+'。本家の設定画面には追加しない。'])
Path('SETTINGS_ja.md').write_bytes(('\n'.join(out)+'\n').encode())
