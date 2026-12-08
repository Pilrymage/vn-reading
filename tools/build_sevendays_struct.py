#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Write `data/engine_trials/struct_sd.json` — the evidence pack for 095's tree.

Two things are recorded, both machine-checked rather than asserted in prose:

  scripts[]  one row per `scenario/*.ks`: its own `;■イベント名`, every
             `;MMDD-NN□*label|title` banner, every titled scene-select label,
             and the record/char count that script contributes to the flat book
  tree{}     the part → 節 layout actually written to
             `data/nitro_records/095-Seven Days-tree.json`, with the count of
             text records and characters under each 節
  checks{}   the invariants: per-file slicing reproduces the flat book record
             for record, and the tree keeps every record (count/multiset/diff 0)

Run after `build_sevendays_tree.py`.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_sevendays_marks import walk  # noqa: E402
from build_sevendays_probe import GAME, markers, story_scripts  # noqa: E402
from emit import TEXT_KINDS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
FLAT = DATA / "nitro_records" / "095-Seven Days.json"
TREE = DATA / "nitro_records" / "095-Seven Days-tree.json"
OUT = DATA / "engine_trials" / "struct_sd.json"


def main() -> int:
    scripts = story_scripts()
    flat_d = json.loads(FLAT.read_text(encoding="utf-8"))
    flat = [r for r in flat_d["records"] if r["kind"] in TEXT_KINDS]
    tree_d = json.loads(TREE.read_text(encoding="utf-8"))

    # --- per-file inventory + exact slicing check ---------------------------
    rows, pos, ok = [], 0, True
    for name in sorted(scripts):
        recs, events = walk(scripts[name])
        chunk = flat[pos : pos + len(recs)]
        same = [(r["kind"], r["speaker"], r["text"]) for r in chunk] == [
            (r["kind"], r["speaker"], r["text"]) for r in recs
        ]
        ok = ok and same
        pos += len(recs)
        meta = markers(scripts[name])
        rows.append(
            {
                "path": name,
                "n": len(recs),
                "chars": sum(len(r["text"]) for r in recs),
                "event": meta["event"],
                "banners": [f"{s['date']}-{s['idx']} {s['label']} {s['title']}".strip()
                            for s in meta["scenes"]],
                "labels": [f"{e['label']} {e['title']}" for e in events
                           if e["kind"] == "label"],
                "calls": [e["storage"] for e in events if e["kind"] == "call"],
                "sliced_exact": same,
            }
        )

    # --- tree inventory -----------------------------------------------------
    parts, cur_part, cur_sec = [], None, None
    for r in tree_d["records"]:
        k = r["kind"]
        if k == "part":
            cur_part = {"title": r["text"], "sections": []}
            parts.append(cur_part)
            cur_sec = None
        elif k == "section":
            cur_sec = {"title": r["text"], "n": 0, "chars": 0}
            cur_part["sections"].append(cur_sec)
        elif k in TEXT_KINDS and cur_sec is not None:
            cur_sec["n"] += 1
            cur_sec["chars"] += len(r["text"])
    for p in parts:
        p["n"] = sum(s["n"] for s in p["sections"])
        p["chars"] = sum(s["chars"] for s in p["sections"])

    body = [r for r in tree_d["records"] if r["kind"] in TEXT_KINDS]
    en = sum(1 for r in body if r["text"].isascii() and any(c.isalpha() for c in r["text"]))
    ja = sum(1 for r in body if any("\u3040" <= c <= "\u30ff" for c in r["text"]))
    pair = sum(
        1
        for i in range(len(body) - 1)
        if body[i]["text"].isascii()
        and any(c.isalpha() for c in body[i]["text"])
        and any("\u3040" <= c <= "\u30ff" for c in body[i + 1]["text"])
    )
    payload = {
        "book": "095-Seven Days",
        "source": str(GAME),
        "engine": "kirikiri",
        "codec_real": "utf-16le (BOM)",
        "flat": {"records": len(flat), "chars": sum(len(r["text"]) for r in flat)},
        "tree": {"root": tree_d["root"], "parts": parts},
        "checks": {
            "scripts": len(scripts),
            "sliced_records": pos,
            "slice_exact": ok and pos == len(flat),
            "tree_records": len(body),
            "tree_chars": sum(len(r["text"]) for r in body),
            "diff_chars": sum(len(r["text"]) for r in body) - sum(len(r["text"]) for r in flat),
            "multiset_equal": collections.Counter(
                (r["kind"], r["speaker"], r["text"]) for r in body
            )
            == collections.Counter((r["kind"], r["speaker"], r["text"]) for r in flat),
            "en_records": en,
            "ja_records": ja,
            "symbol_only": len(body) - en - ja,
            "en_followed_by_ja": pair,
        },
        "scripts": rows,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT}  ({OUT.stat().st_size // 1024} KiB)")
    print(f"checks: {payload['checks']}")
    assert payload["checks"]["slice_exact"] and payload["checks"]["multiset_equal"]
    assert payload["checks"]["diff_chars"] == 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
