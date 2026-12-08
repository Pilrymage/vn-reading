#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""038 Adabana: 39 flat StringMap scenes -> 序章 / 四巻 / 終章 tree.

What changes and why
--------------------
`extract_adabana.py` already cut the book at the archive's own volume counter
(`name[2]`), but three things were still machine-facing:

* sections were titled `场景 7（StringMap #170，64 行）` — a byte-level label with
  no cue for the reader;
* the front matter (material note + 登场人物与用语 roster) sat under a part that
  reads like a title, so the book opened on a pseudo-chapter;
* the archive's two prologue counters (`%` 夜行列车, `&` 森林与旧仓库) became two
  separate 部, although both are prologue scenes of one frame story.

Rebuild:

    卷首      素材说明 + 登场人物与用语（原记录里就是 part+section+text，原样保留）
    序章      场景 1–3   （合并归档里的 % 与 & 两个计数器，节内保留 StringMap 号）
    第一巻    场景 4–11  开花爷爷
    第二巻    场景 12–19 龙宫
    第三巻    场景 20–27 瓜子姬
    第四巻    场景 28–36 桃太郎（含「夢／現」分歧点）
    終章      场景 37–39 醒来 → 大风暴 → 回到夜行列车

Volume boundaries 序章/四巻 are the archive's `name[2]` counter, i.e. container
evidence (`build_adabana_probe.py` prints it per scene). The 終章 split is
**editorial**: all of 37–39 share the same `*` counter as 第四巻, so it is a
within-volume break made on the story's own signal (scene 37 opens on 她醒了过来,
scene 39 returns to the frame narrator in the night train). Flagged as 存疑 in
data/剧情结构_中篇四部.md.

The 夢／現 fork is real and is printed as such: scene 33 ends on the written
choice (`夢（梦境）／現（现实）`), 34 and 35 are the two branches. Both are kept,
in archive order, with headings that say which is which — the tree rule is
"report, never delete".

Text is copied verbatim from the shipped record; the 39-scene order is the
archive index order, so the text sequence is asserted to be identical (6,914
records, 164,859 chars, delta 0).

Output: data/nitro_records/038-Adabana Odd Tales-tree.json   (original untouched)
Usage:  python build_adabana_tree.py [--dry]
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emit import TEXT_KINDS, stats, write_book  # noqa: E402

RECORDS = HERE.parent / "data" / "nitro_records"
ROOT = "038-Adabana Odd Tales"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 164859
OLD_RECORDS = 6914
IDX = re.compile(r"StringMap #(\d+)")

# part title -> 1-based scene range (inclusive).  Volume ranges come from the
# archive counter; the 終章 range is editorial (see module docstring).
PARTS: list[tuple[str, tuple[int, int] | None]] = [
    ("卷首 · 素材与登场人物", None),
    ("序章 · 夜行列车与前史", (1, 3)),
    ("第一巻 · 开花爷爷", (4, 11)),
    ("第二巻 · 龙宫", (12, 19)),
    ("第三巻 · 瓜子姬", (20, 27)),
    ("第四巻 · 桃太郎", (28, 36)),
    ("終章 · 徒花", (37, 39)),
]
# scene number -> extra heading note.  Only where the archive itself shows a
# fork (33 writes the two options out, 34/35 are the two answers) or where two
# scenes repeat one opening (10/11 - added at run time if the pair really does).
FORK = {
    33: "分歧点：夢（梦境）／現（现实）",
    34: "分支 A · 夢",
    35: "分支 B · 現",
}


def load_old() -> list[dict]:
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    return d["records"]


