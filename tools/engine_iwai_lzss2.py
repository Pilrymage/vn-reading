# -*- coding: utf-8 -*-
"""Generic Iwaihime LZSS parameter search, scored by clean-Japanese yield."""
import os
import re
import sys
import itertools

BASE = r"F:\Galgame\_extract\037-Iwaihime\Iwaihime"


def decode(src, dst_len, flag_msb, literal_on_1, pack, len_bias,
           ring_mode, init_idx=0xFEE):
    buf = bytearray(0x1000)
    out = bytearray()
    idx = init_idx
    p = 0
    n = len(src)
    c1 = 0
    bits = 0
    while len(out) < dst_len:
        if bits == 0:
            if p >= n:
                break
            c1 = src[p]
            p += 1
            bits = 8
        if flag_msb:
            bit = (c1 >> (8 - bits)) & 1
        else:
            bit = c1 & 1
            c1 >>= 1
        bits -= 1
        if bool(bit) == literal_on_1:
            if p >= n:
                break
            ch = src[p]
            p += 1
            buf[idx] = ch
            idx = (idx + 1) & 0xFFF
            out.append(ch)
        else:
            if p + 1 >= n:
                break
            b0 = src[p]
            b1 = src[p + 1]
            p += 2
            if pack == "BE_hi12":       # (b0<<8|b1): hi12 idx, lo4 len
                v = (b0 << 8) | b1
                j = v >> 4
                ln = (v & 0xF) + len_bias
            elif pack == "BE_lo12":     # (b0<<8|b1): lo12 idx, hi4 len
                v = (b0 << 8) | b1
                j = v & 0xFFF
                ln = (v >> 12) + len_bias
            elif pack == "LE_lo12":
                v = b0 | (b1 << 8)
                j = v & 0xFFF
                ln = (v >> 12) + len_bias
            elif pack == "LE_hi12":
                v = b0 | (b1 << 8)
                j = v >> 4
                ln = (v & 0xF) + len_bias
            else:                        # YuriSizuku iwaihime_sn.c
                j = b0 | ((b1 & 0xF0) << 4)
                ln = (b1 & 0xF) + len_bias
            if ring_mode == "dist":
                j = (idx - j) & 0xFFF
            for k in range(ln):
                ch = buf[(j + k) & 0xFFF]
                buf[idx] = ch
                idx = (idx + 1) & 0xFFF
                out.append(ch)
                if len(out) >= dst_len:
                    break
    return bytes(out), p


def jp_score(b):
    """clean SJIS NUL-terminated segments w/ >=1 kana."""
    good = 0
    chars = 0
    for m in re.finditer(rb"[^\x00]+", b):
        raw = m.group()
        if len(raw) < 3 or len(raw) > 400:
            continue
        s = raw.decode("cp932", "replace")
        if "\ufffd" in s:
            continue
        kana = sum(1 for ch in s if "\u3040" <= ch <= "\u30ff")
        if kana < 1:
            continue
        ctrl = sum(1 for ch in s if ch < " ")
        if ctrl:
            continue
        good += 1
        chars += len(s)
    return good, chars


def main():
    rel = sys.argv[1] if len(sys.argv) > 1 else r"data\l\0.m"
    raw = open(os.path.join(BASE, rel), "rb").read()
    dst = int.from_bytes(raw[:4], "little")
    src = raw[4:]
    print(rel, "dst", dst)
    best = []
    packs = ("BE_hi12", "BE_lo12", "LE_lo12", "LE_hi12", "YS")
    for flag_msb, lit1, pack, bias, ring in itertools.product(
            (False, True), (True, False), packs, (2, 3), ("abs", "dist")):
        out, used = decode(src, dst, flag_msb, lit1, pack, bias, ring)
        if len(out) != dst:
            continue
        g, c = jp_score(out)
        exact = used == len(src)
        best.append((g, c, exact, used, flag_msb, lit1, pack, bias, ring))
    best.sort(key=lambda t: -t[0])
    for r in best[:12]:
        print("  jp=%5d chars=%7d exact=%s used=%7d | msb=%s lit1=%s %s bias=%d %s" % r)


if __name__ == "__main__":
    main()
