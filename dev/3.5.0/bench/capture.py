"""Capture one window owned by this desktop's probe."""
import ctypes as c
from ctypes import wintypes as w
import zlib,struct
u=c.WinDLL('user32')
g=c.WinDLL('gdi32')
def window(hwnd,path):
    u.GetAncestor.restype=w.HWND
    hwnd=w.HWND(u.GetAncestor(w.HWND(hwnd),2))
    rc=w.RECT()
    assert u.GetWindowRect(hwnd,c.byref(rc))
    x,y=rc.right-rc.left,rc.bottom-rc.top
    assert 0<x<4096 and 0<y<4096
    for func in (u.GetWindowDC,g.CreateCompatibleDC,g.CreateCompatibleBitmap,g.SelectObject):
        func.restype=w.HANDLE
    dc=w.HANDLE(u.GetWindowDC(hwnd))
    mem=w.HANDLE(g.CreateCompatibleDC(dc))
    bmp=w.HANDLE(g.CreateCompatibleBitmap(dc,x,y))
    prev=w.HANDLE(g.SelectObject(mem,bmp))
    assert u.PrintWindow(hwnd,mem,2)
    g.SelectObject(mem,prev)
    bi=struct.pack('<IiiHHIIiiII',40,x,-y,1,32,0,0,0,0,0,0)
    pixels=c.create_string_buffer(4*x*y)
    assert g.GetDIBits(mem,bmp,0,y,pixels,bi,0)==y
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(hwnd,dc)
    raw=bytearray(3*x*y)
    for k in range(3):
        raw[k::3]=pixels.raw[2-k::4]
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    wdt=3*x
    body=b''.join(b'\0'+raw[i:i+wdt] for i in range(0,len(raw),wdt))
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',x,y,8,2,0,0,0))+
                     chunk(b'IDAT',zlib.compress(body))+chunk(b'IEND',b''))
