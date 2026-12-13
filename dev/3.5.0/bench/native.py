"""Capture the first game wait on an isolated Win32 desktop without desktop input."""
from pathlib import Path
import time,ctypes as c,subprocess,os
from ctypes import wintypes as w
from capture import window,u
root=Path('native').resolve()
import hashlib
if hashlib.sha256((root/'Emuera1824+v24.exe').read_bytes()).hexdigest() != '14cf28c137c6b76396c4d02fcb23ba6a31132301ce1fe0fcbab8c9f1c29d8964':
    raise SystemExit('Expected the Survey native executable')
p=subprocess.Popen([str(root/'Emuera1824+v24.exe')],cwd=root)
def windows():
    result={}
    @c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def collect(h,l):
        pid=w.DWORD()
        hwnd=w.HWND(h)
        u.GetWindowThreadProcessId(hwnd,c.byref(pid))
        if pid.value==p.pid and u.IsWindowVisible(hwnd):
            buf=c.create_unicode_buffer(200)
            u.GetWindowTextW(hwnd,buf,len(buf))
            result[h]=buf.value
        return True
    u.EnumWindows(collect,0)
    return result
try:
    time.sleep(3)
    wins=windows()
    print(list(wins.values()))
    for i,h in enumerate(wins):
        window(h,root/('comparison%d.png'%i))
    main=w.HWND(next(iter(wins)))
    @c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def child(h,l):
        hwnd=w.HWND(h)
        r=w.RECT()
        u.GetWindowRect(hwnd,c.byref(r))
        if 17<=r.bottom-r.top<=30 and r.right-r.left>640:
            name=c.create_unicode_buffer(256)
            u.GetClassNameW(hwnd,name,256)
            print(name.value,r.bottom-r.top)
            if 'Window.8' in name.value and r.bottom-r.top==24:
                pos=(12<<16)+95
                for msg,flag in [(0x200,0),(0x201,1),(0x202,0)]:
                    u.PostMessageW(hwnd,msg,flag,pos)
        return True
    u.EnumChildWindows(main,child,0)
    time.sleep(.5)
    print('menu',windows())
    for h,title in windows().items():
        if h not in wins and not title:
            win=w.HWND(h)
            pos=(12<<16)+55
            for msg,flag in [(0x200,0),(0x201,1),(0x202,0)]:
                u.PostMessageW(win,msg,flag,pos)
    time.sleep(.8)
    for h,title in windows().items():
        if h not in wins and title:
            print(title)
            window(h,root/'settings.png')
            u.PostMessageW(w.HWND(h),0x10,0,0)
    time.sleep(.3)
    for h in wins:
        u.PostMessageW(w.HWND(h),0x10,0,0)
    time.sleep(.45)
    for h,title in windows().items():
        if h not in wins and '終了' in title:
            u.PostMessageW(w.HWND(h),0x111,1,0)
    p.wait(3)
finally:
    if p.poll() is None:
        p.terminate()
        p.wait(4)
