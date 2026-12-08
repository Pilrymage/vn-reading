#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Census of `051-Rose Guns Days` chapters: dates, speakers, sizes.

Structure model used here (derived from the script's own labels, see
`build_rgd_story.py`): a chapter starts at every `*rgd*_opning` label and runs
to the next one. This probe prints what the text says about each chapter so the
season/chapter table can be written from evidence instead of memory.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_rgd_probe as P  # noqa: E402

YEAR = re.compile(r"(19[0-9]{2})年")
DATE = re.compile(r"(19[0-9]{2})年\s*([0-9]{1,2})月\s*([0-9]{1,2})日")
SEASON = re.compile(r"Season\s*([1-4])", re.I)


def chapters() -> list[dict]:
    recs = [r for r in P.replay() if r["kind"] != "pagebreak"]
    out: list[dict] = []
    prev = ""
    for r in recs:
        lab = r["label"]
        if lab != prev and lab.endswith("_opning"):
            out.append({"id": lab[: -len("_opning")], "labels": [], "recs": []})
        prev = lab
        if out:
            if not out[-1]["labels"] or out[-1]["labels"][-1] != lab:
                out[-1]["labels"].append(lab)
            out[-1]["recs"].append(r)
    return out


def main() -> int:
    chs = chapters()
    print(f"{'chapter':<14}{'n':>6}{'chars':>8}  labels")
    total = 0
    for c in chs:
        chars = sum(len(r["text"]) for r in c["recs"])
        total += chars
        print(f"{c['id']:<14}{len(c['recs']):>6}{chars:>8}  {','.join(c['labels'])}")
    print(f"\nchapters={len(chs)} chars={total}")
    pre = [r for r in P.replay() if r["kind"] != "pagebreak" and not r["label"].endswith("_opning")]
    covered = set()
    for c in chs:
        covered.update(id(r) for r in c["recs"])
    print("\n--- per chapter: first date, years mentioned, top speakers")
    for c in chs:
        txt = "".join(r["text"] for r in c["recs"])
        years = collections.Counter(YEAR.findall(txt))
        dates = DATE.findall(txt)[:3]
        sp = collections.Counter(r["speaker"] for r in c["recs"] if r["kind"] == "speech")
        head = next((r["text"][:40] for r in c["recs"] if r["kind"] in ("speech", "text")), "")
        print(
            f"{c['id']:<14} years={dict(years.most_common(3))} dates={dates}\n"
            f"   top={sp.most_common(6)}\n   head={head!r}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
