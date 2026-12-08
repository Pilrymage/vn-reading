# -*- coding: utf-8 -*-
"""Carve ShiinaRio WAR entries without the (encrypted) index.

Entry layout observed in Ayakasi WARs (data region starts at file offset 12):
  compressed entry: u32 sig_enc, u32 unpacked_size, payload
      sig = sig_enc ^ ((unpacked_size ^ 0x82AD82) & 0xFFFFFF) in {'YH1','YPK','YLZ'}
      YPK payload: dword[i] ^= ~0x4B4D4B4D for i>=2, then zlib at +0
  raw entry:        payload starts with a real file magic (BM/OggS/RIFF/JPEG/PNG)
"""
import struct
import sys
import zlib

sys.stdout.reconfigure(encoding='utf-8')
MAGICS = {0x4B5059: 'YPK', 0x314859: 'YH1', 0x5A4C59: 'YLZ'}


def scan(path, limit=None):
    d = open(path, 'rb').read()
    n = len(d) if limit is None else min(len(d), limit)
    hits = []
    for o in range(12, n - 12, 1):
        sig_enc, usize = struct.unpack_from('<II', d, o)
        sig = (sig_enc ^ ((usize ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFFFF
        t = sig & 0xFFFFFF
        if t in MAGICS:
            hits.append((o, MAGICS[t], usize))
        elif d[o:o + 2] in (b'BM',) or d[o:o + 4] in (b'OggS', b'RIFF') or d[o:o + 3] == b'\xff\xd8\xff':
            hits.append((o, 'RAW', 0))
    return d, hits


def dec_ypk(d, o):
    sig_enc, usize = struct.unpack_from('<II', d, o)
    body = bytearray(d[o:o + usize + 4096])
    key = 0xB4B2B4B2          # ~0x4B4D4B4D
    for i in range(2, len(body) // 4):
        struct.pack_into('<I', body, 4 * i, struct.unpack_from('<I', body, 4 * i)[0] ^ key)
    i = (len(body) // 4) * 4
    while i < len(body):
        body[i] ^= 0xB2
        i += 1
    try:
        dec = zlib.decompressobj()
        out = dec.decompress(bytes(body[8:]))
        return out, 8 + (len(body) - 8 - len(dec.unused_data))
    except Exception as ex:                      # noqa: BLE001
        return None, str(ex)


if __name__ == '__main__':
    for f in ['AYAL_T1.WAR', 'AYAL_T0.WAR', 'AYAL_S0.WAR', 'AYAL_D0.WAR']:
        p = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\' + f
        d, hits = scan(p, limit=200000)
        print(f'{f}: first hits in 200KB:')
        for o, t, u in hits[:10]:
            print(f'   off={o} {t} usize={u}')
        if hits:
            o, t, u = hits[0]
            if t == 'YPK':
                out, used = dec_ypk(d, o)
                if out is None:
                    print('   YPK failed:', used)
                else:
                    print(f'   YPK ok: {len(out)} bytes, end_at={o+used}')
                    print('   head:', out[:64])
                    try:
                        print('   sjis:', out[:64].decode('cp932', 'replace'))
                    except Exception:            # noqa: BLE001
                        pass
