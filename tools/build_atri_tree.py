#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""094-Atri -- 把 PSB 场景平铺记录重排成「序章 → 第 1–4 章 → 两种结末 → 终章」的树。

为什么这么排
------------
``094-Atri My Dear Moments.json`` 是 ``extract_kkz_psb.py`` 按文件名排序发的：
34 个 ``.scn`` 场景一条 ``section``，**没有 part**，于是书里从第一章直接开始、
开头那段「这颗星球正在沉没——」反倒落在**全书最后**（``b999``，文件名排序的末位）。

场景名的编码是 ``b<章><節><話>``：``b 1 0 1`` / ``b 1 1 4`` / ``b 2 0 7`` / ``b 9 9 9``。
``b1xx`` 是第一章（前 30 多位都是它，11 个场景），``b2xx … b7xx`` 依次往后，
``b999`` 不是第九章：它只有一个场景、内容是开场白。

章界有 **PSB 字符串池里原作的章节卡** 直接作证（``extract_kkz_psb.open_psb`` + 逐串打印）：

    b124  プロローグ／第一章 尾声        -> b1xx 是第一章，b124 收尾
    b200  プロローグ／第二章 序章        -> b2xx 是第二章
    b301  プロローグ／第三章 序章        -> b3xx 是第三章
    b501  エンディング１                -> 结末一
    b601  エンディング２                -> 结末二
    b999  プロローグ（Prologue）         -> 全书开场白

所以：``序章(b999) → 第一章(b101–b124) → 第二章(b200–b207) → 第三章(b301–b304)
→ 第四章(b401–b407) → 结末一(b501) ／ 结末二(b601) → 终章(b701, 六十年后)``。
第四章没有章节卡（那一张是图片，字符串池里没有），按编号与前后文判定。

两种结末是**互斥**的：``b501`` 是亚托莉与伊甸融为一体、沉眠海底，主角回去做研究；
``b601`` 是亚托莉杀了安田、跳楼、失去全部记忆，两天后机能停止。``b701`` 开头
「自太空探索重启的那一天之后，已经过去了六十年」承的是 ``b501`` 的火箭发射
（b501 里「火箭将在今晚发射」那一夜），所以终章排在两种结末之后、归到结末一之下。

正文一条不动
------------
只插 ``part``／``section``／``pagebreak``；``b999`` 整块从文末移到卷首，其余顺序
原样。搬完与「原顺序 + b999 一块前置」**逐段比对**，不等就拒绝写盘。

Run::

    python build_atri_tree.py --check
    python build_atri_tree.py
    python build_atri_tree.py --dump
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, normalise, write_book            # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "094-Atri My Dear Moments.json"
STRUCT = DATA / "engine_trials" / "struct_cn3.json"
ROOT = "094-Atri My Dear Moments"
TREE = ROOT + "-tree"
KEY = "094"

# 场景名 -> 原作章节卡（PSB 字符串池原样；简体槽用的是「第X章 尾声/序章」这种写法）
CARDS = {
    "b999": "プロローグ",
    "b124": "第一章 尾声",
    "b200": "第二章 序章",
    "b301": "第三章 序章",
    "b501": "エンディング１",
    "b601": "エンディング２",
}
# 章号 -> (part 标题, 该章场景名的正则)
CHAPTERS = [
    (1, "第 1 章", r"^b1\d\d$"),
    (2, "第 2 章", r"^b2\d\d$"),
    (3, "第 3 章", r"^b3\d\d$"),
    (4, "第 4 章", r"^b4\d\d$"),
]
ENDINGS = [("b501", "结末一　エンディング１"), ("b601", "结末二　エンディング２")]
FINAL = ("b701", "终章　六十年后")
PROLOGUE = "b999"


def blocks_of(records: list[dict]) -> list[tuple[str, list[dict]]]:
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


def section_title(sec: str, idx: int) -> str:
    card = CARDS.get(sec)
    return f"第 {idx} 节　{sec}" + (f"（{card}）" if card else "")


