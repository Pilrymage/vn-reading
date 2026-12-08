# -*- coding: utf-8 -*-
"""Run Ayakasi.exe's own open_war() (0x43FE70) under unicorn with real file I/O.

open_war(arc_path, entry_name, access, &offset, &size, &unpacked, &flags)
It reads the 12-byte header, derives index_offset, reads 0xA0000 bytes, decrypts
the index with its own code and looks the entry up.  Whatever it produces is by
definition correct -- no reverse-engineering assumptions involved.
"""
import struct
import sys

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from disasm_aya_emu import Emu, SCRATCH  # noqa: E402

ARGS_PAGE = 0x21000000
PATH_BUF = 0x21001000
NAME_BUF = 0x21002000
OUT_PAGE = 0x21003000
IDX_BUF = 0x72EC08          # engine's own global index buffer

E = None


class VFiles:
    def __init__(self):
        self.h = {}
        self.next = 0x100

    def open(self, path):
        f = open(path, 'rb')
        h = self.next
        self.next += 4
        self.h[h] = f
        return h

    def read(self, h, n):
        f = self.h.get(h)
        return f.read(n) if f else b''

    def seek(self, h, pos):
        f = self.h.get(h)
        if f:
            f.seek(pos)
        return pos


V = VFiles()


def impl(self, dll, fname, uc, args):
    if fname == 'lstrlenA':
        return len(self.read_cstr(args[0]))
    if fname == 'lstrcmpiA':
        a, b = self.read_cstr(args[0]).lower(), self.read_cstr(args[1]).lower()
        return (a > b) - (a < b)
    if fname == 'lstrcpyA':
        self.wr(args[0], self.read_cstr(args[1]) + b'\0')
        return args[0]
    if fname == 'CreateFileA':
        path = self.read_cstr(args[0]).decode('cp932', 'replace')
        try:
            h = V.open(path)
        except OSError:
            return 0xFFFFFFFF
        print(f'    CreateFileA({path!r}, access={args[1]:#x}) -> {h:#x}')
        return h
    if fname == 'SetFilePointer':
        h, lo, hip, method = args
        f = V.h[h]
        pos = lo if method == 0 else (0 if method == 1 else f.seek(0, 2))
        V.seek(h, pos)
        return pos
    if fname == 'ReadFile':
        h, buf, n, praw, ov = args
        data = V.read(h, n)
        self.wr(buf, data)
        self.wr(praw, struct.pack('<I', len(data)))
        print(f'    ReadFile(h={h:#x}, n={n:#x}) -> {len(data)} bytes @ {buf:#x}')
        return 1
    if fname == 'CloseHandle':
        V.h.pop(args[0], None)
        return 1
    return 0


Emu._impl = impl
E = Emu(r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe')
E.uc.mem_map(ARGS_PAGE, 0x20000)
if __name__ == '__main__':
    arc = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\AYAL_T0.WAR'
    name = b'start.SCN'
    E.wr(PATH_BUF, arc.encode('cp932') + b'\0')
    E.wr(NAME_BUF, name + b'\0')
    E.wr(OUT_PAGE, b'\0' * 0x40)
    r = E.call(0x43FE70, PATH_BUF, NAME_BUF, 0, OUT_PAGE, OUT_PAGE + 4,
               OUT_PAGE + 8, OUT_PAGE + 0xc)
    print('ret =', r)
    off, size, usize, flags = struct.unpack('<IIII', E.rd(OUT_PAGE, 16))
    print(f'entry: off={off} size={size} unpacked={usize} flags={flags:#x}')
    print('index buffer head:', E.rd(IDX_BUF, 32).hex(' '))

