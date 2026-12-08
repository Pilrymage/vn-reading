# -*- coding: utf-8 -*-
"""Emulate Ayakasi.exe's own WARC code with unicorn (bit-exact, no FP guessing).

Loads the *unpacked* image (data/_aya_dis/Ayakasi.unpacked.exe) at 0x400000,
stubs the imports it needs, and exposes call(addr, *args).

Key addresses recovered from static analysis:
  0x43fe70  open_war()          (ReadFile 12-byte header, version, index)
  0x440de0  decrypt(buf, len)   CryptKey stream cipher  (CryptKey @0x478a34, len 64)
  0x441640  index tail: xor ~0xAA + inflate
"""
import struct
import sys

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX,
                               UC_X86_REG_EDX, UC_X86_REG_ESI, UC_X86_REG_EDI,
                               UC_X86_REG_EBP, UC_X86_REG_ESP, UC_X86_REG_EIP)

IB = 0x400000
STUB_BASE = 0x30000000
SCRATCH = 0x20000000
SCRATCH_SIZE = 0x200000
STACK = 0x28000000
STACK_SIZE = 0x100000
RET_MAGIC = 0x2FFFF000

ARGN = {'lstrlenA': 1, 'lstrcpyA': 2, 'lstrcmpiA': 2, 'lstrcmpA': 2, 'Sleep': 1,
        'CreateFileA': 7, 'ReadFile': 5, 'WriteFile': 5, 'SetFilePointer': 4,
        'CloseHandle': 1, 'GetFileSize': 2, 'GetFileAttributesA': 1, 'SetEndOfFile': 1,
        'GetCurrentThreadId': 0}


def parse_pe(path):
    d = open(path, 'rb').read()
    e = struct.unpack_from('<I', d, 0x3c)[0]
    nsec, = struct.unpack_from('<H', d, e + 6)
    optsz, = struct.unpack_from('<H', d, e + 20)
    opt = e + 24
    ndir, = struct.unpack_from('<I', d, opt + 92)
    dirs = [struct.unpack_from('<II', d, opt + 96 + 8 * i) for i in range(ndir)]
    sec = e + 24 + optsz
    secs = []
    for i in range(nsec):
        o = sec + 40 * i
        name = d[o:o + 8].rstrip(b'\0').decode('latin1')
        vs, va, rs, ro = struct.unpack_from('<IIII', d, o + 8)
        secs.append((name, va, vs, ro, rs))
    return d, secs, dirs


