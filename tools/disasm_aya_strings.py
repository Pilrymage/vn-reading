# -*- coding: utf-8 -*-
"""Locate ASCII strings in Ayakasi.exe and find absolute-address xrefs in the disassembly."""
import re
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8')
PATH = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe'
d = open(PATH, 'rb').read()
SEC = [('.text', 0x1000, 0x638e0, 0x1000, 0x64000),
       ('.rdata', 0x65000, 0x5e82, 0x65000, 0x6000),
       ('.data', 0x6b000, 0x4060e8, 0x6b000, 0x2b000),
       ('.rsrc', 0x472000, 0xdc0, 0x96000, 0x1000),
       ('.riox', 0x473000, 0x460, 0x97000, 0x1000)]
IB = 0x400000


def off2va(off):
    for n, va, vs, ro, rs in SEC:
        if ro <= off < ro + rs:
            return IB + va + (off - ro), n
    return None, None


def find(s):
    out = []
    b = s.encode('latin1')
    i = 0
    while True:
        i = d.find(b, i)
        if i < 0:
            return out
        out.append((i, *off2va(i)))
        i += 1


def show(s):
    for off, va, sec in find(s):
        print(f'{s!r:38s} fileoff={off:#08x} va={"?" if va is None else hex(va)} sec={sec} '
              f'ctx={d[max(0,off-16):off+len(s)+16]!r}')


for s in ['WARC 1.', 'WARC 1.7', 'Crypt Type', 'Yoshikun', 'Shiina', 'warc', 'WAR']:
    show(s)
    print()

# xref scan: find imm32 == va in .text
print('== immediate xrefs from .text ==')
text = d[0x1000:0x1000 + 0x64000]
for s in ['WARC 1.7', 'Crypt Type Yoshikun']:
    for off, va, sec in find(s):
        if va is None:
            continue
        pat = struct.pack('<I', va)
        hits = []
        i = 0
        while True:
            i = text.find(pat, i)
            if i < 0:
                break
            hits.append(0x401000 + i)
            i += 1
        print(f'{s!r} va={va:#x} imm32 xrefs={[hex(h) for h in hits]}')
