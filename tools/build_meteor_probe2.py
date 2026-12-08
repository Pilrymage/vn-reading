#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe #2 for 035: commands, flags and per-chapter heroine presence.

Read-only evidence for the route tree: which `{"cmd"}` nodes exist, where
menus/flags sit, and which heroine dominates each `savetitle` chapter.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_advhd as A  # noqa: E402

EXE = A.EXTRACT / "035-Meteor World Actor/流星·世界演绎者/流星·世界演绎者V1.01.exe"
CACHE = Path(__file__).resolve().parent.parent / "data" / "engine_trials" / "_mwa_chunks.txt"

HEROINES = ["小町", "メル", "シフォン", "クラリス", "ルカ", "琉火", "メリッサ", "琳达", "リンダ"]


def chunks() -> list[str]:
    data = EXE.read_bytes()
    out = []
    for m in re.finditer(rb"ast = \{\r\n", data):
        p = m.start()
        i = p + len(b"ast = {\r\n")
        depth = 1
        while i < len(data) and depth:
            c = data[i:i + 1]
            if c == b"{":
                depth += 1
            elif c == b"}":
                depth -= 1
            i += 1
        out.append(data[p:i].decode("utf-8", "replace"))
    return out


def main() -> int:
    cs = chunks()
    cmd = Counter()
    for c in cs:
        for m in re.finditer(r'\{"([a-z_0-9]+)"', c):
            cmd[m.group(1)] += 1
    print("commands:", dict(cmd.most_common(60)))

    print("\n--- entries with branch-ish commands ---")
    for k, c in enumerate(cs):
        lang = re.search(r'lang="([0-9]+)_', c)
        for m in re.finditer(r'\{"([a-z_0-9]+)"([^\n]*)', c):
            name, rest = m.group(1), m.group(2)
            if name in {"select", "choice", "menu", "if", "flag", "branch", "jump", "goto"}:
                print(f"block {k:>3} lang={lang.group(1) if lang else '?'} {name}: {rest[:200]}")

    print("\n--- per chapter (savetitle) heroine mentions ---")
    per = defaultdict(Counter)
    titles = {}
    for c in cs:
        langs = re.findall(r'lang="([0-9]{4})_', c)
        if not langs:
            continue
        ch = langs[0][:2]
        t = re.search(r'\{"savetitle",text="([^"]*)"\}', c)
        if t:
            titles[ch] = t.group(1)
        recs = A.parse_ast(c)
        joined = "".join(r["text"] for r in recs)
        spk = Counter(r["speaker"] for r in recs if r["speaker"])
        per[ch]["chars"] += len(joined)
        per[ch]["recs"] += len(recs)
        for h in HEROINES:
            per[ch][h] += joined.count(h)
        for s, n in spk.most_common(4):
            per[ch]["spk:" + s] += n
    for ch in sorted(per):
        row = per[ch]
        print(f"{ch} {titles.get(ch,'?'):<12} recs={row['recs']:>5} chars={row['chars']:>7} "
              + " ".join(f"{h}={row[h]}" for h in HEROINES if row[h])
              + " | " + " ".join(f"{k[4:]}={v}" for k, v in row.items() if k.startswith("spk:")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
