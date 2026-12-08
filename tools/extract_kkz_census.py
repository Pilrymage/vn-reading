#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage census for the KiriKiriZ books: per archive, per file, how much text.

Answers the "did we under-read?" question with numbers instead of impressions:

  lts      language-table nodes reachable in the PSB tree
  best     chars if one slot is chosen per node (what a book should print)
  all      chars if every language slot is printed (inflates 2-4x: 日/英/简/繁)
  dropped  nodes whose best slot was empty/filtered
"""
from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(r"D:\github\vn-reading\tools")
sys.path.insert(0, str(TOOLS))

import extract_kkz_psb as X  # noqa: E402

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache"


def census(tag: str, weights: dict[str, int], accept_jp: bool) -> dict:
    files = sorted((CACHE / tag).glob("*.raw"))
    tot = Counter()
    per: list[tuple[str, int, int, int]] = []
    for p in files:
        psb = X.open_psb(p)
        if psb is None:
            per.append((p.name, 0, 0, 0))
            continue
        try:
            root = psb.parse(psb.entrypoint)[0]
        except Exception:
            per.append((p.name, 0, 0, 0))
            continue
        seen_ids: set[int] = set()
        lts: list[list] = []

        def walk(v, depth=0):
            if depth > 80:
                return
            if isinstance(v, list):
                if X.is_langtable(v):
                    if id(v) not in seen_ids:
                        seen_ids.add(id(v))
                        lts.append(v)
                    return
                for e in v:
                    walk(e, depth + 1)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x, depth + 1)

        walk(root)
        best = allc = 0
        dropped = 0
        for lt in lts:
            speaker, text = X.pick_slot(lt, weights)
            if text:
                best += len(text)
            else:
                dropped += 1
            for _sp, t in lt:
                if t:
                    allc += len(X.clean(t))
        per.append((p.name, len(lts), best, allc))
        tot["files"] += 1
        tot["lts"] += len(lts)
        tot["best"] += best
        tot["all"] += allc
        tot["dropped"] += dropped
    return {"tag": tag, "tot": dict(tot), "per": per}


def main(argv: list[str]) -> int:
    which = argv[1] if len(argv) > 1 else "atri"
    if which == "atri":
        cfg = X.GAMES["atri"]
        for tag in ("atri", "atri_data"):
            if not (CACHE / tag).exists():
                print(f"{tag}: no cache")
                continue
            r = census(tag, cfg["weights"], cfg["accept_jp"])
            t = r["tot"]
            print(
                f"## {tag}: files={t.get('files',0)} langtables={t.get('lts',0)} "
                f"best-slot chars={t.get('best',0)} all-slots chars={t.get('all',0)} "
                f"empty={t.get('dropped',0)}"
            )
            rows = sorted(r["per"], key=lambda x: -x[2])
            for name, n, best, allc in rows[:4]:
                print(f"    {name[:24]:26} lts={n:5d} best={best:7d} all={allc:7d}")
            if rows:
                print(f"    ... median best={sorted(x[2] for x in rows)[len(rows)//2]}")
    else:
        cfg = X.GAMES["nine"]
        r = census("nine", cfg["weights"], cfg["accept_jp"])
        t = r["tot"]
        print(f"## nine: files={t.get('files',0)} langtables={t.get('lts',0)} best={t.get('best',0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
