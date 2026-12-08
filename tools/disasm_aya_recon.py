# -*- coding: utf-8 -*-
"""Recon: are WAR entry payloads encrypted? Peek at file starts and count magics."""
import collections
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8')
base = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
FILES = ['AYAL_S0.WAR', 'AYAL_T1.WAR', 'AYAL_D0.WAR', 'AYAL_C0.WAR', 'AYAL_B2.WAR',
         'AYAL_V0.WAR', 'AYAL_G.WAR', 'AYAL_H.WAR', 'AYAL_T0.WAR', 'AYAL_M0.WAR']

for f in FILES:
    d = open(base + f, 'rb').read()
    head = d[:48]
    sig, usize = struct.unpack_from('<II', d, 0)
    plain_sig = (sig ^ ((usize ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFFFF
    tag = struct.pack('<I', plain_sig & 0xFFFFFF)
    print(f'{f:13s} size={len(d):9d} first8={head[:8].hex(" ")}')
    print(f'{"":13s} -> sig=0x{plain_sig:08x} ascii={tag!r} unpacked={usize}')
    # magic census over the whole file
    cnt = collections.Counter()
    for magic in (b'BM', b'OggS', b'\x89PNG', b'YH1', b'YPK', b'YLZ', b'RIFF', b'\xff\xd8\xff'):
        cnt[magic] = d.count(magic)
    print(f'{"":13s} magics: ' + ' '.join(f'{k!r}={v}' for k, v in cnt.items() if v))
    print(f'{"":13s} ascii run@0: {d[:64]!r}')
