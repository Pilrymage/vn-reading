#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Second-pass search for rows that produced no clean shinnku match.

Uses extra query shapes: romaji rebuild, developer name, and the VNDB title
with punctuation stripped. Results are merged into the same hit pool.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shinnku_search import fetch, parse  # noqa: E402

EXTRA = {
    27: ["死印", "Death Mark", "Shiin"],
    32: ["ゾンビのあふれた世界で俺だけが襲われない", "Zombie"],
    33: ["キコニアのなく頃に", "Ciconia"],
    35: ["流星ワールドアクター", "Ryuusei World Actor"],
    44: ["I/O revision", "I/O revisionII", "アイオー"],
    49: ["シルバー事件", "Silver Jiken", "The Silver Case"],
    52: ["彼岸花の咲く夜に", "彼岸花盛开之夜", "Higanbana"],
    55: ["西暦2236年", "Seireki 2236"],
    56: ["ENIGMA", "エニグマ"],
    60: ["歌月十夜", "Kagetsu Tooya", "Kagetsu Tohya"],
    62: ["超電激ストライカー", "Dengeki Stryker"],
    65: ["コミュ", "Comyu", "黒い竜と優しい王国"],
    76: ["願いの欠片と白銀の契約者", "Negai no Kakera"],
    89: ["僕が天使になった理由", "Boku ga Tenshi ni Natta Wake", "130cm"],
    95: ["セヴンデイズ", "Seven Days Anata to Sugosu"],
    52001: ["彼岸花の咲く夜に 第二夜", "彼岸花盛开之夜 第二夜"],
    45001: ["WORLD END ECONOMiCA EP.01", "World end Economica01"],
    45002: ["WORLD END ECONOMiCA EP.02", "World end Economica ep 2"],
    45003: ["WORLD END ECONOMiCA EP.03", "World end Economica03"],
    98001: ["ナルキッソス", "narcissu"],
    102001: ["巨乳ファンタジー外伝", "Kyonyuu Fantasy Gaiden"],
}

# rows whose candidates must be filtered after grading
FILTERS = {
    52001: {"must": "第二夜"},
    45001: {"must": "ep01"},
    45002: {"must": "ep02"},
    45003: {"must": "ep03"},
    98001: {"must": "ナルキッソス", "exclude": "3rd"},
    102001: {"must": "外伝", "exclude": "2"},
}


def main() -> int:
    path = DATA / "shinnku_hits.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for rec in data:
        extra = EXTRA.get(rec["row"])
        if not extra:
            continue
        seen = {h["href"] for h in rec["hits"]}
        added = 0
        for term in extra:
            page = fetch(term)
            for hit in parse(page):
                if hit["href"] in seen:
                    continue
                seen.add(hit["href"])
                rec["hits"].append(hit)
                added += 1
            time.sleep(0.6)
        print(f"row{rec['row']:>6} +{added} hits (total {len(rec['hits'])})", flush=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
