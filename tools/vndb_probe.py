#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Targeted VNDB resolution for rows the bulk pass could not pin down."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "data"
API = "https://api.vndb.org/kana/vn"
FIELDS = "id,title,alttitle,aliases,released,rating,votecount,developers.name,platforms"
HEADERS = {"User-Agent": "vn-reading/0.1 (research tooling)"}

# row -> search terms to try (english / romaji / japanese variants)
PROBES: dict[int, list[str]] = {
    27: ["Shiin", "Death Mark", "Spirit Hunter", "NG", "死印"],
    31: ["Tokeijikake no Ley Line", "時計仕掛けのレイライン", "Ley Line"],
    49: ["The Silver Case", "Silver Jiken", "シルバー事件"],
    68: ["11eyes", "11 eyes", "イレブンアイズ"],
    73: ["Ne no Kami", "ネノカミ", "Nenokami"],
    74: ["Zaishuu", "Guilty", "The Sin", "罪囚"],
    80: ["Kira Kira", "キラ☆キラ", "Kirakira"],
    87: ["Angel Beats", "エンジェルビーツ"],
    102: ["Kyonyuu Fantasy", "Funbag Fantasy", "巨乳ファンタジー"],
}


def search(term: str, limit: int = 10) -> list[dict]:
    for attempt in range(4):
        try:
            r = requests.post(
                API,
                json={"filters": ["search", "=", term], "fields": FIELDS, "results": limit},
                headers=HEADERS,
                timeout=45,
            )
            if r.status_code == 200:
                return r.json().get("results", [])
            time.sleep(2 + attempt * 2)
        except requests.RequestException:
            time.sleep(2 + attempt * 2)
    return []


def main() -> int:
    out: dict[int, list[dict]] = {}
    for row, terms in PROBES.items():
        pool: dict[str, dict] = {}
        for term in terms:
            for hit in search(term):
                pool.setdefault(hit["id"], hit)
            time.sleep(0.4)
        items = sorted(pool.values(), key=lambda h: -(h.get("votecount") or 0))
        out[str(row)] = items
        print(f"\n===== row {row}: {terms}")
        for h in items[:10]:
            devs = ",".join(d["name"] for d in (h.get("developers") or []))
            print(
                f"  {h['id']:<7} {h.get('released') or '????':<10} "
                f"v={h.get('votecount'):<5} {h.get('title')}  [{devs}]"
            )
            if h.get("alttitle"):
                print(f"          alt: {h['alttitle']}")
    (DATA / "vndb_probe.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("\nsaved data/vndb_probe.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
