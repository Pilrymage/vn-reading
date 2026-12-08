#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump one sheet's values to JSON/CSV and print a quick shape summary."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from gsheet_api import api

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> int:
    sid = sys.argv[1]
    rng = sys.argv[2] if len(sys.argv) > 2 else "A1:Z1000"
    slug = sys.argv[3] if len(sys.argv) > 3 else "sheet1"
    res = api(
        f"spreadsheets/{sid}/values/{rng}",
        majorDimension="ROWS",
        valueRenderOption="UNFORMATTED_VALUE",
    )
    rows = res.get("values", [])
    (DATA / f"{slug}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with (DATA / f"{slug}.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)
    print(f"rows={len(rows)} range={res.get('range')}")
    width = max((len(r) for r in rows), default=0)
    print(f"max_width={width}")
    for i, r in enumerate(rows[:6]):
        print(f"--- row {i} ---")
        for j, v in enumerate(r):
            s = str(v)
            if len(s) > 120:
                s = s[:120] + "…"
            print(f"  [{j}] {s}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
