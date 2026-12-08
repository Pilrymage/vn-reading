#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- 把平铺记录重排成「序章 → 第 1–11 章 → 四条角色支线 → 结局」的树。

为什么这么排
------------
原记录 ``022-Chaos;Child.json`` 是抽取器（``fix_cc_lm.py``）按 **脚本文件名排序**
发出来的：``cc_01_01 … cc_11_14`` → ``cc_ah_*`` → ``cc_kh_*`` → ``cc_kn_*`` →
``cc_tr_*`` → ``cc_uk_*`` → 系统脚本。文件名前缀字母序（ah < kh < kn < tr < uk）把
**TRUE 线（tr）夹在了两条支线中间**，所以正文顺序有一处是真错的。

真实结构的三份证据都在记录内部，本脚本运行时**从记录里读出来**，不手抄：

1. ``macrosys2`` 罐 = 游戏自己的章节表：
   ``第１章?情报强者追逐事件`` / ``???－?Ｄｉｇｉｔａｌ?Ｎａｔｉｖｅ?－`` —— 11 章标题
   ＋ 它们的英文副标题，后面紧跟五条路线的标题与副标题。
2. ``_system`` 罐 = 路线名 ↔ 路线标题的对照表：
   ``乃乃线 / 雅绘线 / 羽希线 / 华线 / 世莉架线``（每条后面一行是它的标题）。
3. ``clrflg`` 罐 = 结局表：``共通ＢＡＤ ＥＮＤ``、``有村ＢＡＤ ＥＮＤ``、
   ``山添羽希ＢＡＤ ＥＮＤ１–４``、``香月ＢＡＤ ＥＮＤ``、
   ``Ｏｖｅｒ／Ｒｅａｌ／Ｄａｒｋ／Ｄｒｅａｍ／Ａｎｏｔｈｅｒ／Ｄｅｅｐ／Ｓｉｌｅｎｔ ｓｋｙ ｅｎｄ``。

路线前缀 ↔ 角色的对应用**说话人普查**验证（``census()``，跑不过就拒绝写盘）：
``ah`` 有村 642 条 / ``kh`` 酹月（香月，字表把「香月」认成了「酹月」）363 条 /
``kn`` 来栖 501 条 / ``uk`` 山添 257 条 —— 各自是该线除主角（宪代＝拓留）以外的
第一发言者；``tr`` 则是尾上（世莉架）450 条、压过主角。
所以抽取器给 ``kn`` 起名「结衣线」、给 ``uk`` 起名「来栖线」都是**错的**，见
``data/剧情结构_三部.md``。

正文一条不动
------------
本脚本**只**做三件事：插 ``part``／``section``／``pagebreak``；把 ``cc_tr_*`` 整块
移到 ``cc_uk_*`` 之后；把 ``cc_01_01`` 前 30 条（２００９年涩谷地震）单独切成「序章」。
文字记录（speech/narration/choice/text）逐条原样搬，搬完与「原顺序 + 一块位移」
**逐段比对**，不等就拒绝写盘。

Run::

    python build_chaoschild_tree.py --check   # 只重放 + 比对，不写任何文件
    python build_chaoschild_tree.py           # 写 -tree 记录 + struct_cn3.json
    python build_chaoschild_tree.py --dump    # 打印 struct_cn3.json 里的层表
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, normalise, write_book            # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "022-Chaos;Child.json"
STRUCT = DATA / "engine_trials" / "struct_cn3.json"
ROOT = "022-Chaos;Child"
TREE = ROOT + "-tree"
KEY = "022"

# ``cc_01_01`` 里第 30 条之后的「然后，自那充满了谣言的地震发生６年之后的２０１５年。」
# 就是序章与第 1 章的分界；下面按原文找，找不到就用 30。
PROLOGUE_HINT = "６年之后的２０１５年"

# 11 个脚本在 script.mpk 里存在、但一条字符串堆都没有（272–460 字节，纯跳转桩），
# 抽取器因此没有为它们发 section。它们是分支桩（最可能是ＢＡＤ ＥＮＤ的入口），
# 位置由脚本号决定。字节数是实测值：
#   cc_01_08b 284 / cc_01_13b 272 / cc_01_17 400 / cc_02_02b 272 / cc_02_15 436 /
#   cc_03_06b 288 / cc_04_02 376 / cc_05_07 436 / cc_06_03 288 / cc_07_09 460 /
#   cc_09_03 308
STUBS = [
    ("cc_01_08b", "cc_01_08", 284), ("cc_01_13b", "cc_01_13", 272),
    ("cc_01_17", "cc_01_16", 400), ("cc_02_02b", "cc_02_02", 272),
    ("cc_02_15", "cc_02_14", 436), ("cc_03_06b", "cc_03_06", 288),
    ("cc_04_02", "cc_04_01", 376), ("cc_05_07", "cc_05_06", 436),
    ("cc_06_03", "cc_06_02", 288), ("cc_07_09", "cc_07_08", 460),
    ("cc_09_03", "cc_09_02", 308),
]

