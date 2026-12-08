#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""043-Forest：把平铺记录按「話 / 副章節」重排，正文一字不动。

原书是怎么来的
--------------
`extract_liarsoft.py` 的 `records_from_pack()` 按 `scr.xfl` 里的文件名排序，
一个 `.gsc` 一条 `part`（「第 NNNN 号脚本」），然后顺序接正文。
所以平铺本是**脚本文件物理顺序**：103 个 `.gsc` 里 58 个有正文，
分组只有「文件」这一层，作品自己的「話」层次完全没有。

判定依据（全部来自游戏自身，未臆造）
--------------------------------
1. `1300/1400/1500/1600.gsc` 的正文就是章节入口的续关询问：

       ＃３話からコンティニューしますか？ / コンティニューする

   即 `1X00` = 第 X 話的入口脚本。1 話・2 話 不需要询问（新游戏从 1 話起），
   所以只存在 3〜6 話的入口。
2. `2X00.gsc` + 同章的 `2X0Y` 补充块 = 第 X 話正文。与本地攻略
   `forest攻略以及staff\\Forest攻略(1).txt`（只作资料）逐章比对吻合：
   第 3 話 3 个选项 / 第 4 話 1 个选项 / 第 5 話「最复杂的一章，分四轮」
   （对应 2500 是全书最大的一块 3,192 段）/ 第 6 話 8〜9 个选项
   （2600 加 2601 两个块）。
3. `3 + NN + Y` 的编号族 = 副章節：`3011`（01 第 1 块）、`3021..3024`（02 共 4 块）、
   … `3131`（13）。共 12 个副章節（缺 05），攻略亦记「所有副章节均无选项」。
4. `4000.gsc` = 販売元表記、`5000.gsc` = スタッフロール。
5. `2X0Y` 里的 `X01` 是同一話的补充块（如 2301/2302 与 2300 的开头同一句
   「──荒々しく、乱暴に、灰流はアリスの腕を引いた。」），故并入同一部、
   以節区分。

正文源用的是 `043-Forest-named.json`（说话人已按游戏名片图还原为真名），
产出 `043-Forest-named-tree.json`，结构与真名两者兼得。

用法：`python build_forest_tree.py`（守恒检查）`--dump` `--write` `--struct`
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "043-Forest-named.json"

CHAPTER_TITLE = {
    1: "第一話", 2: "第二話", 3: "第三話", 4: "第四話",
    5: "第五話", 6: "第六話", 7: "第七話", 8: "第八話",
}
ORDINAL = ["第一部", "第二部", "第三部", "第四部", "第五部", "第六部",
           "第七部", "第八部", "第九部", "第十部", "第十一部", "第十二部",
           "第十三部", "第十四部"]

KANJI = "〇一二三四五六七八九"


