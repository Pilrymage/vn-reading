#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Resolve every sheet row to a VNDB id with verifiable rules.

Rules (in order):
  1. A manual decision in data/vndb_decisions.json always wins.
  2. Otherwise pull a wide search pool for each known title variant and keep
     candidates whose normalized title / alttitle / alias equals the query.
  3. Among those exact matches prefer the highest votecount.
  4. Anything still uncertain is emitted as "needs review" instead of guessed.
"""
from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from pathlib import Path

from vndb import vn_by_id, vn_search

DATA = Path(__file__).resolve().parent.parent / "data"
FIELDS = "id,title,alttitle,aliases,released,rating,votecount,developers.name,platforms,length_minutes"


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", html.unescape(text or "")).lower()
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+", " ", text).strip()


def variants(rec: dict) -> list[str]:
    out = []
    for t in (rec.get("en", ""), rec.get("ja", "")):
        t = (t or "").strip(" .")
        if not t:
            continue
        out.append(t)
        # strip parenthetical qualifiers and series suffixes for a second shot
        bare = re.sub(r"\((?:[^)]*)\)", "", t).strip(" .:-")
        if bare and bare != t:
            out.append(bare)
        head = re.split(r"[:~\-–—]", t)[0].strip(" .")
        if head and len(head) > 3 and head not in out:
            out.append(head)
    seen, uniq = set(), []
    for v in out:
        k = norm(v)
        if k and k not in seen:
            seen.add(k)
            uniq.append(v)
    return uniq


def pool(terms: list[str]) -> dict[str, dict]:
    got: dict[str, dict] = {}
    for term in terms:
        for hit in vn_search(term, fields=FIELDS, results=60):
            got.setdefault(hit["id"], hit)
    return got


def resolve(rec: dict, decisions: dict) -> dict:
    row = str(rec["row"])
    if row in decisions:
        d = decisions[row]
        return {
            "id": d["id"],
            "title": d["title"],
            "alttitle": d.get("alttitle"),
            "released": d.get("released"),
            "votecount": d.get("votecount"),
            "confidence": "manual",
            "note": d.get("note", ""),
        }
    terms = variants(rec)
    cands = pool(terms)
    want = {norm(t) for t in terms}
    exact = [c for c in cands.values() if norm(c.get("title")) in want or norm(c.get("alttitle")) in want]
    alias = [
        c
        for c in cands.values()
        if any(norm(a) in want for a in (c.get("aliases") or []))
    ]
    if exact:
        best = max(exact, key=lambda c: c.get("votecount") or 0)
        conf = "exact"
        note = f"{len(exact)} exact-title candidate(s)"
    elif alias:
        best = max(alias, key=lambda c: c.get("votecount") or 0)
        conf = "alias"
        note = "matched via alias"
    else:
        best = max(cands.values(), key=lambda c: c.get("votecount") or 0) if cands else None
        conf = "weak"
        note = "no exact title match; highest-vote search hit"
    if not best:
        return {"id": None, "confidence": "none", "note": "no search result"}
    return {
        "id": best["id"],
        "title": best.get("title"),
        "alttitle": best.get("alttitle"),
        "released": best.get("released"),
        "rating": best.get("rating"),
        "votecount": best.get("votecount"),
        "developers": [d["name"] for d in (best.get("developers") or [])],
        "platforms": best.get("platforms"),
        "length_minutes": best.get("length_minutes"),
        "confidence": conf,
        "note": note,
        "alternatives": [
            {"id": c["id"], "title": c.get("title"), "votes": c.get("votecount")}
            for c in sorted(cands.values(), key=lambda c: -(c.get("votecount") or 0))[:4]
            if c["id"] != best["id"]
        ],
    }


def enrich(res: dict) -> dict:
    """Fill alttitle/aliases from VNDB by id so later matching has every name."""
    if not res.get("id"):
        return res
    got = vn_by_id(res["id"], fields=FIELDS)
    if not got:
        return res
    for key in ("title", "alttitle", "released", "rating", "votecount", "length_minutes"):
        if not res.get(key):
            res[key] = got.get(key)
    res["aliases"] = got.get("aliases") or []
    res["developers"] = [d["name"] for d in (got.get("developers") or [])]
    res["platforms"] = got.get("platforms")
    return res


def main() -> int:
    rows = json.loads((DATA / "sheet1.json").read_text(encoding="utf-8"))
    decisions = json.loads((DATA / "vndb_decisions.json").read_text(encoding="utf-8"))
    out, review = [], []
    for idx, r in enumerate(rows[1:], start=2):
        cells = [c if isinstance(c, str) else ("" if c is None else str(c)) for c in r]
        cells += [""] * (3 - len(cells))
        if cells[2].strip() == "1" or (not cells[0].strip() and not cells[1].strip()):
            continue
        rec = {"row": idx, "en": cells[0].strip(), "ja": cells[1].strip()}
        res = enrich(resolve(rec, decisions))
        merged = {**rec, "vndb": res}
        out.append(merged)
        if res["confidence"] in ("weak", "none"):
            review.append(merged)
        print(
            f"{res['confidence']:<7} row{idx:>3} {rec['en'][:26]:<26} -> "
            f"{str(res.get('id')):<7} {(res.get('title') or '')[:44]}",
            flush=True,
        )
    (DATA / "vndb_resolved.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nrows={len(out)} review={len(review)}")
    for m in review:
        print(f"  row{m['row']:>3} {m['en']!r} / {m['ja']!r} -> {m['vndb'].get('id')} ({m['vndb'].get('title')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