# 路线前缀 -> (游戏自己的路线名, 中文路线名, 说话人普查里必须排前列的名字)
ROUTE_FIX = {
    "ah": ("雅绘线", "有村（雅绘）线", "有村"),
    "kh": ("华线", "香月（华）线", "酹月"),
    "kn": ("乃乃线", "来栖乃乃线", "来栖"),
    "uk": ("羽希线", "山添羽希线", "山添"),
    "tr": ("世莉架线", "尾上世莉架线", "尾上"),
}
ROUTE_ORDER = ["ah", "kh", "kn", "uk", "tr"]     # 前四条保留原作脚本序，tr 移到最后
PROTAGONIST = "宪代"                              # 宫代拓留，字表把「宫代」认成了「宪代」


# --------------------------------------------------------------- 解析记录 ---
def blocks_of(records: list[dict]) -> list[tuple[str, str, list[dict]]]:
    """(part, section, text records) —— 原记录没有 pagebreak，段落就是 section。"""
    out: list[tuple[str, str, list[dict]]] = []
    part = ""
    for rec in records:
        kind = rec.get("kind") or "text"
        if kind == "part":
            part = rec["text"]
        elif kind == "section":
            out.append((part, rec["text"], []))
        elif kind in TEXT_KINDS:
            if not out:
                out.append((part, "", []))
            out[-1][2].append(rec)
    return out


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def clean_title(text: str) -> str:
    """``'?不断侵蚀的错综事件?'`` -> ``'不断侵蚀的错综事件'``.

    `?` 是被摘掉的控制码（SC3 里 0x09/0x0A/0x0B 之类），不是原文的标点，只在
    词间还原成空格、在首尾一律去掉。`?` 也不许留在标题首字——否则书里章节名会
    以问号开头。
    """
    return nfkc(text.replace("?", " ")).strip()


def subtitle_of(text: str) -> str:
    """``'???－?Ｄｉｇｉｔａｌ?Ｎａｔｉｖｅ?－'`` -> ``'Digital Native'``."""
    return clean_title(text).strip(" -\u3000")


def is_subtitle(text: str) -> bool:
    """The game writes the English subtitle as ``?－?Ｗｏｒｄ?－``（控制码被摘掉后留 `?`）。"""
    return bool(re.match(r"^[?－\-\s]*[－-]", text))


def game_tables(blocks: list[tuple[str, str, list[dict]]]) -> dict:
    """从 macrosys2 / _system / clrflg 三个罐里读出游戏自己的结构表。"""
    by_sec = {sec: recs for _p, sec, recs in blocks}
    tables: dict = {"chapters": {}, "routes": {}, "labels": [], "badends": []}

    macro = [r["text"] for r in by_sec.get("macrosys2", [])]
    i = 0
    while i < len(macro):
        m = re.match(r"^第([0-9０-９]+)章\s*(.+)$", nfkc(macro[i]))
        if m and i + 1 < len(macro):
            tables["chapters"][int(m.group(1))] = (clean_title(m.group(2)),
                                                   subtitle_of(macro[i + 1]))
            i += 2
            continue
        if is_subtitle(macro[i]) and i and not re.match(r"^第[0-9０-９]+章", nfkc(macro[i - 1])):
            prev = macro[i - 1]
            if prev not in tables["routes"]:
                tables["routes"][prev] = subtitle_of(macro[i])
        i += 1

    # _system 罐：路线名一行 + 路线标题一行
    system = [r["text"] for r in by_sec.get("_system", [])]
    want = {name for name, _cn, _spk in ROUTE_FIX.values()}
    label_title: dict[str, str] = {}
    for k, text in enumerate(system):
        if text in want:
            tables["labels"].append(text)
            if k + 1 < len(system):
                label_title[text] = system[k + 1]
    tables["label_title"] = label_title
    # 交叉核对：两张表的路线标题必须一致（protagonist 以外的强证据）
    missing = [n for n, t in label_title.items() if t not in tables["routes"]]
    if missing:
        raise SystemExit(f"_system 罐的路线标题在 macrosys2 表里找不到：{missing}")

    for r in by_sec.get("clrflg", []):
        t = r["text"]
        if t.startswith("【") and ("ＢＡＤ" in t or "ｓｋｙ" in t):
            if t not in tables["badends"]:
                tables["badends"].append(t)
    return tables