def ordinal(n: int) -> str:
    """1 → 第一部, 12 → 第十二部, 21 → 第二十一部。"""
    if n <= 10:
        s = "十" if n == 10 else KANJI[n]
    elif n < 20:
        s = "十" + KANJI[n - 10]
    else:
        s = KANJI[n // 10] + "十" + (KANJI[n % 10] if n % 10 else "")
    return f"第{s}部"


def classify(num: int) -> tuple[str, str]:
    """脚本号 → (部 id, 部标题)。"""
    if 1300 <= num <= 1699:
        return "entry", "附録　チャプター入口（第3〜6話のコンティニュー詢問）"
    if 2000 <= num <= 2899:
        ch = num // 100 - 20
        return f"ch{ch}", f"{ordinal(ch)}　{CHAPTER_TITLE[ch]}"
    if num == 2900 or 2900 <= num <= 2999:
        return "epilogue", "第九部　エピローグ"
    if 3000 <= num <= 3999:
        side = (num - 3000) // 10
        return f"side{side:02d}", f"副章節 {side:02d}"
    if num == 4000:
        return "staff", "附録　販売元表記"
    if num == 5000:
        return "staff", "附録　スタッフロール"
    return "other", "その他"


def build() -> tuple[list[dict], dict]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    blocks: list[tuple[int, list[dict]]] = []
    for rec in d["records"]:
        if rec["kind"] == "part":
            m = re.search(r"(\d+)", rec["text"])
            if not m:
                raise SystemExit(f"part 无编号: {rec['text']}")
            blocks.append((int(m.group(1)), []))
            continue
        if not blocks:
            raise SystemExit("正文在第一个 part 之前")
        blocks[-1][1].append(rec)

    groups: dict[str, list[tuple[int, list[dict]]]] = {}
    titles: dict[str, str] = {}
    for num, recs in blocks:
        pid, title = classify(num)
        groups.setdefault(pid, []).append((num, recs))
        titles[pid] = title if pid != "side" else titles.get(pid)
        if pid.startswith("side"):
            titles[pid] = f"副章節 {(num - 3000) // 10:02d}"

    # 部的顺序：本篇 1〜8 話 → エピローグ → 副章節 01.. → 附録
    order = [f"ch{i}" for i in range(1, 9)] + ["epilogue"]
    order += sorted([p for p in groups if p.startswith("side")])
    order += ["entry", "staff", "other"]
    order = [p for p in order if p in groups]

    records: list[dict] = []
    skeleton: list[tuple[str, str, int, int]] = []
    part_rows: list[dict] = []

    for n, pid in enumerate(order, 1):
        rows = sorted(groups[pid], key=lambda t: t[0])
        title = titles.get(pid, pid)
        if pid.startswith("ch"):
            head = f"{ordinal(n)}　{CHAPTER_TITLE[int(pid[2:])]}"
        elif pid == "epilogue":
            head = f"{ordinal(n)}　エピローグ　いまのいま、ここは新宿"
        elif pid.startswith("side"):
            head = f"{ordinal(n)}　{titles[pid]}"
        else:
            head = titles[pid]
        records.append({"kind": "part", "speaker": "", "text": head})
        n_seg = sum(len(r) for _num, r in rows)
        n_chr = sum(len(x["text"]) for _num, r in rows for x in r)
        note = "、".join(f"{num}（{len(r)} 段）" for num, r in rows)
        records.append({
            "kind": "section", "speaker": "",
            "text": f"脚本文件 {note} ／ 合计 {n_seg} 段 / {n_chr} 字",
        })
        skeleton.append(("part", head, n_seg, n_chr))
        for num, recs in rows:
            records.append({
                "kind": "section", "speaker": "",
                "text": f"▸ 第 {num} 号脚本（{len(recs)} 段 / "
                        f"{sum(len(x['text']) for x in recs)} 字）",
            })
            records.extend(recs)
            skeleton.append(("file", str(num), len(recs), sum(len(x["text"]) for x in recs)))
        part_rows.append({"part": head, "files": [num for num, _r in rows],
                          "records": n_seg, "chars": n_chr})

    stats = {"blocks": len(blocks), "groups": {k: len(v) for k, v in groups.items()},
             "parts": part_rows, "skeleton": skeleton, "records": records}
    return records, stats


def main() -> int:
    records, stats = build()
    body = [r for r in records if r.get("kind") in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    print(f"原书  {flat['stats']['records']} 段 / {flat['stats']['chars']} 字  spk={flat['stats']['speakers']}")
    print(f"新书  {st['records']} 段 / {st['chars']} 字  spk={st['speakers']}   差 {st['chars'] - flat['stats']['chars']:+d} 字")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} 条，"
          f"section {sum(1 for r in records if r['kind'] == 'section')} 条")
    new = Counter((r["kind"], r["speaker"], r["text"]) for r in body)
    old = Counter((r["kind"], r["speaker"], r["text"]) for r in flat["records"] if r["kind"] in emit.TEXT_KINDS)
    print("正文多重集一致（含说话人）:", new == old)
    if new != old:
        for t, n in (old - new).items():
            print("  少:", t, n)
        for t, n in (new - old).items():
            print("  多:", t, n)
    print("脚本块 原/新:", len({b for b in stats["groups"].values()}) and flat["records"].count(
        {"kind": "part", "speaker": "", "text": ""}) if False else sum(stats["groups"].values()))
    if "--dump" in sys.argv:
        for kind, text, n_seg, n_chr in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==   {n_seg} 段 / {n_chr} 字")
            else:
                print(f"     {text:<8}{n_seg:>6} 段 {n_chr:>7} 字")
    if "--struct" in sys.argv:
        out = DATA / "engine_trials" / "struct_rest.json"
        payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        payload["forest"] = {
            "slug": "struct_forest",
            "root": "043-Forest",
            "engine": "Liar-soft `.gsc`（scr.xfl 103 個、58 個有正文）",
            "source": r"F:\Galgame\_extract\043-Forest\scr.xfl（cp932）",
            "method": (
                "以 scr.xfl 内 .gsc 的编号族分章：1X00＝第X話入口（正文即"
                "「＃３話からコンティニューしますか？」），2X00／2X0Y＝第X話本文，"
                "3+NN+Y＝副章節 NN 的第 Y 块，4000＝販売元表記，5000＝スタッフロール。"
                "正文源用 043-Forest-named.json（说话人已还原真名）。"
            ),
            "counts": {"parts": len(stats["parts"]), "scripts": sum(stats["groups"].values())},
            "layout": stats["parts"],
            "verification": {
                "flat_records": flat["stats"]["records"], "tree_records": st["records"],
                "flat_chars": flat["stats"]["chars"], "tree_chars": st["chars"],
                "char_delta": st["chars"] - flat["stats"]["chars"],
                "speakers": st["speakers"], "speaker_delta": st["speakers"] - flat["stats"]["speakers"],
                "multiset_equal": new == old,
            },
            "doubts": [
                "2X00＝第X話 是推断：1X00 的续关询问只覆盖 3〜6 話，1・2 話没有入口脚本，"
                "故 2100/2200 归第 1・2 話只能由章长与本地攻略的选项数比对支持（第3話3选项/第4話1选项/"
                "第5話四轮/第6話8〜9选项）。",
                "2101/2301/2302/2501/2601/2701/2801 是同一話的补充块（2301/2302 与 2300 首句相同），"
                "并入该話；它们在游戏里的触发条件（选项或周回）无法从 .gsc 字符串表判定。",
                "副章節只到 13 且缺 05；3011 是「01 的第 1 块」。是否另有 05 号副章節，scr.xfl 里没有文件。",
                "`.gsc` 文本表不带选项字符串，平铺本 choice 计数为 0，故本树没有「▸ 分歧点」条目；"
                "攻略里的选项名是外部资料，未写入正文。",
                "未进书的 45 个 .gsc（0000〜1150、0901〜0999 等）是系统/章节选择/特效脚本，"
                "文本表里没有正文块——本树未增补，只在此记录。",
                "4000/5000 属制作表记，归附録，不计入剧情。",
            ],
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("  ->", out)
    if "--write" in sys.argv:
        out_records = records
        out = emit.write_book(
            root="043-Forest-named-tree",
            records=out_records,
            file="scr.xfl",
            codec="cp932",
            engine="liarsoft",
            tag="生肉",
            title="Forest（结构重排本・真名版）",
            note=(
                "由 043-Forest-named.json（说话人已还原真名）原样重排：正文零增删，只加 part/section。"
                "分章依据 .gsc 编号族（1X00 入口 / 2X00 各話 / 3+NN+Y 副章節 / 4000・5000 表记），"
                "并用本地攻略的逐章选项数交叉核对。"
            ),
        )
        print("->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
