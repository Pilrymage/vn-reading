#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""073 Ne no Kami: inventory `scenario_chs/*.txt` and their scene boundaries.

Read-only.  The shipped record keeps one `part` per scenario file, so the book
has chapter-level headings only.  This probe prints, per file, the record count
that `extract_advhd.parse_scn` produces, plus every structural marker the ADV
script carries: `*label` jump targets, `[背景 ...]` background switches,
`[sceneend]` / `[jump ...]` / `[select ...]` commands and `#` directives.

Usage: python build_nenokami_probe.py [--labels] [--file 05_3syou_1]
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_pfs import open_pfs  # noqa: E402
from extract_advhd import parse_scn, scn_speakers  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\073-Ne no Kami"
            r"\Ne no Kami - The Two Princess Knights of Kyoto Part 1")

MARK = re.compile(
    r"^(?P<kind>\*[^\s]+|#[^\s]+|\[[^\]]*\]//?.*)$"
)
STRUCT = re.compile(r"\[(背景|sceneend|jump|select|eval|ex|excall|scene|lyc|lydel|flash)\b")


def entries() -> list[tuple[str, str]]:
    arc = open_pfs(BASE / "root.pfs")
    names = sorted(e.name for e in arc.entries
                   if e.name.lower().startswith("scenario") and e.name.lower().endswith(".txt"))
    out = []
    for n in names:
        raw = arc.read_entry(n)
        for enc in ("utf-8", "cp932"):
            try:
                out.append((n, raw.decode(enc)))
                break
            except UnicodeDecodeError:
                continue
    return out


def main(argv: list[str]) -> int:
    texts = entries()
    speakers: set[str] = set()
    for _n, t in texts:
        speakers |= scn_speakers(t)
    only = None
    for i, a in enumerate(argv):
        if a == "--file":
            only = argv[i + 1]
    print(f"files={len(texts)} speakers={len(speakers)}")
    total = 0
    for n, t in texts:
        recs = parse_scn(t, speakers)
        chars = sum(len(r["text"]) for r in recs)
        total += len(recs)
        lines = t.splitlines()
        marks = [(i, ln.strip()) for i, ln in enumerate(lines)
                 if STRUCT.search(ln) or ln.strip().startswith("*")]
        print(f"  {Path(n).stem:<16} {len(lines):5d}行 -> {len(recs):5d}段 {chars:6d}字 "
              f"marks={len(marks)}")
        if only and Path(n).stem == only:
            for i, ln in marks:
                print(f"      [{i:5d}] {ln[:90]}")
        if "--labels" in argv:
            for i, ln in marks:
                print(f"      {Path(n).stem} [{i:5d}] {ln[:90]}")
    print("total records:", total)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
