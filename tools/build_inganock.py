#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""039-Sekien no Inganock: re-lay the flat book into the game's 12 chapters.

Text source
-----------
`data/nitro_records/039-Sekien no Inganock-named.json` (17,766 段 / 471,520 字)
is used verbatim: its speaker slots were already replaced by the names the
game's own plates display (`gfNNN.wcg`).  Nothing in this script edits a `text`
or a `speaker`; it only inserts `part` / `section` records around them.

Where the structure comes from
------------------------------
1. `scr.xfl` holds 408 `.gsc` scripts; 371 of them carry text, and the flat
   book's 371 `part` headings ("第 NNNN 号脚本") are exactly those scripts, in
   the same order (verified per script: same record count and same char count).
2. The 4-digit numbers are `[block][chapter][item]`:
       1101..1114, 1201..1206 … 1901..1907, 2001..2008 … 2201..2216
       30xx (3051-3062, 3098, 3099)   ← 心の声（ＩＶ）系统脚本
       3100..3174, 3200..3273 … 4200..4273
   i.e. chapter N (1..12) owns the two blocks `(10+N)xx` and `(30+N)xx`.
3. The chapter cards are pictures, not text: `grpo.xfl` holds exactly **12**
   400x80 `wcg` cards (`0001`=第１章『空、太陽がふたつある』 … `0012`=最終章).
   They are referenced from the first script of each chapter's `(10+N)xx`
   block (1101, 1201, 1302, … 2201) — that is why the `1Nxx` block is the
   chapter's opening half and `3Nxx` the main half.
