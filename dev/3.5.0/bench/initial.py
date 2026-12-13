"""Profile everything up to the first VM entry. No session instrumentation."""
import cProfile
import json
import sys
from pathlib import Path
from measure import args,check
check()
sys.path.insert(0,str(Path('PyEmuera.pyz').resolve()))
from pyemuera import cli
pr=cProfile.Profile()
class Cut(cli.VM):
    def run(self,*a,**k):
        pr.disable()
        return super().run(*a,**k)
cli.VM=Cut
pr.enable()
rc=cli.main(args('z1'))
assert rc==0
def label(code):
    return code if isinstance(code,str) else Path(code.co_filename).name+':'+str(code.co_firstlineno)+' '+code.co_qualname
stats=pr.getstats()
def rank(order):
    return [(label(x.code),x.callcount,x.inlinetime,x.totaltime) for x in sorted(stats,key=order)[:60]]
Path(sys.argv[1],'init-profile.json').write_text(json.dumps(dict(total=sum(x.inlinetime for x in stats),
    self_top=rank(lambda x:-x.inlinetime),cumulative=rank(lambda x:-x.totaltime)),indent=2))
