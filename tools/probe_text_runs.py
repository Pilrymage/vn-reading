#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Is any plaintext in these files at all?

Decodes the whole file as CP932 and as GBK, then reports the longest runs whose
characters are mostly kana (Japanese) or mostly han (Chinese). If a run of real
prose exists, its offset tells us where the text pool lives; if nothing exists,
the payload is genuinely encrypted/compressed and the bytecode walk is pointless.
"""
from __future__ import annotations

import sys

TARGETS = [
    r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT",
    r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\seen_sc.bin",
    r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT",
]


def runs(text: str, want: str, min_len: int = 12) -> list[tuple[int, str]]:
    out, cur, start = [], [], 0
    for i, c in enumerate(text):
        ok = ("\u3040" <= c <= "\u30ff") if want == "kana" else ("\u4e00" <= c <= "\u9fff")
        if ok or c in "、。！？…「」『』ー・":
            if not cur:
                start = i
            cur.append(c)
        else:
            if len(cur) >= min_len:
                out.append((start, "".join(cur)))
            cur = []
    if len(cur) >= min_len:
        out.append((start, "".join(cur)))
    return out


def probe(path: str) -> None:
    b = open(path, "rb").read()
    print(f"\n=== {path.split(chr(92))[-1]}  {len(b)}B")
    for enc in ("cp932", "gbk"):
        t = b.decode(enc, "replace")
        for want in ("kana", "han"):
            r = runs(t, want)
            print(f"  {enc:5s} {want:4s}: {len(r)} runs, longest={max((len(x) for _, x in r), default=0)}")
            for off, s in sorted(r, key=lambda x: -len(x[1]))[:3]:
                print(f"    @{off:#08x} {s[:60]}")


if __name__ == "__main__":
    for p in sys.argv[1:] or TARGETS:
        probe(p)
