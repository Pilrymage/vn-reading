#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #3: per-script inventory for 080 (records, first lines, ids).

Prints, for every entry of data01000.arc: decompressed size, prose-line count,
the first/last prose lines, and any ASCII identifiers in the code area.
Also greps the decompressed bytecode for flag-ish identifiers so the route
switch conditions can be read out instead of guessed.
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
ASCII_RUN = re.compile(rb"[\x20-\x7e]{3,}")
FLAGISH = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")


def prose(d: bytes) -> list[str]:
    tbl = T.table_offset(d)
    if not tbl:
        return []
    strings = T.split_table(d, tbl)
    return T.references(d, tbl, strings)


def main() -> None:
    tab = read_bgi(ARC)
    names = sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n))
    total = 0
    for name in names:
        try:
            d = D.decompress(tab[name])
        except D.DscError:
            print(f"{name}: DSC FAIL")
            continue
        tbl = T.table_offset(d)
        lines = prose(d)
        total += sum(len(x) for x in lines)
        # identifiers anywhere in the file (code + table)
        ids = sorted({m.group().decode("ascii", "ignore")
                      for m in ASCII_RUN.finditer(d[:tbl] if tbl else d)})
        ids = [i for i in ids if FLAGISH.fullmatch(i)]
        print(f"=== {name:14} dec={len(d):7} tbl={tbl:#07x} prose={len(lines):4} "
              f"chars={sum(len(x) for x in lines):6}")
        if lines:
            print(f"    first: {lines[0][:60]}")
            print(f"    last : {lines[-1][:60]}")
        if ids:
            print(f"    ids  : {ids[:24]}")
    print(f"TOTAL prose chars = {total}")


if __name__ == "__main__":
    main()
