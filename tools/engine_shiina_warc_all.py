# -*- coding: utf-8 -*-
"""Decrypt every real WARC 1.7 index (emulating Ayakasi.exe) and dump entries."""
import glob
import json
import os
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from engine_shiina_warc_emu import decrypt_index  # noqa: E402

BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h'
KEY = 0x55      # ~WarcVersion & 0xFF  (engine: not 0xAAAAAAAA -> 0x55)


def parse(path):
    d, idx_off, avail, out, _z = decrypt_index(path)
    if out[8] != 0x78 ^ KEY:
        return None, dict(idx=idx_off, avail=avail, b8=out[8])
    z = bytes(b ^ KEY for b in out[8:8 + avail - 8])
    try:
        raw = zlib.decompressobj().decompress(z)
    except Exception as ex:                        # noqa: BLE001
        return None, dict(idx=idx_off, avail=avail, b8=out[8], err=str(ex))
    ents = []
    for i in range(0, len(raw) - 39, 40):
        r = raw[i:i + 40]
        nm = r[:16].split(b'\0')[0]
        if not nm or r[0] >= 0x80:
            continue
        off, size, usize = struct.unpack_from('<III', r, 16)
        ft, flags = struct.unpack_from('<qI', r, 28)
        ents.append(dict(name=nm.decode('cp932', 'replace'), off=off, size=size,
                         usize=usize, flags=flags))
    return ents, dict(idx=idx_off, avail=avail, inflated=len(raw))


if __name__ == '__main__':
    out = {}
    for p in sorted(glob.glob(os.path.join(BASE, 'AYAL_*.WAR'))):
        name = os.path.basename(p)
        ents, info = parse(p)
        if ents is None:
            print(f'{name:14s} FAIL {info}')
            continue
        print(f'{name:14s} OK  idx=0x{info["idx"]:08x} avail={info["avail"]:6d} '
              f'inflated={info["inflated"]:6d} entries={len(ents)}')
        ext = {}
        for e in ents:
            x = os.path.splitext(e['name'])[1].lower()
            ext[x] = ext.get(x, 0) + 1
        print('               ext:', sorted(ext.items(), key=lambda t: -t[1])[:12])
        out[name] = dict(info=info, entries=ents)
    json.dump(out, open(r'D:\github\vn-reading\data\_aya_dis\indexes.json', 'w',
                        encoding='utf-8'), ensure_ascii=False, indent=1)
    print('wrote indexes.json; archives ok:', len(out))
