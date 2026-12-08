#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe for 106-Yume Miru Kusuri (ruf / AdvHD-WSC family), round 3.

Goal: decide *structurally* what a WSC payload is, without assuming an encoding.
Priors from round 1/2 (all on this same file): not cp932/gbk/utf-16 straight;
530 constant-XOR / bit-reverse transforms failed; first byte is almost always
== 2 (mod 4); a bijective byte substitution cannot compress 63 distinct first
byte values into 64 slots -> suspected 6-bit packing.

This probe:
  1. re-reads the index (16-byte header + 17-byte entries) and dumps raw heads;
  2. applies ROTR2 (GARbro ArcWILL.DecodeScript = RotByteR(x,2)), the protection
     the *sibling* Will/AdvHD title 044-IO uses on the very same container;
  3. scores cp932/gbk/utf-16le on raw / rotr2 / rotl2 / xor-0xff;
  4. byte-histogram + entropy per 4/6-byte alignment column;
  5. looks for ASCII-ish runs (NUL-terminated) under each hypothesis.
"""
from __future__ import annotations

import math
import struct
import sys
import unicodedata
from collections import Counter
from pathlib import Path

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")

HIRA = range(0x3041, 0x3097)
KATA = range(0x30A1, 0x30FB)
KANJI = range(0x4E00, 0x9FB0)
CJK_PUNCT = list(range(0x3000, 0x3040))


def entropy(counter: Counter, total: int) -> float:
    if not total:
        return 0.0
    h = 0.0
    for n in counter.values():
        p = n / total
        h -= p * math.log2(p)
    return h


def read_index(data: bytes):
    if data[4:8] != b"WSC\0":
        raise ValueError("not WSC")
    count = struct.unpack_from("<I", data, 8)[0]
    idx = struct.unpack_from("<I", data, 12)[0]
    out = []
    for i in range(count):
        b = idx + i * 17
        name = data[b:b + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, b + 9)
        out.append((name, size, off))
    return count, idx, out


def rotr(b: bytes, n: int) -> bytes:
    m = n & 7
    return bytes((((x >> m) | (x << (8 - m))) & 0xFF) for x in b)


def rotl(b: bytes, n: int) -> bytes:
    return rotr(b, 8 - n)


def score_text(raw: bytes, enc) -> tuple[int, int, int, int]:
    """(hira, kata, kanji, other_junk) after decoding, counting valid CJK glyphs."""
    try:
        s = raw.decode(enc, "replace")
    except LookupError:
        return (0, 0, 0, 0)
    h = k = c = junk = 0
    for ch in s:
        o = ord(ch)
        if o in HIRA:
            h += 1
        elif o in KATA:
            k += 1
        elif o in KANJI:
            c += 1
        elif ch == "\ufffd":
            junk += 1
    return h, k, c, junk


def printable_ratio(raw: bytes) -> float:
    if not raw:
        return 0.0
    ok = sum(1 for x in raw if 0x20 <= x < 0x7F or x in (9, 10, 13))
    return ok / len(raw)


def show(tag: str, blob: bytes, n: int = 96):
    head = blob[:n]
    print(f"  {tag:<10} {head.hex(' ')}")
    asc = "".join(chr(x) if 0x20 <= x < 0x7F else "." for x in head)
    print(f"  {'':<10} {asc}")


def main() -> None:
    data = RIO.read_bytes()
    count, idx, entries = read_index(data)
    print(f"rio.arc size={len(data)} count={count} index_off={idx} "
          f"index_end={idx + count * 17} first_off={entries[0][2]}")
    print(f"max(off+size)={max(o + s for _, s, o in entries)}")
    print("names:", ", ".join(n for n, _, _ in entries))

    # global byte histogram over all payloads, raw and rot variants
    variants = {
        "raw": lambda b: b,
        "rotr2": lambda b: rotr(b, 2),
        "rotl2": lambda b: rotl(b, 2),
        "rotr1": lambda b: rotr(b, 1),
        "rotr3": lambda b: rotr(b, 3),
        "not": lambda b: bytes(x ^ 0xFF for x in b),
    }
    print("\n== global byte stats ==")
    for vname, fn in variants.items():
        hist = Counter()
        tot = 0
        for name, size, off in entries:
            blob = fn(data[off:off + size])
            hist.update(blob)
            tot += len(blob)
        print(f"{vname:<6} bytes={tot} entropy={entropy(hist, tot):.4f} "
              f"printable={sum(v for k, v in hist.items() if 0x20 <= k < 0x7F) / tot:.3f} "
              f"nul={hist.get(0, 0) / tot:.4f} top={hist.most_common(6)}")

    print("\n== hypothesis scoring (hira/kata/kanji/fffd over all payloads) ==")
    for vname in ("raw", "rotr2", "rotl2", "rotr1", "rotr3", "not"):
        fn = variants[vname]
        for enc in ("cp932", "shift_jis", "gbk", "utf-16le", "big5", "euc_jp"):
            h = k = c = j = 0
            for name, size, off in entries:
                blob = fn(data[off:off + size])
                a, b, cc, d = score_text(blob, enc)
                h += a
                k += b
                c += cc
                j += d
            if h + k + c > 0:
                print(f"{vname:<6} {enc:<9} hira={h:<7} kata={k:<7} kanji={c:<7} fffd={j}")

    print("\n== per-entry heads (raw / rotr2) ==")
    for name, size, off in entries[:6] + entries[-3:]:
        blob = data[off:off + size]
        print(f"[{name}] size={size} off=0x{off:X}")
        show("raw", blob)
        show("rotr2", rotr(blob, 2))
        show("rotl2", rotl(blob, 2))

    print("\n== alignment column entropy (raw, first 0x400 bytes each) ==")
    for step in (2, 3, 4, 6, 8):
        cols = [Counter() for _ in range(step)]
        for name, size, off in entries:
            blob = data[off:off + min(size, 0x400)]
            for i, x in enumerate(blob):
                cols[i % step][x] += 1
        hs = [entropy(c, sum(c.values())) for c in cols]
        print(f"step={step}: " + " ".join(f"{h:.3f}" for h in hs))

    print("\n== first-byte mod 4 / mod 8 histogram ==")
    m4 = Counter()
    m8 = Counter()
    for name, size, off in entries:
        b = data[off]
        m4[b % 4] += 1
        m8[b % 8] += 1
    print("mod4:", dict(sorted(m4.items())), " mod8:", dict(sorted(m8.items())))

    print("\n== NUL-terminated ASCII-looking runs (rotr2) ==")
    for name, size, off in entries[:4]:
        blob = rotr(data[off:off + size], 2)
        runs = []
        cur = bytearray()
        for x in blob:
            if 0x20 <= x < 0x7F:
                cur.append(x)
            else:
                if len(cur) >= 4:
                    runs.append(bytes(cur))
                cur.clear()
        print(f"[{name}] {len(runs)} ascii runs, first 8:", [r[:24] for r in runs[:8]])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
