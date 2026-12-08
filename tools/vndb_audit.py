#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Audit pass: for each questionable row, list the VNDB entries that could be
what the sheet's short English name actually means.

The sheet uses community short names ("Dies Irae", "Killer Queen", "Narcissu"),
which frequently cover a whole series. This tool prints the real candidates
side by side so a human can pick, instead of trusting one fuzzy match.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vndb import vn_search  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
FIELDS = "id,title,alttitle,released,votecount,developers.name"

QUERIES = {
    21: ["CHAOS;HEAD", "CHAOS;HEAD Noah"],
    25: ["ISLAND"],
    27: ["Shiin", "Death Mark", "Shikabane"],
    31: ["Tokeijikake no Ley Line"],
    35: ["Ryuusei World Actor"],
    36: ["ROBOTICS;NOTES", "ROBOTICS;NOTES Elite", "ROBOTICS;NOTES DaSH"],
    44: ["I/O", "I/O revision II"],
    45: ["WORLD END ECONOMiCA"],
    49: ["Silver Jiken"],
    51: ["Rose Guns Days"],
    52: ["Higanbana no Saku Yoru ni"],
    54: ["Killer Queen", "Secret Game"],
    57: ["Dies irae", "Dies irae Amantes amentes"],
    62: ["Dengeki Stryker"],
    69: ["9-nine-"],
    73: ["Ne no Kami"],
    74: ["Guilty The SiN", "Zaishuu"],
    89: ["Boku ga Tenshi ni Natta Wake", "Boku wa Tenshi Janai yo"],
    91: ["Summer Pockets", "Summer Pockets REFLECTION BLUE"],
    98: ["narcissu"],
    102: ["Kyonyuu Fantasy"],
    108: ["Crescendo"],
}


def main() -> int:
    out: dict[str, list[dict]] = {}
    for row, terms in QUERIES.items():
        pool: dict[str, dict] = {}
        for term in terms:
            for hit in vn_search(term, fields=FIELDS, results=20):
                pool.setdefault(hit["id"], hit)
        items = sorted(pool.values(), key=lambda h: h.get("released") or "")
        out[str(row)] = [
            {
                "id": h["id"],
                "title": h.get("title"),
                "alttitle": h.get("alttitle"),
                "released": h.get("released"),
                "votecount": h.get("votecount"),
                "developers": [d["name"] for d in (h.get("developers") or [])],
            }
            for h in items
        ]
        print(f"\n===== row {row}   queries={terms}")
        for h in items:
            devs = ",".join(d["name"] for d in (h.get("developers") or []))
            print(
                f"  {h['id']:<7} {str(h.get('released'))[:10]:<10} "
                f"{str(h.get('votecount')):>5}  {str(h.get('title'))[:52]:<52} "
                f"| {str(h.get('alttitle'))[:30]:<30} [{devs}]"
            )
    (DATA / "vndb_audit.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
