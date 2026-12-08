#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the final, reviewable download plan.

For every row it picks the best shinnku candidate, resolves the landing page to
a direct mirror URL, and prints one line per game with size and 生肉/熟肉 tag.
Nothing is downloaded here: the plan is a JSON file plus a TSV for eyeballing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shinnku_resolve import landing  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"


TAG_RANK = {"熟肉": 0, "生肉": 1, "手机": 3}

# when the chosen VNDB entry IS a re-release, the base release must not win
EDITION_MARK = {
    "v22505": ["noah"],
    "v1099": ["secret game"],
    "v1542": ["3rd"],
    "v29": [],           # base game plus Full Voice both acceptable
    "v10804": [],
}


def prefer_edition(rec: dict, pool: list[dict]) -> list[dict]:
    vid = (rec.get("vndb") or {}).get("id")
    marks = EDITION_MARK.get(vid or "")
    if not marks:
        return pool
    keep = [m for m in pool if any(k in m["filename"].lower() for k in marks)]
    return keep or pool


def pick(rec: dict) -> dict | None:
    """Pick the closest match, not the biggest file.

    Order of preference:
      1. exact title match (equal) over a longer variant such as "ISLAND DIARY"
      2. no sequel/edition markers in the leftover text
      3. PC build over phone (ONS) build
      4. 熟肉 over 生肉
      5. shortest cleaned name (the base game, not `... 初回版 特典同梱`)
      6. largest file
    """
    good = [m for m in rec["matches"] if not m["junk"]]
    if not good:
        return None
    pc = [m for m in good if (m.get("tag") or "") != "手机"]
    pool = pc or good
    clean = [m for m in pool if not m["variant"]] or pool
    clean = prefer_edition(rec, clean)
    tier_rank = {"equal": 0, "prefix": 1, "dominant": 2, "weak": 3, "manual": 0}
    best_tier = min(tier_rank.get(m["tier"], 9) for m in clean)
    same_tier = [m for m in clean if tier_rank.get(m["tier"], 9) == best_tier]
    best_tag = min(TAG_RANK.get(m.get("tag") or "", 2) for m in same_tier)
    cands = [m for m in same_tier if TAG_RANK.get(m.get("tag") or "", 2) == best_tag]
    return sorted(cands, key=lambda m: (len(m["cleaned"]), -(m.get("bytes") or 0)))[0]


def main() -> int:
    graded = json.loads((DATA / "shinnku_graded.json").read_text(encoding="utf-8"))
    plan, missing = [], []
    for rec in graded:
        chosen = pick(rec)
        if not chosen:
            missing.append(rec)
            continue
        if not chosen.get("download"):
            got = landing(chosen["href"])
            chosen.update(got)
        plan.append(
            {
                "row": rec["row"],
                "title_en": rec["en"],
                "title_ja": rec["ja"],
                "vndb": (rec["vndb"] or {}).get("id"),
                "vndb_title": (rec["vndb"] or {}).get("title"),
                "file": chosen["filename"],
                "size": chosen["size"],
                "bytes": chosen["bytes"],
                "tag": chosen["tag"],
                "landing": "https://www.shinnku.com" + chosen["href"],
                "download": chosen.get("download"),
                "alternates": [
                    {"file": m["filename"], "size": m["size"], "tag": m["tag"]}
                    for m in rec["matches"][1:4]
                    if m is not chosen
                ],
            }
        )
        print(
            f"row{rec['row']:>3} {rec['en'][:22]:<22} {chosen['size'] or '?':>9} "
            f"{chosen['tag'] or '':<4} {'OK' if chosen.get('download') else 'NO-URL'} "
            f"{chosen['cleaned'][:48]}",
            flush=True,
        )
    (DATA / "download_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    with (DATA / "download_plan.tsv").open("w", encoding="utf-8-sig", newline="") as fh:
        fh.write("row\tvndb\ttitle\tsize\ttag\tfile\tdownload\n")
        for p in plan:
            fh.write(
                f"{p['row']}\t{p['vndb']}\t{p['title_en']}\t{p['size']}\t{p['tag']}\t"
                f"{p['file']}\t{p['download'] or ''}\n"
            )
    ok = [p for p in plan if p["download"]]
    total = sum(p["bytes"] or 0 for p in ok)
    print(f"\nplanned={len(plan)} with_url={len(ok)} missing={len(missing)} total={total/1024**3:.1f} GiB")
    for m in missing:
        print(f"  MISSING row{m['row']:>3} {m['en']!r} / {m['ja']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
