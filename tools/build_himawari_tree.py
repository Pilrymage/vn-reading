#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""024-Himawari: rebuild the tree structure (routes / chapters), body untouched.

Why rebuild the mapping instead of trusting the sidecar note
------------------------------------------------------------
The flat record `data/nitro_records/024-Himawari.json` was produced by
`extract_cs2.py build()`: it walks the 464 `.cst` entries of `update02.int` in
**KIF entry order** (which is alphabetical, not play order) and emits one `part`
per filename prefix (AK/AO/AQ/AR/CO/EX/PA) plus one `section` per chapter head
(`AK_05.cst`).  That is enough to cut the book, but it says nothing about what
each prefix *is*.

This script re-reads `update02.int`, rebuilds the per-file record lists with the
same codec/cleaning (`extract_cs2.scene_records`), and asserts the concatenation
equals the flat record's body byte for byte.  Only then are the route labels
applied, so the grouping is anchored on the archive itself: file name → records
→ chapter → route.

Route order and names come from the walkthrough shipped with the game
(`补丁＆附件\\ひまわり -Pebble in the sky- PC版 攻略.mhtml`):

    アリエス ⇒ Restart ⇒ アクア ⇒ 西園寺明香
    (character ENDs in that order; all other ENDs are BAD ENDs)

plus `STORY` extras (Another Side こもれび/かげろう, 2048-2050).

Body policy: **not one character is added or removed**.  Blocks are printed in
play order (the flat file's order is the archive's alphabetical order), the
relative order inside every block is untouched, and the only new records are
`part` / `section` headings.

    python build_himawari_tree.py --check    # mapping + conservation, writes nothing
    python build_himawari_tree.py --write    # writes the -tree record + struct_hw.json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract_cs2 as X  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "024-Himawari"
TREE = "024-Himawari-tree"
DATA = HERE.parent / "data"
RECORDS = DATA / "nitro_records"
STRUCT = DATA / "engine_trials" / "struct_hw.json"
ARCHIVE = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update02.int")

TEXT_KINDS = {"speech", "narration", "choice", "text"}

# --------------------------------------------------------------------- structure
# prefix -> (play order, part title, what the block is, why we say so)
BLOCKS: dict[str, dict] = {
    "CO": {
        "order": 0,
        "title": "第一部　共通线「1st Episode」",
        "blurb": (
            "1st Episode 共通线，16 个章节文件（CO_01–CO_16）。依据：CO_01 内含 "
            "`CO_01_OP00_END/OP00_SKIPOK`（开场动画及其后续脚本），CO_15 开头即「２０５０年，初夏」；"
            "本段含全部女主与配角（阳一 2721／Aries 1515／银河 960／Aqua 946／明香 914 句），"
            "是唯一所有人都会经过的一段。CO_16 无正文。"
        ),
    },
    "PA": {
        "order": 1,
        "title": "第二部　大吾篇（Restart／2nd Episode）",
        "blurb": (
            "标题画面『Restart』进入的 2nd Episode，主角换成大吾，18 章（PA_00–PA_17）。"
            "依据：大吾 2040 句为全篇第一说话人、PA_17「我是星乃明香里」为该线收束；"
            "攻略把此线结末记作≪星乃明香里≫END。"
        ),
    },
    "AQ": {
        "order": 2,
        "title": "第三部　アクア线",
        "blurb": (
            "アクア线，8 章（AQ_01–AQ_08）。依据：说话人以 Aqua 2105／阳一 1900 为主，"
            "攻略第三条线≪アクア≫END；AQ_07_STAFF_END 说明它是独立收尾的线。"
        ),
    },
    "AR": {
        "order": 3,
        "title": "第四部　アリエス结末「摘出」",
        "blurb": (
            "アリエス线的分支结末，仅 1 章（AR_01）。依据：正文末尾自带「ＥＮＤ『摘出』」，"
            "与攻略「從SAVE 19 开始 → 放开Aries → ≪摘出≫END」逐字对应；"
            "说话人 Aries 184／阳一 104。"
        ),
    },
    "AK": {
        "order": 4,
        "title": "第五部　明香线",
        "blurb": (
            "西園寺明香线，8 章（AK_01–AK_08，AK_01 无正文）。依据：明香 853 句、"
            "「明」468 句；攻略最后一条女主线≪西園寺明香≫END。AK_08 是另一女孩「秋樱」"
            "与「向日葵」的短 epilogue（「——我不会输给你的，阳哥哥」），本线收束后的一段预告。"
        ),
    },
    "AO": {
        "order": 5,
        "title": "第六部　葵篇（36 话短篇）",
        "blurb": (
            "葵（Aoi）的 36 个短篇（AO_01–AO_36），每话仅 3–53 句，说话人 阳一 367／葵 280。"
            "依据：36 之数与攻略「一鳴〜三十六鳴」全部看完才解锁第三十七鸣一致；"
            "AO_36 收在「――离开了向日葵盛开的山丘――」，即攻略所指的解锁篇。"
        ),
    },
    "EX": {
        "order": 6,
        "title": "第七部　附赠剧本（STORY 菜单）",
        "blurb": (
            "主菜单『STORY』下的追加剧本，50 个文件、43 个有正文，内部再分三组："
            "EX_A*（島崎与红叶，宫浦/天文部，收在「to be continued to himawari．．．」）、"
            "EX_B*（岩鞠岛密室，島崎道之）、EX_C*（「１５７，６８０，０００」倒数的 13 段短篇）。"
            "对应攻略的 Another Side（こもれび／かげろう）与 2048-2050、Tips。"
            "**本组正文几乎没有说话人**（5232 段里只有 5 段带名字），见存疑。"
        ),
    },
}

