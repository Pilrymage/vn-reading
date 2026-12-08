#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe the `【名字】` UI tags in the four records before splitting them.

The house convention (087 Angel Beats, Siglus/RealLive/NScripter backends) is
that `【名字】` is a UI nameplate, not prose: the tag characters go away and the
name becomes `speaker`.  Before rewriting anything this counts, per book:

  * how many records match `^【([^】]{1,24})】(.*)$`,
  * how many of those have nothing after `】` (nameplate only -> dropped),
  * how many `【…】` lines are *not* matched (tag too long, nested, etc.),
  * the character arithmetic: markers removed vs content characters kept.

Read-only.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS  # noqa: E402

RECORDS = Path(__file__).resolve().parent.parent / "data" / "nitro_records"
TAG = re.compile(r"^【([^】]{1,24})】(.*)$", re.S)
ANY = re.compile(r"^【[^】]*】")

BOOKS = [
    "45001-WEE1", "45002-WORLD END ECONOMiCA EP.02", "45003-WORLD END ECONOMiCA EP.03",
    "098-Narcissu",
]


def main() -> int:
    for name in BOOKS:
        d = json.loads((RECORDS / f"{name}.json").read_text(encoding="utf-8"))
        body = [r for r in d["records"] if r.get("kind") in TEXT_KINDS]
        hit = only = miss = 0
        marker_chars = content_chars = dropped_chars = 0
        speakers: Counter[str] = Counter()
        samples: list[tuple[str, str]] = []
        loose: list[str] = []
        for r in body:
            t = r["text"]
            m = TAG.match(t)
            if m:
                nm, rest = m.group(1), m.group(2)
                if not rest.strip():
                    only += 1
                    dropped_chars += len(t)
                    continue
                hit += 1
                marker_chars += len(t) - len(rest)
                content_chars += len(rest)
                speakers[nm] += 1
                if len(samples) < 3:
                    samples.append((nm, rest[:26]))
            elif ANY.match(t):
                miss += 1
                loose.append(t[:40])
        print(f"{name}: 正文 {len(body)} 段 | 命中 {hit} | 只有名字牌 {only} | 未命中(有【但过长/异常) {miss}")
        print(f"   标记字符 {marker_chars}  保留内容 {content_chars}  丢弃(牌) {dropped_chars}"
              f"  唯一名字 {len(speakers)}")
        print(f"   常见名字 {speakers.most_common(6)}")
        for nm, rest in samples:
            print(f"   例: 【{nm}】 -> {rest}")
        for t in loose[:3]:
            print(f"   未命中: {t!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