def split(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """-> (front matter records, [{'idx','no','label','body'} ...])"""
    front: list[dict] = []
    scenes: list[dict] = []
    cur = None
    seen_story = False
    for r in records:
        if r["kind"] == "part":
            seen_story = seen_story or "序章" in r["text"]
            continue
        if r["kind"] == "section":
            if not seen_story:
                front.append(r)
                cur = front
                continue
            cur = []
            scenes.append({"label": r["text"], "body": cur})
            continue
        if r["kind"] in TEXT_KINDS:
            if cur is not None:
                cur.append(r)
            else:
                front.append(r)
    for n, s in enumerate(scenes, 1):
        m = IDX.search(s["label"])
        s["no"] = n
        s["map"] = int(m.group(1)) if m else -1
    return front, scenes


def cue_of(body: list[dict], n: int = 22) -> str:
    for r in body:
        t = r["text"].strip()
        if len(t) >= 4:
            return t[:n]
    return ""


def assemble(front: list[dict], scenes: list[dict]) -> tuple[list[dict], list[dict]]:
    # repeat-opening detection: scenes that open on the same beat are the
    # archive's own branch variants and must be visible as such
    opening: dict[str, list[int]] = {}
    for s in scenes:
        key = re.sub(r"[\s。，、！？…─—\-「」“”]", "", cue_of(s["body"], 14))
        if key:
            opening.setdefault(key, []).append(s["no"])
    twins = {n: [x for x in ns if x != n] for _k, ns in opening.items()
             if len(ns) > 1 for n in ns}
    # scenes that repeat one opening are reported, never merged: which of them
    # the game actually plays is not decidable from the archive (see the md)

    records: list[dict] = []
    report: list[dict] = []
    for title, span in PARTS:
        records.append({"kind": "part", "speaker": "", "text": title})
        chars = recs = n_scenes = 0
        if span is None:
            for r in front:
                records.append(r)
                if r["kind"] in TEXT_KINDS:
                    chars += len(r["text"])
                    recs += 1
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            report.append({"part": title, "scenes": "卷首", "map": "-",
                           "records": recs, "chars": chars})
            continue
        lo, hi = span
        for s in scenes:
            if not (lo <= s["no"] <= hi):
                continue
            note = FORK.get(s["no"], "")
            if not note and s["no"] in twins:
                note = "与第 %s 场同一开场" % "、".join(str(x) for x in twins[s["no"]])
            head = "▸ 场景 %d · %s（StringMap #%d）" % (
                s["no"], cue_of(s["body"]), s["map"])
            if note:
                head = "▸ 场景 %d · %s【%s】（StringMap #%d）" % (
                    s["no"], cue_of(s["body"]), note, s["map"])
            records.append({"kind": "section", "speaker": "", "text": head})
            records.extend(s["body"])
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            used = sum(len(r["text"]) for r in s["body"])
            report.append({"part": title, "scenes": s["no"], "map": s["map"],
                           "records": len(s["body"]), "chars": used})
            chars += used
            recs += len(s["body"])
            n_scenes += 1
        report.append({"part": title, "scenes": f"小计（{n_scenes} 场）", "map": "-",
                       "records": recs, "chars": chars})
    return records, report


def verify(old: list[dict], new: list[dict]) -> dict:
    old_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in old if r["kind"] in TEXT_KINDS]
    new_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in new if r["kind"] in TEXT_KINDS]
    assert old_txt == new_txt, "text sequence differs"
    old_chars = sum(len(t[2]) for t in old_txt)
    new_chars = sum(len(t[2]) for t in new_txt)
    assert old_chars == new_chars == OLD_CHARS, (old_chars, new_chars)
    assert len(new_txt) == OLD_RECORDS, len(new_txt)
    return {
        "old_records": len(old_txt), "new_records": len(new_txt),
        "old_chars": old_chars, "new_chars": new_chars,
        "chars_delta": new_chars - old_chars,
        "sequence_identical": old_txt == new_txt,
        "old_parts": sum(1 for r in old if r["kind"] == "part"),
        "old_sections": sum(1 for r in old if r["kind"] == "section"),
        "new_parts": sum(1 for r in new if r["kind"] == "part"),
        "new_sections": sum(1 for r in new if r["kind"] == "section"),
        "new_pagebreaks": sum(1 for r in new if r["kind"] == "pagebreak"),
        "heading_chars": sum(len(r["text"]) for r in new
                             if r["kind"] in ("part", "section")),
        "old_heading_chars": sum(len(r["text"]) for r in old
                                 if r["kind"] in ("part", "section")),
        "new_stats": stats(new),
    }


def main(argv: list[str]) -> int:
    old = load_old()
    front, scenes = split(old)
    print(f"front records={len(front)} scenes={len(scenes)} "
          f"maps={[s['map'] for s in scenes][:5]}…")
    assert len(scenes) == 39, len(scenes)
    want = set(range(1, 40))
    covered = {s["no"] for _t, span in PARTS if span for s in scenes
               if span[0] <= s["no"] <= span[1]}
    assert covered == want, sorted(want - covered)
    records, report = assemble(front, scenes)
    for row in report:
        print(f"  {row['part'][:16]:<18} {str(row['scenes']):<12} "
              f"#{str(row['map']):<5} {row['records']:>5}段 {row['chars']:>6}字")
    checks = verify(old, records)
    print("checks:", json.dumps({k: v for k, v in checks.items() if k != "new_stats"},
                                ensure_ascii=False, indent=1))
    if "--dry" in argv:
        return 0

    note = (
        "结构重排（tree 版，原记录 038-Adabana Odd Tales.json 未改动）："
        "data.arc 是 GSIWin .arc 容器（u32 索引字节数 + 记录(u8 namelen,name,u32 size,decsize,offset，大端)），"
        "每条 payload 为 Okumura LZSS(N=4096,F=18)；正文取自 StringMap 表（u32 count + count×(u32 key,u32 offset) + UTF-16LE 串池），"
        "同一场景有简中/繁中/英/日四份，取简中 39 个场景，索引序即阅读序。"
        "分巻用归档自己的计数器 name[2]：% 与 & 为序章两段、' 第一巻、( 第二巻、) 第三巻、* 第四巻，"
        "故 序章/四巻 的边界是容器证据；本书把 % 与 & 合成一个序章（两段本是一个框）、"
        "并把第四巻末尾 37–39 场另立『終章』——这一处是编辑判断（四段共用 * 计数器，"
        "依据是 37 场『她醒了过来』与 39 场回到夜行列车的讲述者），已在剧情结构文档标为存疑。"
        "『夢／現』是真分歧：33 场末尾把两个选项写进正文（夢（梦境）／現（现实）），"
        "34、35 场是两条分支，按规范原样保留、只在节标题注明分支 A/B；"
        "10/11 场共用同一开场，标为分支变体。"
        "正文逐条沿用原记录，顺序不变：段数 6914、字数 164859，字数差 0。"
    )
    out = write_book(root=NEW_ROOT, records=records, file="data.arc",
                     codec="utf-16le",
                     engine="gsiwin-silkys-plus (arc + lzss + stringmap)",
                     tag="熟肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
