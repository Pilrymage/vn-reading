#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""080-Kira Kira: text out of BGI scenario scripts via string references.

The instruction stream of this 2007 build is not the documented
`BurikoCompiledScriptVer1.00` layout (no magic, u32 opcodes of unknown width),
so instead of guessing widths the extractor uses the property that *only* real
references matter:

* the string table is the trailing NUL-separated cp932 blob; its offset is the
  header u32 that maximises "decodes with kana" (verified: 0x4d3c for 1010,
  starting with `1010.bss / bss.h / 1010 / bgm_150`, then the prose),
* a dialogue reference is the byte pattern `03 00 00 00` + u32 address where
  the address is a *string start* and the string reads as prose.

Scanning (not walking) keeps the story order, because the code references the
strings in the order they are shown, and it cannot get permanently desynced by
an opcode width this build does not document.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402

KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u4e00-\u9fff]")
# strings that are engine identifiers rather than prose
JUNK = re.compile(r"^[\w.\-]+\.(bss|h|cpp|dat|bin)$|^bgm_\d+$|^se_?\d+$|^[\w]+\.bss$")


def table_offset(d: bytes) -> int:
    """Header u32 that best explains a trailing cp932 prose table."""
    best, best_score = 0, -1
    for i in range(0, min(0x40, len(d)), 4):
        cand = struct.unpack_from("<I", d, i)[0]
        if not (0x40 < cand < len(d) - 32):
            continue
        tail = d[cand:]
        if len(tail) < 64:
            continue
        try:
            s = tail.decode("cp932")
        except UnicodeDecodeError:
            s = tail.decode("cp932", "replace")
        kana = len(KANA.findall(s))
        bad = s.count("\ufffd")
        if kana and bad == 0:
            score = kana + len(HAN.findall(s)) // 4
            if score > best_score:
                best, best_score = cand, score
    return best


def split_table(d: bytes, start: int) -> dict[int, str]:
    out: dict[int, str] = {}
    pos = start
    while pos < len(d):
        end = d.find(b"\x00", pos)
        if end < 0:
            end = len(d)
        if end > pos:
            try:
                out[pos] = d[pos:end].decode("cp932")
            except UnicodeDecodeError:
                pass
        pos = end + 1
    return out


def is_prose(s: str) -> bool:
    s = s.strip("\u3000 \t\r\n")
    if len(s) < 2 or JUNK.match(s):
        return False
    kana, han = len(KANA.findall(s)), len(HAN.findall(s))
    return kana + han >= 1


def references(d: bytes, tbl: int, strings: dict[int, str]) -> list[str]:
    """Prose strings in the order the code refers to them.

    Repeats are kept: the engine re-pushes a speaker name before every line it
    speaks, so dropping an address after its first use (`seen`) is what loses
    ~96% of the speaker attribution.  Only an *immediately* repeated address is
    collapsed, which is the one thing a byte scan can emit spuriously.
    """
    out: list[str] = []
    last: int | None = None
    for m in re.finditer(rb"\x03\x00\x00\x00", d[:tbl]):
        o = m.end()
        if o + 4 > tbl:
            continue
        addr = struct.unpack_from("<I", d, o)[0]
        if addr not in strings or addr == last:
            continue
        last = addr
        s = strings[addr]
        if is_prose(s):
            out.append(s)
    return out


def script_lines(d: bytes) -> list[str]:
    tbl = table_offset(d)
    if not tbl:
        return []
    strings = split_table(d, tbl)
    return references(d, tbl, strings)


def main() -> None:
    from engine_arc_bgi import read_bgi

    arc = Path(sys.argv[1])
    tab = read_bgi(arc)
    names = sys.argv[2:] or list(tab)[:2]
    for name in names:
        d = D.decompress(tab[name])
        tbl = table_offset(d)
        lines = script_lines(d)
        print(f"=== {name} {len(d)}B table=0x{tbl:x} lines={len(lines)}")
        for s in lines[:14]:
            print("   ", s[:70])


if __name__ == "__main__":
    main()
