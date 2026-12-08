#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Structure probe #3 for 106-Yume Miru Kusuri: route / ending evidence.

  1. chars + script count per family (sanity vs record total 430555);
  2. shared-line matrix: which scripts repeat lines (ending variants, or a
     common tail printed twice);
  3. full text of the short closing scripts of each family (they are the
     candidate endings) and the last records of each family's final script;
  4. the one menu in M004_02A with its surrounding lines.
"""
from __future__ import annotations

import io
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")


def load():
    data = RIO.read_bytes()
    entries, _ = R.read_index(data)
    scripts = {}
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        blob = R.unrot(data[off:off + size])
        recs, st = R.parse_script(blob)
        scripts[name] = recs
    return scripts


def main() -> int:
    scripts = load()
    fams = defaultdict(list)
    for n in scripts:
        fams[n.split("_")[0]].append(n)

    print("== 1. per family ==")
    grand = 0
    for fam in sorted(fams):
        items = sorted(fams[fam], key=R.chapter_key)
        chars = sum(len(r["text"]) for n in items for r in scripts[n])
        recs = sum(len(scripts[n]) for n in items)
        chs = sorted({R.chapter_key(n)[0] for n in items})
        grand += chars
        print(f"  {fam}: {len(items):2d} scripts, {recs:5d} recs, {chars:6d} chars, "
              f"chapters {chs[0]}..{chs[-1]} ({len(chs)})")
    print("  grand chars:", grand)

    print("\n== 2. shared lines across scripts (len>=10, count>=3) ==")
    lines = {n: [r["text"] for r in recs if len(r["text"]) >= 10] for n, recs in scripts.items()}
    sets = {n: set(v) for n, v in lines.items()}
    names = sorted(scripts)
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            inter = sets[a] & sets[b]
            if len(inter) >= 3:
                pairs.append((len(inter), a, b, sorted(inter)[:2]))
    pairs.sort(reverse=True)
    print("  pairs:", len(pairs))
    for n, a, b, sample in pairs[:40]:
        print(f"   {n:3d}  {a:<9} ~ {b:<9}  e.g. {sample[0][:36] if sample else ''}")

    print("\n== 3a. full text of closing candidates ==")
    targets = ["A002_13", "A002_14", "A002_15", "N003_13C", "N003_15C",
               "M004_12", "M004_13", "T001_13"]
    for t in targets:
        if t not in scripts:
            continue
        recs = scripts[t]
        print(f"\n--- {t}  ({len(recs)} recs, {sum(len(r['text']) for r in recs)} chars)")
        for r in recs:
            who = f"<{r['speaker']}> " if r["speaker"] else ""
            print(f"   {who}{r['text'][:78]}")

    print("\n== 3b. first 12 records of each family's first script ==")
    for fam in sorted(fams):
        first = sorted(fams[fam], key=R.chapter_key)[0]
        print(f"\n--- {first}")
        for r in scripts[first][:12]:
            who = f"<{r['speaker']}> " if r["speaker"] else ""
            print(f"   {who}{r['text'][:74]}")

    print("\n== 4. the M004_02A menu in context ==")
    recs = scripts["M004_02A"]
    for k, r in enumerate(recs):
        if r["kind"] == "choice" or 30 <= k <= 44:
            print(f"   [{k:3d}] {r['kind']:<9} {r['text'][:80]!r}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
