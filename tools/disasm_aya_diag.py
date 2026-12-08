# -*- coding: utf-8 -*-
"""Fast: decrypt each WARC 1.7 index by emulation, then inspect the deflate payload."""
import glob
import os
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from disasm_aya_emu import Emu, SCRATCH, STUB_BASE  # noqa: E402

BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h'
MAXIDX = 0xA0000
E = Emu(r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe')
# native thunk: mov eax,64 ; ret 4  -> lstrlenA(CryptKey) == 64, no python hook needed
CAVE = STUB_BASE + 0x8000
E.wr(CAVE, b'\xb8\x40\x00\x00\x00\xc2\x04\x00')
E.uc.mem_write(0x46520c, struct.pack('<I', CAVE))


def decrypt(path):
    d = open(path, 'rb').read()
    idx = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    avail = min(len(d) - idx, MAXIDX)
    buf = bytearray(MAXIDX)
    buf[:avail] = d[idx:idx + avail]
    E.wr(SCRATCH, bytes(buf))
    E.call(0x440de0, SCRATCH, MAXIDX)
    D = bytearray(E.rd(SCRATCH, MAXIDX))
    for i in range(0, MAXIDX, 4):
        struct.pack_into('<I', D, i, struct.unpack_from('<I', D, i)[0] ^ idx)
    return D, idx, avail


def bits(data, pos, n):
    v = 0
    for k in range(n):
        v |= ((data[(pos + k) >> 3] >> ((pos + k) & 7)) & 1) << k
    return v


if __name__ == '__main__':
    files = [p for p in sorted(glob.glob(os.path.join(BASE, 'AYAL_*.WAR')))
             if open(p, 'rb').read(8) == b'WARC 1.7']
    for p in files:
        D, idx, avail = decrypt(p)
        n = os.path.basename(p)
        print(f'{n:14s} plain[0:16]={bytes(D[:16]).hex(" ")}')
        z = bytes(b ^ 0x55 for b in D[8:1024])
        ok = None
        try:
            ok = len(zlib.decompressobj().decompress(z))
        except Exception as ex:                     # noqa: BLE001
            err = str(ex)
        # raw deflate parse
        raw = bytes(b ^ 0x55 for b in D[10:1024])
        bfinal = bits(raw, 0, 1)
        btype = bits(raw, 1, 2)
        hlit = bits(raw, 3, 5) + 257
        hdist = bits(raw, 8, 5) + 1
        hclen = bits(raw, 13, 4) + 4
        print(f'{"":14s} zlib={"OK %d" % ok if ok else "FAIL"} '
              f'deflate: BFINAL={bfinal} BTYPE={btype} HLIT={hlit} HDIST={hdist} HCLEN={hclen}')
        if btype == 2 and hclen <= 19:
            order = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]
            cl = [0] * 19
            for i in range(hclen):
                cl[order[i]] = bits(raw, 17 + 3 * i, 3)
            print(f'{"":14s} codelen-lengths={cl} (nzero={sum(1 for c in cl if c)})')
