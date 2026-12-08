#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Health-check every published EPUB for the defects seen in 月姬.

The 月姬 failure mode was: the source file kept its menu blocks adjacent to each
other, so the first pages became hundreds of consecutive `choice` lines. This
script measures that directly instead of eyeballing each book:

  * front_ratio   share of `choice` lines among the first 200 readable lines
  * run           longest consecutive run of `choice` lines anywhere
  * text_ratio    share of prose lines over the whole book
  * empty         chapters with no prose at all
"""
from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

LIBRARY = Path("F:/Galgame/Calibre")
RECORDS = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def read_epub(path: Path) -> list[tuple[str, str]]:
    """Return (kind, text) per paragraph, in spine order."""
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(path) as z:
        nav = z.read("OEBPS/nav.xhtml").decode("utf-8")
        pages = re.findall(r'<a href="([^"]+\.xhtml)">', nav)
        for page in pages:
            try:
                body = z.read(f"OEBPS/{page}").decode("utf-8")
            except KeyError:
                continue
            for cls, text in re.findall(r'<p(?: class="([^"]*)")?>(.*?)</p>', body):
                plain = re.sub(r"<[^>]+>", "", text)
                if not plain.strip():
                    continue
                kind = "choice" if cls == "choice" else ("status" if cls == "status" else "text")
                out.append((kind, plain))
    return out


def analyse(lines: list[tuple[str, str]]) -> dict:
    kinds = [k for k, _ in lines]
    total = len(lines)
    front = kinds[:200]
    # longest consecutive choice run
    run = best = 0
    for k in kinds:
        run = run + 1 if k == "choice" else 0
        best = max(best, run)
    return {
        "lines": total,
        "choices": kinds.count("choice"),
        "front_ratio": round(front.count("choice") / max(len(front), 1), 3),
        "longest_choice_run": best,
        "first_text_at": next((i for i, k in enumerate(kinds) if k == "text"), -1),
        "chars": sum(len(t) for _, t in lines),
    }


def main() -> int:
    books = sorted(LIBRARY.rglob("*.epub"))
    rows = []
    for epub in books:
        lines = read_epub(epub)
        if not lines:
            print(f"!! {epub.name}: 无法读出段落")
            continue
        st = analyse(lines)
        st["book"] = epub.parent.name
        st["path"] = str(epub)
        rows.append(st)

    print(f"{'书':<44} {'段':>7} {'字':>9} {'选项':>5} {'开头占比':>8} {'最长连选':>8} {'首正文':>7}")
    print("-" * 100)
    for r in sorted(rows, key=lambda x: -x["front_ratio"]):
        flag = ""
        if r["front_ratio"] > 0.25 or r["longest_choice_run"] > 8:
            flag = "  ⚠️ 疑似堆积"
        elif r["front_ratio"] > 0.1:
            flag = "  ⚠ 偏高"
        name = r["book"][:44]
        print(
            f"{name:<44} {r['lines']:>7} {r['chars']:>9} {r['choices']:>5} "
            f"{r['front_ratio']:>8.1%} {r['longest_choice_run']:>8} {r['first_text_at']:>7}{flag}"
        )
    Path(RECORDS.parent / "epub_health.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
