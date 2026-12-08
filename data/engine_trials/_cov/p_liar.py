#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe: Liar-soft .xfl / .gsc — how many scripts actually carry prose.

The book build emits one `part` per .gsc that produced records, so "part count"
already equals "scripts with text".  The question a coverage audit has to answer
is whether the scripts that produced nothing were *empty* or *lost*.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import engine_liarsoft as L  # noqa: E402

E = Path(r"F:\Galgame\_extract")

JOBS = {
    "039-Sekien no Inganock": [E / "039-Sekien no Inganock" / "scr.xfl"],
    "040-Ourai no Gahkthun": [E / "040-Ourai no Gahkthun" / "黄雷的伽克苏恩" / "scr.xfl"],
    "043-Forest": [E / "043-Forest" / "scr.xfl"],
    "042-Cannonball": sorted((E / "042-Cannonball" / "scr").glob("*.gsc")),
}

only = sys.argv[1:] or list(JOBS)

for book in only:
    print(f"#### {book}")
    total = with_text = 0
    chars = 0
    empties = []
    for path in JOBS[book]:
        if path.suffix.lower() == ".xfl":
            try:
                members = L.read_xfl(path)
            except Exception as exc:  # noqa: BLE001
                print("   xfl error", exc)
                continue
            items = [(n, b) for n, b in members.items() if n.lower().endswith(".gsc")]
        else:
            items = [(path.name, path.read_bytes())]
        codec = L.detect_codec(b"".join(b for _n, b in items)) if items else "cp932"
        for name, blob in items:
            total += 1
            recs = L.gsc_records(blob, codec, name)
            if recs:
                with_text += 1
                chars += sum(len(r["text"]) for r in recs if r.get("text"))
            else:
                empties.append((name, len(blob)))
    print(f"   scripts={total} with_text={with_text} coverage={with_text / max(total, 1):.3f} chars={chars}")
    print(f"   empty={len(empties)} sample={empties[:8]}")
