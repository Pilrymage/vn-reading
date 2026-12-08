#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extra rows: titles the sheet only names as part of a series.

The sheet has one row per entry, but a few entries are really a series
("Funbag Fantasy Series") or were confirmed to need two volumes
(Higanbana 第一夜 + 第二夜, World End Economica EP.01-03). Those extra
volumes are declared here with their own VNDB id and file hint so they flow
through the same grading and download pipeline.
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# synthetic row ids are row*1000+n so they never collide with sheet rows
EXTRA = [
    {
        "row": 52001,
        "en": "Higanbana no Saku Yoru ni - Dai Ni Ya",
        "ja": "彼岸花の咲く夜に 第二夜",
        "vndb": {"id": "v8832", "title": "Higanbana no Saku Yoru ni - Dai Ni Ya",
                 "alttitle": "彼岸花の咲く夜に 第二夜", "confidence": "manual",
                 "note": "用户确认：第二夜也一起下"},
        "must": "第二夜",
    },
    {
        "row": 45001,
        "en": "WORLD END ECONOMiCA EP.01",
        "ja": "WORLD END ECONOMiCA episode.01",
        "vndb": {"id": "v7184", "title": "WORLD END ECONOMiCA", "alttitle": None,
                 "confidence": "manual", "note": "三部曲第一部"},
        "must": "ep01",
    },
    {
        "row": 45002,
        "en": "WORLD END ECONOMiCA EP.02",
        "ja": "WORLD END ECONOMiCA episode.02",
        "vndb": {"id": "v7184", "title": "WORLD END ECONOMiCA", "alttitle": None,
                 "confidence": "manual", "note": "三部曲第二部"},
        "must": "ep02",
    },
    {
        "row": 45003,
        "en": "WORLD END ECONOMiCA EP.03",
        "ja": "WORLD END ECONOMiCA episode.03",
        "vndb": {"id": "v7184", "title": "WORLD END ECONOMiCA", "alttitle": None,
                 "confidence": "manual", "note": "三部曲第三部"},
        "must": "ep03",
    },
    {
        "row": 98001,
        "en": "narcissu",
        "ja": "ナルキッソス",
        "vndb": {"id": "v10", "title": "narcissu", "alttitle": None,
                 "confidence": "manual", "note": "系列首作，与 3rd 分开保留"},
        "must": "ナルキッソス",
        "exclude": "3rd",
    },
    {
        "row": 102001,
        "en": "Kyonyuu Fantasy Gaiden",
        "ja": "巨乳ファンタジー外伝",
        "vndb": {"id": "v6355", "title": "Kyonyuu Fantasy Gaiden",
                 "alttitle": "巨乳ファンタジー外伝", "confidence": "manual",
                 "note": "用户确认按倾向：首作已单列，此处补外伝"},
        "must": "外伝",
        "exclude": "2",
    },
]


def main() -> int:
    path = DATA / "shinnku_graded.json"
    graded = json.loads(path.read_text(encoding="utf-8"))
    have = {r["row"] for r in graded}
    added = 0
    for item in EXTRA:
        if item["row"] in have:
            continue
        graded.append(
            {
                "row": item["row"],
                "en": item["en"],
                "ja": item["ja"],
                "vndb": item["vndb"],
                "matches": [],
                "extra": True,
                "must": item.get("must"),
                "exclude": item.get("exclude"),
            }
        )
        added += 1
    path.write_text(json.dumps(graded, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"added {added} extra rows; total {len(graded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
