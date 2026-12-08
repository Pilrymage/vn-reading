#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""105 Kana Imouto: flat (alphabetically ordered) record -> chapter tree.

What the shipped record gets wrong
----------------------------------
`ISC` is an `SM2MPX10` archive stored **alphabetically** (`ED1 … ED6, EV00 …
EV4A, LOAD, MAIN, …`), and `extract_light_kana.py` emitted it in that order, so
the book opens with the six ending scripts and only then starts the story.
Every `part` heading is a bare script code (`ED1`, `EV21`), so nothing in the
book says what a chapter is.

Order evidence (in-container, recomputable)
-------------------------------------------
`MAIN.ISF` is the story dispatcher: opcode `0x02` = "run this script", `0x01` =
"back to TITLE".  Its operand stream lists the scenes in playing order:

    EV00, EV01, [TITLE], EV11, EV21, EV22, EV23, EV24, EV242, EV25, EV26,
    EV31, EV32, EV33, EV341, EV341A, EV341B, EV342, EV36, EV37,
    EV41, EV42, EV43, EV432, EV44, EV45, EV46, EV462A, EV462B, EV463,
    EV47A, EV47B, EV472, EV473, EV48, EV482A, EV482B, EV49A, EV49B,
    EV49B2, EV49B3, EV494, EV40A, EV40B, EV4A,
    ED1, STAFF_K, [TITLE], ED2, STAFF_K, … ED6, [TITLE]

`OMAKE.ISF` (the ending gallery) runs `ED1 … ED6`, each followed by a staff
roll, which pins the `ED*` scripts as the **six endings** — the count the
publisher documents for this title.

Chapter split: the script code itself is `EV<scene>` with the leading digit the
chapter (`EV1x` → 第一章 … `EV4x` → 第四章) and `EV01` the prologue; `EV242`,
`EV341A`, `EV432`, `EV462A` … are branch variants of the scene in front of them
and are kept adjacent, in `MAIN` order.  The Chinese release ships no on-screen
chapter titles (grep for `第…章` / week-day cards finds none), so the chapter
names below are editorial labels taken from each chapter's opening line.

Text is not re-extracted
------------------------
Each script slice is copied **verbatim** from the shipped record, so no line can
be re-cleaned, re-encoded or dropped.  Only the order of the slices changes and
only `part` / `section` / `pagebreak` records are added; the check at the end
asserts the multimap of (kind, speaker, text) is bit-identical and that the
character total is unchanged (delta must be 0).