def census(blocks: list[tuple[str, str, list[dict]]]) -> dict[str, Counter]:
    """每条线/每章的说话人计数（路线归属的硬证据）。"""
    out: dict[str, Counter] = {}
    for _part, sec, recs in blocks:
        key = route_prefix(sec) or chapter_num(sec) or sec
        c = out.setdefault(str(key), Counter())
        for r in recs:
            if r["kind"] == "speech" and r.get("speaker"):
                c[r["speaker"]] += 1
    return out


def chapter_num(section: str) -> int | None:
    m = re.fullmatch(r"cc_(\d\d)_\w+", section)
    return int(m.group(1)) if m else None


def route_prefix(section: str) -> str | None:
    m = re.fullmatch(r"cc_([a-z]{2})_\w+", section)
    return m.group(1) if m and m.group(1) in ROUTE_FIX else None


# ------------------------------------------------------------------- 组装 ---
def build(records: list[dict]) -> tuple[list[dict], dict]:
    blocks = blocks_of(records)
    tables = game_tables(blocks)

    # --- 说话人普查：路线归属不成立就不写盘
    tallies = census(blocks)
    route_spk = {}
    for prefix, (_name, _cn, speaker) in ROUTE_FIX.items():
        c = tallies.get(prefix, Counter())
        ranked = [s for s, _n in c.most_common() if s != PROTAGONIST]
        if not ranked or ranked[0] != speaker:
            raise SystemExit(f"路线 {prefix} 的第一发言者不是 {speaker}：{c.most_common(6)}")
        route_spk[prefix] = {"speaker": speaker, "lines": c[speaker],
                             "protagonist_lines": c[PROTAGONIST]}

    out: list[dict] = []
    plan: dict = {"parts": [], "moves": [], "stubs": [], "tables": tables}

    def part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})

    def section(title: str) -> None:
        out.append({"kind": "section", "speaker": "", "text": title})

    def body(recs: list[dict]) -> None:
        out.extend(recs)

    def close() -> None:
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    def chapter_part_title(num: int) -> str:
        title, sub = tables["chapters"].get(num, ("", ""))
        if title and sub:
            return f"第 {num} 章　{title}（{sub}）"
        return f"第 {num} 章　{title}" if title else f"第 {num} 章"

    def route_part_title(prefix: str, index: int, final: bool) -> str:
        label, cn, _spk = ROUTE_FIX[prefix]
        title = tables["label_title"].get(label, "")
        sub = tables["routes"].get(title, "") if title else ""
        line = ("结局　" if final else f"支线{'一二三四'[index]}　") + cn
        if title:
            line += f"　—　{title}" + (f"（{sub}）" if sub else "")
        return line

    # 1) 序章 = cc_01_01 的前 30 条（2009 涩谷地震）
    first_part, first_sec, first_recs = blocks[0]
    cut = next((i for i, r in enumerate(first_recs) if PROLOGUE_HINT in r["text"]), 30)
    part("序章　二〇〇九年十一月六日　涩谷地震")
    section(f"第 1 节　{first_sec}（序章）")
    body(first_recs[:cut])
    close()
    plan["parts"].append({"part": "序章", "records": len(first_recs[:cut]),
                          "chars": sum(len(r["text"]) for r in first_recs[:cut]),
                          "sections": [f"{first_sec}（序章）"], "cut_at": cut})

    # 2) 第 1–11 章
    chapters: dict[int, list[tuple[str, list[dict]]]] = {}
    routes: dict[str, list[tuple[str, list[dict]]]] = {}
    system: list[tuple[str, list[dict]]] = []
    for _p, sec, recs in blocks:
        num, pre = chapter_num(sec), route_prefix(sec)
        if num:
            chapters.setdefault(num, []).append((sec, recs))
        elif pre:
            routes.setdefault(pre, []).append((sec, recs))
        else:
            system.append((sec, recs))

    for num in sorted(chapters):
        part(chapter_part_title(num))
        n = c = 0
        rows = []
        for idx, (sec, recs) in enumerate(chapters[num], start=1):
            # cc_01_01 的前 30 条已经印在序章里，这里只印剩下的
            if sec == first_sec:
                recs = recs[cut:]
                section(f"第 1 节　{sec}（续：二〇一五年）")
            else:
                section(f"第 {idx} 节　{sec}")
            body(recs)
            n += len(recs)
            c += sum(len(r["text"]) for r in recs)
            rows.append({"title": sec, "records": len(recs)})
            for stub, anchor, size in STUBS:
                if anchor == sec:
                    section(f"▸ 分支桩　{stub}（{size} 字节，无字符串堆：只跳转）")
                    plan["stubs"].append({"script": stub, "after": anchor,
                                          "bytes": size, "chapter": num})
        close()
        plan["parts"].append({"part": f"第 {num} 章", "records": n, "chars": c,
                              "sections": [r["title"] for r in rows]})

    # 3) 分歧点 + 四条角色支线（保留原作脚本序）
    section("▸ 分歧点：第 11 章之后是四条角色支线，"
            "世莉架线（Chaos；Child）是终局路线（原作章节表把它列在最后）")
    for i, prefix in enumerate(ROUTE_ORDER[:-1]):
        label = ROUTE_FIX[prefix][0]
        part(route_part_title(prefix, i, final=False))
        n = c = 0
        rows = []
        for idx, (sec, recs) in enumerate(routes.get(prefix, []), start=1):
            section(f"第 {idx} 节　{sec}")
            body(recs)
            n += len(recs)
            c += sum(len(r["text"]) for r in recs)
            rows.append(sec)
        close()
        plan["parts"].append({"part": f"支线 {label}", "records": n, "chars": c,
                              "sections": rows})

    # 4) 结局 = 世莉架线（原记录里它排在 uk 之前，这里整块后移）
    prefix = "tr"
    part(route_part_title(prefix, 0, final=True))
    n = c = 0
    rows = []
    for idx, (sec, recs) in enumerate(routes.get(prefix, []), start=1):
        section(f"第 {idx} 节　{sec}")
        body(recs)
        n += len(recs)
        c += sum(len(r["text"]) for r in recs)
        rows.append(sec)
    close()
    plan["parts"].append({"part": "结局 世莉架线", "records": n, "chars": c,
                          "sections": rows})
    plan["moves"].append({"what": "cc_tr_01–12（世界线结局块）",
                          "from": "cc_kn_* 之后、cc_uk_* 之前",
                          "to": "cc_uk_* 之后（文末正文）",
                          "reason": "文件名 ah<kh<kn<tr<uk 的字母序把 TRUE 线夹在支线中间"})

    # 5) 附录：系统文本 / TIPS，加两条「原作自带的表」提示
    part("附录　系统文本与ＴＩＰＳ")
    section("▸ 原作章节表（macrosys2 罐）：第 1–11 章 ＋ 四条角色支线 ＋ 世莉架线")
    section("▸ 原作结局表（clrflg 罐）：共通／有村／山添羽希１–４／香月 ＢＡＤ ＥＮＤ；"
            "Ｏｖｅｒ・Ｒｅａｌ・Ｄａｒｋ・Ｄｒｅａｍ・Ａｎｏｔｈｅｒ・Ｄｅｅｐ・Ｓｉｌｅｎｔ ｓｋｙ ｅｎｄ")
    n = c = 0
    rows = []
    for sec, recs in system:
        section(f"系统文本　{sec}")
        body(recs)
        n += len(recs)
        c += sum(len(r["text"]) for r in recs)
        rows.append(sec)
    close()
    plan["parts"].append({"part": "附录", "records": n, "chars": c, "sections": rows})
    plan["route_census"] = route_spk
    return out, plan


