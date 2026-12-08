#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `051-Rose Guns Days` as a Season × chapter book (no text touched).

Why this shape
--------------
The script has no story branches at all: its ten `select` statements are the
engine's own menus (mini-game on/off, save-score carry-over between seasons,
scenario jump), so the book cannot be a tree. What it *does* declare, in its own
labels, is a two-level structure:

    *rgd1_opning .. *rgd7_opning            Season 1, chapters 1-7
    *rgds2_1_opning .. *rgds2_7_opning      Season 2, chapters 1-7
    *rgds3_1_opning .. *rgds3_5_opning      Season 3, chapters 1-5 (+2 split files)
    *rgds4_1_opning .. *rgds4_5_opning      Season 4, chapters 1-5 (+1 split file)

A chapter owns every record that sits between its own opening label and the next
one, which is where the game's mission blocks (`*map_N`, `*mapmodeN_end`) live:
they are played inside the chapter, so they stay inside it. The order of the
opening labels also matches the game's own scenario-jump menu, which lists
`rgd1 … rgd7, rgds2_1 … rgds2_3, rgds2_4 … rgds3_3, rgds3_4 … rgds4_5` — the
same sequence, so no record is being moved across chapters.

Text is never edited: the record list is a fixed point of the original file
(same kinds, speakers and strings, same order inside each chapter), so the
character count is checked against the shipped book and must be exactly equal.

Output: data/nitro_records/051-Rose Guns Days-story.json  (new file; the flat
original stays untouched).
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_rgd_probe as P  # noqa: E402
import emit  # noqa: E402
from emit import write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "051-Rose Guns Days.json"
ROOT = "051-Rose Guns Days-story"

PROLOGUE_LABEL = "tutorial"
# The 16 labels after the last chapter's prose: engine/UI strings that the
# linear parse swept up (`$tmp`, "$season_number", menu options). They carry no
# story, so they are parked in an appendix instead of being glued to chapter 5.
TAIL_LABELS = {
    "eye1", "eye2", "eye11", "eye12", "r_exit3_ep5", "tutorial_sentaku_lp",
    "r_exit2_saveandload", "ld_data", "battle_game_yesNo",
    "hikitugi_yes_or_no", "hikitugi_yes_or_no_s2", "hikitugi_yes_or_no_s3",
    "scenario_jump_q", "introduction_flg", "jump_start",
}

SEASONS = [
    {
        "title": "第1部　Season 1",
        "chapters": [("rgd1", "第1章"), ("rgd2", "第2章"), ("rgd3", "第3章"),
                     ("rgd4", "第4章"), ("rgd5", "第5章"), ("rgd6", "第6章"),
                     ("rgd7", "第7章")],
    },
    {
        "title": "第2部　Season 2",
        "chapters": [("rgds2_1", "第1章"), ("rgds2_2", "第2章"), ("rgds2_3", "第3章"),
                     ("rgds2_4", "第4章"), ("rgds2_5", "第5章"),
                     ("rgds2_6", "第6章"), ("rgds2_7", "第7章")],
    },
    {
        "title": "第3部　Season 3",
        "chapters": [("rgds3_1", "第1章"), ("rgds3_2", "第2章"),
                     ("rgds3_2_1", "第2章（续）"), ("rgds3_3", "第3章"),
                     ("rgds3_4", "第4章"), ("rgds3_4_2", "第4章（续）"),
                     ("rgds3_5", "第5章")],
    },
    {
        "title": "第4部　Season 4",
        "chapters": [("rgds4_1", "第1章"), ("rgds4_1_2", "第1章（续）"),
                     ("rgds4_2", "第2章"), ("rgds4_3", "第3章"),
                     ("rgds4_4", "第4章"), ("rgds4_5", "第5章")],
    },
]