class Emu:
    def __init__(self, path):
        self.data, self.secs, self.dirs = parse_pe(path)
        self.uc = Uc(UC_ARCH_X86, UC_MODE_32)
        uc = self.uc
        # map image
        lo = IB
        hi = max(IB + va + max(vs, rs) for _, va, vs, ro, rs in self.secs)
        hi = (hi + 0xFFF) & ~0xFFF
        uc.mem_map(lo, hi - lo)
        for name, va, vs, ro, rs in self.secs:
            if rs:
                uc.mem_write(IB + va, self.data[ro:ro + rs])
        uc.mem_map(SCRATCH, SCRATCH_SIZE)
        uc.mem_map(STUB_BASE, 0x10000)
        uc.mem_write(STUB_BASE, b'\xc3' * 0x10000)   # every import stub is a bare ret
        uc.mem_map(STACK, STACK_SIZE)
        uc.mem_map(RET_MAGIC, 0x1000)
        self.imports = {}
        self.stubs = {}
        self.hooks = {}
        self._setup_imports()
        uc.hook_add(UC_HOOK_CODE, self._on_code)
        self.ret_value = 0

    # ---------- imports ----------
    def _rva2off(self, rva):
        for name, va, vs, ro, rs in self.secs:
            if va <= rva < va + max(vs, rs):
                return ro + (rva - va)
        return None

    def _setup_imports(self):
        rva, sz = self.dirs[1]
        off = self._rva2off(rva)
        d = self.data
        n = 0
        while True:
            o = off + 20 * n
            ilt, ts, fc, name_rva, iat = struct.unpack_from('<IIIII', d, o)
            if name_rva == 0:
                break
            no = self._rva2off(name_rva)
            dll = d[no:d.index(b'\0', no)].decode('latin1')
            t = self._rva2off(ilt or iat)
            j = 0
            while True:
                v, = struct.unpack_from('<I', d, t + 4 * j)
                if v == 0:
                    break
                if not (v & 0x80000000):
                    fo = self._rva2off(v)
                    fname = d[fo + 2:d.index(b'\0', fo + 2)].decode('latin1')
                    self.imports[iat + 4 * j] = (dll, fname)
                j += 1
            n += 1
        # patch IAT: each slot -> a unique stub address
        for k, (iat_rva, (dll, fname)) in enumerate(sorted(self.imports.items())):
            addr = STUB_BASE + 0x10 * k
            self.uc.mem_write(IB + iat_rva, struct.pack('<I', addr))
            self.stubs[addr] = (dll, fname)
            self.hooks[addr] = self._make_stub(dll, fname)

    def _make_stub(self, dll, fname):
        nargs = ARGN.get(fname, 0)

        def fn(uc):
            esp = uc.reg_read(UC_X86_REG_ESP)
            args = [struct.unpack('<I', uc.mem_read(esp + 4 + 4 * i, 4))[0] for i in range(max(nargs, 1))]
            ret = struct.unpack('<I', uc.mem_read(esp, 4))[0]
            eax = self._impl(dll, fname, uc, args)
            uc.reg_write(UC_X86_REG_EAX, eax & 0xFFFFFFFF)
            uc.reg_write(UC_X86_REG_ESP, esp + 4 + 4 * nargs)   # stdcall: callee pops args
            uc.reg_write(UC_X86_REG_EIP, ret)
        return fn

    def _impl(self, dll, fname, uc, args):
        if fname == 'lstrlenA':
            return len(self.read_cstr(args[0]))
        if fname in ('lstrcmpiA', 'lstrcmpA'):
            a, b = self.read_cstr(args[0]), self.read_cstr(args[1])
            a, b = a.lower(), b.lower()
            return (a > b) - (a < b)
        if fname == 'lstrcpyA':
            self.wr(args[0], self.read_cstr(args[1]) + b'\0')
            return args[0]
        if fname in ('Sleep', 'SetThreadPriority', 'GetCurrentThreadId'):
            return 0
        return 0

    # ---------- util ----------
    def read_cstr(self, addr):
        out = b''
        while True:
            b = uc_read(self.uc, addr + len(out), 1)
            if not b or b[0] == 0:
                return out
            out += b

    def _on_code(self, uc, address, size, user):
        h = self.hooks.get(address)
        if h:
            h(uc)

    def call(self, addr, *args):
        uc = self.uc
        sp = STACK + STACK_SIZE - 0x100 - 4 * (len(args) + 1)
        uc.mem_write(sp, struct.pack('<I', RET_MAGIC))
        for i, a in enumerate(args):
            uc.mem_write(sp + 4 + 4 * i, struct.pack('<I', a & 0xFFFFFFFF))
        uc.reg_write(UC_X86_REG_ESP, sp)
        uc.reg_write(UC_X86_REG_EBP, 0)
        try:
            uc.emu_start(addr, RET_MAGIC, count=200_000_000)
        except Exception as e:                     # noqa: BLE001
            print('   emu exception:', e, 'eip=', hex(uc.reg_read(UC_X86_REG_EIP)))
            return None
        return uc.reg_read(UC_X86_REG_EAX)

    def rd(self, addr, n):
        return bytes(self.uc.mem_read(addr, n))

    def wr(self, addr, b):
        self.uc.mem_write(addr, bytes(b))


def uc_read(uc, addr, n):
    try:
        return bytes(uc.mem_read(addr, n))
    except Exception:                              # noqa: BLE001
        return b''


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    e = Emu(r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe')
    print('imports:', len(e.imports))
    for iat_rva, (dll, fn) in sorted(e.imports.items()):
        if iat_rva in (0x6520c, 0x65134, 0x65108, 0x65114, 0x650f4, 0x6511c, 0x65120, 0x6515c):
            print(f'  IAT {IB+iat_rva:#x} = {dll}!{fn}')
    # sanity: lstrlenA on the CryptKey
    print('lstrlenA(0x478a34) =', e.call(IB + 0x6520c, 0x478a34))