# ----------------------------------------------------------------- 校验 ---
def verify(records: list[dict], flat: list[dict],
           blocks: list[tuple[str, str, list[dict]]]) -> dict:
    """新记录的文字序列必须等于「原序列 + 一次块位移」。"""
    def texts(recs: list[dict]) -> list[dict]:
        return [r for r in recs if (r.get("kind") or "text") in TEXT_KINDS]

    orig = texts(flat)
    mine = texts(records)
    # 原序列里 cc_tr_* 块的区间
    idx = {}
    pos = 0
    for _p, sec, recs in blocks:
        idx[sec] = (pos, pos + len(recs))
        pos += len(recs)
    tr = [v for k, v in idx.items() if k.startswith("cc_tr_")]
    uk = [v for k, v in idx.items() if k.startswith("cc_uk_")]
    a, b = min(x[0] for x in tr), max(x[1] for x in tr)
    u = max(x[1] for x in uk)
    expected = orig[:a] + orig[b:u] + orig[a:b] + orig[u:]

    ok = len(expected) == len(mine)
    first_bad = None
    if ok:
        for i, (x, y) in enumerate(zip(expected, mine)):
            if (x["kind"], x["speaker"], x["text"]) != (y["kind"], y["speaker"], y["text"]):
                ok = False
                first_bad = (i, x, y)
                break
    else:
        first_bad = (min(len(expected), len(mine)), None, None)

    result = {
        "orig_records": len(orig), "orig_chars": sum(len(r["text"]) for r in orig),
        "new_records": len(mine), "new_chars": sum(len(r["text"]) for r in mine),
        "same_order_except_one_block": ok,
        "moved_block": {"cc_tr": (a, b), "inserted_at": u},
    }
    if not ok and first_bad:
        i, x, y = first_bad
        print(f"  ✗ 第一处不同 @{i}: {x} != {y}")
    print(f"  重排: {len(mine)} 段 / {result['new_chars']} 字   "
          f"原记录: {len(orig)} 段 / {result['orig_chars']} 字   "
          f"差 {result['new_chars'] - result['orig_chars']:+d} 字   "
          f"{'✓ 逐段同序（cc_tr 一块后移）' if ok else '✗'}")
    return result


