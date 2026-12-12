"""Diagnostic only. Count tokenizations, without recording ERB source text."""
from collections import Counter
import json
from pathlib import Path
import sys
from measure import args, check

check()
sys.path.insert(0,str(Path('PyEmuera.pyz').resolve()))
from pyemuera import cli, expr
phase = 'load'
calls = {'load': Counter(), 'play': Counter()}
sites = {'load': Counter(), 'play': Counter()}
target = expr.tokenize.__code__
arg = target.co_varnames[0]

def tracer(frame, event, value):
    if event == 'call' and frame.f_code is target:
        calls[phase][frame.f_locals[arg]] += 1
        sites[phase][frame.f_back.f_code.co_name] += 1

class Boundary(cli.VM):
    def run(self,*a,**k):
        global phase
        phase = 'play'
        try:
            return super().run(*a,**k)
        finally:
            sys.setprofile(None)

cli.VM = Boundary
sys.setprofile(tracer)
assert cli.main(args('z1')) == 0
out = {}
for k,values in calls.items():
    out[k] = dict(count=sum(values.values()),distinct=len(values),sites=sites[k],
                  repeated=sum((v-1)*len(s) for s,v in values.items()),
                  characters=sum(v*len(s) for s,v in values.items()))
Path(sys.argv[1],'tokens.json').write_text(json.dumps(out,indent=2))
