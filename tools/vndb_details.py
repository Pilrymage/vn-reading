#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fetch full VNDB records for every resolved id and cache them.

Resumable: everything already in data/vndb_details.json is skipped, and the
cache is written after each id so a killed run loses at most one request.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from vndb import vn_by_id

DATA = Path(__file__).resolve().parent.parent / "data"
FIELDS = (
    "id,title,alttitle,aliases,released,rating,votecount,developers.name,"
    "platforms,length_minutes,tags.name,image.url"
)


def main() -> int:
    resolved = json.loads((DATA / "vndb_resolved.json").read_text(encoding="utf-8"))
    cache_path = DATA / "vndb_details.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    wanted = []
    for rec in resolved:
        vid = (rec.get("vndb") or {}).get("id")
        if vid and vid not in cache and vid not in wanted:
            wanted.append(vid)
    print(f"need {len(wanted)} vn details (cached {len(cache)})", flush=True)
    for i, vid in enumerate(wanted, 1):
        got = vn_by_id(vid, fields=FIELDS)
        if not got:
            print(f"  [fail] {vid}", flush=True)
            continue
        cache[vid] = got
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  [{i}/{len(wanted)}] {vid} {got.get('title')}", flush=True)
    print(f"done, cache={len(cache)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
