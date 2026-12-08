#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 2 for 106-Yume Miru Kusuri: ROTR2 is confirmed (ASCII layer names appear),
so the open question is only *what the NUL-terminated runs are encoded in*.

This probe splits every payload into NUL-terminated runs and, for each run,
tries cp932 / gbk / big5(cp950) / euc_jp / utf-16le, scoring strict-validity
(no replacement char) plus hiragana/katakana/kanji counts.  It then prints
samples of the best-scoring runs per encoding so the answer can be eyeballed.
"""
from __future__ import annotations

import struct
import sys
from collections import Counter
from pathlib import Path

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
HIRA = range(0x3041, 0x3097)
KATA = range(0x30A1, 0x30FB)
KANJI = range(0x4E00, 0x9FB0)


def rotr(b: bytes, n: int = 2) -> bytes:
    return bytes((((x >> n) | (x << (8 - n))) & 0xFF) for x in b)


def read_index(data: bytes):
    count = struct.unpack_from("<I", data, 8)[0]
    idx = struct.unpack_from("<I", data, 12)[0]
    out = []
    for i in range(count):
        b = idx + i * 17
        name = data[b:b + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, b + 9)
        out.append((name, size, off))
    return out


def runs(blob: bytes, minlen: int = 2):
    """maximal non-NUL runs (>= minlen bytes)."""
    cur = bytearray()
    start = 0
    for i, x in enumerate(blob):
        if x == 0:
            if len(cur) >= minlen:
                yield start, bytes(cur)
            cur.clear()
            start = i + 1
        else:
            if not cur:
                start = i
            cur.append(x)
    if len(cur) >= minlen:
        yield start, bytes(cur)


def score(b: bytes, enc: str):
    try:
        s = b.decode(enc)
    except (UnicodeDecodeError, LookupError):
        return None
    h = k = c = 0
    for ch in s:
        o = ord(ch)
        if o in HIRA:
            h += 1
        elif o in KATA:
            k += 1
        elif o in KANJI:
            c += 1
    return h, k, c, s


def main() -> None:
    data = RIO.read_bytes()
    entries = read_index(data)
    allruns: list[tuple[str, int, bytes]] = []
    for name, size, off in entries:
        blob = rotr(data[off:off + size], 2)
        for pos, r in runs(blob, 2):
            allruns.append((name, pos, r))
    print(f"total runs: {len(allruns)}  (len>=2)")
    lens = Counter(min(len(r) // 10 * 10, 200) for _, _, r in allruns)
    print("length buckets:", sorted(lens.items())[:20])

    print("\n== strict-decodable runs per encoding ==")
    best = {}
    for enc in ("cp932", "gbk", "cp950", "big5", "euc_jp", "utf-16le"):
        n_ok = 0
        h = k = c = 0
        okruns = []
        for name, pos, r in allruns:
            sc = score(r, enc)
            if sc and sc[0] + sc[1] + sc[2] > 0:
                n_ok += 1
                h += sc[0]
                k += sc[1]
                c += sc[2]
                okruns.append((sc[0] + sc[1] + sc[2], name, pos, r, sc[3]))
        best[enc] = okruns
        print(f"{enc:<9} ok_runs={n_ok:<6} hira={h:<7} kata={k:<7} kanji={c}")

    print("\n== samples: cp932 (top by CJK count) ==")
    for sc, name, pos, r, s in sorted(best["cp932"], reverse=True)[:15]:
        print(f"  [{name}+0x{pos:X}] n={sc} {s[:60]!r}")

    print("\n== samples: gbk ==")
    for sc, name, pos, r, s in sorted(best["gbk"], reverse=True)[:15]:
        print(f"  [{name}+0x{pos:X}] n={sc} {s[:60]!r}")

    print("\n== samples: cp950/big5 ==")
    for sc, name, pos, r, s in sorted(best["cp950"], reverse=True)[:10]:
        print(f"  [{name}+0x{pos:X}] n={sc} {s[:60]!r}")

    print("\n== longest runs overall (raw bytes, first 12) ==")
    for name, pos, r in sorted(allruns, key=lambda t: -len(t[2]))[:12]:
        print(f"  [{name}+0x{pos:X}] len={len(r)} {r[:48].hex(' ')}")
        for enc in ("cp932", "gbk"):
            try:
                print(f"      {enc}: {r[:48].decode(enc)!r}")
            except Exception as e:
                print(f"      {enc}: <{type(e).__name__}>")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
