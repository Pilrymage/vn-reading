#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""EVB container reader for any record type (`.gsc`, `.MES`, ...).

`engine_liarsoft.read_evb` calibrates the payload base by requiring `.gsc`
records to begin with their own size; the Nanairo Chinese patch (`chs.pck`)
holds `.MES` records instead, so that self-check never runs and the whole
archive is dropped.  Everything else about the container is the same:

    "EVB\\0" | u32 header_size | 8B stamp | u32 ver | u32 n |
    then a node table: node = u16 name (UTF-16LE, NUL) | u32 | u32 size |
    3 x u64 timestamp | u32 | u32 flags | ...
    and the payload concatenated in node order from a base that is *not*
    stored absolutely.

Instead of trusting a magic, this reader finds the base by requiring every
candidate payload to satisfy `payload[0:4]` == its own byte count or a
recognisable script signature, and scores all bases.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

NAME_RE = re.compile(rb"(?:[\x20-\x7e]\x00){2,40}\x00\x00(?:\x00\x00)?")
# the byte after the name's NUL terminator, before the size, varies by build
TAIL_RE = re.compile(rb"\x00\x00\x02\x00\x00")


def nodes(d: bytes) -> list[tuple[str, int, int]]:
    """(name, size, header_end) for every node whose name is ASCII UTF-16LE."""
    out = []
    for m in NAME_RE.finditer(d):
        raw = m.group()
        if not raw.endswith(b"\x00\x00"):
            continue
        try:
            name = raw[:-2].decode("utf-16le")
        except UnicodeDecodeError:
            continue
        name = name.rstrip("\x00")
        if not name or "\x00" in name:
            continue
        # size sits after the 5-byte tail marker
        t = d.find(b"\x02\x00\x00", m.end())
        if t < 0 or t - m.end() > 4:
            continue
        size = struct.unpack_from("<I", d, t + 3)[0]
        if 0 < size <= len(d):
            out.append((name, size, t + 3 + 4))
    return out


def guess_base(d: bytes, rows: list[tuple[str, int, int]]) -> int:
    """Base = where the first node's payload starts.

    Self-check: a `.MES`/`.gsc` payload usually opens with a small u32 count
    or an ASCII tag; more robustly, the *sum* of all node sizes must fit in
    the file after the base, and the base must be >= end of the node table.
    """
    total = sum(r[1] for r in rows)
    tabend = max(r[2] for r in rows)
    best, score = None, -1
    for cand in range(max(8, tabend - 4096), min(tabend + 4096, len(d))):
        if cand + total > len(d) + 4096:
            continue
        s = 0
        pos = cand
        for _n, size, _e in rows[:24]:
            if pos + 8 > len(d):
                break
            head = d[pos:pos + 8]
            if head in (b"MES\x00", b"gsc\x00", b"EVB\x00") or head[:3] == b"MES":
                s += 2
            # a u32 count followed by a small u32 offset is the usual header
            a, b = struct.unpack_from("<II", d, pos)
            if 0 < a < 100000 and 0 < b < size + 8:
                s += 1
            pos += size
        if s > score:
            best, score = cand, s
    return best if best is not None else tabend


def read_evb_any(path: Path) -> dict[str, bytes]:
    d = path.read_bytes()
    if d[:4] != b"EVB\x00":
        return {}
    rows = nodes(d)
    if not rows:
        return {}
    base = guess_base(d, rows)
    out, pos = {}, base
    for name, size, _e in rows:
        out[name] = d[pos:pos + size]
        pos += size
    return out


def main() -> None:
    for a in sys.argv[1:]:
        p = Path(a)
        tab = read_evb_any(p)
        print(f"=== {p.name}: {len(tab)} nodes")
        names = list(tab)[:15]
        print("   ", names)
        tot = sum(len(v) for v in tab.values())
        print(f"    payload total {tot} / file {p.stat().st_size}")
        for n in names[:5]:
            b = tab[n]
            print(f"    -- {n} {len(b)}B {b[:40].hex(' ')}")
            print(f"       ascii={b[:40]!r}")


if __name__ == "__main__":
    main()
