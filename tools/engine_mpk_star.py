#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""propeller / "RIO" engine MPK archive reader  (076-Pygmalion of Overlapping Shadows)

Layout (reverse engineered, verified on Scenario.mpk / System.mpk / cm.mpk):

    +0x00  u32   table_off      absolute offset of the file-name table
    +0x04  u32   count          number of entries
    +0x08  ..    payload        raw file bodies, back to back
    table_off + i*40:
                    +0x00 char[32]  name, NUL padded, every byte XOR 0x58
                                    (paths look like "\\Scenario\\01game.msc";
                                     the leading 0x5C is stored as 0x04)
                    +0x20 u32       absolute payload offset   (XOR 0x58 per byte)
                    +0x24 u32       payload size              (XOR 0x58 per byte)

    EOF == table_off + count*40  (checked on all three archives)

The 0x58 ("X") mask is what makes an archive look like it is padded with the
letter X, and it is why the raw magics "differ per file": byte 0 of the first
payload is an ordinary data byte, xor'd differently depending on content.
The *payload itself is NOT encrypted* - BMP ("BM"), Ogg ("OggS") and script
headers come out verbatim.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

MASK = 0x58
REC = 40


@dataclass
class Entry:
    name: str
    offset: int
    size: int


def _unmask(b: bytes) -> bytes:
    return bytes(x ^ MASK for x in b)


def read_mpk(path: str | Path) -> tuple[bytes, list[Entry]]:
    """Return (payload_blob, entries).  `offset` is absolute in the file."""
    raw = Path(path).read_bytes()
    table_off, count = struct.unpack_from("<II", raw, 0)
    if table_off + count * REC != len(raw):
        raise ValueError(
            f"{path}: table 0x{table_off:x}+{count}*40 != size {len(raw)}")
    entries: list[Entry] = []
    for i in range(count):
        rec = raw[table_off + i * REC: table_off + (i + 1) * REC]
        name = _unmask(rec[:32]).split(b"\0")[0].decode("cp932", "replace")
        off, size = struct.unpack("<II", _unmask(rec[32:40]))
        entries.append(Entry(name, off, size))
    return raw, entries


def extract(path: str | Path, outdir: str | Path, only: str = "",
            verbose: bool = True) -> list[Entry]:
    raw, entries = read_mpk(path)
    outdir = Path(outdir)
    keep = [e for e in entries if only in e.name]
    if verbose:
        print(f"{Path(path).name}: {len(entries)} entries, {len(keep)} kept")
    for e in keep:
        rel = e.name.lstrip("\\").replace("\\", "/")
        dst = outdir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(raw[e.offset:e.offset + e.size])
    return keep


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        blob, ents = read_mpk(p)
        print(f"== {p}  size={len(blob)}  entries={len(ents)}")
        bad = 0
        prev = -1
        for e in ents:
            if e.offset < prev or e.offset + e.size > 0xFFFFFFFF:
                bad += 1
            prev = e.offset
            print(f"   {e.offset:>10}  {e.size:>8}  {e.name}")
        print(f"   non-monotonic: {bad}")
