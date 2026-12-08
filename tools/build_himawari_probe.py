#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: what structural markers do 024-Himawari / 025-Island records carry?

Read-only. Prints key sets, kinds, and any per-record metadata that could serve
as a scene / file / route boundary.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def probe(root: str, sample: int = 12) -> None:
    p = DATA / f"{root}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    print("=" * 78)
    print(f"{root}  ({p.stat().st_size:,} bytes)")
    print("top keys:", list(d.keys()))
    for k in ("root", "file", "codec", "engine", "tag", "note"):
        print(f"  {k} = {str(d.get(k))[:300]}")
    print("  stats:", d.get("stats"))
    recs = d["records"]
    print(f"  records={len(recs)}  status={len(d.get('status') or [])}")
    keys = collections.Counter()
    for r in recs:
        keys[tuple(sorted(r))] += 1
    print("  record key-shapes:", dict(keys))
    print("  kinds:", dict(collections.Counter(r.get("kind") for r in recs)))
    speakers = collections.Counter(r.get("speaker") or "" for r in recs)
    print(f"  distinct speakers={len(speakers)}  top:",
          [(k or "<none>", v) for k, v in speakers.most_common(15)])
    chars = sum(len(r.get("text") or "") for r in recs)
    print(f"  chars={chars}")
    print(f"  -- first {sample} --")
    for i, r in enumerate(recs[:sample]):
        print(f"   [{i}] {r.get('kind')} | {r.get('speaker','')} | {r.get('text','')[:80]}")
    print(f"  -- last 6 --")
    for i, r in enumerate(recs[-6:], start=len(recs) - 6):
        print(f"   [{i}] {r.get('kind')} | {r.get('speaker','')} | {r.get('text','')[:80]}")
    st = d.get("status") or []
    if st:
        print("  -- status sample --")
        for r in st[:10]:
            print("   ", r.get("kind"), "|", r.get("text", "")[:100])


if __name__ == "__main__":
    for root in (sys.argv[1:] or ["024-Himawari", "025-Island"]):
        probe(root)
