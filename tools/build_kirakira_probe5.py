#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #5: can the flat 080 record be split back into its scripts?

Re-runs `extract_arc_bgi.build()` per script (same code path, same order) and
compares the resulting record stream with the flat record's body, one to one.
If they match, every existing record can be attributed to a script name, and a
tree can be built by *moving* records -- no text is regenerated.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from extract_arc_bgi import GAME, ROOT, clean, is_label  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records" / f"{ROOT}.json"
ARC = GAME / "data01000.arc"

QUOTE_START = re.compile(r"^[\u300c\u300e\uff08(]")
HAN_CHAR = re.compile(r"^[\u4e00-\u9fff]$")
PUNCT = re.compile(r"[、。！？…‥「」『』（）\u3000]")
HEROINES = ["きらり", "千絵", "舞", "紗理奈", "美雪", "智", "村上", "殿谷", "八木原",
            "樫原", "美佳", "屋代", "恩田"]


def script_records(d: bytes) -> list[dict]:
    """Same loop as extract_arc_bgi.build(), for one decompressed script."""
    tbl = T.table_offset(d)
    if not tbl:
        return []
    strings = T.split_table(d, tbl)
    lines = T.references(d, tbl, strings)
    out: list[dict] = []
    prose = [s for s in lines if not is_label(s.strip())]
    i = 0
    while i < len(prose):
        cur = prose[i].strip()
        nxt = prose[i + 1].strip() if i + 1 < len(prose) else ""
        bare = (1 <= len(cur) <= 12 and not PUNCT.search(cur)
                and not (len(cur) == 1 and not HAN_CHAR.match(cur)))
        if bare and QUOTE_START.match(nxt):
            out.append({"kind": "speech", "speaker": clean(cur), "text": clean(nxt)})
            i += 2
            continue
        if bare:
            i += 1
            continue
        kind = "speech" if QUOTE_START.match(cur) else "narration"
        out.append({"kind": kind, "speaker": "", "text": clean(cur)})
        i += 1
    return out


def main() -> None:
    flat = json.loads(REC.read_text(encoding="utf-8"))["records"]
    body = [r for r in flat if r["kind"] not in ("part", "section")]
    print(f"flat body records: {len(body)}  chars={sum(len(r['text']) for r in body)}")

    tab = read_bgi(ARC)
    names = sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n))
    per: dict[str, list[dict]] = {}
    stream: list[dict] = []
    for name in names:
        try:
            d = D.decompress(tab[name])
        except D.DscError:
            continue
        rs = script_records(d)
        per[name] = rs
        stream.extend(rs)
    print(f"re-extracted records: {len(stream)}  "
          f"chars={sum(len(r['text']) for r in stream)}")
    ok = len(stream) == len(body)
    print(f"same length: {ok}")
    if ok:
        diffs = [(i, a, b) for i, (a, b) in enumerate(zip(stream, body))
                 if a["text"] != b["text"] or a["kind"] != b["kind"]
                 or a.get("speaker", "") != b.get("speaker", "")]
        print(f"diff records: {len(diffs)}")
        for i, a, b in diffs[:5]:
            print("  ", i, a["kind"], a["speaker"], a["text"][:40])
            print("     vs", b["kind"], b["speaker"], b["text"][:40])
    # name census per script family
    print("\n--- heroine mentions (prose only) per family")
    fam: dict[str, Counter] = {}
    for name, rs in per.items():
        if re.match(r"^[a-z]", name):
            f = name.rstrip("0123456789").rstrip("_") or name
        else:
            f = name[:1]
        c = fam.setdefault(f, Counter())
        for r in rs:
            for h in HEROINES:
                if h in r["text"]:
                    c[h] += 1
    for f in sorted(fam):
        print(f"  {f:12} n={sum(1 for n in per if n.startswith(f)):3} "
              f"{dict(fam[f].most_common(8))}")


if __name__ == "__main__":
    main()
