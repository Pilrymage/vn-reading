#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""073 Ne no Kami: `part`-per-file record -> chapter tree.

The shipped record has one `part` per `scenario_chs/*.txt` and nothing else, so
the book shows twelve bare file names (`05_3syou_1`) and no chapter at all.

Chapter evidence (in-container, recomputable)
---------------------------------------------
Every scenario file carries the engine's own save-title command near its head,
in the Chinese translation of this release:

    01_josyou.txt      [セーブタイトル text="序章"]
    02_1syou.txt       [セーブタイトル text="第一章"]
    04_2syou.txt       [セーブタイトル text="第二章"]
    05/06/07_3syou_*   [セーブタイトル text="第三章"]
    08/09/10_4syou_*   [セーブタイトル text="第四章"]
    11/12/13_4.5syou_* [セーブタイトル text="转章"]

`build_nenokami_probe.py` prints them, and `06_3syou_2_h` / `09_4syou_2_h` /
`12_4.5syou_2_h` are the `_h` (adult) scenes inside their chapter — same
save-title, so they stay inside the chapter instead of forming their own.

The route question: this part-1 script contains **no live choice menu**.  The
two menus the developer left in are commented out (`;★選択肢1` … `;★1b選択で
badend.txtへ`), only the `1a` continuation is played, and `badend.txt` is not in
the Chinese `scenario_chs` set at all.  So the book is linear: chapters in file
order, one section per scene file.

`test_script.txt` is the engine's own command reference in Japanese (`\\file：`,
`\\time：` …), not story; it is kept in full but moved to a clearly labelled
appendix so it does not sit inside 转章.

Text is copied verbatim from the shipped record and the sequence is asserted to
be **identical** (same order, 8,006 records, 170,629 chars, delta 0).

Output: data/nitro_records/073-Ne no Kami-tree.json   (original untouched)
Usage:  python build_nenokami_tree.py [--dry]
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emit import TEXT_KINDS, stats, write_book  # noqa: E402

RECORDS = HERE.parent / "data" / "nitro_records"
ROOT = "073-Ne no Kami"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 170629
OLD_RECORDS = 8006

# (part title, [(file stem, section label, cue)]) — part titles are the game's
# own セーブタイトル strings; section labels are the file's place in the chapter.
PARTS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("序章", [
        ("01_josyou", "幕一 · 鞍马山中的两个人", "某月某日　深夜、鞍马　天岳山中"),
    ]),
    ("第一章", [
        ("02_1syou", "幕一 · 恳求她去死", "「拜托了。为了我们人类，请你死去吧」"),
    ]),
    ("第二章", [
        ("04_2syou", "幕一 · 融化的暑气", "「好热……要融化了……」"),
    ]),
    ("第三章", [
        ("05_3syou_1", "幕一 · 浓雾下的京都", "街道被雾气所覆盖"),
        ("06_3syou_2_h", "幕二 · 受卖命的心意（H）", "现在的受卖命……到底是什么样的心情呢"),
        ("07_3syou_3", "幕三 · 无法直视她", "「……抱、抱歉。我现在脑子里一片空白」"),
    ]),
    ("第四章", [
        ("08_4syou_1", "幕一 · 深夜的作战会议", "「不好意思深夜把大家叫了起来」"),
        ("09_4syou_2_h", "幕二 · 艾草的香气（H）", "「抱歉……呢，一直都是我在渴求着受卖命」"),
        ("10_4syou_3", "幕三 · 醒来的早晨", "「嗯……现在是几点……」"),
    ]),
    ("转章", [
        ("11_4.5syou_1", "幕一 · 土御门带来的蛋糕", "那一天，土御门罕见地带了蛋糕来"),
        ("12_4.5syou_2_h", "幕二 · 久违的体温（H）", "「真的……太久没做，身子里都发痒了」"),
        ("13_4.5syou_3", "幕三 · 沉默之后", "……／…………／………………"),
    ]),
    ("附录 · 脚本指令参考（开发文档，非剧情）", [
        ("test_script", "test_script · \\. 指令说明", "引擎自带的命令说明，日文原文"),
    ]),
]


def load_old() -> list[dict]:
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    return d["records"]


def slice_scenes(records: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    cur = None
    for r in records:
        if r["kind"] == "part":
            cur = r["text"].strip()
            out[cur] = []
            continue
        if cur is None:
            raise ValueError(f"text before first part marker: {r['text'][:40]!r}")
        out[cur].append(r)
    return out


def assemble(scenes: dict[str, list[dict]]) -> tuple[list[dict], list[dict]]:
    records: list[dict] = []
    report: list[dict] = []
    for title, members in PARTS:
        records.append({"kind": "part", "speaker": "", "text": title})
        chars = recs = 0
        for stem, label, cue in members:
            body = scenes.get(stem)
            if not body:
                continue
            records.append({"kind": "section", "speaker": "",
                            "text": f"▸ {label}（{stem}）　{cue}"})
            records.extend(body)
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            used = sum(len(r["text"]) for r in body)
            report.append({"part": title, "scene": stem, "label": label,
                           "records": len(body), "chars": used})
            chars += used
            recs += len(body)
        report.append({"part": title, "scene": "小计", "label": "",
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
    scenes = slice_scenes(old)
    want = {stem for _t, ms in PARTS for stem, _l, _c in ms}
    print(f"scenes in record={len(scenes)} covered={len(want)}")
    print(f"missing from PARTS={sorted(want - set(scenes))} "
          f"unplaced={sorted(set(scenes) - want)}")
    assert want == set(scenes), "PARTS must cover every scenario file exactly once"
    records, report = assemble(scenes)
    for row in report:
        print(f"  {row['part'][:22]:<24} {row['scene']:<16} {row['records']:>5}段 "
              f"{row['chars']:>6}字  {row['label'][:22]}")
    checks = verify(old, records)
    print("checks:", json.dumps({k: v for k, v in checks.items() if k != "new_stats"},
                                ensure_ascii=False, indent=1))
    if "--dry" in argv:
        return 0

    note = (
        "结构重排（tree 版，原记录 073-Ne no Kami.json 未改动）："
        "root.pfs（pf6 明文）内的 scenario_chs/*.txt 每个文件都带引擎的存档标题命令，"
        "汉化版已译出——01_josyou=序章、02_1syou=第一章、04_2syou=第二章、"
        "05/06/07_3syou_*=第三章、08/09/10_4syou_*=第四章、11/12/13_4.5syou_*=转章，"
        "故章界不是推测而是剧本自带；_h 三个文件是同章的成人场景，留在原章内。"
        "本部分是单线：两处菜单在脚本里被注释掉（;★選択肢1 … ;★1b選択でbadend.txtへ），"
        "只播放 1a 分支，且汉化 scenario_chs 里没有 badend.txt，故不分线。"
        "test_script.txt 是引擎命令说明（日文开发文档，\\file：\\time： 等），"
        "全量保留但移到『附录 · 脚本指令参考』，不混在转章里。"
        "章内按文件名顺序（01,02,04…13）＝剧本顺序，节标题取自各场首句。"
        "正文逐条沿用原记录，顺序完全一致：段数 8006、字数 170629，字数差 0。"
    )
    out = write_book(root=NEW_ROOT, records=records,
                     file="root.pfs!scenario_chs/*.txt", codec="utf-8",
                     engine="artemis", tag="熟肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
