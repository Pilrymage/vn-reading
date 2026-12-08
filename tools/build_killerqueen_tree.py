#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `054-Killer Queen` as a route x day book (no text touched).

What the script itself declares
-------------------------------
`nscript.dat` is a Chinese-patched NScripter script.  Two structures are stated
by the game, not guessed:

1. a **scenario select** at `*loop3`, the menu right after `New Game`:

        if %0 ==1 : ... goto *KQA0101      咲实編
        if %0 ==2 : ... goto *KQB0101      丽佳編
        if %0 ==3 : ... goto *KQC0101      渚編
        if %0 ==4 : ... goto *KQD0101      まとめ編

2. an **episode table** in the flag comments at `*start`:

        ;１＝エピソード１開放 … ;６＝エピソード４開放
        ;３＝渚ルートのみをクリアした状態
        ;４＝かりんルートのみをクリアした状態
        ;５＝エピソード４開放

   i.e. エピソード1 = 咲实編, 2 = 丽佳編, 3-1 = 渚編, 3-2 = かりん(卡琳)編,
   4 = まとめ編 — five episodes, with かりん being the second arm of a *choice*
   inside 渚編 rather than a menu entry:

        ;■卡琳ルート分岐
        csel "「一个人去确认」",*KQC1,"「大家一起去确认」",*KQC2

Every scene also carries a header comment naming its own slot:

        ;// ファイル名　　：KQA0201
        ;// シナリオ区分　：咲实編２日目
        ;// 特記事項　　　：２日目開始 / ２日目終了 / 咲実編エピローグ

so the day boundaries inside a route are the script's, not the builder's.

Text is never edited and no record is dropped: the flat book's 37,342 records
are partitioned into parts/sections and re-emitted in the same relative order
(only カ琳編, physically parked at the end of the file, moves forward to its
episode-numbered slot 3-2).  Character counts must match exactly.

Output: data/nitro_records/054-Killer Queen-tree.json (new file; the flat
original stays untouched), plus data/engine_trials/struct_kq.json.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_killerqueen_probe as P  # noqa: E402
from emit import write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "054-Killer Queen.json"
TRIAL = DATA / "engine_trials" / "struct_kq.json"
ROOT = "054-Killer Queen-tree"

SCENE = re.compile(r"^KQ([A-D])(\d\d)(\d\d)$")
KARIN = re.compile(r"^卡琳(\d\d)(\d\d)$")

PART_TITLES = {
    "A": "第1部　咲实编（エピソード１）",
    "B": "第2部　丽佳编（エピソード２）",
    "C": "第3部　渚编（エピソード３−１）",
    "K": "第4部　卡琳编（エピソード３−２ · 渚编分歧的另一支）",
    "D": "第5部　まとめ编（エピソード４）",
}
DAY_NAMES = {1: "第1日目", 2: "第2日目", 3: "第3日目", 4: "第4日目"}
# a day whose last scene exists only as a header comment (its body is the 回想
# block that follows), so the span end has to come from the script, not records
EPILOGUE = {"A4": "KQA0405", "B3": "KQB0311", "C3": "KQC0308", "D3": "KQD0311"}
# labels that carry no story at all
APPENDIX = ["title2", "OMAKE", "NGVOICE"]


def key_of(rec: dict, last: tuple[str, int] | None) -> tuple[str, int] | None:
    """(route letter, day) for one record, or None for the appendix."""
    lab = rec["label"]
    m = SCENE.match(lab)
    if m:
        return (m.group(1), int(m.group(2)))
    if lab == "KQC1":
        return ("C", 2)
    if lab == "KQC2":
        m = KARIN.match(rec.get("mark") or "")
        return ("K", int(m.group(1))) if m else ("K", 2)
    if lab.startswith("memo") and last:
        # 回想モード blocks sit inside the scene they belong to; they carry no
        # header of their own, so they inherit the running scene's day.
        return last
    if lab in APPENDIX:
        return None
    raise SystemExit(f"记录落在未知 label：{lab!r} text={rec['text'][:40]!r}")


