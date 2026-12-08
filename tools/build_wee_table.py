#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch table over the cached WEE dumps (no archive reads).

`build_wee.py --stage dump` leaves one scratch JSON per episode in
`%TEMP%/wee_struct/`; this prints the 章/場 grid that the tree builder uses, so
the structure decision can be reviewed without touching the archives again.
"""
from __future__ import annotations

import collections
import json
import tempfile
from pathlib import Path

SCRATCH = Path(tempfile.gettempdir()) / "wee_struct"


def main() -> int:
    for key in ["45001-WEE1", "45002", "45003"]:
        p = SCRATCH / f"{key}.json"
        if not p.exists():
            print(f"!! {p} missing (run build_wee.py --stage dump)")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        per: dict[str, list[tuple[str, int, int]]] = collections.OrderedDict()
        for f in d["files"]:
            name = Path(f["name"]).name
            batch = name.split("-")[0] if "-" in name else name
            per.setdefault(batch, []).append((name, f["records"], f["chars"]))
        print(f"==== {key}  ({d['root']})  files={len(d['files'])} "
              f"recs={d['total_records']} chars={d['total_chars']}")
        for b, v in per.items():
            scenes = [
                x[0].split("-")[1].replace(".ks", "") if "-" in x[0] else x[0]
                for x in v
            ]
            recs = sum(x[1] for x in v)
            chars = sum(x[2] for x in v)
            print(f"  {b:10} 場={len(v):2} 段={recs:5} 字={chars:6}  {','.join(scenes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
