"""Launch only this local lab's GUI test process on a noninteractive Windows desktop."""
import ctypes as c
from ctypes import wintypes as w
import subprocess,sys,os,uuid
from pathlib import Path
if len(sys.argv)<2 or not sys.argv[1].replace('-', '').isalnum():
    raise SystemExit('Pass an alphanumeric run name with optional dashes')
kernel=c.WinDLL('kernel32',use_last_error=True)
user=c.WinDLL('user32',use_last_error=True)
user.CreateDesktopW.restype=w.HANDLE
class SI(c.Structure):
    _fields_=[('cb',w.DWORD),('reserved',w.LPWSTR),('desktop',w.LPWSTR),('title',w.LPWSTR)]+[
        (x,w.DWORD) for x in 'abcdefgF']+[('show',w.WORD),('cb2',w.WORD),('ptr',w.LPVOID),
        ('stdin',w.HANDLE),('stdout',w.HANDLE),('stderr',w.HANDLE)]
class PI(c.Structure):
    _fields_=[('proc',w.HANDLE),('thread',w.HANDLE),('pid',w.DWORD),('tid',w.DWORD)]
desktop='p0_'+uuid.uuid4().hex
handle=user.CreateDesktopW(desktop,None,None,0,0x1ff,None)
if not handle:
    raise c.WinError(c.get_last_error())
try:
    si=SI()
    si.cb=c.sizeof(si)
    si.desktop=desktop
    pi=PI()
    cmd=c.create_unicode_buffer(subprocess.list2cmdline([sys.executable,'-B','-u','inside.py',*sys.argv[1:]]))
    if not kernel.CreateProcessW(sys.executable,cmd,None,None,False,0x08000000,None,str(Path.cwd()),c.byref(si),c.byref(pi)):
        raise c.WinError(c.get_last_error())
    kernel.CloseHandle(w.HANDLE(pi.thread))
    proc=w.HANDLE(pi.proc)
    if kernel.WaitForSingleObject(proc,180000):
        kernel.TerminateProcess(proc,1)
        raise TimeoutError('lab')
    code=w.DWORD()
    kernel.GetExitCodeProcess(proc,c.byref(code))
    kernel.CloseHandle(proc)
    print(Path(sys.argv[1]+'.log').read_text(encoding='utf8')[-850:])
    sys.exit(code.value)
finally:
    user.CloseDesktop(w.HANDLE(handle))
