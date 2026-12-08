#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""`086-Eden` -> act/scene tree, text untouched.

What the archive itself says
----------------------------
`scr_cn.paz` holds 21 scene scripts whose names carry the game's own grouping:

    A001                    序章
    B001 … B006             第一部（７０３研究所）
    C001 … C013             第二部（湖畔的两年）
    D001                    終章（ED）

and every script ends with `.chain <next>.sc`, a single unbroken chain
`A001 -> B001 -> … -> B006 -> C001 -> … -> C013 -> D001` with **no `.select`**
anywhere: the work is linear, so the scene is the natural 幕 and the letter is
the natural 部.  `D001.sc` ends in `.movie ed.avi` (the ending movie).

`.if eden_D001 == 1 …` blocks sprinkle second-playthrough inserts through the
scenes; they are *inside* the scenes and stay where they are.

Text is never edited and no record is dropped: the flat record's 8,858 段 /
154,973 字 are re-emitted in the same order, only grouped.  `test.sc` is the
extractor's skip list (a 135-char engine test card) and is not in the flat
record either.

Output: data/nitro_records/086-Eden-tree.json (new file; 086-Eden.json stays),
plus an entry in data/engine_trials/struct_short.json.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_paz import PazArchive, load_keys  # noqa: E402
from extract_paz import (  # noqa: E402
    SELECT_RE,
    _scene_key,
    clean_text,
    decode_script,
    norm_speaker,
    parse_messages,
    parse_select,
)
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "086-Eden.json"
TRIAL = DATA / "engine_trials" / "struct_short.json"
ROOT = "086-Eden-tree"
ARC = Path(r"F:\Galgame\_extract\086-Eden\eden\scr_cn.paz")

PARTS = [
    ("第一部　序章（A001）", "A", "序章"),
    ("第二部　７０３研究所（B001–B006）", "B", "第"),
    ("第三部　湖畔（C001–C013）", "C", "第"),
    ("終章（D001）", "D", "终章"),
]
SCENE_NOTE = {
    "A001.sc": "序章・军港：亮在出发前回想",
    "D001.sc": "終章・诗音的墓前，归途",
}


def merge_trial(book: str, payload: dict) -> None:
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(TRIAL.read_text(encoding="utf-8")) if TRIAL.exists() else {}
    doc[book] = payload
    TRIAL.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def replay() -> tuple[list[tuple[dict, str]], dict[str, str]]:
    """Records exactly as the flat book holds them, tagged with their scene."""
    table = load_keys()
    arc = PazArchive(ARC, table["eden* (jp)"]["pmscr"])
    entries = [e for e in arc.entries if e.name.lower().endswith(".sc") and e.name.lower() != "test.sc"]
    entries.sort(key=lambda e: _scene_key(e.name))
    out: list[tuple[dict, str]] = []
    chains: dict[str, str] = {}
    for e in entries:
        blob = arc.read(e)
        text, codec = decode_script(blob, None)
        for line in text.splitlines():
            if line.startswith(".chain"):
                chains[e.name] = line.split(None, 1)[1].strip()
        for m in parse_messages(blob, codec):
            name = norm_speaker(m["name"])
            if not m["body"].strip():
                continue
            for para in clean_text(m["body"]):
                out.append(
                    ({"kind": "speech" if name else "narration", "speaker": name, "text": para}, e.name)
                )
        for line in text.splitlines():
            if SELECT_RE.match(line.strip()):
                for opt in parse_select(line.strip()):
                    out.append(({"kind": "choice", "speaker": "", "text": opt}, e.name))
    return out, chains


