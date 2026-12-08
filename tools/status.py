#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Project status: what is resolved, downloaded, and extractable.

Reads the artefacts produced by the pipeline (download plan, download report,
extract report) and prints one table plus a machine readable summary. This is
the file to look at when asking "where do we stand".
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name: str, default):
    p = DATA / name
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    plan = load("download_plan.json", [])
    report = load("download_report.json", [])
    extracted = load("extract_report.json", [])
    sheet = load("vndb_resolved.json", [])
    extras_n = sum(1 for p in plan if p["row"] >= 1000)
    got = {r["row"]: r["state"] for r in report}
    rows = []
    for p in plan:
        rows.append(
            {
                "row": p["row"],
                "title": p["title_en"],
                "vndb": p["vndb"],
                "tag": p["tag"],
                "gib": round((p.get("bytes") or 0) / 1024**3, 2),
                "download": got.get(p["row"], "pending"),
            }
        )
    total = sum(r["gib"] for r in rows)
    have = sum(r["gib"] for r in rows if r["download"] in ("ok", "skip"))
    print(f"sheets rows resolved : {len(sheet)}")
    print(f"downloadable entries : {len(rows)}  ({total:.1f} GiB)   [含系列补卷 {extras_n}]")
    print(f"on disk              : {have:.1f} GiB")
    print(f"not found on shinnku : {len(sheet) - (len(rows) - extras_n)}")
    print()
    by_tag: dict[str, int] = {}
    for r in rows:
        by_tag[r["tag"] or "?"] = by_tag.get(r["tag"] or "?", 0) + 1
    print("edition mix:", by_tag)
    print()
    for e in extracted:
        ext = e.get("extract") or {}
        print(
            f"  {e['dir'][:28]:<28} {e['engine']:<12} "
            f"lines={ext.get('text_lines', '-')} chars={ext.get('chars', '-')}"
        )
    (DATA / "status.json").write_text(
        json.dumps({"rows": rows, "extract": extracted}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
