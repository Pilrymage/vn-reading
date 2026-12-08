# -*- coding: utf-8 -*-
"""Last-ditch battery: keep the emulator-derived keystream/x-chain, vary one detail at a time."""
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from engine_shiina_warc import CRYPTKEY  # noqa: E402

BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
MAXIDX = 0xA0000
M = 0x5D588B65
KL = len(CRYPTKEY)
MINV = pow(M, -1, 1 << 32)

sys.path.insert(0, r'D:\github\vn-reading\tools')
from disasm_aya_emu import Emu, SCRATCH  # noqa: E402

E = Emu(r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe')
E.wr(0x30000000 + 0x8000, b'\xb8\x40\x00\x00\x00\xc2\x04\x00')
E.uc.mem_write(0x46520c, struct.pack('<I', 0x30000000 + 0x8000))


def rotr(v):
    return ((v >> 1) | ((v & 1) << 7)) & 0xFF


def prep(path):
    d = open(path, 'rb').read()
    idx = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    avail = min(len(d) - idx, MAXIDX)
    buf = bytearray(MAXIDX)
    buf[:avail] = d[idx:idx + avail]
    E.wr(SCRATCH, bytes(buf))
    E.call(0x440de0, SCRATCH, MAXIDX)
    s = struct.unpack('<I', E.rd(0x86ec70, 4))[0]
    for _ in range(1022):
        s = ((s - 1) * MINV) % (1 << 32)
    return bytes(buf), idx, s


def build(C, idx, seed, x0, n0, xsrc, outlen=1024):
    buf = bytearray(C[:outlen])
    s = seed
    n = n0
    x = x0
    for i in range(2, outlen):
        s = (M * s + 1) & 0xFFFFFFFF
        d = buf[i] ^ (s >> 24)
        pre = d
        d = rotr(d)
        d ^= CRYPTKEY[n % KL] ^ CRYPTKEY[x % KL]
        buf[i] = d
        x = ((d if xsrc == 'post' else pre)) % KL
        n += 1
    for i in range(0, outlen, 4):
        struct.pack_into('<I', buf, i, struct.unpack_from('<I', buf, i)[0] ^ idx)
    return buf


def inflates(buf, key=0x55):
    p = bytes(b ^ key for b in buf[8:1024])
    for wb in (15, -15):
        try:
            r = zlib.decompressobj(wb).decompress(p)
            if len(r) >= 40:
                return r
        except Exception:                        # noqa: BLE001
            pass
    return None


if __name__ == '__main__':
    targets = ['AYAL_T1.WAR', 'AYAL_T0.WAR', 'AYAL_S0.WAR', 'AYAL_D0.WAR']
    pre = {t: prep(BASE + t) for t in targets}
    found = 0
    for n0 in range(0, 64, 1):
        for xsrc in ('post', 'pre'):
            for nshift in (0,):
                for t in targets:
                    C, idx, seed = pre[t]
                    for x0 in range(KL):
                        buf = build(C, idx, seed, x0, n0, xsrc)
                        r = inflates(buf)
                        if r:
                            print('HIT', t, 'n0=', n0, 'x0=', x0, 'xsrc=', xsrc, 'len=', len(r))
                            print('   ', r[:60])
                            found += 1
                            if found > 4:
                                sys.exit(0)
    print('no hit; combinations tried =', 64 * 2 * KL)
