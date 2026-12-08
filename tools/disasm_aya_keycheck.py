# -*- coding: utf-8 -*-
"""Recover the index XOR byte implied by each WAR:  key = P8 ^ (idx_off & 0xFF) ^ 0x78."""
import struct
import sys

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from engine_shiina_warc import ShiinaRioDecoder, MAX_INDEX_LENGTH  # noqa: E402

base = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
files = ['AYAL_T0.WAR', 'AYAL_T1.WAR', 'AYAL_S0.WAR', 'AYAL_D0.WAR', 'AYAL_C0.WAR',
         'AYAL_B2.WAR', 'AYAL_M0.WAR', 'AYAL_F.WAR', 'AYAL_T0.WAR']
for f in files:
    d = open(base + f, 'rb').read()
    ver = 100 + (d[7] - 0x30) * 10
    idx = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    n = min(len(d) - idx, MAX_INDEX_LENGTH)
    buf = bytearray(MAX_INDEX_LENGTH)
    buf[:n] = d[idx:idx + n]
    dec = ShiinaRioDecoder(ver)
    dec.decrypt(buf, 0, MAX_INDEX_LENGTH, is_index=True)
    struct.pack_into('<I', buf, 8, struct.unpack_from('<I', buf, 8)[0] ^ idx)
    implied = buf[8] ^ (idx & 0xFF) ^ 0x78
    print(f'{f:13s} idx=0x{idx:08x} avail={n:6d} P8=0x{buf[8]:02x} implied_key=0x{implied:02x} '
          f'a={buf[0]:02x} b={buf[1]:02x}')