def main() -> int:
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_recs = orig["records"]
    got_all = P._normalise_like_emit(P.replay())
    replay = [r for r in got_all if r["kind"] != "pagebreak"]
    same = len(replay) == len(orig_recs) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(replay, orig_recs)
    )
    if not same:
        raise SystemExit("replay 与原记录不一致，拒绝重建")
    print(f"回放校验：{len(replay)} 段  与原书逐条一致 ✓（replay 另产生 {len(got_all) - len(replay)} 条 pagebreak，"
          f"平铺原书是在 emit 修复之前写的，所以一条都没有）")

    groups: collections.OrderedDict[tuple[str, int], list[dict]] = collections.OrderedDict()
    appendix: collections.OrderedDict[str, list[dict]] = collections.OrderedDict()
    last = None
    for r in replay:
        k = key_of(r, last)
        if k is None:
            appendix.setdefault(r["label"], []).append(r)
            continue
        last = k
        groups.setdefault(k, []).append(r)

    def stats(recs: list[dict]) -> tuple[int, int]:
        return len(recs), sum(len(r["text"]) for r in recs)

    order = sorted(groups, key=lambda k: ("ABCKD".index(k[0]), k[1]))
    records: list[dict] = []
    trial: dict = {"book": ROOT, "source": str(P.SCRIPT), "parts": []}
    total_n = total_c = 0
    cur_part = None
    for k in order:
        letter, day = k
        recs = groups[k]
        labels = []
        for r in recs:
            if not labels or labels[-1] != r["label"]:
                labels.append(r["label"])
        n, chars = stats(recs)
        total_n += n
        total_c += chars
        sp = collections.Counter(r["speaker"] for r in recs if r["kind"] == "speech")
        part = PART_TITLES[letter]
        if part != cur_part:
            records.append({"kind": "part", "speaker": "", "text": part})
            trial["parts"].append({"part": part, "sections": []})
            cur_part = part
        head = DAY_NAMES.get(day, f"第{day}日目")
        kq = [l for l in labels if l.startswith("KQ")]
        memos = [l for l in labels if l.startswith("memo")]
        note = ""
        if letter == "A" and day == 4:
            note = "エピローグ"
        if letter == "B" and day == 3:
            note = "エピローグ"
        if letter == "C" and day == 3:
            note = "エピローグ"
        if letter == "K" and day == 3:
            note = "エピローグ"
        if letter == "D" and day == 3:
            note = "エピローグＢ＝ハッピーエンド"
        if letter == "K":
            marks = [r["mark"] for r in recs if r.get("mark")]
            span = f"脚本 KQC2 · {marks[0]}–{marks[-1]}" if marks else "脚本 KQC2"
        else:
            end = EPILOGUE.get(f"{letter}{day}", kq[-1] if kq else "?")
            span = f"脚本 {kq[0]}–{end}" if kq else "脚本 ?"
        extra = []
        if memos:
            extra.append("含回想 " + "/".join(memos))
        if note:
            extra.append(note)
        sec = f"{head}　（{span}{('，' + '、'.join(extra)) if extra else ''}）"
        records.append({"kind": "section", "speaker": "", "text": sec})
        if letter == "C" and day == 2:
            # the one real choice in the whole script sits at the end of
            # KQC0203; its two arms are KQC1 (rejoins) and KQC2 (卡琳編).
            first_choice = next((i for i, r in enumerate(recs) if r["kind"] == "choice"), None)
            first_kqc1 = next((i for i, r in enumerate(recs) if r["label"] == "KQC1"), None)
            if first_choice is None or first_kqc1 is None:
                raise SystemExit("KQC0203 的分歧或 KQC1 支线未找到，拒绝重建")
            records.extend(recs[:first_choice])
            records.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": "◇ 分歧点：卡琳ルート　「一个人去确认」→ KQC1 支线（回到主线）；"
                            "「大家一起去确认」→ 卡琳编（第4部）",
                }
            )
            records.extend(recs[first_choice:first_kqc1])
            records.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": "▸ 选「一个人去确认」：KQC1 支线（之后回到 2 日目主线）",
                }
            )
            records.extend(recs[first_kqc1:])
        else:
            records.extend(recs)
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        trial["parts"][-1]["sections"].append(
            {
                "section": sec,
                "labels": labels,
                "records": n,
                "chars": chars,
                "top_speakers": sp.most_common(3),
            }
        )
        print(f"{letter}{day}  {sec[:52]:<54} {n:>5} 段 {chars:>7} 字  主说话人={sp.most_common(3)}")

    records.append({"kind": "part", "speaker": "", "text": "附录　おまけ与引擎残留"})
    trial["parts"].append({"part": "附录　おまけ与引擎残留", "sections": []})
    tail_n = tail_c = 0
    for lab in APPENDIX:
        recs = appendix.pop(lab, [])
        if not recs:
            continue
        n, chars = stats(recs)
        tail_n += n
        tail_c += chars
        title = {"title2": "引擎残留文本（脚本 *title2，立ち位置／画像／エフェクト说明）",
                 "OMAKE": "おまけ剧本（脚本 OMAKE）",
                 "NGVOICE": "ＮＧボイス（脚本 NGVOICE，其他路线的台词去粗）"}[lab]
        records.append({"kind": "section", "speaker": "", "text": title})
        records.extend(recs)
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        trial["parts"][-1]["sections"].append(
            {"section": title, "labels": [lab], "records": n, "chars": chars}
        )
        print(f"附录 {lab:<8} {n:>5} 段 {chars:>7} 字")
    if appendix:
        raise SystemExit(f"未归类的附录 label：{list(appendix)}")

    body_n = total_n + tail_n
    body_c = total_c + tail_c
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
        tag="熟肉",
        title="Secret Game -KILLER QUEEN-（五编合订·路线重排）",
        note=(
            "从平铺本重排：部=エピソード（咲实/丽佳/渚/卡琳/まとめ），节=脚本自报的"
            "「N日目」（*KQx 的 シナリオ区分 注释）。卡琳编是渚编 2 日目 csel 分歧的另一支"
            "（脚本 KQC2，物理位置在文件末尾，按エピソード 3-2 前移到まとめ编之前）。"
            "正文逐条搬移、一字未删；只新增 part/section 标记。"
        ),
    )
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

    trial["total"] = {"parts": len(trial["parts"]), "records": body_n, "chars": body_c}
    trial["flat"] = {"records": len(orig_recs), "chars": orig_c}
    TRIAL.write_text(json.dumps(trial, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"结构诊断 -> {TRIAL.relative_to(DATA)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
