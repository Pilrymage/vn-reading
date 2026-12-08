#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Print the tables and receipts used in data/剧情结构_106-Yume Miru Kusuri.md.

Read-only. Sections:
  1. per-chapter speaker focus (who each chapter is about)
  2. per-route chapter/char table
  3. ending receipts (first/last lines, shared lines between alternatives)
  4. opcode census summary from data/engine_trials/struct_ym.json
"""
from __future__ import annotations

import io
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load() -> dict[str, list[dict]]:
    from build_yumemiru_read import load as L
    return L()


def main() -> int:
    sc = load()
    fams: dict[str, list[str]] = {}
    for n in sc:
        fams.setdefault(n.split("_")[0], []).append(n)

    print("== 1. per script speaker focus (top3, speaker records only) ==")
    for fam in ["T001", "N003", "A002", "M004"]:
        print(f"\n-- {fam}")
        for n in sorted(fams[fam], key=R.chapter_key):
            spk = Counter(r["speaker"] for r in sc[n] if r["speaker"])
            chars = sum(len(r["text"]) for r in sc[n])
            top = " ".join(f"{k}{v}" for k, v in spk.most_common(3))
            print(f"   {n:<10} {chars:5d}字  {top}")

    print("\n== 2. per family ==")
    for fam in ["T001", "N003", "A002", "M004"]:
        items = fams[fam]
        chars = sum(sum(len(r["text"]) for r in sc[n]) for n in items)
        recs = sum(len(sc[n]) for n in items)
        chs = sorted({R.chapter_key(n)[0] for n in items})
        print(f"   {fam}: {len(items)} scripts, {recs} recs, {chars} chars, "
              f"chapters {chs[0]}-{chs[-1]} ({len(chs)})")

    print("\n== 3. ending receipts ==")
    ends = ["T001_13", "A002_13", "A002_14", "A002_15",
            "N003_15A", "N003_15B", "N003_15C", "M004_11", "M004_12", "M004_13"]
    for n in ends:
        recs = sc[n]
        sp = sum(1 for r in recs if r["kind"] == "speech")
        print(f"\n-- {n}: {len(recs)} recs, {sum(len(r['text']) for r in recs)} chars, "
              f"speech={sp} narration={len(recs)-sp}")
        for r in recs[:2]:
            print(f"   first: {r['text'][:60]}")
        for r in recs[-2:]:
            print(f"   last : {r['text'][:60]}")

    a, b = sc["A002_13"], sc["A002_14"]
    la = {r["text"] for r in a if len(r["text"]) >= 10}
    lb = {r["text"] for r in b if len(r["text"]) >= 10}
    shared = sorted(la & lb)
    print(f"\n-- A002_13 ∩ A002_14 = {len(shared)} identical lines (len>=10)")
    for s in shared[:4]:
        print("   ", s[:60])

    print("\n-- N003_15A last -> 15C first (handoff)")
    print("   15A last:", sc["N003_15A"][-1]["text"][:60])
    print("   15C first:", sc["N003_15C"][0]["text"][:60])
    print("   15B first:", sc["N003_15B"][0]["text"][:60])

    print("\n== 4. opcode census ==")
    p = HERE / "data" / "engine_trials" / "struct_ym.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        cens = d["opcode_census"]
        tot41 = sum(v["op41_narration_runs"] for v in cens.values())
        tot42 = sum(v["op42_speech_runs"] for v in cens.values())
        print(f"   scripts={len(cens)} op41_runs={tot41} op42_runs={tot42}")
        print("   checks:", json.dumps(d["checks"], ensure_ascii=False)[:400])
        print("   container:", d["container"])
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