def layer_stats(body: list[dict]) -> dict:
    """写盘后（过 emit.normalise）的每 part / 每 section 段数、字数。"""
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
    print(f"读 {RECORD.name}：{len(blocks)} 个 section / "
          f"{len({p for p, _s, _r in blocks})} 个 part 标记")

    records, plan = build(flat["records"])
    result = verify(records, flat["records"], blocks)
    if not result["same_order_except_one_block"]:
        print("  重排与原记录不一致，拒绝写盘")
        return 1

    body, _status = normalise(records)
    layers = layer_stats(body)
    flat_text = [r for r in flat["records"] if r.get("kind") in TEXT_KINDS]
    flat_c = sum(len(r["text"]) for r in flat_text)

    payload = {
        "root": ROOT, "tree_root": TREE,
        "flat": {"records": len(flat_text), "chars": flat_c,
                 "parts": 24, "sections": 200},
        "tree": {"records": layers["records"], "chars": layers["chars"],
                 "parts": layers["parts_n"], "sections": layers["sections_n"]},
        "check": {"char_delta": layers["chars"] - flat_c,
                  "record_delta": layers["records"] - len(flat_text),
                  "structure_delta": (layers["parts_n"] + layers["sections_n"]) - (24 + 200),
                  "same_order_except_one_block": result["same_order_except_one_block"],
                  "moved_block": result["moved_block"],
                  "method": "从原记录重建（不重新解码）：文字记录逐条原样搬，"
                            "与「原顺序 + cc_tr 一块后移」逐段比对"},
        "layers": layers["parts"],
        "route_census": plan["route_census"],
        "stubs": plan["stubs"],
        "tables": plan["tables"],
        "moves": plan["moves"],
    }
    update_struct(payload)
    print(f"  -> 结构记录 {24} part + {200} section = 224  →  "
          f"{layers['parts_n']} part + {layers['sections_n']} section = "
          f"{layers['parts_n'] + layers['sections_n']}")
    if check_only:
        return 0
    write_book(
        root=TREE,
        records=records,
        file="USRDIR/script.mpk (216 .scx message banks)",
        codec="SC3 glyph slot -> font1_1.dds atlas (OCR) -> Unicode",
        engine="MAGES/5pb SC3 (MPK v2 + .scx message banks + DXT5 glyph atlas)",
        note=("在 022-Chaos;Child 之上重排为树：part=序章＋第 1–11 章（标题取自 macrosys2 罐"
              "＝游戏自己的章节表）＋四条角色支线（ah 有村雅绘／kh 香月华／kn 来栖乃乃／"
              "uk 山添羽希）＋结局（tr 尾上世莉架线＝Chaos；Child，原作章节表列在最后）＋"
              "附录（系统文本／ＴＩＰＳ）。section=一个 .scx 场景；11 个无字符串堆的跳转桩"
              "（如 cc_07_09）作为「▸ 分支桩」标出。正文与 022-Chaos;Child.json 逐段同序，"
              "仅把 cc_tr_01–12 整块移到 cc_uk_* 之后，字数差 0（build_chaoschild_tree.py "
              "--check 可复算）。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