def chapters(recs: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Split records into prologue / chapter list / appendix, by label only."""
    prologue: list[dict] = []
    tail: list[dict] = []
    out: list[dict] = []
    seen_opning = False
    prev = ""
    for r in recs:
        lab = r["label"]
        if lab != prev and lab.endswith("_opning"):
            out.append({"id": lab[: -len("_opning")], "labels": [lab], "recs": []})
            seen_opning = True
        elif out and out[-1]["labels"][-1] != lab and lab not in TAIL_LABELS:
            out[-1]["labels"].append(lab)
        prev = lab
        if lab == PROLOGUE_LABEL and not seen_opning:
            prologue.append(r)
        elif lab in TAIL_LABELS:
            tail.append(r)
        elif out:
            out[-1]["recs"].append(r)
        else:
            raise SystemExit(f"record outside any chapter: label={lab!r} text={r['text'][:40]!r}")
    return prologue, out, tail


def expected_ids() -> list[str]:
    return [cid for s in SEASONS for cid, _ in s["chapters"]]


def main() -> int:
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_recs = orig["records"]
    replay = [r for r in P.replay() if r["kind"] != "pagebreak"]
    same = len(replay) == len(orig_recs) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(replay, orig_recs)
    )
    if not same:
        raise SystemExit("replay 与原记录不一致，拒绝重建")
    print(f"回放校验：{len(replay)} 段  与原书逐条一致 ✓")

    prologue, chs, tail = chapters(replay)
    got = [c["id"] for c in chs]
    if got != expected_ids():
        raise SystemExit(f"章标签与预期不符\n  实际={got}\n  预期={expected_ids()}")

    def stats(recs: list[dict]) -> tuple[int, int]:
        return len(recs), sum(len(r["text"]) for r in recs)

    records: list[dict] = []
    records.append({"kind": "part", "speaker": "", "text": "第0部　序　（操作说明／チュートリアル）"})
    records.append({"kind": "section", "speaker": "", "text": "※ 原文为游戏内操作说明，非剧情"})
    records.extend(prologue)
    records.append({"kind": "pagebreak", "speaker": "", "text": ""})
    print(f"\n序  {len(prologue):>5} 段 {sum(len(r['text']) for r in prologue):>8} 字")

    by_id = {c["id"]: c for c in chs}
    total_n = total_c = 0
    for season in SEASONS:
        records.append({"kind": "part", "speaker": "", "text": season["title"]})
        names = [n for _, n in season["chapters"]]
        for cid, name in season["chapters"]:
            c = by_id[cid]
            n, chars = stats(c["recs"])
            sp = collections.Counter(r["speaker"] for r in c["recs"] if r["kind"] == "speech")
            head = sp.most_common(3)
            records.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"{name}　（脚本 *{cid}_opning）",
                }
            )
            records.extend(c["recs"])
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            total_n += n
            total_c += chars
            print(f"{cid:<12} {name:<8} {n:>5} 段 {chars:>8} 字  主说话人={head}")

    records.append({"kind": "part", "speaker": "", "text": "附录　系统残留文本"})
    records.append(
        {
            "kind": "section",
            "speaker": "",
            "text": "※ 引擎菜单／变量残留，保留原文，不从正文删除",
        }
    )
    records.extend(tail)
    tn, tc = stats(tail)
    print(f"\n附录 {tn} 段 {tc} 字")

    body_n = len(prologue) + total_n + tn
    body_c = sum(len(r["text"]) for r in prologue) + total_c + tc
    orig_c = sum(len(r["text"]) for r in orig_recs)
    print(f"\n正文合计 {body_n} 段 / {body_c} 字   原书 {len(orig_recs)} 段 / {orig_c} 字")
    if body_n != len(orig_recs) or body_c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out = write_book(
        root=ROOT,
        records=records,
        file="nscript.dat",
        codec="cp932",
        engine="nscripter",
        tag="生肉",
        title="Rose Guns Days（Season 1-4 合订·章节重排）",
        note=(
            "从平铺本重排：部=Season，节=章（脚本 *rgd*_opning / *rgds*_opning 边界）。"
            "正文逐条搬移、一字未删；只新增 part/section/pagebreak 标记。"
            "序为操作说明，附录为引擎残留。"
        ),
    )
    # 自检：写盘后的正文必须与原文一致
    d = json.loads(out.read_text(encoding="utf-8"))
    textkinds = {"speech", "narration", "choice", "text"}
    body = [r for r in d["records"] if r["kind"] in textkinds]
    got_c = sum(len(r["text"]) for r in body)
    print(f"落盘自检：正文 {len(body)} 段 / {got_c} 字  差 {got_c - orig_c:+d}")
    assert len(body) == len(orig_recs) and got_c == orig_c
    assert collections.Counter((r["kind"], r["speaker"], r["text"]) for r in body) == collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in orig_recs
    ), "记录集合发生变化"
    print("记录集合与原书逐一对应 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