def build(records: list[dict]) -> tuple[list[dict], dict]:
    blocks = blocks_of(records)
    by_sec = {sec: recs for sec, recs in blocks}
    plan: dict = {"parts": [], "moves": []}
    out: list[dict] = []

    def part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})

    def section(title: str) -> None:
        out.append({"kind": "section", "speaker": "", "text": title})

    def emit(secs: list[str], title_fmt=section_title) -> tuple[int, int]:
        n = c = 0
        for idx, sec in enumerate(secs, start=1):
            section(title_fmt(sec, idx))
            recs = by_sec[sec]
            out.extend(recs)
            n += len(recs)
            c += sum(len(r["text"]) for r in recs)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        return n, c

    # 1) 序章：b999（原记录里排在最后，按文件名排序的锅）
    part("序章　プロローグ")
    n, c = emit([PROLOGUE])
    plan["parts"].append({"part": "序章", "records": n, "chars": c, "sections": [PROLOGUE]})
    plan["moves"].append({"what": f"{PROLOGUE}（プロローグ，{n} 段）",
                          "from": "原记录末尾", "to": "卷首",
                          "reason": "文件名 b999 排最后，但内容是全书开场白"})

    # 2) 第 1–4 章
    used = {PROLOGUE}
    for _num, title, pat in CHAPTERS:
        secs = [s for s, _r in blocks if re.match(pat, s) and s not in used]
        if not secs:
            continue
        part(title)
        n, c = emit(secs)
        used.update(secs)
        plan["parts"].append({"part": title, "records": n, "chars": c, "sections": secs})

    # 3) 两种结末（互斥）——先立一条分歧标记
    part("结末")
    section("▸ 结末分歧点：エンディング１（b501）／ エンディング２（b601）—— 二者互斥；"
            "终章 b701 承接的是结局１（火箭发射之后六十年）")
    out.append({"kind": "pagebreak", "speaker": "", "text": ""})
    plan["parts"].append({"part": "结末", "records": 0, "chars": 0, "sections": ["分歧标记"]})
    for sec, title in ENDINGS:
        part(title)
        n, c = emit([sec])
        used.add(sec)
        plan["parts"].append({"part": title, "records": n, "chars": c, "sections": [sec]})

    # 4) 终章
    sec, title = FINAL
    part(title)
    n, c = emit([sec])
    used.add(sec)
    plan["parts"].append({"part": title, "records": n, "chars": c, "sections": [sec]})

    left = [s for s, _r in blocks if s not in used]
    if left:
        raise SystemExit(f"有场景没被结构吃掉：{left}")
    return out, plan


def verify(records: list[dict], flat: list[dict],
           blocks: list[tuple[str, list[dict]]]) -> dict:
    def texts(recs):
        return [r for r in recs if (r.get("kind") or "text") in TEXT_KINDS]

    orig, mine = texts(flat), texts(records)
    counts = {sec: len(recs) for sec, recs in blocks}
    tail = counts[PROLOGUE]                       # b999 块的长度（原序列末尾）
    expected = orig[-tail:] + orig[:-tail]        # 前置 b999
    ok = len(expected) == len(mine)
    if ok:
        for i, (a, b) in enumerate(zip(expected, mine)):
            if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
                print(f"  ✗ 第一处不同 @{i}: {a} != {b}")
                ok = False
                break
    oc, mc = sum(len(r["text"]) for r in orig), sum(len(r["text"]) for r in mine)
    print(f"  重排: {len(mine)} 段 / {mc} 字   原记录: {len(orig)} 段 / {oc} 字   "
          f"差 {mc - oc:+d} 字   {'✓ 逐段同序（b999 一块前置）' if ok else '✗'}")
    return {"same_order": ok, "records": len(mine), "chars": mc,
            "orig_records": len(orig), "orig_chars": oc, "moved_records": tail}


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
    result = verify(records, flat["records"], blocks)
    if not result["same_order"]:
        print("  重排与原记录不一致，拒绝写盘")
        return 1

    body, _status = normalise(records)
    layers = layer_stats(body)
    flat_text = [r for r in flat["records"] if r.get("kind") in TEXT_KINDS]
    flat_c = sum(len(r["text"]) for r in flat_text)

    payload = {
        "root": ROOT, "tree_root": TREE,
        "flat": {"records": len(flat_text), "chars": flat_c, "parts": 0, "sections": 34},
        "tree": {"records": layers["records"], "chars": layers["chars"],
                 "parts": layers["parts_n"], "sections": layers["sections_n"]},
        "check": {"char_delta": layers["chars"] - flat_c,
                  "record_delta": layers["records"] - len(flat_text),
                  "structure_delta": (layers["parts_n"] + layers["sections_n"]) - 34,
                  "same_order": result["same_order"],
                  "moved_records": result["moved_records"],
                  "moves": plan["moves"],
                  "method": "从原记录重建：文字记录逐条原样搬，b999 整块前置后逐段比对"},
        "layers": layers["parts"],
        "chapter_cards": CARDS,
        "moves": plan["moves"],
    }
    update_struct(payload)
    print(f"  -> 结构记录 0 part + 34 section = 34  →  "
          f"{layers['parts_n']} part + {layers['sections_n']} section = "
          f"{layers['parts_n'] + layers['sections_n']}")
    if check_only:
        return 0
    write_book(
        root=TREE,
        records=records,
        file="vol1.xp3 (34 *.scn PSB scenario banks)",
        codec="utf-8 (PSB string pool, 日/英/简/繁 四槽择简体)",
        engine="kirikiri/KiriKiriZ (XP3 + CXDEC .scn + PSB tree)",
        note=("在 094-Atri My Dear Moments 之上重排为树：part=序章＋第 1–4 章＋两种结末＋"
              "终章（六十年后），section=一个 .scn 场景（PSB 树的一个场景节点）。"
              "章界取自 PSB 字符串池里原作的章节卡（b124「第一章 尾声」、b200「第二章 序章」、"
              "b301「第三章 序章」、b501「エンディング１」、b601「エンディング２」、"
              "b999「プロローグ」）。唯一位移：b999 从文末移到卷首（文件名排序的锅），"
              "字数与段数不变；b501／b601 是互斥结末，原样并列印出、只标分歧点。"
              "正文与 094-Atri My Dear Moments.json 同序同字，字数差 0"
              "（build_atri_tree.py --check 可复算）。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
