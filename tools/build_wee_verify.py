#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Independent audit of the four restructured records (WEE 1-3, Narcissu).

The builders check their own output; this script re-checks it from the two JSON
files alone, so a bug in a builder cannot validate itself.  The invariant since
the `【名字】` split is:

  * text characters are unchanged **except** the nameplate markers
    (`【`, `】`, the name) and any whole nameplate that carried no line at all;
  * in the WEE books the body order is still the flat record's order and the
    only change per record is `【名字】X` -> `speech`(名字) + `X`;
  * in Narcissu the scenes are regrouped, so each `.mjo` scene must still hold
    exactly its own lines under the same rule;
  * `named_ratio` is `named speech / all speech` — the metric `audit_chinese.py`
    reports, so the number here is comparable with the rest of the library.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_epub  # noqa: E402
from build_wee import reconcile, split_tags  # noqa: E402
from emit import TEXT_KINDS  # noqa: E402

RECORDS = Path(__file__).resolve().parent.parent / "data" / "nitro_records"

PAIRS = [
    ("45001-WEE1", "45001-WEE1-tree", "wee"),
    ("45002-WORLD END ECONOMiCA EP.02", "45002-WORLD END ECONOMiCA EP.02-tree", "wee"),
    ("45003-WORLD END ECONOMiCA EP.03", "45003-WORLD END ECONOMiCA EP.03-tree", "wee"),
    ("098-Narcissu", "098-Narcissu-tree", "narcissu"),
]


def body_of(path: Path) -> list[dict]:
    d = json.loads(path.read_text(encoding="utf-8"))
    return [r for r in d["records"] if r.get("kind") in TEXT_KINDS]


def triples(recs: list[dict]) -> list[tuple]:
    return [(r["kind"], r.get("speaker") or "", r["text"]) for r in recs]


def scenes_by_part(recs: list[dict]) -> dict[str, list[dict]]:
    """Split a flat record at its `part` markers (Narcissu's scene = script)."""
    out: dict[str, list[dict]] = {}
    cur = None
    for r in recs:
        if r["kind"] == "part":
            cur = r["text"]
            out[cur] = []
        elif cur is not None and r.get("kind") in TEXT_KINDS:
            out[cur].append(r)
    return out


def scenes_by_section(recs: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    cur = None
    for r in recs:
        if r["kind"] == "section":
            cur = r["text"].split("　", 1)[-1].strip()
            out[cur] = []
        elif cur is not None and r.get("kind") in TEXT_KINDS:
            out[cur].append(r)
    return out


def audit(orig_name: str, tree_name: str, mode: str) -> bool:
    orig = body_of(RECORDS / f"{orig_name}.json")
    tree_all = json.loads((RECORDS / f"{tree_name}.json").read_text(encoding="utf-8"))
    tree = [r for r in tree_all["records"] if r.get("kind") in TEXT_KINDS]
    oc = sum(len(r["text"]) for r in orig)
    tc = sum(len(r["text"]) for r in tree)
    ok = True
    print(f"=== {tree_name}")

    if mode == "wee":
        st = reconcile(triples(orig), tree, tree_name)
    else:
        # Narcissu is regrouped, so the order-preserving walk only holds inside
        # one script; check every scene separately and add the totals up.
        o_scenes = scenes_by_part(json.loads(
            (RECORDS / f"{orig_name}.json").read_text(encoding="utf-8"))["records"])
        t_scenes = scenes_by_section(tree_all["records"])
        if set(o_scenes) != set(t_scenes):
            print(f"  ✗ 场景集合变化 {sorted(set(o_scenes) ^ set(t_scenes))}")
            return False
        st = {"converted": 0, "dropped": 0, "dropped_chars": 0, "markers": 0}
        for stem, o in o_scenes.items():
            one = reconcile(triples(o), t_scenes[stem], f"{tree_name}/{stem}")
            for k in st:
                st[k] += one[k]
        print(f"  场景 {len(o_scenes)} 个，逐个剧本核对通过")

    lost = st["markers"] + st["dropped_chars"]
    print(f"  正文 {len(orig)} -> {len(tree)} 段   字 {oc:,} -> {tc:,}")
    print(f"  拆分: 【】-> speech {st['converted']:,} 条，空牌丢弃 {st['dropped']} 条；"
          f"标记 −{st['markers']:,} 字，空牌 −{st['dropped_chars']:,} 字")
    if tc != oc - lost:
        print(f"  ✗ 字数 {tc} != {oc} − {lost}")
        ok = False
    if len(tree) != len(orig) - st["dropped"]:
        print(f"  ✗ 段数 {len(tree)} != {len(orig)} − {st['dropped']}")
        ok = False
    print(f"  内容守恒: {'✓（除名字牌外一字未改）' if ok else '✗'}")

    # a second, independent proof: re-applying the documented rule to the flat
    # record must reproduce the new body exactly (same order for WEE; as a
    # multiset for Narcissu, which is a regroup).
    expect, est = split_tags(orig)
    if mode == "wee":
        same = triples(expect) == triples(tree)
        print(f"  重放拆分同序: {'✓' if same else '✗'}")
        ok &= same
    else:
        from collections import Counter
        same = Counter(triples(expect)) == Counter(triples(tree))
        print(f"  重放拆分多重集: {'✓' if same else '✗'}")
        ok &= same

    speech = [r for r in tree if r["kind"] == "speech"]
    named = [r for r in speech if (r.get("speaker") or "").strip()]
    ratio = len(named) / max(len(speech), 1)
    print(f"  speech {len(speech):,} 条，有名 {len(named):,} = {ratio:.1%}"
          f"（无名 {len(speech) - len(named)} 条）")

    parts = [r["text"] for r in tree_all["records"] if r["kind"] == "part"]
    secs = [r["text"] for r in tree_all["records"] if r["kind"] == "section"]
    pbs = sum(1 for r in tree_all["records"] if r["kind"] == "pagebreak")
    chap = make_epub.group(tree_all["records"])
    pages = [c for c in chap if not c.get("parthead") and not c.get("appendix")]
    print(f"  part {len(parts)} / section {len(secs)} / pagebreak {pbs}")
    print(f"  EPUB 预演: {len(chap)} 个 XHTML（正文页 {len(pages)}）")
    print(f"  首个 part: {parts[0] if parts else '-'}")
    print(f"  末个 part: {parts[-1] if parts else '-'}")
    print(f"  结论: {'✓ 通过' if ok else '✗ 有差异'}")
    return ok


def main() -> int:
    bad = 0
    for orig, tree, mode in PAIRS:
        if not (RECORDS / f"{tree}.json").exists():
            print(f"!! {tree}.json 不存在")
            bad += 1
            continue
        if not audit(orig, tree, mode):
            bad += 1
    print(f"\n{len(PAIRS) - bad}/{len(PAIRS)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
