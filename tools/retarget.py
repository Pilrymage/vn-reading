#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Replace a plan entry with a better source archive.

Two sheet rows can point at one archive when a release bundles several games
(`月姫 -歌月十夜-.rar` holds only 歌月十夜). This tool swaps in a standalone
archive for one of those rows, re-resolving the landing page to a direct URL
and verifying it before writing the plan back.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shinnku_resolve import landing  # noqa: E402
from shinnku_search import fetch, parse  # noqa: E402
from verify_plan import probe  # noqa: E402

# row -> (exact shinnku filename to use)
TARGETS = {
    59: "[001229][TYPE-MOON] 月姬 v1.6.rar",
}


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    by_row = {p["row"]: p for p in plan}
    changed = 0
    for row, filename in TARGETS.items():
        item = by_row.get(row)
        if not item:
            print(f"row{row}: not in plan, skipping")
            continue
        hits = parse(fetch("月姬"))
        hit = next((h for h in hits if h["filename"] == filename), None)
        if not hit:
            # the archive may sit under a different search term
            for term in ("月姫", "Tsukihime"):
                hits = parse(fetch(term))
                hit = next((h for h in hits if h["filename"] == filename), None)
                if hit:
                    break
        if not hit:
            print(f"row{row}: {filename!r} not found in search results")
            continue
        got = landing(hit["href"])
        if not got.get("ok"):
            print(f"row{row}: landing page gave no download URL")
            continue
        new = {
            **item,
            "file": hit["filename"],
            "size": hit["size"],
            "bytes": hit.get("bytes"),
            "tag": hit["tag"],
            "landing": "https://www.shinnku.com" + hit["href"],
            "download": got["download"],
        }
        verified = probe(new)
        new["verified"] = verified.get("verified")
        if not (new["verified"] or {}).get("ok"):
            print(f"row{row}: verification failed {new['verified']}")
            continue
        by_row[row] = new
        changed += 1
        print(f"row{row} -> {hit['filename']}")
        print(f"   {hit['size']} [{hit['tag']}]  verified={new['verified']}")
    # write back through the ORIGINAL list, not the dict copy
    plan[:] = [by_row.get(item["row"], item) for item in plan]
    (DATA / "download_plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"\nupdated {changed} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