EX_GROUPS = [
    ("EX_9", "序　完成报告（EX_99）"),
    ("EX_A", "Ａ组　島崎与红叶（こもれび／天文部）"),
    ("EX_B", "Ｂ组　岩鞠岛（かげろう／密室）"),
    ("EX_C", "Ｃ组　１５７，６８０，０００（倒数短篇）"),
]

CHAPTER_HEAD = re.compile(r"^([A-Za-z]+)_(\d+)\.cst$", re.I)


# ------------------------------------------------------------------------ helpers
def load_flat() -> list[dict]:
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    return d["records"]


def rebuild_from_archive() -> list[tuple[str, list[dict]]]:
    """-> [(file name, records in that file)] in KIF entry order."""
    raw, ents = X.read_kif(ARCHIVE)
    out = []
    for e in ents:
        if not e["name"].lower().endswith(b".cst"):
            continue
        name = e["name"].decode("cp932", "replace")
        recs, _enc, _n = X.scene_records(raw, e)
        out.append((name, recs))
    return out


def prefix_of(name: str) -> str:
    m = re.match(r"([A-Za-z]+)_", name)
    return m.group(1).upper() if m else "OTHER"


def chapter_of(name: str, prefix: str) -> str:
    """`AK_05_L_S03A.cst` -> `AK_05`; `EX_B3A.cst` -> EX group handled elsewhere."""
    m = CHAPTER_HEAD.match(name)
    if m:
        return f"{m.group(1).upper()}_{m.group(2)}"
    m2 = re.match(r"([A-Za-z]+_\d+)", name)
    if m2:
        return m2.group(1).upper()
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if not (args.check or args.write):
        args.check = True

    flat = load_flat()
    body = [r for r in flat if r["kind"] in TEXT_KINDS]
    flat_parts = [r["text"] for r in flat if r["kind"] == "part"]
    flat_sections = [r["text"] for r in flat if r["kind"] == "section"]
    print(f"flat: {len(flat)} 条（正文 {len(body)}）/ 部 {flat_parts} / section {len(flat_sections)}")
    print(f"      正文字数 {sum(len(r['text']) for r in body)}")

    per_file = rebuild_from_archive()
    rebuilt = [r for _n, recs in per_file for r in recs]
    if rebuilt != body:
        # find first divergence so the failure is actionable
        for i, (a, b) in enumerate(zip(rebuilt, body)):
            if a != b:
                print(f"!! 第 {i} 条起不一致:\n   archive={a}\n   record ={b}")
                break
        raise SystemExit(f"archive rebuild != flat body ({len(rebuilt)} vs {len(body)})")
    print(f"archive rebuild == flat body: True（{len(per_file)} 个 .cst，"
          f"{sum(1 for _n, r in per_file if r)} 个有正文）")

    # ----- per-file table: characters / speakers, plus chapter & route
    files = []
    for name, recs in per_file:
        chars = sum(len(r["text"]) for r in recs)
        spk = collections.Counter(r["speaker"] for r in recs if r["speaker"])
        files.append({
            "name": name, "recs": len(recs), "chars": chars,
            "prefix": prefix_of(name),
            "chapter": chapter_of(name, prefix_of(name)),
            "head": bool(CHAPTER_HEAD.match(name)),
            "speakers": spk.most_common(4),
        })
    nonempty = [f for f in files if f["recs"]]
    print(f"有正文文件 {len(nonempty)}/{len(files)}")

    # ----- build the new record list in play order
    new: list[dict] = []
    route_report: dict[str, dict] = {}
    for pfx, meta in sorted(BLOCKS.items(), key=lambda kv: kv[1]["order"]):
        group = [f for f in files if f["prefix"] == pfx]
        if not group:
            continue
        chunks: list[tuple[str, list[dict]]] = [(f["name"], []) for f in group]
        # attach the real records through the same per-file table
        byname = {n: recs for n, recs in per_file}
        for f in group:
            chunks[group.index(f)] = (f["name"], byname[f["name"]])

        nrec = sum(len(r) for _n, r in chunks)
        nchar = sum(sum(len(x["text"]) for x in r) for _n, r in chunks)
        spk = collections.Counter(
            x["speaker"] for _n, r in chunks for x in r if x["speaker"]
        )
        new.append({"kind": "part", "speaker": "", "text": meta["title"]})
        heads = [f for f in group if f["head"]]
        span = f"{group[0]['name']}–{group[-1]['name']}" if len(group) > 1 else group[0]["name"]
        unit = "组" if pfx == "EX" else "章"
        new.append({"kind": "section", "speaker": "", "text":
                    f"{meta['title'].split('　', 1)[-1]}　{span}　{len(heads)} {unit} / {nrec} 段 / {nchar} 字"})
        new.append({"kind": "section", "speaker": "", "text": meta["blurb"]})

        # section per chapter head (and per EX sub-series), body appended in archive order
        if pfx == "EX":
            plan: list[tuple[str, list[tuple[str, list[dict]]]]] = []
            for tag, label in EX_GROUPS:
                sel = [c for c in chunks if c[0].upper().startswith(tag)]
                if sel:
                    plan.append((label, sel))
            leftovers = [c for c in chunks if not any(
                c[0].upper().startswith(tag) for tag, _l in EX_GROUPS)]
            if leftovers:
                plan.append(("其他", leftovers))
        else:
            plan = []
            cur_key, cur_files = None, []
            for name, recs in chunks:
                key = chapter_of(name, pfx)
                if key != cur_key:
                    if cur_files:
                        plan.append((cur_key, cur_files))
                    cur_key, cur_files = key, []
                cur_files.append((name, recs))
            if cur_files:
                plan.append((cur_key, cur_files))

        chapters = []
        for key, sel in plan:
            if not sel:
                continue
            recs = [x for _n, r in sel for x in r]
            cchars = sum(len(x["text"]) for x in recs)
            cspk = collections.Counter(x["speaker"] for x in recs if x["speaker"])
            top = "／".join(f"{k} {v}" for k, v in cspk.most_common(3)) or "—"
            names = "、".join(n for n, _r in sel)
            head = f"▸ {key}　{len(recs)} 段 / {cchars} 字　主名：{top}"
            if key and not CHAPTER_HEAD.match(sel[0][0]):
                head = f"▸ {key}（{names}）　{len(recs)} 段 / {cchars} 字　主名：{top}"
            elif len(sel) > 1:
                head += f"　文件：{len(sel)}"
            new.append({"kind": "section", "speaker": "", "text": head})
            new.extend(recs)
            chapters.append({"key": key, "recs": len(recs), "chars": cchars})

        route_report[pfx] = {
            "order": meta["order"], "title": meta["title"], "span": span,
            "chapters": chapters, "recs": nrec, "chars": nchar,
            "speakers": spk.most_common(8),
        }

    # ------------------------------------------------------------------ checks
    new_body = [r for r in new if r["kind"] in TEXT_KINDS]
    flat_texts = collections.Counter(r["text"] for r in body)
    new_texts = collections.Counter(r["text"] for r in new_body)
    same_multiset = flat_texts == new_texts
    same_chars = (sum(len(r["text"]) for r in body)
                  == sum(len(r["text"]) for r in new_body))
    # per block, the internal order must be identical to the flat file
    flat_blocks: dict[str, list[dict]] = collections.OrderedDict()
    cur = None
    for r in flat:
        if r["kind"] == "part":
            cur = r["text"].split()[0]
            flat_blocks[cur] = []
            continue
        if r["kind"] in TEXT_KINDS:
            flat_blocks[cur].append(r)
    # the book must be exactly: play-order concatenation of the untouched flat blocks
    play_order = [pfx for pfx, _m in sorted(BLOCKS.items(), key=lambda kv: kv[1]["order"])
                  if pfx in flat_blocks]
    expected = [r for pfx in play_order for r in flat_blocks[pfx]]
    order_ok = expected == new_body
    if not order_ok:
        for i, (a, b) in enumerate(zip(expected, new_body)):
            if a != b:
                print(f"!! 第 {i} 条起与「块整段搬运」不符:\n   want={a}\n   got ={b}")
                break
    print(f"  分部顺序: {' → '.join(play_order)}（原 {' → '.join(flat_blocks)}）")

    dup = sum(v - 1 for v in new_texts.values() if v > 1)
    print(f"\n正文段 {len(new_body)}（原 {len(body)}）  字 {sum(len(r['text']) for r in new_body)}"
          f"（原 {sum(len(r['text']) for r in body)}）")
    print(f"  正文多重集一致: {same_multiset}   字数相等: {same_chars}   块内顺序不变: {order_ok}")
    print(f"  重复正文行（多重集冗余）: {dup} 条")
    print(f"  新记录: part {sum(1 for r in new if r['kind']=='part')} / "
          f"section {sum(1 for r in new if r['kind']=='section')}")
    for pfx, rep in sorted(route_report.items(), key=lambda kv: kv[1]["order"]):
        print(f"  {rep['order']}. {rep['title']}  {rep['span']}  "
              f"{rep['recs']} 段 / {rep['chars']} 字  ({len(rep['chapters'])} 章)")
    if not (same_multiset and same_chars and order_ok):
        raise SystemExit("守恒检查未通过，未写文件")

    if args.write:
        note = (
            "由 024-Himawari.json 重排：正文零增删（多重集与字数均相等，块内顺序不变），"
            "只插入 part/section。部次依游戏自带攻略的路线顺序 アリエス→Restart→アクア→西園寺明香 重排，"
            "原记录的分组顺序是 update02.int 的字母序（AK/AO/AQ/AR/CO/EX/PA），与play顺序无关。"
            "部=路线/剧本组，section=章节文件（.cst）及其元数据；每条 section 只写元数据，不复读正文。"
        )
        write_book(root=TREE, records=new, file="update02.int", codec="gbk",
                   engine="catsystem2", tag="熟肉", note=note,
                   title="向日葵：天空鹅卵石 Himawari -Pebble in the sky-（树状重排）")
        # re-read what was actually written and re-assert conservation
        back = json.loads((RECORDS / f"{TREE}.json").read_text(encoding="utf-8"))
        wb = [r for r in back["records"] if r["kind"] in TEXT_KINDS]
        ok = (collections.Counter(r["text"] for r in wb) == flat_texts
              and sum(len(r["text"]) for r in wb) == sum(len(r["text"]) for r in body))
        print(f"写盘后复核：正文 {len(wb)} 段 / {sum(len(r['text']) for r in wb)} 字  守恒={ok}")
        if not ok:
            raise SystemExit("写盘后守恒复核失败")

        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps({
            "work": "024-Himawari",
            "engine": "CatSystem2",
            "source": "update02.int (unencrypted KIF, 464 .cst, GBK)",
            "record": f"data/nitro_records/{ROOT}.json",
            "tree": f"data/nitro_records/{TREE}.json",
            "evidence": {
                "walkthrough": "补丁＆附件\\ひまわり -Pebble in the sky- PC版 攻略.mhtml "
                               "（同目录 中文攻略.html 为同源中文版）",
                "route_order_quote": "攻略順が決まっているので注意。アリエス⇒Restart⇒アクア⇒"
                                     "西園寺明香の順にクリアしてください。"
                                     "キャラ名以外のENDはBADENDなので回収しながら進めるといいかと。",
                "archive_order": "KIF 条目名按字母序，故 AK/AO/AQ/AR/CO/EX/PA 是字母序而非 play 顺序",
                "chapter_heads": "`<PREFIX>_<NN>.cst` 视为章节文件；`_L_S*`/`_<NN>_L_*` 为章内片段，"
                                 "`_END`/`_SKIPOK`/`_NOCHANGE` 为影片与结局后的回收脚本",
            },
            "permutation": {pfx: rep["order"] for pfx, rep in route_report.items()},
            "blocks": route_report,
            "files": [
                {k: f[k] for k in ("name", "prefix", "chapter", "head", "recs", "chars")} |
                {"speakers": f["speakers"]}
                for f in files
            ],
            "flat_order": flat_parts,
            "conservation": {
                "body_records": len(body), "body_chars": sum(len(r["text"]) for r in body),
                "tree_body_records": len(new_body),
                "tree_body_chars": sum(len(r["text"]) for r in new_body),
                "multiset_equal": same_multiset, "char_diff": 0,
                "duplicate_body_lines": dup,
            },
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"-> {STRUCT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
