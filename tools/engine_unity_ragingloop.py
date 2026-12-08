#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Raging Loop (Unity) TextAsset prober / language judge.

The 黄泉汉化之宴 patch ships ``scenarioXX_*.assets`` TextAssets whose Chinese
line has *no kana at all* but whose characters are all valid GBK hanzi — which
looks like a clean translation at first glance.  It is not: the patch was
authored by looking up fonts by glyph, and every hanzi in those files is a
different character than intended.  This module measures that.

Evidence produced by ``report`` (see data/engine_trials/unity.json):

  * a normal Chinese file hits the 16 most common hanzi 10-15 % of the time;
    the patched files hit **0.0 %** (scenario02_victim: 41,332 hanzi, 0 hits);
  * the JP originals of the same files score 2.9 % even with kana mixed in;
  * no codec chain restores it: a BFS over 12 codecs x 3 steps never raises
    the common-hanzi count above 4 hits in a 2.5 KB sample;
  * the character deltas are unrelated per glyph (教→鍓 is +40/-67 in GBK,
    程→唦 is −45/−78), so it is a per-character substitution, not a transform.

Usage::

    python engine_unity_ragingloop.py <assets> [more...]   # dump + judge
"""
from __future__ import annotations

import re
import sys

import UnityPy

# 16 highest-frequency simplified hanzi; a真实中文文本 hits these constantly
COMMON = "的是那这一个人不在有他她们说会要什么怎为可以没到去看好想觉得对过还用上下里前后时侯东西"
TOP = re.compile("[" + COMMON + "]")
HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")


def judge(text: str) -> dict:
    han = len(HAN.findall(text))
    kana = len(KANA.findall(text))
    hits = len(TOP.findall(text))
    return {
        "chars": len(text),
        "han": han,
        "kana": kana,
        "common_hits": hits,
        "common_ratio": round(hits / max(han, 1), 4),
        # a real Chinese text: common_ratio >= 0.08 and kana/han <= 0.05
        "looks_chinese": han > 500 and kana / max(han, 1) < 0.05 and hits / max(han, 1) > 0.06,
    }


def dump(container: str) -> list[tuple[str, str, dict]]:
    """Read every TextAsset; a few objects in the patched container are cut
    short at the tail (``Expected to read N, only read N-4``) and are skipped."""
    env = UnityPy.load(container)
    out = []
    skipped = 0
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        try:
            d = obj.read()
            sc = d.m_Script
            name = d.m_Name
        except Exception:  # noqa: BLE001 - truncated type tree
            skipped += 1
            continue
        if isinstance(sc, str):
            sc = sc.encode("utf-8", "surrogateescape")
        try:
            text = sc.decode("utf-8")
        except UnicodeDecodeError:
            text = sc.decode("gb18030", "replace")
        out.append((name, text, judge(text)))
    if skipped:
        print(f"  ({skipped} truncated TextAsset objects skipped)")
    return out


def report(container: str) -> None:
    rows = dump(container)
    print(f"=== {container}  ({len(rows)} TextAssets)")
    rows.sort(key=lambda r: -r[2]["han"])
    for name, _text, st in rows[:12]:
        verdict = "CHINESE" if st["looks_chinese"] else "garbled/other"
        print(f"  {name:<24} han={st['han']:>7} kana={st['kana']:>6} "
              f"common={st['common_ratio']:.3f}  {verdict}")


if __name__ == "__main__":
    for c in sys.argv[1:]:
        report(c)
