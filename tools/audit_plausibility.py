#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Catch text that is made of valid Chinese characters but is not Chinese.

`audit_chinese.py` measures proportions (han ratio, kana, half-width katakana,
rare-character density). None of them catch Chaos;Child's glyph-table OCR, where
`这` became `跫` and `在` became `圯`: every character is a legitimate hanzi, the
han ratio is unchanged, and the rare-character density only moves from 2.5% to
3.4% because the wrong characters are not that rare either.

What does change is *co-occurrence*: real Chinese is made of bigrams that repeat
millions of times across the corpus (什么、因为、这样、自己), while OCR confusion
produces pairs that essentially never occur. So: build the bigram set from the
corpus of 熟肉 books, then report the fraction of each book's adjacent character
pairs that are known. Garbled books fall off a cliff; clean books sit near 0.95.

Output: `data/可信度.json` plus a table. Informational — no exit-code gate, since
the thresholds are empirical and a new engine legitimately lands lower.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"
TEXT_KINDS = {"speech", "narration", "choice", "text"}
MIN_BIGRAM_COUNT = 5      # keep pairs that actually recur, not one-off noise
FLAG_BELOW = 0.80         # below this a book needs a human look


def han_only(text: str) -> str:
    return "".join(c for c in text if "\u4e00" <= c <= "\u9fff")


def main() -> int:
    files = sorted(RECORDS.glob("*.json"))
    books = []
    for p in files:
        d = json.loads(p.read_text(encoding="utf-8"))
        text = "".join(han_only(r.get("text") or "") for r in d.get("records", [])
                       if r.get("kind") in TEXT_KINDS)
        books.append((p, d, text))

    corpus = Counter()
    for _p, d, text in books:
        if d.get("tag") == "熟肉":
            corpus.update(text[i:i + 2] for i in range(len(text) - 1))
    known = {bg for bg, n in corpus.items() if n >= MIN_BIGRAM_COUNT}
    print(f"语料 bigram: {len(corpus):,} 种，保留 {len(known):,} 种（count≥{MIN_BIGRAM_COUNT}）")

    rows = []
    for p, d, text in books:
        if len(text) < 2000:
            continue
        pairs = [text[i:i + 2] for i in range(len(text) - 1)]
        hit = sum(1 for bg in pairs if bg in known)
        rows.append({
            "root": d.get("root") or p.stem,
            "file": p.name,
            "tag": d.get("tag", ""),
            "chars": len(text),
            "bigram_coverage": round(hit / max(len(pairs), 1), 4),
        })
    rows.sort(key=lambda r: r["bigram_coverage"])
    (DATA / "可信度.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'书':<40}{'字':>9}{'bigram 覆盖':>12}")
    print("-" * 64)
    for r in rows[:14]:
        print(f"{r['root'][:39]:<40}{r['chars']:>9}{r['bigram_coverage']:>12.3f}")
    print("  ...")
    for r in rows[-3:]:
        print(f"{r['root'][:39]:<40}{r['chars']:>9}{r['bigram_coverage']:>12.3f}")

    weak = [r for r in rows if r["tag"] == "熟肉" and r["bigram_coverage"] < FLAG_BELOW]
    print(f"\n{len(weak)} 本熟肉的 bigram 覆盖率低于 {FLAG_BELOW}：")
    for r in weak:
        print(f"  - {r['root']}: {r['bigram_coverage']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
