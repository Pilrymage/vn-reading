# -*- coding: utf-8 -*-
"""Iwaihime (iw2 engine) LZSS decoder -- verified parameter set.

Verified 2026-11-29 on all 5 payloads under F:\\Galgame\\_extract\\037-Iwaihime:
    data/l/0.m .. 3.m, data/sn.bin   (each: u32 LE decompressed size + bitstream)

Grammar (the game's own decrypt(), iw.exe VA 0x445F40; also YuriSizuku/GalgameReverse
project/criware/src/iwaihime_sn.c v0.1.1):
    flag register c1: LSB first, 8 tokens per fetched byte, sentinel bit 8
        bit == 1 : literal byte, also stored in the 0x1000 ring
        bit == 0 : 2-byte back reference
                     index  = b0 | ((b1 & 0xF0) << 4)     (12-bit, ABSOLUTE ring index)
                     length = (b1 & 0x0F) + 3             (3..18)
    ring 0x1000 bytes, write cursor starts at 0xFEE.

Scoring that picked this variant out of 80 candidates on 0.m:
    clean-SJIS segments 19,967 / 545,313 chars  (runner-up: 857 / 30,978)
"""

RING = 0x1000
START = 0xFEE


def decrypt(payload, dst_len, literal_on_1=True):
    buf = bytearray(RING)
    out = bytearray()
    idx = START
    p = 0
    n = len(payload)
    c1 = 0
    bits = 0
    while len(out) < dst_len:
        if bits == 0:
            if p >= n:
                break
            c1 = payload[p]
            p += 1
            bits = 8
        bit = c1 & 1
        c1 >>= 1
        bits -= 1
        if bool(bit) == literal_on_1:
            if p >= n:
                break
            ch = payload[p]
            p += 1
            buf[idx] = ch
            idx = (idx + 1) & 0xFFF
            out.append(ch)
        else:
            if p + 1 >= n:
                break
            b0 = payload[p]
            b1 = payload[p + 1]
            p += 2
            j = b0 | ((b1 & 0xF0) << 4)
            ln = (b1 & 0x0F) + 3
            for k in range(ln):
                ch = buf[(j + k) & 0xFFF]
                buf[idx] = ch
                idx = (idx + 1) & 0xFFF
                out.append(ch)
                if len(out) >= dst_len:
                    break
    return bytes(out), p


def decode_blob(raw):
    """raw = whole file (u32 size prefix)."""
    dst_len = int.from_bytes(raw[0:4], "little")
    out, used = decrypt(raw[4:], dst_len)
    return dst_len, out, used
