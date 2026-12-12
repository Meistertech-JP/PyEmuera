"""Run inside a fresh lab with z1, z2 and raster ERB/CSV pairs. No original game writes."""
from pathlib import Path
import hashlib
import json

def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode('utf8'))

write("z1.txt","0\nlook\ninventory\nnorth\neast\nlook\nquit\ny\n")
write("raster.txt","")
write("mix.txt","")
write("mix/CSV/GameBase.csv","")
write("mix/ERB/mix.ERB","""@SYSTEM_TITLE
#DIM BENCHI
#DIM BENCHV, 128
FOR BENCHI, 0, 12000
    BENCHV:(BENCHI % 128) += BENCHF(BENCHI, BENCHV:((BENCHI + 5) % 128))
    SIF BENCHI % 40 == 0
        PRINTFORML [{BENCHI}] {BENCHV:(BENCHI % 128)}
NEXT
PRINTFORML end={BENCHV:95}
QUIT

@BENCHF(ARG, ARG:1)
#FUNCTION
RETURNF (ARG * 37 + ARG:1) % 101
""")
write("canvas/CSV/GameBase.csv","")
write("canvas/ERB/title.ERB","""@SYSTEM_TITLE
REDRAW 0
A = GCREATE(19,320,180)
A = GCLEAR(19,0xFF14B852)
A = CBGSETG(19,48,-200,1)
PRINTL PyEmuera
PRINTL [1] Start
PRINTL [2] Options
PRINTL [0] Exit
REDRAW 1
INPUT
REPEAT 12
    REDRAW 0
    A = GCLEAR(19,0xFF143060 + COUNT * 0x00070900)
    PRINTFORML Frame {COUNT}
    REDRAW 1
    INPUT
REND
QUIT
""")
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

roots = ['z1','z2','raster','mix','canvas','reference_gui']
manifest = {}
for root in roots:
    files = {p.as_posix():digest(p) for p in sorted(Path(root).rglob('*'))
             if p.is_file() and '__pycache__' not in p.parts}
    assert files, root
    manifest[root] = {'files':files,'sha256':hashlib.sha256(json.dumps(
        files,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()}
manifest['fixed'] = {k:digest(Path(k)) for k in ['z1.txt','mix.txt','raster.txt','PyEmuera.pyz']}
write('assets.json', json.dumps(manifest,indent=2,sort_keys=True)+'\n')
