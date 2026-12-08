# -*- coding: utf-8 -*-
"""Recover (rand-steps k, start key index x) for the WARC 1.7 index cipher by
cross-file consistency:  P8 ^ (index_offset & 0xFF) == 0x78 ^ global_xor_byte."""
import struct
import sys

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from engine_shiina_warc import CRYPTKEY, MAX_INDEX_LENGTH, ShiinaRioDecoder, sbyte  # noqa: E402

base = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
FILES = ['AYAL_T0.WAR', 'AYAL_T1.WAR', 'AYAL_S0.WAR', 'AYAL_D0.WAR',
         'AYAL_C0.WAR', 'AYAL_B2.WAR', 'AYAL_M0.WAR', 'AYAL_F.WAR']
MULT = 0x5D588B65
KL = len(CRYPTKEY)


def rotr1(v):
    return ((v >> 1) | ((v & 1) << 7)) & 0xFF


def prep(path):
    d = open(path, 'rb').read()
    ver = 100 + (d[7] - 0x30) * 10
    idx = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    n = min(len(d) - idx, MAX_INDEX_LENGTH)
    buf = bytearray(MAX_INDEX_LENGTH)
    buf[:n] = d[idx:idx + n]
    dec = ShiinaRioDecoder(ver)
    a = sbyte(buf[0]) ^ sbyte(MAX_INDEX_LENGTH)
    b = sbyte(buf[1]) ^ sbyte(MAX_INDEX_LENGTH // 2)
    s1 = (MAX_INDEX_LENGTH ^ (int(dec.helper1(a) * 1e8) & 0xFFFFFFFF)) & 0xFFFFFFFF
    return dict(name=path.split('\\')[-1], ver=ver, idx=idx, buf=buf, a=a, b=b, s1=s1)


def decrypt_head(buf, state, x0, count):
    """returns bytes P[2..count-1] using LCG stream from `state`"""
    out = []
    x = x0
    nn = 0
    for i in range(2, count):
        state = (MULT * state + 1) & 0xFFFFFFFF
        d = buf[i] ^ (state >> 24)
        d = rotr1(d)
        d ^= CRYPTKEY[nn] ^ CRYPTKEY[x]
        out.append(d)
        x = d % KL
        nn += 1
        if nn >= KL:
            nn = 0
    return out


def main():
    Ws = [prep(base + f) for f in FILES]
    hits = []
    for k in range(0, 4000):
        states = []
        for w in Ws:
            s = w['s1']
            for _ in range(k):
                s = (MULT * s + 1) & 0xFFFFFFFF
            states.append(s)
        for x0 in range(KL):
            vals = []
            ok = True
            for w, s in zip(Ws, states):
                head = decrypt_head(w['buf'], s, x0, 9)
                p8 = head[6]                       # byte index 8 -> 7th decrypted byte
                vals.append(p8 ^ (w['idx'] & 0xFF))
                if len(set(vals)) > 1 and k > 0:
                    ok = False
                    break
            if ok and len(set(vals)) == 1:
                hits.append((k, x0, vals[0]))
                print(f'HIT k={k} x={x0} P8^idx=0x{vals[0]:02x} -> xor_key=0x{vals[0]^0x78:02x}')
    print('total hits', len(hits))


if __name__ == '__main__':
    main()
