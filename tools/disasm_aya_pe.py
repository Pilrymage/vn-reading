# -*- coding: utf-8 -*-
"""PE header / section / import inspection for Ayakasi.exe (no external deps)."""
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8')

PATH = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe'


def parse(path=PATH):
    d = open(path, 'rb').read()
    e = struct.unpack_from('<I', d, 0x3c)[0]
    assert d[e:e + 4] == b'PE\0\0', 'not PE'
    nsec, = struct.unpack_from('<H', d, e + 6)
    optsz, = struct.unpack_from('<H', d, e + 20)
    print('size       ', len(d))
    print('nsec       ', nsec, 'optsize', hex(optsz))
    opt = e + 24
    magic, = struct.unpack_from('<H', d, opt)
    print('opt magic  ', hex(magic), '(0x10b=PE32, 0x20b=PE32+)')
    if magic == 0x10b:
        ib, = struct.unpack_from('<I', d, opt + 28)
        base_of_data, = struct.unpack_from('<I', d, opt + 24)
        print('imagebase  ', hex(ib), 'base_of_data', hex(base_of_data))
        ndir_off = opt + 96
        ndir_at = opt + 92
    else:
        ib, = struct.unpack_from('<Q', d, opt + 24)
        print('imagebase  ', hex(ib))
        ndir_off = opt + 112
    ndir, = struct.unpack_from('<I', d, opt + 92)
    dirs = [struct.unpack_from('<II', d, ndir_off + 8 * i) for i in range(min(ndir, 16))]
    sec = e + 24 + optsz
    sections = []
    print('sections:')
    for i in range(nsec):
        o = sec + 40 * i
        name = d[o:o + 8].rstrip(b'\0').decode('latin1')
        vs, va, rs, ro = struct.unpack_from('<IIII', d, o + 8)
        ch, = struct.unpack_from('<I', d, o + 36)
        sections.append(dict(name=name, va=va, vs=vs, ro=ro, rs=rs, ch=ch))
        print(f'  {name:8s} rva={va:#08x} vsz={vs:#08x} rawoff={ro:#08x} rawsz={rs:#08x} ch={ch:#010x}')
    names = ['export', 'import', 'resource', 'exception', 'security', 'reloc', 'debug',
             'arch', 'globalptr', 'tls', 'loadcfg', 'boundimp', 'iat', 'delayimp', 'com', 'rsv']
    print('data directories:')
    for i, (rva, sz) in enumerate(dirs):
        if rva or sz:
            print(f'  {names[i]:10s} rva={rva:#08x} size={sz:#x}')
    return d, ib, sections, dirs


def rva2off(rva, sections):
    for s in sections:
        if s['va'] <= rva < s['va'] + max(s['vs'], s['rs']):
            return s['ro'] + (rva - s['va'])
    return None


def imports(d, sections, dirs):
    rva, sz = dirs[1]
    off = rva2off(rva, sections)
    ib = 0x400000
    out = []
    i = 0
    while True:
        o = off + 20 * i
        ilt, ts, fc, name_rva, iat = struct.unpack_from('<IIIII', d, o)
        if name_rva == 0:
            break
        no = rva2off(name_rva, sections)
        dll = d[no:d.index(b'\0', no)].decode('latin1')
        funcs = []
        t = rva2off(ilt or iat, sections)
        j = 0
        while True:
            v, = struct.unpack_from('<I', d, t + 4 * j)
            if v == 0:
                break
            if v & 0x80000000:
                funcs.append('#%d' % (v & 0xffff))
            else:
                fo = rva2off(v, sections)
                nm = d[fo + 2:d.index(b'\0', fo + 2)].decode('latin1')
                funcs.append(nm)
            j += 1
        out.append((dll, funcs))
        i += 1
    for dll, funcs in out:
        hot = [f for f in funcs if any(k in f.lower() for k in
                                      ('file', 'read', 'write', 'map', 'seek', 'size', 'crypt', 'zlib', 'inflate'))]
        print(f'--- {dll} ({len(funcs)} imports)')
        print('    key-ish:', ', '.join(hot))
    return out


if __name__ == '__main__':
    d, ib, secs, dirs = parse()
    print()
    imports(d, secs, dirs)

