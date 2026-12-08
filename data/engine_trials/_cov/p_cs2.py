#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe: CatSystem2 .int / KIF index entries vs extracted records.

For each archive we print: KIF entry count, .cst count, how many .cst decode to
a non-empty CatScene, and the summed text characters of the whole archive.  That
is the "authoritative count" side of the coverage table.
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[3] / "tools"
sys.path.insert(0, str(TOOLS))

import extract_cs2 as C  # noqa: E402

BOOKS = {
    "024-Himawari": [
        r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update02.int",
        r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update00.int",
        r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update01.int",
        r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\scene.int",
    ],
    "025-Island": [
        r"F:\Galgame\_extract\025-Island\ISLAND\cnscene.int",
        r"F:\Galgame\_extract\025-Island\ISLAND\scene.int",
    ],
}


def probe(path: Path) -> None:
    print(f"== {path.name}  {path.stat().st_size:,} B")
    try:
        raw, ents = C.read_kif(path)
    except Exception as exc:  # noqa: BLE001
        print(f"   KIF read failed: {exc}")
        return
    enc = C.is_encrypted(ents)
    ext = collections.Counter(
        e["name"].split(b".")[-1].decode("latin1").lower() for e in ents if b"." in e["name"]
    )
    cst = [e for e in ents if e["name"].lower().endswith(b".cst")]
    print(f"   entries={len(ents)} encrypted={enc} ext={ext.most_common(6)} cst={len(cst)}")
    if enc or not cst:
        return
    empty = 0
    chars = 0
    recs_total = 0
    names = []
    for e in cst:
        try:
            recs, _enc2, _n = C.scene_records(raw, e)
        except Exception:  # noqa: BLE001
            empty += 1
            continue
        if not recs:
            empty += 1
            names.append(e["name"].decode("cp932", "replace"))
            continue
        recs_total += len(recs)
        chars += sum(len(r["text"]) for r in recs)
    print(f"   cst_decoded={len(cst) - empty} cst_empty={empty} records={recs_total} chars={chars}")
    if names:
        print(f"   empty_names={names[:12]}{' ...' if len(names) > 12 else ''}")


for book, paths in BOOKS.items():
    print(f"#### {book}")
    for p in paths:
        pp = Path(p)
        if pp.exists():
            probe(pp)
        else:
            print(f"== missing {p}")
