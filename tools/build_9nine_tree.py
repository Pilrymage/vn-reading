#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""069-9 Nine -- 把 PSB 场景平铺记录重排成「Episode → 各话（章） → 场景」的树。

为什么这么排
------------
``069-9 Nine.json`` 是 ``extract_kkz_psb.py`` 发的：一个 ``.scn`` 场景一条
``section``（46 条），**一条 part 都没有**，所以书里从头到尾没有章。而这个
``data.xp3`` 里的场景名本身就把结构写在了文件名上：

    scn__c01a / c01b / c01c / c01d     第 1 章 の 4 場景
    scn__c06b / c06c                   第 6 章（c06a 缺，見下）
    scn__c11a1 … c11a4 / c11b          第 11 章 の 5 場景
    scn__c15                           第 15 章（＝エピローグ）

``c`` 之后的两位数就是**話（章）**号，其后的字母／数字是同一章里的场景序号。
``scn__cNN`` 分组后正好 15 章（c01–c15），组内场景按字母序＝原作顺序：
``c01`` 从「二年に進級し、新学期が始まり」开篇，``c15`` 收在
「それじゃ、今度こそ話は以上。頼んだわよ――／ナイン」这句系列收尾语上，
中间各组首尾相接（``c01`` 尾「魔眼を回収できれば…」→ ``c02`` 首「放課後、中庭で
先輩を待つ」），所以「章」不是硬凑的分组。

本編の同定：``data.xp3`` の親アーカイブ名が
``[190426][ぱれっと] 9-nine-はるいろはるこいはるのかぜ``（＝シリーズ第 3 編）、
話者普查もそれと一致する —— 春風 2,123 条（翔 2,281 条に次ぐ 2 位、都 196 条）、
つまり本編のヒロインは香坂春風。

两个场景没进记录（不是本次重排造成的）
--------------------------------------
``scn__c06a`` / ``scn__c11c`` 在缓存里存在（298 KB / 541 KB），但它们的 XOR 掩码
**不是单字节常量**（``raw[0..3] ^ "PSB\\0"`` 得不出同一个 key），
``extract_kkz_psb.open_psb()`` 直接返回 None，整场被跳过。补它们会改变字数，
本次按硬要求**不补**，只在原位插一条「▸ 欠番」标出来。

正文一条不动
------------
只插 ``part``／``section``／``pagebreak``；文字记录逐条原样搬，搬完与原记录
**逐段比对**，不等就拒绝写盘。

Run::

    python build_9nine_tree.py --check
    python build_9nine_tree.py
    python build_9nine_tree.py --dump
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, normalise, write_book            # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "069-9 Nine.json"
STRUCT = DATA / "engine_trials" / "struct_cn3.json"
ROOT = "069-9 Nine"
TREE = ROOT + "-tree"
KEY = "069"

EPISODE = "ＥＰＩＳＯＤＥ　３　はるいろはるこいはるのかぜ"
# 章节号 -> 备注（只有 c15 有内容上的证据：数週間後＝エピローグ）
CHAPTER_NOTE = {15: "エピローグ"}
# 缓存里有、记录里没有的两个场景：XOR 掩码不是单字节常量，open_psb 拒收。
MISSING = {"scn__c06a": ("scn__c06b", 298535), "scn__c11c": ("scn__c11b", 541459)}


def blocks_of(records: list[dict]) -> list[tuple[str, list[dict]]]:
    """(section 名, 文字记录)；原记录的 pagebreak 只是场景分隔，不参与结构。"""
    out: list[tuple[str, list[dict]]] = []
    for rec in records:
        kind = rec.get("kind") or "text"
        if kind == "section":
            out.append((rec["text"], []))
        elif kind in TEXT_KINDS:
            if not out:
                out.append(("", []))
            out[-1][1].append(rec)
    return out


def chapter_of(section: str) -> int | None:
    m = re.match(r"^scn__c(\d\d)", section)
    return int(m.group(1)) if m else None


