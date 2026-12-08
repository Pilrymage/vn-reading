#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Match every unfinished galgame from the sheet against VNDB.

Output: data/vndb_matches.json — one record per sheet row with ranked candidates
so the mapping can be reviewed instead of trusted blindly.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "data"
API = "https://api.vndb.org/kana/vn"
FIELDS = "id,title,alttitle,aliases,released,rating,votecount,developers.name,platforms,image.url"
HEADERS = {"User-Agent": "vn-reading/0.1 (research tooling)"}

DONE_FLAG = {"1"}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = re.sub(r"[\u2018\u2019'\"`]", "", text)
    text = re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def score(a: str, b: str) -> float:
    """Blended similarity: exact/prefix bonus on top of difflib ratio."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    if a.startswith(b) or b.startswith(a):
        ratio = max(ratio, 0.9)
    elif a in b or b in a:
        ratio = max(ratio, 0.85)
    return ratio


def vndb(body: dict) -> dict:
    for attempt in range(4):
        try:
            r = requests.post(API, json=body, headers=HEADERS, timeout=45)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(2 + attempt * 2)
                continue
            print(f"[warn] vndb {r.status_code}: {r.text[:200]}", file=sys.stderr)
            return {"results": []}
        except requests.RequestException as exc:
            print(f"[warn] vndb net {exc}; retry", file=sys.stderr)
            time.sleep(2 + attempt * 2)
    return {"results": []}


def search(term: str, limit: int = 8) -> list[dict]:
    res = vndb({"filters": ["search", "=", term], "fields": FIELDS, "results": limit})
    return res.get("results", [])


def candidates(row: dict) -> list[dict]:
    """Rank VNDB candidates coming from every title variant we know."""
    variants = [v for v in (row["en"], row["ja"]) if v]
    pool: dict[str, dict] = {}
    for term in variants:
        for hit in search(term):
            pool.setdefault(hit["id"], hit)
    ranked = []
    for hit in pool.values():
        names = [hit.get("title") or "", hit.get("alttitle") or ""]
        names += hit.get("aliases") or []
        best = 0.0
        bestname = ""
        for want in variants:
            for have in names:
                s = score(want, have)
                if s > best:
                    best, bestname = s, have
        ranked.append(
            {
                "id": hit["id"],
                "title": hit.get("title"),
                "alttitle": hit.get("alttitle"),
                "released": hit.get("released"),
                "rating": hit.get("rating"),
                "votecount": hit.get("votecount"),
                "developers": [d.get("name") for d in (hit.get("developers") or [])],
                "platforms": hit.get("platforms"),
                "matched_name": bestname,
                "score": round(best, 3),
            }
        )
    ranked.sort(key=lambda c: (-c["score"], -(c["votecount"] or 0)))
    return ranked


def main() -> int:
    rows = json.loads((DATA / "sheet1.json").read_text(encoding="utf-8"))
    out = []
    for idx, r in enumerate(rows[1:], start=2):
        cells = [c if isinstance(c, str) else ("" if c is None else str(c)) for c in r]
        cells += [""] * (3 - len(cells))
        if cells[2].strip() in DONE_FLAG:
            continue
        if not cells[0].strip() and not cells[1].strip():
            continue
        row = {"row": idx, "en": cells[0].strip(), "ja": cells[1].strip()}
        cands = candidates(row)
        row["candidates"] = cands[:5]
        row["best"] = cands[0] if cands else None
        out.append(row)
        top = cands[0] if cands else None
        mark = "OK " if top and top["score"] >= 0.85 else "?? "
        print(
            f"{mark} row{idx:>3} {row['en'][:34]:<34} -> "
            f"{(top['id'] + ' ' + (top['title'] or '')[:34]) if top else 'NONE'}"
            f"  score={top['score'] if top else 0}",
            flush=True,
        )
        time.sleep(0.4)
    (DATA / "vndb_matches.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"\nrows={len(out)} saved data/vndb_matches.json")
    weak = [o for o in out if not o["best"] or o["best"]["score"] < 0.85]
    print(f"needs review: {len(weak)}")
    for o in weak:
        print(f"  row{o['row']:>3} {o['en']!r} / {o['ja']!r} -> {o['best']['score'] if o['best'] else 0}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
