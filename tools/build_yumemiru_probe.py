#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: what does the existing 106-Yume Miru Kusuri record look like?

Read-only. Prints kind histogram, part/section skeleton, and the head of each
part so we can decide how to re-cut the tree.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import TEXT_KINDS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def main(root: str = "106-Yume Miru Kusuri") -> None:
    d = json.loads((DATA / f"{root}.json").read_text(encoding="utf-8"))
    recs = d["records"]
    print("root   :", d.get("root"))
    print("file   :", d.get("file"))
    print("codec  :", d.get("codec"))
    print("engine :", d.get("engine"))
    print("tag    :", d.get("tag"))
    print("note   :", (d.get("note") or "")[:400])
    print("stats  :", d.get("stats"))
    print("status :", len(d.get("status") or []))
    print("kinds  :", Counter(r["kind"] for r in recs).most_common())
    print("total  :", len(recs))

    chars = 0
    seen = 0
    for i, r in enumerate(recs):
        if r["kind"] in TEXT_KINDS:
            chars += len(r["text"])
        if r["kind"] == "part":
            print(f"  [{i:6d}] PART  chars_so_far={chars}  {r['text'][:90]}")
        elif r["kind"] == "pagebreak":
            seen += 1
    print("pagebreaks:", seen)
    print("chars     :", chars)

    # sections
    secs = [(i, r["text"]) for i, r in enumerate(recs) if r["kind"] == "section"]
    print("sections  :", len(secs))
    for i, t in secs[:80]:
        print(f"  [{i:6d}] SEC  {t[:100]}")

    # speakers
    spk = Counter(r["speaker"] for r in recs if r.get("speaker"))
    print("speakers  :", len(spk))
    for s, n in spk.most_common(40):
        print(f"   {n:6d}  {s}")


if __name__ == "__main__":
    import io

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main(*sys.argv[1:])