def build(records: list[dict]) -> tuple[list[dict], dict]:
    blocks = blocks_of(records)
    chapters: dict[int, list[tuple[str, list[dict]]]] = {}
    for sec, recs in blocks:
        num = chapter_of(sec)
        if num is None:
            raise SystemExit(f"场景名不带章号：{sec}")
        chapters.setdefault(num, []).append((sec, recs))

    out: list[dict] = []
    plan: dict = {"parts": [], "missing": []}

    def part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})

    def section(title: str) -> None:
        out.append({"kind": "section", "speaker": "", "text": title})

    # 前付：本編の同定（本文ゼロ、標題だけ）
    speakers = Counter(r["speaker"] for r in records if r.get("speaker"))
    hero = speakers.most_common(3)
    part(EPISODE)
    section("▸ 本記録＝シリーズ第 3 編「はるいろ」の一編まるごと；"
            f"話者普查：翔 {speakers['翔']:,} 条／春風 {speakers['春風']:,} 条／"
            f"天 {speakers['天']:,} 条（＝ヒロインは香坂春風）")
    out.append({"kind": "pagebreak", "speaker": "", "text": ""})
    plan["parts"].append({"part": EPISODE, "records": 0, "chars": 0, "sections": ["同定"]})

    for num in sorted(chapters):
        note = CHAPTER_NOTE.get(num)
        part(f"第 {num} 章" + (f"（{note}）" if note else ""))
        n = c = 0
        rows = []
        for idx, (sec, recs) in enumerate(chapters[num], start=1):
            # 欠番は本来の位置（直後の场景の前）に挿す
            for miss, (after, size) in MISSING.items():
                if after == sec:
                    section(f"▸ 欠番　{miss}（{size:,} バイト、単バイト XOR でないため"
                            f"未復号；本記録に正文なし）")
                    plan["missing"].append({"scene": miss, "bytes": size,
                                            "before": sec, "chapter": num})
            section(f"第 {idx} 節　{sec}")
            out.extend(recs)
            n += len(recs)
            c += sum(len(r["text"]) for r in recs)
            rows.append(sec)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        plan["parts"].append({"part": f"第 {num} 章", "records": n, "chars": c,
                              "sections": rows})
    plan["speakers"] = hero
    return out, plan


def verify(records: list[dict], flat: list[dict]) -> dict:
    def texts(recs):
        return [r for r in recs if (r.get("kind") or "text") in TEXT_KINDS]

    orig, mine = texts(flat), texts(records)
    ok = len(orig) == len(mine)
    if ok:
        for i, (a, b) in enumerate(zip(orig, mine)):
            if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
                print(f"  ✗ 第一处不同 @{i}: {a} != {b}")
                ok = False
                break
    oc, mc = sum(len(r["text"]) for r in orig), sum(len(r["text"]) for r in mine)
    print(f"  重排: {len(mine)} 段 / {mc} 字   原记录: {len(orig)} 段 / {oc} 字   "
          f"差 {mc - oc:+d} 字   {'✓ 逐段同序' if ok else '✗'}")
    return {"same_order": ok, "records": len(mine), "chars": mc,
            "orig_records": len(orig), "orig_chars": oc}


def layer_stats(body: list[dict]) -> dict:
    parts: list[dict] = []
    cur_part = cur_sec = None
    for rec in body:
        kind = rec["kind"]
        if kind == "part":
            cur_part = {"part": rec["text"], "records": 0, "chars": 0, "sections": []}
            parts.append(cur_part)
            cur_sec = None
        elif kind == "section":
            if cur_part is None:
                cur_part = {"part": "", "records": 0, "chars": 0, "sections": []}
                parts.append(cur_part)
            cur_sec = {"title": rec["text"], "records": 0, "chars": 0}
            cur_part["sections"].append(cur_sec)
        elif kind in TEXT_KINDS and cur_part is not None:
            cur_part["records"] += 1
            cur_part["chars"] += len(rec["text"])
            if cur_sec is not None:
                cur_sec["records"] += 1
                cur_sec["chars"] += len(rec["text"])
    return {"parts": parts,
            "records": sum(p["records"] for p in parts),
            "chars": sum(p["chars"] for p in parts),
            "parts_n": len(parts),
            "sections_n": sum(len(p["sections"]) for p in parts)}