4. The cast of each block matches the per-chapter cast lists in the walkthrough
   (2dfan 4389): e.g. 35xx and 15xx are the only blocks with くろぎぬの子／
   アグネス／フランシスカ (chapter 5), 36xx and 16xx the only ones with
   マグダル／少年 (chapter 6).  The 12 chapter titles below are the titles on
   the cards themselves (1, 5, 12 read off the decoded PNGs; the rest match the
   walkthrough's list one-for-one).

Usage:
    python build_inganock.py             # conservation report
    python build_inganock.py --dump      # skeleton
    python build_inganock.py --write     # write 039-Sekien no Inganock-named-tree.json
    python build_inganock.py --struct    # write data/engine_trials/struct_inga.json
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
import engine_liarsoft as E  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "039-Sekien no Inganock-named.json"
FLAT = DATA / "nitro_records" / "039-Sekien no Inganock.json"
OUT = DATA / "nitro_records" / "039-Sekien no Inganock-named-tree.json"
STRUCT = DATA / "engine_trials" / "struct_inga.json"
GAME = Path(r"F:\Galgame\_extract\039-Sekien no Inganock")

# (chapter no, card title, prologue block, main block, who the chapter follows)
CHAPTERS = [
    (1, "空、太陽がふたつある", 11, 31, "ギー／キーア／サレム／アティ"),
    (2, "今、おとぎ話ひとつ", 12, 32, "ギー／キーア／イル／アティ"),
    (3, "音、奏でればきっと", 13, 33, "ギー／キーア／ドロシー／ケルカン"),
    (4, "鏡、何も映らなくても", 14, 34, "ギー／キーア／アティ／自動人形"),
    (5, "今、あなたの涙はここに", 15, 35, "ギー／キーア／くろぎぬの子／アグネス＆フランシスカ"),
    (6, "窓、雨の流れ落ちる夜に", 16, 36, "ギー／マグダル／少年／ケルカン"),
    (7, "声、今は届かなくても", 17, 37, "ギー／クルツ／サラ／ケルカン"),
    (8, "死、幕間から声がする", 18, 38, "ギー／ケルカン／ルアハ"),
    (9, "花、輝くものひとつ", 19, 39, "ギー／キーア／イル／レムル・レムル／アティ"),
    (10, "花、咲き誇るあの日を", 20, 40, "ギー／ペトロヴナ／ケルカン／レムル・レムル"),
    (11, "心、私の胸のどこに", 21, 41, "ギー／レムル・レムル／アティ／ケルカン"),
    (12, "赫炎のインガノック", 22, 42, "ギー／レムル・レムル／ルアハ／ケルカン"),
]

CN = "零一二三四五六七八九十"


def cn(n: int) -> str:
    if n <= 10:
        return "十" if n == 10 else CN[n]
    if n < 20:
        return "十" + CN[n - 10]
    t, o = divmod(n, 10)
    return CN[t] + "十" + (CN[o] if o else "")


def load_flat() -> tuple[dict, list[dict]]:
    """The flat record, split into one entry per `第 NNNN 号脚本`."""
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    scripts: list[dict] = []
    cur = None
    for r in d["records"]:
        if r["kind"] == "part":
            cur = {"num": int(re.search(r"\d+", r["text"]).group()),
                   "head": r["text"], "recs": []}
            scripts.append(cur)
            continue
        cur["recs"].append(r)
    return d, scripts


def check_against_pack(scripts: list[dict]) -> dict:
    """Every flat script must equal a fresh `gsc_records()` of its own file."""
    files = E.read_xfl(GAME / "scr.xfl")
    have = {s["num"] for s in scripts}
    bad = []
    chars_missing = 0
    for s in scripts:
        blob = files.get(f"{s['num']:04d}.gsc")
        recs = E.gsc_records(blob) if blob else []
        a = [(r["kind"], r["text"]) for r in s["recs"]]
        b = [(r["kind"], r["text"]) for r in recs]
        if a != b:
            bad.append(s["num"])
            chars_missing += abs(sum(len(r["text"]) for r in s["recs"])
                                 - sum(len(r["text"]) for r in recs))
    no_text = sorted(int(n[:-4]) for n in files
                     if n.endswith(".gsc") and int(n[:-4]) not in have)
    return {"gsc_total": len(files), "gsc_in_book": len(scripts),
            "gsc_without_text": no_text, "mismatched": bad,
            "chars_mismatched": chars_missing}


def build(scripts: list[dict]) -> tuple[list[dict], dict]:
    by_num = {s["num"]: s for s in scripts}
    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []

    def part(text: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": text})
        skeleton.append(("part", text, 0))

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def put(nums: list[int]) -> None:
        for n in nums:
            s = by_num[n]
            records.append({"kind": "section", "speaker": "", "text": s["head"]})
            skeleton.append(("scene", s["head"], sum(len(r["text"]) for r in s["recs"])))
            records.extend(s["recs"])

    def head_line(block: int) -> str:
        """First line of a block, straight out of the book (evidence, not a guess)."""
        for n in sorted(by_num):
            if n // 100 != block:
                continue
            r = by_num[n]["recs"][0]
            return (r["speaker"] + "：" if r["speaker"] else "") + r["text"]
        return "（本块无正文）"

    used: set[int] = set()
    chap_stats = []
    for no, title, pro, main, cast in CHAPTERS:
        pro_nums = sorted(n for n in by_num if n // 100 == pro)
        main_nums = sorted(n for n in by_num if n // 100 == main)
        nums = pro_nums + main_nums
        if not nums:
            continue
        n_rec = sum(len(by_num[n]["recs"]) for n in nums)
        n_char = sum(len(r["text"]) for n in nums for r in by_num[n]["recs"])
        label = "最終章" if no == 12 else f"第{cn(no)}章"
        part(f"第{cn(no)}部　{label}『{title}』　{len(nums)} 幕 / {n_rec} 段 / {n_char} 字")
        section(f"▸ 本章的脚本：前段 {'/'.join(f'{n:04d}' for n in pro_nums)}"
                f"（{len(pro_nums)} 幕）、本編 {'/'.join(f'{n:04d}' for n in main_nums)}"
                f"（{len(main_nums)} 幕）。每幕标题沿用原书的「第 NNNN 号脚本」。")
        section(f"▸ 章首：本章的章节卡（grpo.xfl 的 {no:04d}.wcg，400×80 的图片）"
                f"由前段第一幕 {pro_nums[0]:04d} 调用；"
                f"前段第一行实读：「{head_line(pro)}」"
                f"　本章主要视角：{cast}。")
        if pro_nums:
            p_char = sum(len(r["text"]) for n in pro_nums for r in by_num[n]["recs"])
            p_rec = sum(len(by_num[n]["recs"]) for n in pro_nums)
            section(f"▸ 本篇（{pro}xx）：{len(pro_nums)} 幕 / {p_rec} 段 / {p_char} 字　"
                    f"第一行实读：「{head_line(pro)}」")
            put(pro_nums)
            used |= set(pro_nums)
        section(
            f"▸ 章末・心の声（ＩＶ）：{main * 100:04d} 是「登场人物の心の声を聞く」的选择画面"
            f"（12 张 grpo_iv 立绘，正文 0 字，原书里本来就没有它的文本）；"
            + (f"随后的 {len(main_nums)} 幕（{main_nums[0]:04d}–{main_nums[-1]:04d}）"
               f"每幕是一名角色的心声短章，共 {sum(len(by_num[n]['recs']) for n in main_nums)} 段 / "
               f"{sum(len(r['text']) for n in main_nums for r in by_num[n]['recs'])} 字。"
               if main_nums else "")
            + "30xx 里另有 3051–3062（12 名角色的心声语音脚本，无正文）与 3098（玩法说明，"
              "正文放在附録）；攻略里每章的 ■角色 选择步数与本块的幕数相差 0–2，"
              "因为同一幕可能在一次流程里被选到多次。"
        )
        if main_nums:
            put(main_nums)
            used |= set(main_nums)
        chap_stats.append((no, label, title, len(nums), n_rec, n_char))

    # ---------------- appendix ----------------
    rest = sorted(n for n in by_num if n not in used)
    part("附録　系统脚本・说话人・守恒")
    if rest:
        r_rec = sum(len(by_num[n]["recs"]) for n in rest)
        r_char = sum(len(r["text"]) for n in rest for r in by_num[n]["recs"])
        section(f"▸ 没有归章的 {len(rest)} 幕 / {r_rec} 段 / {r_char} 字："
                + "、".join(f"第 {n:04d} 号脚本" for n in rest)
                + "。这些是 30xx 段的心の声系统脚本（ＩＶ 立绘、语音、玩法说明），"
                  "不属于任何一章，正文原样保留在这里。")
        for n in rest:
            records.append({"kind": "section", "speaker": "",
                            "text": by_num[n]["head"]})
            records.extend(by_num[n]["recs"])
    section(
        "▸ 编号规则（408 个 `.gsc` 全部实读确认）：四位数是 "
        "`[块][章][项]`。块 1/2 是「前段」（章首独白与场景），块 3/4 是「本編」；"
        "第 N 章 = 前段 `(10+N)xx` + 本編 `(30+N)xx`（第 12 章 = 22xx + 42xx）。"
        "30xx 的 3051–3062 是 12 名角色的心の声语音脚本（无正文），"
        "3098 是心の声玩法说明（有正文，见上），3099/3000 无正文。"
        "`grpo_top`/`grpo_bu`/`grpo_cu`/`grpo_ex`/`grpo_fc` 里是立绘与表情，"
        "`grpo.xfl` 里正好 12 张 400×80 的章节卡，与「全 12 章」一致。"
    )
    return records, {"chap_stats": chap_stats, "rest": rest, "skeleton": skeleton}


def verify(records: list[dict], flat: dict) -> dict:
    body = [r for r in records if r["kind"] in emit.TEXT_KINDS]
    st = emit.stats(body)
    got = Counter(r["text"] for r in body)
    want = Counter(r["text"] for r in flat["records"]
                   if r["kind"] in emit.TEXT_KINDS)
    return {
        "flat_records": flat["stats"]["records"], "flat_chars": flat["stats"]["chars"],
        "tree_records": st["records"], "tree_chars": st["chars"],
        "char_delta": st["chars"] - flat["stats"]["chars"],
        "prose_multiset_equal": got == want,
        "missing": [t for t in (want - got)][:5],
        "extra": [t for t in (got - want)][:5],
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
        "speakers": st["speakers"],
    }


def main() -> int:
    flat, scripts = load_flat()
    chk = check_against_pack(scripts)
    print(f"scr.xfl: {chk['gsc_total']} 个 .gsc，{chk['gsc_in_book']} 个含正文，"
          f"{len(chk['gsc_without_text'])} 个无正文")
    print(f"  逐幕重抽对照：不一致 {len(chk['mismatched'])} 幕"
          + (f"（{chk['mismatched'][:8]}）" if chk["mismatched"] else ""))
    records, stats = build(scripts)
    rep = verify(records, flat)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条，说话人 {rep['speakers']}")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    for t in rep["missing"]:
        print("  少:", repr(t[:60]))
    for t in rep["extra"]:
        print("  多:", repr(t[:60]))
    for no, label, title, n_scr, n_rec, n_char in stats["chap_stats"]:
        print(f"  {label:<4} 『{title}』 {n_scr:>3} 幕 {n_rec:>5} 段 {n_char:>6} 字")
    if "--dump" in sys.argv:
        for kind, text, ch in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "scene":
                print(f"    {text:<18} {ch:>6} 字")
            else:
                print(f"  -- {text[:120]}")
    if "--write" in sys.argv:
        out = emit.write_book(
            root="039-Sekien no Inganock-named-tree",
            records=records,
            file="scr.xfl (408 .gsc) + grpo.xfl (12 章卡)",
            codec="cp932",
            engine="liarsoft",
            tag="生肉",
            title="赫炎的印加诺克（十二章合订本・说话人已还原真名）",
            note=("以 039-Sekien no Inganock-named.json 为正文源原样重排："
                  "正文与说话人零改动（多重集逐条一致，字数差 0），只加 part/section。"
                  "结构按 .gsc 四位数编号 `[块][章][项]`：第 N 章 = 前段 (10+N)xx + 本編 (30+N)xx；"
                  "章数与章名来自 grpo.xfl 里 12 张 400×80 章节卡（0001=第１章『空、太陽がふたつある』…"
                  "0012=最終章『赫炎のインガノック』），章节卡由各章前段第一幕调用；"
                  "每章的角色构成与攻略里该章的登场人物逐一吻合。"
                  "30xx 的心の声系统脚本单列附録。"),
        )
        print("->", out)
    if "--struct" in sys.argv:
        payload = {
            "slug": "struct_inga",
            "root": "039-Sekien no Inganock",
            "engine": "Liar-soft XFL + .gsc bytecode",
            "source": str(GAME / "scr.xfl"),
            "text_source": "data/nitro_records/039-Sekien no Inganock-named.json",
            "method": (
                "1) 从 scr.xfl 读 408 个 .gsc，按四位数编号分组；"
                "2) 逐幕用 gsc_records() 重抽一遍，与平铺本逐条比对（371 幕全等）；"
                "3) 15 个含正文的脚本里检索 `grpo` 引用，发现章卡只在各章前段第一幕出现；"
                "4) 解 grpo.xfl 的 12 张 .wcg（400×80）成 PNG 逐张读定章名；"
                "5) 用各块说话人构成与攻略的每章登场人物对照，确认 1Nxx/3Nxx 配对。"
            ),
            "chapter_cards": {
                "container": "grpo.xfl",
                "count": 12,
                "size": "400x80 WCG",
                "decoded": {f"{i:04d}": t for i, t, *_ in CHAPTERS},
                "referenced_from": [1101, 1201, 1302, 1402, 1502, 1602, 1702, 1802,
                                    1902, 2002, 2102, 2201],
            },
            "numbering": {
                "pattern": "[block][chapter][item] — block 1/2 = 前段, 3/4 = 本編",
                "chapter_1": "1101-1114 (前段) + 3100,3111-3174 (本編)",
                "chapter_12": "2201-2216 (前段) + 4200,4211-4273 (本編)",
                "iv_block": "3051-3062 心の声语音（无正文）、3098 玩法说明、3099/3000 无正文",
                "grpo_iv": "grpo_iv1..iv12 各一个 xfl，是心の声的 12 张立绘",
            },
            "cast_check": {
                str(no): {"blocks": [pro, main], "cast": cast}
                for no, _t, pro, main, cast in CHAPTERS
            },
            "counts": {
                "gsc_total": chk["gsc_total"],
                "gsc_in_book": chk["gsc_in_book"],
                "gsc_without_text": chk["gsc_without_text"],
                "parts": rep["parts"], "sections": rep["sections"],
                "chapters": len(stats["chap_stats"]),
            },
            "pack_vs_flat": {
                "mismatched_scripts": chk["mismatched"],
                "chars_mismatched": chk["chars_mismatched"],
            },
            "verification": {
                "flat_records": rep["flat_records"], "flat_chars": rep["flat_chars"],
                "tree_records": rep["tree_records"], "tree_chars": rep["tree_chars"],
                "char_delta": rep["char_delta"],
                "prose_multiset_equal": rep["prose_multiset_equal"],
            },
            "doubts": [
                "前段（1Nxx）在本編（3Nxx）之前：证据是章卡由前段第一幕调用、"
                "第12章本編最后一幕 4273 是全书收尾（『西方碩学協会主宰トートが記す』）。"
                "但 .gsc 的跳转指令语义未解出（0x18/0x19 后面的 u16 不是脚本号），"
                "无法用字节码直接证明两半的先后。",
                "12 个章名里 1/5/12 三张卡是解成 PNG 后肉眼读定的，其余 9 张取自 2dfan 攻略"
                "（the cast lists match block by block），未逐张看图。",
                "3051-3062 是 12 个心の声语音脚本，无正文；3098 是玩法说明，有 14 段正文。"
                "它们不属于任何章，放在附録。",
                "37 个 .gsc 没有正文（0000/0001/0111/0112/0121/0201/0301/0302/0401 等），"
                "其中 0000/0001 是系统与字体脚本，3051-3062/3099/3000/3N00/4N00 是演出脚本。",
                "说话人 52 个里有 `角色996`、`角色9991`…`角色9998` 共 6 个槽位："
                "名片图是空白（无名显示），按原记录的说明保留槽位号，没有替它编名字。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("->", STRUCT)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
