#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Final fixups where the title alone cannot identify the shinnku file.

Some rows are genuinely absent from shinnku (死印, 西暦2236年, ENIGMA:) or are
written with different characters (I/O uses full-width Ｉ／Ｏ; 彼岸花盛开 is the
Simplified Chinese name). These are encoded as explicit, documented picks.
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# row -> (substring that must appear in the raw shinnku filename, why)
PICKS = {
    44: ["Ｉ／Ｏ", "ROMAN: 全角 Ｉ／Ｏ，标题 i/o 无法匹配"],
    52: ["彼岸花盛开之夜 第一夜", "简体译名，非日文彼岸花の咲く夜に"],
    49: ["シルバー事件", "The Silver Case = シルバー事件"],
    55: ["西暦2236", "Seireki 2236-nen"],
    27: ["死印", "Shiin = 死印"],
    56: ["ENIGMA", "ENIGMA:"],
}


def norm(text: str) -> str:
    import html
    import re
    import unicodedata

    t = unicodedata.normalize("NFKC", html.unescape(text or ""))
    return re.sub(r"[^0-9A-Za-z\u3040-\u30ff\u4e00-\u9fff]+", "", t).lower()


def main() -> int:
    graded = json.loads((DATA / "shinnku_graded.json").read_text(encoding="utf-8"))
    raw = {r["row"]: r for r in json.loads((DATA / "shinnku_hits.json").read_text(encoding="utf-8"))}
    fixed = 0
    for rec in graded:
        row = rec["row"]
        if row not in PICKS:
            continue
        needle, why = PICKS[row]
        hits = raw[row]["hits"]
        chosen = [h for h in hits if needle.lower() in h["filename"].lower()]
        if not chosen:
            print(f"row{row}: still nothing for {needle!r}")
            continue
        entries = []
        for h in chosen:
            entries.append(
                {
                    "tier": "manual",
                    "key": needle,
                    "kind": "manual",
                    "cleaned": h["filename"].rsplit(".", 1)[0],
                    "variant": False,
                    "junk": h["filename"].endswith((".txt", ".md")),
                    "bytes": h.get("bytes"),
                    "size": h.get("size"),
                    "tag": h.get("tag"),
                    "href": h["href"],
                    "filename": h["filename"],
                    "relpath": h["relpath"],
                    "download": h.get("download"),
                    "reason": why,
                }
            )
        rec["matches"] = entries + rec["matches"]
        fixed += 1
        print(f"row{row} fixed: {entries[0]['cleaned'][:60]}")
    (DATA / "shinnku_graded.json").write_text(json.dumps(graded, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"fixed {fixed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