def update_struct(payload: dict) -> None:
    data = {}
    if STRUCT.exists():
        try:
            data = json.loads(STRUCT.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[KEY] = payload
    data.setdefault("_meta", {"note": "结构重排层表：022/069/094，由三个 build_*_tree.py 各自写入本键",
                              "tools": ["build_chaoschild_tree.py", "build_9nine_tree.py",
                                        "build_atri_tree.py"]})
    STRUCT.parent.mkdir(parents=True, exist_ok=True)
    STRUCT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  -> {STRUCT.relative_to(DATA.parent)}  [{KEY}]")


def dump_struct() -> int:
    if not STRUCT.exists():
        print("struct_cn3.json 还没生成")
        return 1
    data = json.loads(STRUCT.read_text(encoding="utf-8"))
    for key in sorted(k for k in data if k.isdigit()):
        d = data[key]
        print(f"### {key}  {d['root']}  ->  {d['tree_root']}")
        print(f"    原记录 {d['flat']['records']} 段 / {d['flat']['chars']} 字  "
              f"({d['flat']['parts']} part + {d['flat']['sections']} section)")
        print(f"    新记录 {d['tree']['records']} 段 / {d['tree']['chars']} 字  "
              f"({d['tree']['parts']} part + {d['tree']['sections']} section)")
        for p in d["layers"]:
            print(f"    {p['part'][:44]:44s} {len(p['sections']):3d} 节 "
                  f"{p['records']:6d} 段 {p['chars']:7d} 字")
    return 0


def main() -> int:
    if "--dump" in sys.argv:
        return dump_struct()
    check_only = "--check" in sys.argv
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    blocks = blocks_of(flat["records"])
    print(f"读 {RECORD.name}：{len(blocks)} 个场景")

    records, plan = build(flat["records"])
    result = verify(records, flat["records"])
    if not result["same_order"]:
        print("  重排与原记录不一致，拒绝写盘")
        return 1

    body, _status = normalise(records)
    layers = layer_stats(body)
    flat_text = [r for r in flat["records"] if r.get("kind") in TEXT_KINDS]
    flat_c = sum(len(r["text"]) for r in flat_text)

    payload = {
        "root": ROOT, "tree_root": TREE,
        "flat": {"records": len(flat_text), "chars": flat_c, "parts": 0, "sections": 46},
        "tree": {"records": layers["records"], "chars": layers["chars"],
                 "parts": layers["parts_n"], "sections": layers["sections_n"]},
        "check": {"char_delta": layers["chars"] - flat_c,
                  "record_delta": layers["records"] - len(flat_text),
                  "structure_delta": (layers["parts_n"] + layers["sections_n"]) - 46,
                  "same_order": result["same_order"],
                  "moves": [],
                  "method": "从原记录重建：文字记录逐条原样搬，同序比对"},
        "layers": layers["parts"],
        "speakers": dict(Counter(r["speaker"] for r in flat_text if r["speaker"]).most_common(12)),
        "missing_scenes": plan["missing"],
        "moves": [],
    }
    update_struct(payload)
    print(f"  -> 结构记录 0 part + 46 section = 46  →  "
          f"{layers['parts_n']} part + {layers['sections_n']} section = "
          f"{layers['parts_n'] + layers['sections_n']}")
    if check_only:
        return 0
    write_book(
        root=TREE,
        records=records,
        file="data.xp3 (46 *.scn PSB scenario banks)",
        codec="cp932 (PSB string pool)",
        engine="kirikiri/KiriKiriZ (XP3 + CXDEC .scn + PSB tree)",
        note=("在 069-9 Nine 之上重排为树：part=各話（章，取自场景名 scn__cNN* 的两位数，"
              "c01–c15），section=一个 .scn 场景（PSB 树的一个场景节点）。"
              "本記録＝シリーズ第 3 編「はるいろはるこいはるのかぜ」一編まるごと"
              "（話者普查：春風 2,123 条＝ヒロイン）。c15 は数週間後のエピローグ。"
              "scn__c06a / c11c 两个场景的 XOR 掩码不是单字节常量、原抽取器拒收，"
              "本记录无其正文，只在原位标「▸ 欠番」。正文与 069-9 Nine.json 逐段同序、"
              "字数差 0（build_9nine_tree.py --check 可复算）。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
