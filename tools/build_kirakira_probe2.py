#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #2: BGI script inventory + code-section identifiers.

Looks for ASCII/CP932 identifiers in the *code* half of every 080 script,
because BGI builds keep function/label names in the bytecode header area and
those names are the only in-file evidence of route intent.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402

GAME = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")
ARC = GAME / "data01000.arc"

ASCII_RUN = re.compile(rb"[\x20-\x7e]{4,}")
CP932_RUN = re.compile(rb"(?:[\x81-\x9f\xe0-\xef][\x40-\xfc]|[\x20-\x7e]){3,}")


def main() -> None:
    tab = read_bgi(ARC)
    names = sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n))
    print(f"data01000.arc: {len(tab)} entries")
    print("names:", names)
    print()
    for name in names:
        raw = tab[name]
        try:
            d = D.decompress(raw)
        except D.DscError as e:
            print(f"  {name}: dsc error {e}")
            continue
        tbl = T.table_offset(d)
        code = d[:tbl] if tbl else d
        ids = []
        for m in ASCII_RUN.finditer(code):
            s = m.group().decode("ascii", "replace")
            if re.search(r"[A-Za-z]", s) and not re.fullmatch(r"[\d.]+", s):
                ids.append(s)
        jp = []
        for m in CP932_RUN.finditer(code):
            try:
                s = m.group().decode("cp932")
            except UnicodeDecodeError:
                continue
            if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s) and len(s) >= 2:
                jp.append(s)
        print(f"=== {name}  raw={len(raw)} dec={len(d)} tbl=0x{tbl:x} "
              f"code={len(code)}  ascii_ids={len(ids)} jp_runs={len(jp)}")
        if ids:
            print("    ascii:", ids[:40])
        if jp:
            print("    jp   :", jp[:30])
        print("    head :", d[:48].hex(" "))


if __name__ == "__main__":
    main()
