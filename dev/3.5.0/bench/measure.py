"""P0 repetitions. Time process, uninstrumented entry, and VM boundary separately."""
import gc
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from contextlib import redirect_stdout, redirect_stderr

clock = time.perf_counter
cpu = time.process_time
exe = sys.executable
if os.name == 'nt':
    import ctypes as ct
    import winreg
    def peak():
        data = (ct.c_size_t * 12)()
        data[0] = ct.sizeof(data)
        assert ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(-1),ct.byref(data),data[0])
        return int(data[1])
    def machine():
        data = (ct.c_ulonglong * 8)()
        data[0] = ct.sizeof(data)
        assert ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(data))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0],data[1]
else:
    import resource
    def peak():
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    def machine():
        return (next((l.split(':',1)[1].strip() for l in open('/proc/cpuinfo') if l.startswith('model name')),platform.machine()),
                int(Path('/proc/meminfo').read_text().split()[1])*1024)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def env():
    return dict(os=platform.platform(aliased=False),cpu_ram=machine(),logical=os.cpu_count(),
                python=sys.version,implementation=sys.implementation.name,
                engine=sha(Path('PyEmuera.pyz').read_bytes()),assets=sha(Path('assets.json').read_bytes()),
                hashseed=os.getenv('PYTHONHASHSEED'),time_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))

def check():
    assets=json.loads(Path('assets.json').read_text())
    for k,v in assets.items():
        for path,h in (v if k=='fixed' else v['files']).items():
            if sha(Path(path).read_bytes())!=h:
                raise RuntimeError(path)

def args(route):
    return [route,'--inputs',route+'.txt','--seed','350','--no-wait','--columns','80','--renderer','stream','--color','never']+(
        ['--entry','DM_PREPARE'] if route=='raster' else [])

def driver(route,profile=False):
    sys.path.insert(0,str(Path('PyEmuera.pyz').resolve()))
    from pyemuera import cli
    rows=[]
    if profile:
        import cProfile
        pr=cProfile.Profile()
    class Timed(cli.VM):
        def run(self,*a,**k):
            if profile:
                pr.enable()
            start=clock(),cpu()
            try:
                return super().run(*a,**k)
            finally:
                row.update(vm=clock()-start[0],vm_cpu=cpu()-start[1],steps=self.steps)
                if profile:
                    pr.disable()
    cli.VM=Timed
    for i in range(1 if profile else 4):
        gc.collect()
        out,err=io.StringIO(),io.StringIO()
        row={'i':i}
        with redirect_stdout(out),redirect_stderr(err):
            start=clock(),cpu()
            rc=cli.main(args(route))
            row.update(cli=clock()-start[0],cli_cpu=cpu()-start[1])
        if rc or 'steps' not in row:
            raise ValueError((rc,err.getvalue()[:240]))
        row.update(peak=peak(),stdout=sha(out.getvalue().encode()))
        rows.append(row)
    if profile:
        def name(c):
            if isinstance(c,str):
                return c
            return Path(c.co_filename).name+':'+str(c.co_firstlineno)+' '+c.co_qualname
        stats=pr.getstats()
        rows=dict(total=sum(x.inlinetime for x in stats),
                  self_top=[(name(x.code),x.callcount,x.inlinetime,x.totaltime)
                            for x in sorted(stats,key=lambda x:-x.inlinetime)[:60]])
    print(json.dumps(rows))

def main(dest):
    root=Path(dest)
    root.mkdir(exist_ok=True)
    check()
    result={'env':env(),'series':{}}
    for route in ('z1','mix','raster'):
        data=result['series'][route]={'args':args(route),'direct':[]}
        for i in range(4):
            start=clock()
            p=subprocess.run([exe,'-B','PyEmuera.pyz',*args(route)],capture_output=True,timeout=180)
            elapsed=clock()-start
            if p.returncode:
                raise ValueError(p.stderr[:180])
            data['direct'].append(dict(i=i,wall=elapsed,stdout=sha(p.stdout.replace(os.linesep.encode(),b'\n'))))
        data['runs']=json.loads(subprocess.check_output([exe,'-B',__file__,'run',route],timeout=450))
        rep=root/(route+'-journal.json')
        p=subprocess.run([exe,'-B','PyEmuera.pyz',*args(route),'--session-report',str(rep)],capture_output=True,check=True,timeout=300)
        j=json.loads(rep.read_bytes())
        data['observation']={k:j[k] for k in ['steps','outcome','input_responses','wait_instructions','sources_sha256']}
        data['observation'].update({k:v for k,v in j['final_state'].items() if k.endswith('sha256')})
        assert len({r['steps'] for r in data['runs']}|{j['steps']})==1
        assert len({r['stdout'] for r in data['runs']+data['direct']}|{sha(p.stdout.replace(os.linesep.encode(),b'\n'))})==1
        print(route,j['outcome'],j['steps'],flush=True)
        (root/'baseline.json').write_text(json.dumps(result,indent=2)+'\n')
    if sys.implementation.name=='cpython':
        for route in result['series']:
            raw=subprocess.check_output([exe,'-B',__file__,'profile',route],timeout=450)
            (root/(route+'-profile.json')).write_bytes(raw)
    check()

if __name__=='__main__':
    if sys.argv[1] in ('run','profile'):
        driver(sys.argv[2],sys.argv[1]=='profile')
    else:
        main(sys.argv[1])