def main() -> int:
    recs, chains = replay()
    flat = json.loads(ORIG.read_text(encoding="utf-8"))["records"]
    flat = [r for r in flat if r["kind"] in TEXT_KINDS]
    if len(recs) != len(flat) or any(
        a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]
        for (a, _), b in zip(recs, flat)
    ):
        raise SystemExit("replay 与平铺记录不一致，拒绝重建")
    orig_n, orig_c = len(flat), sum(len(r["text"]) for r in flat)
    print(f"回放校验：{orig_n} 段 / {orig_c} 字  与原记录逐条一致 ✓")

    by_scene: dict[str, list[dict]] = collections.defaultdict(list)
    for rec, scene in recs:
        by_scene[scene].append(rec)
    order = list(by_scene)
    print("场景链：" + " → ".join(order))
    for a, b in chains.items():
        if order.index(b) != order.index(a) + 1:
            raise SystemExit(f".chain 与记录顺序不符：{a} -> {b}")

    out: list[dict] = []
    parts: list[dict] = []
    for title, letter, prefix in PARTS:
        scenes = [s for s in order if s[0] == letter]
        if not scenes:
            raise SystemExit(f"{title} 没有场景")
        out.append({"kind": "part", "speaker": "", "text": title})
        parts.append({"part": title, "sections": []})
        for i, scene in enumerate(scenes, 1):
            recs_here = by_scene[scene]
            n = len(recs_here)
            c = sum(len(r["text"]) for r in recs_here)
            sp = collections.Counter(r["speaker"] for r in recs_here if r["kind"] == "speech")
            top = "・".join(name for name, _ in sp.most_common(3))
            head = SCENE_NOTE.get(scene)
            if head:
                sec = f"{head}（{scene}　主：{top}）"
            elif letter == "D":
                sec = f"{scene}　（主：{top}）"
            else:
                sec = f"{prefix}{i}幕　{scene}　（主：{top}）"
            out.append({"kind": "section", "speaker": "", "text": sec})
            out.extend(recs_here)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            parts[-1]["sections"].append(
                {"section": sec, "scene": scene, "records": n, "chars": c, "top_speakers": sp.most_common(3)}
            )
            print(f"  {sec[:58]:<60} {n:>4} 段 {c:>6} 字  {top}")

    body = [r for r in out if r["kind"] in TEXT_KINDS]
    n, c = len(body), sum(len(r["text"]) for r in body)
    print(f"\n正文合计 {n} 段 / {c} 字   原书 {orig_n} 段 / {orig_c} 字")
    if n != orig_n or c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out_path = write_book(
        root=ROOT,
        records=out,
        file="scr_cn.paz",
        codec="gbk",
        engine="minori-paz",
        tag="熟肉",
        title="eden* They Were Only Two, On The Planet.（幕别编）",
        note=(
            "从平铺本重排：部取脚本文件名的字母组（A 序章 / B ７０３研究所 / C 湖畔 / D 終章），"
            "幕=一个 .sc 场景。依据是每个脚本末尾的 .chain 单链（A001→B001→…→C013→D001，"
            "断点 0，全篇 0 个 .select）：作品是纯线性，场景即幕。"
            "二周目追加块（.if eden_D001 == 1）留在原场景内。正文逐条搬移、一字未删。"
        ),
    )

    d = json.loads(out_path.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - orig_c:+d}")
    if len(got) != orig_n or got_c != orig_c:
        raise SystemExit("落盘后不守恒")
    if collections.Counter((r["kind"], r["speaker"], r["text"]) for r in got) != collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat
    ):
        raise SystemExit("记录集合发生变化")
    print("记录集合与原书逐一对应 ✓")

    merge_trial(
        ROOT,
        {
            "book": ROOT,
            "source": str(ARC),
            "engine": "minori PAZ (scr_cn.paz, 汉化补丁)",
            "parts": parts,
            "total": {"parts": len(parts), "records": n, "chars": c},
            "flat": {"records": orig_n, "chars": orig_c},
            "evidence": {"chain": chains, "select": 0, "scenes": len(order)},
            "caveats": [
                "脚本里没有内建章名（全套 .sc 无「第N章」字样，sys_cn.paz 只有 2 张图），"
                "部名由文件名 A/B/C/D 组 + 剧情地标给出；C 部 13 幕可再按 C010「最后一幕」二分，未做",
                "二周目追加块（.if eden_D001 == 1）留在原场景，未单独成幕",
            ],
        },
    )
    print(f"结构诊断 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
