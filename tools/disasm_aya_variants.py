# -*- coding: utf-8 -*-
"""Variant battery for the WARC 1.7 index cipher.

Facts already pinned by emulation of Ayakasi.exe's own Decrypt():
  * a = sbyte(C[0]) ^ 0, b = sbyte(C[1]) ^ 0   (length 0xA0000 -> low bytes 0)
  * Rand0 = 0xA0000 ^ (uint)(helper1(a) * 1e8); the engine's helper2 does NOT
    advance the global Rand (verified: inverting 1022 LCG steps from the final
    Rand returns exactly the post-helper1 value).
  * bytes 0..1 untouched; loop i = 2..1023
  * CryptKey = 64-byte banner string at VA 0x478a34
"""
import glob
import os
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from engine_shiina_warc import CRYPTKEY  # noqa: E402

BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h'
MAXIDX = 0xA0000
M = 0x5D588B65
KL = len(CRYPTKEY)


def rotr(v):
    return ((v >> 1) | ((v & 1) << 7)) & 0xFF


def rotl(v):
    return ((v << 1) & 0xFF) | (v >> 7)


def load(p):
    d = open(p, 'rb').read()
    idx = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    avail = min(len(d) - idx, MAXIDX)
    buf = bytearray(MAXIDX)
    buf[:avail] = d[idx:idx + avail]
    return bytes(buf), idx, avail


def keystream(seed, count):
    out = []
    s = seed
    for _ in range(count):
        s = (M * s + 1) & 0xFFFFFFFF
        out.append(s >> 24)
    return out


def run(C, idx, seed, x0, ks, variant):
    buf = bytearray(C[:1024])
    n = 0
    x = x0
    for k, i in enumerate(range(2, 1024)):
        d = buf[i] ^ ks[k]
        if variant.get('rot_first'):
            pass
        d = rotr(d) if not variant.get('rotl') else rotl(d)
        key = CRYPTKEY[n] ^ CRYPTKEY[x]
        d ^= key
        if variant.get('revkey'):
            d = buf[i] ^ ks[k]
            d = rotr(d)
            d ^= CRYPTKEY[(KL - 1 - n) % KL] ^ CRYPTKEY[(KL - 1 - x) % KL]
        buf[i] = d
        x = d % KL
        n = (n + 1) % KL
        if variant.get('n1'):
            pass
    for i in range(0, 1024, 4):
        struct.pack_into('<I', buf, i, struct.unpack_from('<I', buf, i)[0] ^ idx)
    return buf


def check(buf):
    out = []
    for start in (8,):
        for wb in (15, -15):
            try:
                r = zlib.decompressobj(wb).decompress(bytes(b ^ 0x55 for b in buf[start:1024]))
                out.append((start, wb, len(r), r[:40]))
            except Exception:                        # noqa: BLE001
                pass
    return out


if __name__ == '__main__':
    # seeds from the emulator (post-helper1 RNG state) for a few archives
    SEEDS = {}
    import disasm_aya_diag as D   # reuses the fast emulator + prints seeds below
    # recompute seeds by inverting the LCG from the post-call global
    from disasm_aya_emu import SCRATCH
    MINV = pow(M, -1, 1 << 32)
    files = [p for p in sorted(glob.glob(os.path.join(BASE, 'AYAL_*.WAR')))
             if open(p, 'rb').read(8) == b'WARC 1.7']
    for p in files:
        C, idx, avail = load(p)
        D.E.wr(SCRATCH, bytes(bytearray(C)))
        D.E.call(0x440de0, SCRATCH, MAXIDX)
        s = struct.unpack('<I', D.E.rd(0x86ec70, 4))[0]
        for _ in range(1022):
            s = ((s - 1) * MINV) % (1 << 32)
        SEEDS[p] = s
    print('archives:', len(SEEDS))
    variants = [{}, {'rotl': True}, {'revkey': True}]
    for name, v in variants:
        print('--- variant', v)
        for p, seed in SEEDS.items():
            C, idx, avail = load(p)
            ks = keystream(seed, 1100)
            for x0 in range(KL):
                buf = run(C, idx, seed, x0, ks, v)
                r = check(buf)
                if r:
                    print('  HIT', os.path.basename(p), 'x0=', x0, r[0][:3])
