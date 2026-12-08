#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Per-scene table of the extracted 025-Island record (read-only).

The record's `part` markers are the extractor's own `SCENE NNN` labels, one per
archive entry that yielded Chinese text.  This prints what each scene actually
contains so the route grouping can be read off the text instead of guessed.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def main() -> int:
    d = json.loads((DATA / "025-Island.json").read_text(encoding="utf-8"))
    recs = d["records"]
    scenes: list[dict] = []
    cur = None
    for r in recs:
        if r["kind"] == "part":
            cur = {"name": r["text"], "recs": [], "speakers": collections.Counter()}
            scenes.append(cur)
            continue
        if cur is None:
            continue
        cur["recs"].append(r)
        if r["speaker"]:
            cur["speakers"][r["speaker"]] += 1

    first = sys.argv[1] if len(sys.argv) > 1 else ""
    last = sys.argv[2] if len(sys.argv) > 2 else ""
    for s in scenes:
        n = s["name"]
        if first and n < first:
            continue
        if last and n > last:
            continue
        body = s["recs"]
        chars = sum(len(r["text"]) for r in body)
        spk = ",".join(f"{k}{v}" for k, v in s["speakers"].most_common(3))
        head = next((r["text"] for r in body if r["text"]), "")
        tail = next((r["text"] for r in reversed(body) if r["text"]), "")
        print(f'{n:10s} {len(body):4d} {chars:6d} {spk[:34]:34s} | {head[:52]}  ||  {tail[:30]}')
    print(f"# scenes={len(scenes)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
