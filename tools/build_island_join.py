#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Join 025-Island's record scenes with the archive entry names, and label each.

The record's `part` markers are `SCENE NNN` in archive order; `_island_scenes.json`
(this repo's probe dump) carries the KIF entry name for the same order.  Printing
the pair, plus the speakers and the first/last line, is what the route grouping
is decided from.  Read-only.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "nitro_records"
TRIALS = ROOT / "data" / "engine_trials"

LATIN = re.compile(r"^[A-Za-z][A-Za-z0-9]+$")
ENDMARK = "ＥＮＤ"


def main() -> int:
    rec = json.loads((DATA / "025-Island.json").read_text(encoding="utf-8"))["records"]
    probe = json.loads((TRIALS / "_island_scenes.json").read_text(encoding="utf-8"))
    scenes: list[dict] = []
    cur = None
    for r in rec:
        if r["kind"] == "part":
            cur = {"name": r["text"], "body": [], "spk": collections.Counter()}
            scenes.append(cur)
            continue
        if cur is None:
            continue
        cur["body"].append(r)
        if r["speaker"]:
            cur["spk"][r["speaker"]] += 1

    print(f"# scenes={len(scenes)} probe={len(probe)}", file=sys.stderr)
    for i, s in enumerate(scenes):
        p = probe[i] if i < len(probe) else {}
        entry = p.get("entry", "?")
        body = s["body"]
        chars = sum(len(r["text"]) for r in body)
        latin = sum(v for k, v in s["spk"].items() if LATIN.match(k))
        namecnt = sum(s["spk"].values())
        mode = "LAT" if namecnt and latin / namecnt > 0.4 else "kan"
        endscene = any(ENDMARK in r["text"] for r in body[-4:]) if body else False
        tail = next((r["text"] for r in reversed(body) if r["text"]), "")
        import re as _re
        dig = _re.search(r"([^\d]*?)(\d\d)", entry)
        print(f'{i+1:3d} {entry[:26]:26s} {len(body):4d} {chars:6d} {mode} '
              f'{"END" if endscene else "   "} {str(s["spk"].most_common(2))[:40]:40s} | {tail[:36]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