Output: data/nitro_records/105-Kana Imouto-tree.json   (original untouched)
Usage:  python build_kana_tree.py [--dry]
"""
from __future__ import annotations

import io
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emit import TEXT_KINDS, stats, write_book  # noqa: E402

RECORDS = HERE.parent / "data" / "nitro_records"
ROOT = "105-Kana Imouto"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 230375
OLD_RECORDS = 16028

# part title -> scene scripts, in MAIN dispatch order (scenes renamed for the
# reader; the script code stays visible so every heading is checkable).
PARTS: list[tuple[str, list[str]]] = [
    ("序章 · 回忆", ["EV01"]),
    ("第一章 · 妹妹", ["EV11"]),
    ("第二章 · 远足的那个夏天",
     ["EV21", "EV22", "EV23", "EV24", "EV242", "EV25", "EV26"]),
    ("第三章 · 暑假",
     ["EV31", "EV32", "EV33", "EV341", "EV341A", "EV341B", "EV342", "EV36", "EV37"]),
    ("第四章 · 毕业与手术",
     ["EV41", "EV42", "EV43", "EV432", "EV44", "EV45", "EV46", "EV462A",
      "EV462B", "EV463", "EV47A", "EV47B", "EV472", "EV473", "EV48",
      "EV482A", "EV482B", "EV49A", "EV49B", "EV49B2", "EV49B3", "EV494",
      "EV40A", "EV40B", "EV4A"]),
    ("结局 · 六种终幕",
     ["ED1", "ED2", "ED3", "ED4", "ED4B", "ED5", "ED5B", "ED6"]),
]

# One-line cue per scene, written for the reader from the scene's own opening
# narration.  Recorded here instead of guessed in code so the mapping is
# reviewable; -v marks the two variant scripts.
CUES = {
    "EV01": "偶尔，我会想起她来",
    "EV11": "我有一个妹妹",
    "EV21": "第一次失恋的那个夏天，全家去远足",
    "EV22": "加奈也到了入院期",
    "EV23": "三人组闯进病房",
    "EV24": "512 号室",
    "EV242": "理科课上的插曲（分歧变体）",
    "EV25": "加奈的手滑了",
    "EV26": "全校授业参观日",
    "EV31": "积雨云与泳池",
    "EV32": "接送加奈上学的日子",
    "EV33": "夏日阳光最盛的时候",
    "EV341": "少年：你是藤堂的哥哥吧",
    "EV341A": "勇太接送的第一天（变体）",
    "EV341B": "暑假到了（变体）",
    "EV342": "见到须摩子叔母的那一天",
    "EV36": "到了学期末",
    "EV37": "敲门，里面在翻箱倒柜",
    "EV41": "毕业典礼",
    "EV42": "老实说并没有想来参加",
    "EV43": "出院与入院之间",
    "EV432": "鹿岛夕美（变体）",
    "EV44": "双亲回老家的夜里",
    "EV45": "病房前撞见勇太",
    "EV46": "加奈今天出院",
    "EV462A": "体操服（变体）",
    "EV462B": "明天又要回医院（变体）",
    "EV463": "加奈换好衣服回房间之后",
    "EV47A": "哥哥，你来了",
    "EV47B": "两周没去探望之后",
    "EV472": "走廊上想起加奈的病",
    "EV473": "加奈在哭",
    "EV48": "全家一起去看望加奈",
    "EV482A": "「欢迎回来」",
    "EV482B": "「欢迎」——意外的沉着",
    "EV49A": "和加奈散步，黄昏时分",
    "EV49B": "搬家的临时工",
    "EV49B2": "波浪声传来",
    "EV49B3": "到家时天已经黑了",
    "EV494": "加奈哭了",
    "EV40A": "医生与父亲的对话",
    "EV40B": "盆栽能带回去吗",
    "EV4A": "结果——奇迹",
    "ED1": "移植成功，崭新的人生",
    "ED2": "夏天",
    "ED3": "移植后三周，七周后",
    "ED4": "时间慢慢流逝",
    "ED4B": "三天后（ED4 补章）",
    "ED5": "生命宣告完结的十分钟后",
    "ED5B": "短章（ED5 补章）",
    "ED6": "靠在墙边的身影",
}


def load_old() -> tuple[dict, list[dict]]:
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    return d, d["records"]


def slice_scenes(records: list[dict]) -> dict[str, list[dict]]:
    """Split the shipped record by its `part` markers (one per .ISF file)."""
    out: dict[str, list[dict]] = {}
    cur = None
    for r in records:
        if r["kind"] == "part":
            cur = r["text"].strip().upper()
            out[cur] = []
            continue
        if cur is None:
            raise ValueError(f"text before first part marker: {r['text'][:40]!r}")
        out[cur].append(r)
    return out


def assemble(scenes: dict[str, list[dict]]) -> tuple[list[dict], list[dict]]:
    records: list[dict] = []
    report: list[dict] = []
    for title, names in PARTS:
        records.append({"kind": "part", "speaker": "", "text": title})
        chars = recs = 0
        for i, nm in enumerate(names):
            body = scenes.get(nm)
            if not body:
                continue
            cue = CUES.get(nm, "")
            head = f"▸ {nm}" + (f"　{cue}" if cue else "")
            records.append({"kind": "section", "speaker": "", "text": head})
            records.extend(body)
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            used = sum(len(r["text"]) for r in body)
            report.append({"part": title, "scene": nm, "cue": cue,
                           "records": len(body), "chars": used})
            chars += used
            recs += len(body)
        report.append({"part": title, "scene": "小计", "cue": "",
                       "records": recs, "chars": chars})
    return records, report


def verify(old: list[dict], new: list[dict]) -> dict:
    old_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in old if r["kind"] in TEXT_KINDS]
    new_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in new if r["kind"] in TEXT_KINDS]
    old_chars = sum(len(t[2]) for t in old_txt)
    new_chars = sum(len(t[2]) for t in new_txt)
    assert old_chars == new_chars == OLD_CHARS, (old_chars, new_chars)
    assert len(old_txt) == len(new_txt) == OLD_RECORDS, (len(old_txt), len(new_txt))
    # order deliberately changed (archive order -> MAIN order), so equality is
    # asserted on the multiset of records: same text, nothing lost, nothing new
    same_multiset = Counter(old_txt) == Counter(new_txt)
    assert same_multiset, "record multiset differs"
    assert new_txt != old_txt, "order was supposed to change"
    return {
        "old_records": len(old_txt), "new_records": len(new_txt),
        "old_chars": old_chars, "new_chars": new_chars,
        "chars_delta": new_chars - old_chars,
        "multiset_identical": same_multiset,
        "order_changed": new_txt != old_txt,
        "old_parts": sum(1 for r in old if r["kind"] == "part"),
        "old_sections": sum(1 for r in old if r["kind"] == "section"),
        "new_parts": sum(1 for r in new if r["kind"] == "part"),
        "new_sections": sum(1 for r in new if r["kind"] == "section"),
        "new_pagebreaks": sum(1 for r in new if r["kind"] == "pagebreak"),
        "heading_chars": sum(len(r["text"]) for r in new
                             if r["kind"] in ("part", "section")),
        "old_heading_chars": sum(len(r["text"]) for r in old
                                 if r["kind"] in ("part", "section")),
        "old_stats": {}, "new_stats": stats(new),
    }


def main(argv: list[str]) -> int:
    _d, old = load_old()
    scenes = slice_scenes(old)
    missing = {n for _t, names in PARTS for n in names} - set(scenes)
    extra = set(scenes) - {n for _t, names in PARTS for n in names}
    print(f"scenes in record={len(scenes)} covered={sum(len(n) for _t, n in PARTS)}")
    print(f"missing from PARTS={sorted(missing)}  in record but unplaced={sorted(extra)}")
    assert not missing and not extra, "PARTS must cover every scene script exactly once"
    records, report = assemble(scenes)
    for row in report:
        print(f"  {row['part'][:18]:<20} {row['scene']:<8} {row['records']:>5}段 "
              f"{row['chars']:>6}字  {row['cue'][:26]}")
    checks = verify(old, records)
    print("checks:", json.dumps({k: v for k, v in checks.items()
                                 if k not in ("old_stats", "new_stats")},
                                ensure_ascii=False, indent=1))
    if "--dry" in argv:
        return 0

    note = (
        "结构重排（tree 版，原记录 105-Kana Imouto.json 未改动）："
        "ISC 是 SM2MPX10 归档，**按文件名字母序**存放（ED1…ED6 在 EV 之前），"
        "原记录照抄归档序，故书一开场就是六个结局。本版按 ISC 内 MAIN.ISF 的调度序重排："
        "MAIN 用 0x02 依次调用 EV00、EV01、EV11、EV21…EV4A、ED1…ED6（0x01=回标题），"
        "OMAKE.ISF（结局回放廊）以 ED1…ED6 各接一段 STAFF 串起，"
        "据此判定 ED* 为六个结局（与发行方公布的 6 结局一致）。"
        "分章取脚本号首位：EV1x=第一章、EV2x=第二章、EV3x=第三章、EV4x=第四章，EV01 为序章；"
        "EV242/EV341A/EV341B/EV432/EV462A/EV462B/EV482A/EV482B 为前一场景的分支变体，按 MAIN 序紧邻保留。"
        "游戏内无章节字幕（全文扫不到『第…章』或日期卡），章名与每场小标题为编辑标注，取自该场首句。"
        "正文逐条沿用原记录（未重新解码、未清洗），只重排顺序并加 part/section/pagebreak；"
        "记录多重集与原记录完全相同、段数 16028、字数 230375，字数差 0。"
    )
    out = write_book(root=NEW_ROOT, records=records,
                     file="ISC (SM2MPX10) -> ED*.ISF / EV*.ISF (Ikura GDL, SECRETFILTER100a)",
                     codec="gbk", engine="ikura-gdl", tag="熟肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
