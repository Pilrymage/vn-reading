#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076 .msc: string census + encoding decision.

Strings inside .msc are stored as  u32 length + raw bytes.
We pull every such string out and see how the >0x80 bytes decode as
shift-jis vs gbk, then dump the longest ones from a story script.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

MPK = Path(r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\_mpk")
OUT = Path(r"D:\github\vn-reading\tools\_msc_census.txt")


def plausible(bs: bytes) -> bool:
    if not bs:
        return False
    bad = 0
    for c in bs:
        if c < 0x20 and c not in (0x09, 0x0A, 0x0D):
            return False
        if 0x7F <= c < 0x80:
            return False
    return bad == 0


def strings(raw: bytes):
    """Yield (offset, payload) for every u32-length prefixed string."""
    n = len(raw)
    i = 0
    while i + 4 <= n:
        ln = struct.unpack_from("<I", raw, i)[0]
        if 4 <= ln <= 4096 and i + 4 + ln <= n:
            blob = raw[i + 4:i + 4 + ln]
            if plausible(blob):
                yield i, blob
                i += 4 + ln
                continue
        i += 1


def main() -> None:
    lines: list[str] = []
    say = lines.append
    total = {"sjis": 0, "gbk": 0, "ascii": 0}
    for p in sorted(MPK.glob("*.msc")):
        raw = p.read_bytes()
        got = list(strings(raw))
        hi = [b for _, b in got if any(c >= 0x80 for c in b)]
        say(f"{p.name:24s} size={len(raw):7d} strings={len(got):6d} nonascii={len(hi)}")
        total["sjis"] += len(hi)
        for b in hi[:3]:
            for enc in ("shift_jis", "gbk", "big5"):
                try:
                    say(f"      {enc:10s} {b.decode(enc)}")
                except Exception as e:
                    say(f"      {enc:10s} <fail {type(e).__name__}>")
    say(f"\ntotal non-ascii strings: {total['sjis']}")

    # focused dump of a story script
    for nm in ("yan_060.msc", "agreement_011.msc"):
        p = MPK / nm
        raw = p.read_bytes()
        say(f"\n===== {nm} longest strings =====")
        got = sorted(strings(raw), key=lambda t: -len(t[1]))[:25]
        for off, b in got:
            for enc in ("shift_jis", "gbk"):
                try:
                    s = b.decode(enc)
                except Exception:
                    s = "<fail>"
                say(f"  +{off:#06x} [{enc}] {s}")
            say("")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
