#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe of `098-Narcissu.json`: one row per `.mjo` scene.

Prints, for every `part` marker the extractor wrote, its record/char count, the
first lines, and the speakers that appear inside it.  That is enough to tell
which of the eight script families (`nar1`, `nar2`, `nar3`, `nara`, `narb`,
`nard`, `hime_ep`, `product`) is which story without guessing from the names.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def main() -> int:
    d = json.loads((DATA / "098-Narcissu.json").read_text(encoding="utf-8"))
    recs = d["records"]
    out: list[dict] = []
    cur: dict | None = None
    for r in recs:
        if r["kind"] == "part":
            cur = {"name": r["text"], "n": 0, "ch": 0, "lines": [], "spk": collections.Counter()}
            out.append(cur)
            continue
        if cur is None:
            continue
        cur["n"] += 1
        cur["ch"] += len(r["text"])
        if len(cur["lines"]) < 2:
            cur["lines"].append(r["text"][:30])
        if r.get("speaker"):
            cur["spk"][r["speaker"]] += 1
    chars = sum(o["ch"] for o in out)
    print(f"parts={len(out)}  chars={chars}  records={sum(o['n'] for o in out)}")
    for o in out:
        head = " / ".join(o["lines"])[:58]
        spk = ",".join(list(o["spk"])[:4])
        print(f"{o['name']:10} {o['n']:5}段 {o['ch']:6}字 | {head:<58} | {spk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
