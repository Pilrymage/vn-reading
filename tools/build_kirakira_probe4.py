#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #4: 080 main-script call lists + opening lines of each block.

`main` / `amain` / `bmain` / `cmain` / `dmain` have no prose but keep the
script names they call in their string table, in reference order -- that is
the game's own chapter list.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402

GAME = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")
ARC = GAME / "data01000.arc"

SENT = re.compile(r"[。！？…」]")


def table_strings(d: bytes) -> list[str]:
    """Every string of the script's table, in file order."""
    tbl = T.table_offset(d)
    if not tbl:
        # no prose table: dump NUL-terminated printable runs from 0x10 on
        out = []
        pos = 0x10
        while pos < len(d):
            e = d.find(b"\x00", pos)
            if e < 0:
                break
            raw = d[pos:e]
            if raw and all(0x20 <= b < 0x7f for b in raw):
                out.append(raw.decode("ascii"))
            pos = e + 1
        return out
    return list(T.split_table(d, tbl).values())


def main() -> None:
    tab = read_bgi(ARC)
    which = sys.argv[1:] or ["main", "amain", "bmain", "cmain", "dmain"]
    for name in which:
        if name not in tab:
            print(f"!! {name} not in arc")
            continue
        d = D.decompress(tab[name])
        ss = table_strings(d)
        print(f"=== {name}  dec={len(d)}  strings={len(ss)}")
        print("   ", ss)
        print()
    if sys.argv[1:]:
        return
    # openings of the first script of each family
    for name in ["1010", "2010", "3010", "9020", "a010", "a410", "b010", "c010", "e010"]:
        d = D.decompress(tab[name])
        tbl = T.table_offset(d)
        strings = T.split_table(d, tbl)
        lines = T.references(d, tbl, strings)
        print(f"--- {name}: {len(lines)} lines")
        for s in lines[:6]:
            print("     ", s[:78])
        print("      ...")
        for s in lines[-3:]:
            print("     ", s[:78])


if __name__ == "__main__":
    main()
