#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Find the BGI scenario instruction width by self-consistency.

The decompressed script is (header)(4-byte instruction stream)(cp932 string
table).  The header is not `BurikoCompiledScriptVer1.00` in Kira Kira (2007),
so the only reliable facts are:

* some u32 in the header equals the string-table offset (the candidate whose
  bytes decode as cp932 with kana wins),
* a `push string` instruction must reference a *string start*, and a correct
  walker therefore makes almost every push land exactly on one.

Scoring every candidate layout against "did the address land on a string
start" needs no opcode table at all.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402

CACHE = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "arcwork"
GAME = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")


def script(name: str) -> bytes:
    p = CACHE / "080__data01000.arc"
    if not p.exists():
        p = GAME / "data01000.arc"
    return D.decompress(read_bgi(p)[name])


def strings_in(d: bytes, start: int) -> dict[int, str]:
    out: dict[int, str] = {}
    pos = start
    while pos < len(d):
        end = d.find(b"\x00", pos)
        if end < 0:
            end = len(d)
        raw = d[pos:end]
        if raw:
            try:
                out[pos] = raw.decode("cp932")
            except UnicodeDecodeError:
                out[pos] = raw.decode("cp932", "replace")
        pos = end + 1
    return out


def guess_table(d: bytes) -> int:
    """The string-table offset is one of the first 0x28 u32s; pick the one that
    maximises 'decodes with kana and no replacement chars'."""
    best, best_score = None, -1
    for i in range(0, 0x28, 4):
        cand = struct.unpack_from("<I", d, i)[0]
        if not (0x40 < cand < len(d)):
            continue
        s = strings_in(d, cand)
        kana = sum(1 for v in list(s.values())[:80]
                   if any("\u3040" <= c <= "\u30ff" for c in v))
        junk = sum(1 for v in list(s.values())[:80] if "\ufffd" in v)
        score = kana * 3 - junk
        if score > best_score:
            best, best_score = cand, score
    return best or 0


def walk(d: bytes, hs: int, tbl: int, push_len: int, msg_len: int,
         push_op: int = 0x03, msg_op: int = 0x140) -> tuple[int, int, list[int]]:
    """Return (pushes, aligned, addresses) for one instruction layout."""
    addrs = []
    i = hs
    aligned = 0
    while i + 6 <= tbl:
        op = struct.unpack_from("<H", d, i)[0]
        if op == push_op:
            a = struct.unpack_from("<I", d, i + push_len - 4)[0]
            addrs.append(a)
            i += push_len
            continue
        if op == msg_op:
            i += msg_len
            continue
        i += 4
    starts = set(strings_in(d, tbl))
    for a in addrs:
        if hs + a in starts:
            aligned += 1
    return len(addrs), aligned, addrs


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "1010"
    d = script(name)
    hs = D.header_size(d)
    tbl = guess_table(d)
    print(f"{name}: size={len(d)} header_size=0x{hs:x} table=0x{tbl:x}")
    print("   header u32s:", [struct.unpack_from('<I', d, i)[0] for i in range(0, 0x28, 4)])
    print(f"   strings at table: {len(strings_in(d, tbl))}")
    for push_len in (3, 4, 5, 6, 7, 8):
        for msg_len in (2, 4):
            n, ok, addrs = walk(d, hs, tbl, push_len, msg_len)
            print(f"   push={push_len} msg={msg_len}: pushes={n} aligned={ok} "
                  f"first={[hex(a) for a in addrs[:4]]}")
    print("   code head:", d[hs:hs + 64].hex(" "))


if __name__ == "__main__":
    main()
