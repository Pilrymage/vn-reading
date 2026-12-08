#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Recon for Kanon (AVG32) Chinese build: where are the dialogue codes?

The archive layer is already solved (`tools/engine_avg32.py`).  What failed last
round is the *text* layer: the payloads only yielded system strings.  This probe
prints, for a chosen script entry, the opcode skeleton and the raw bytes of every
long string so the CJK code space can be identified from evidence.

usage:  python tools/extract_kanon_probe.py names
        python tools/extract_kanon_probe.py dump <SEEN0xx> [max_strings]
"""
from __future__ import annotations

import re
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_avg32 import PaclArchive  # noqa: E402

SEEN = Path(r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT")


def strings(payload: bytes, min_len: int = 2) -> list[tuple[int, bytes]]:
    out, cur, start = [], bytearray(), 0
    for i, b in enumerate(payload):
        if b == 0:
            if len(cur) >= min_len:
                out.append((start, bytes(cur)))
            cur = bytearray()
        else:
            if not cur:
                start = i
            cur.append(b)
    return out


def hexd(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def names() -> None:
    arc = PaclArchive.open(SEEN)
    for i, (n, off, packed, unpacked) in enumerate(arc.entries):
        print("%2d %-14s off=%8d packed=%8d unpacked=%8d" % (i, n, off, packed, unpacked))


def dump(want: str, max_strings: int = 40) -> None:
    arc = PaclArchive.open(SEEN)
    for i, (n, off, packed, unpacked) in enumerate(arc.entries):
        if not n.upper().startswith(want.upper()):
            continue
        payload = arc.read_entry(i)
        print("=== %s unpacked=%d got=%d" % (n, unpacked, len(payload)))
        ss = strings(payload)
        print("strings:", len(ss))
        # byte histogram of the whole payload
        hist = Counter(payload)
        print("distinct bytes:", len(hist))
        hi = [b for b in payload if b >= 0x80]
        print("hi bytes: %d / %d = %.3f" % (len(hi), len(payload), len(hi) / len(payload)))
        # opcode skeleton: the first 200 bytes
        print("head:", hexd(payload[:96]))
        shown = 0
        for at, s in ss:
            if len(s) < 6:
                continue
            try:
                t = s.decode("gbk")
                gbk = "GBK:" + t
            except UnicodeDecodeError:
                gbk = ""
            try:
                t = s.decode("cp932")
                sjis = "SJIS:" + t
            except UnicodeDecodeError:
                sjis = ""
            print("@%05x %-40s %s" % (at, hexd(s[:24]), (gbk or sjis)[:70]))
            shown += 1
            if shown >= max_strings:
                break
    return


def big5(raw: bytes) -> str | None:
    try:
        s = raw.decode("big5")
    except UnicodeDecodeError:
        return None
    if any(0x20 <= c < 0x7F for c in raw) and len(raw) <= 3:
        return None
    cjk = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    return s if cjk else None


def trace(want: str, at: int, span: int) -> None:
    """Byte-level walk of a script region, annotating every Big5 string."""
    arc = PaclArchive.open(SEEN)
    for i, (n, off, packed, unpacked) in enumerate(arc.entries):
        if not n.upper().startswith(want.upper()):
            continue
        p = arc.read_entry(i)
        print("=== %s" % n)
        end = min(len(p), at + span)
        i2 = at
        while i2 < end:
            if p[i2] == 0:
                i2 += 1
                continue
            j = p.find(b"\0", i2)
            if j < 0 or j > end:
                break
            run = p[i2:j]
            s = big5(run)
            mark = "TEXT" if s and len(run) > 3 else ("code" if s else "")
            print("%05x %-3s %-44s %s" % (i2, mark, hexd(run[:20]) + (" ..." if len(run) > 20 else ""),
                                          (s or "")[:60]))
            i2 = j + 1


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "names":
        names()
        return 0
    if argv[0] == "dump":
        dump(argv[1], int(argv[2]) if len(argv) > 2 else 40)
        return 0
    if argv[0] == "trace":
        trace(argv[1], int(argv[2], 0), int(argv[3], 0) if len(argv) > 3 else 0x200)
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
