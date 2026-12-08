# -*- coding: utf-8 -*-
"""Search Ayakasi.exe for the numeric constants used by the WARC 1.7 crypto."""
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8')
PATH = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe'
d = open(PATH, 'rb').read()
IB = 0x400000
SEC = [('.text', 0x1000, 0x638e0, 0x1000, 0x64000),
       ('.rdata', 0x65000, 0x5e82, 0x65000, 0x6000),
       ('.data', 0x6b000, 0x4060e8, 0x6b000, 0x2b000),
       ('.rsrc', 0x472000, 0xdc0, 0x96000, 0x1000),
       ('.riox', 0x473000, 0x460, 0x97000, 0x1000)]


def off2va(off):
    for n, va, vs, ro, rs in SEC:
        if ro <= off < ro + rs:
            return IB + va + (off - ro), n
    return None, None


CONSTS = {
    '0xF182AD82 index-xor': 0xF182AD82,
    '1566083941 LCG mult': 1566083941,
    '1 LCG add': 1,
    '0x314859 YH1': 0x314859,
    '0x4b5059 YPK': 0x4b5059,
    '0x5a4c59 YLZ': 0x5a4c59,
    '0x1ffffff mask': 0x0FFFFFFF,
    '0x82AD82 sig-xor': 0x82AD82,
    '0x5A827999 sha c2': 0x5A827999,
    '0x6ED9EBA1 sha c3': 0x6ED9EBA1,
    '0x8F1BBCDC sha c4': 0x8F1BBCDC,
    '0xA953FD4E sha c5': 0xA953FD4E,
    '0x6DB88320 crc poly': 0x6DB88320,
    '0xFEFFFFFF ~0x1000000': 0xFEFFFFFF,
}
print('=== scan whole file for LE uint32 constants ===')
for label, v in CONSTS.items():
    pat = struct.pack('<I', v)
    hits = []
    i = 0
    while True:
        i = d.find(pat, i)
        if i < 0:
            break
        va, sec = off2va(i)
        hits.append((i, va, sec))
        i += 1
    if len(hits) > 40:
        print(f'{label:26s} {len(hits)} hits (too many, skipped listing)')
        continue
    print(f'{label:26s} {len(hits)} hits')
    for off, va, sec in hits:
        print(f'    off={off:#08x} va={"?" if va is None else hex(va)} {sec}')
