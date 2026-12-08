#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""096 ONE ～輝く季節へ～：把抽取器的「千位分段」平铺重排成真实路线结构。

## 依据（全部可回查）

1. `g00\\SEEN####.TXT` 142 个场景，记录里保留 113 个（其余是菜单/演示场景或
   重复字节码）。场景号本身就是结构：
   - `1xxx` 共通线 11/30–1/3；`1999` 是「永遠の世界」序章（纯旁白，534 段）
   - `2xxx` 上月澪线；`3xxx` 12/21 起的**三线分岔**（同一日期有多个变体文件）；
     `4xxx` 七瀬留美线；`5/6xxx` 各线日付插话；`7xxx` 七瀬线插话；`8xxx` 里村茜线
2. `3xxx` 的变体号 = 路线：`3211/3221/3241/3251` 椎名繭（复学线）、
   `3212/3222/3242/3259` 長森瑞佳（恋人ごっこ→永遠の世界）、
   `3220/3240/3250/3260/3270/3280` 川名みさき（2/24・3/4 卒業）。
   判据是场景内人物名出现次数与日期（见 `build_one_names.py`）。
3. 字节码里**没有**跨场景跳转：所有 `goto/goto_on` 的整数操作数都是场景内字节
   偏移（单调递增，且与 `SEEN` 名字空间只有 8/1672 偶然重合），每个场景尾部都是
   同一条 `23 01 04 b0 04 00 00 00` 收尾调用。所以路线归属只能靠场景号 + 文本，
   引擎侧的场景链不在脚本里（`GAMEEXE.INI` 只有 `#SEEN_START=0001`）。

## 硬约束

正文一个字不动：本脚本只**搬动整场景**（每个场景内部顺序不变）并重发
`part`/`section`，段数/字数/文本多重集必须与旧记录完全一致，脚本内断言。
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "096-One To the Radiant Season.json"
ROOT = "096-One To the Radiant Season-tree"
BODY_KINDS = ("speech", "narration", "choice", "text")

# ---------------------------------------------------------------- 结构表
# (部标题, [(场景号, 节标签后缀), ...])  —— 顺序即成书顺序
TRUNK = [
    1000, 1010, 1020, 1030, 1040, 1050, 1070, 1080, 1090, 1100, 1101, 1110,
    1140, 1150, 1160, 1170, 1180, 1190, 1220, 1240, 1250,
]
MIO = [2000, 2001, 2210, 2211, 2220, 2240, 2250, 2260]
MAYU = [3211, 3221, 3241, 3251]
MIZUKA = [3212, 3222, 3242, 3259, 3262]
MISAKI = [3220, 3240, 3250, 3260, 3270, 3280]
RUMI = [4140, 4150, 4160, 4170, 4180, 4190, 4210, 4220, 4240, 4250, 4260]
RUMI_X = [7146, 7147, 7156, 7157, 7158, 7171, 7266, 7500, 7501]
AKANE = [8001, 8002, 8003, 8004, 8006, 8007, 8211, 8220, 8221, 8240,
         8250, 8260, 8270, 8271, 8600, 8700, 8821]
INSERT = [5046, 5116, 5117, 5141, 5151, 5171, 5191, 5211, 5221, 5222, 5226,
          5227, 5241, 5242, 5243, 5244, 5246, 5247, 5251, 5256, 5257, 5258,
          5259, 6211, 6212, 6221, 6311, 6501, 6502, 6503, 6600]

STRUCT: list[tuple[str, list[int]]] = [
    ("序章　永遠の世界（SEEN1999）", [1999]),
    ("第一部　共通線　11月30日〜1月3日", TRUNK),
    ("第二部　上月澪線", MIO),
    ("第三部　椎名繭線　12月21日〜1月3日", MAYU),
    ("第四部　長森瑞佳線　12月21日〜1月3日", MIZUKA),
    ("第五部　川名みさき線　12月22日〜3月4日", MISAKI),
    ("第六部　七瀬留美線　12月14日〜3月22日", RUMI + RUMI_X),
    ("第七部　里村茜線　12月16日〜3月1日", AKANE),
    ("附　挿話（各線の日付イベント・5xxx／6xxx）", INSERT),
]

# 挿話部分：按人物密度给每节加一个（推定）标签，只影响标题，不动正文
INSERT_TAG = {
    5046: "長森", 5116: "椎名", 5117: "七瀬", 5141: "七瀬", 5151: "長森",
    5171: "茜", 5191: "長森", 5211: "長森", 5221: "共通", 5222: "茜",
    5226: "長森", 5227: "共通", 5241: "長森", 5242: "長森", 5243: "長森",
    5244: "長森", 5246: "長森", 5247: "長森", 5251: "七瀬", 5256: "長森",
    5257: "長森", 5258: "長森", 5259: "七瀬", 6211: "澪", 6212: "澪",
    6221: "みさき", 6311: "七瀬", 6501: "長森", 6502: "長森", 6503: "長森",
    6600: "永遠",
}
ROUTE_TAG = {
    **{n: "" for n in [1999] + TRUNK},
    **{n: "上月澪" for n in MIO},
    **{n: "椎名繭" for n in MAYU},
    **{n: "長森瑞佳" for n in MIZUKA},
    **{n: "川名みさき" for n in MISAKI},
    **{n: "七瀬留美" for n in RUMI + RUMI_X},
    **{n: "里村茜" for n in AKANE},
}


def split_scenes(recs: list[dict]) -> tuple[dict[int, list[dict]], list[str]]:
    """按 `section` 标签把平铺记录切成 场景号 -> 正文段。"""
    scenes: dict[int, list[dict]] = {}
    order: list[str] = []
    cur = None
    for r in recs:
        if r["kind"] == "part":
            continue
        if r["kind"] == "section":
            m = re.search(r"SEEN(\d{4})", r["text"])
            cur = int(m.group(1)) if m else None
            if cur is not None:
                scenes.setdefault(cur, [])
                order.append(r["text"])
            continue
        if cur is not None:
            scenes[cur].append(r)
    return scenes, order


def date_of(label: str) -> str:
    return label.split(" · ", 1)[1] if " · " in label else ""


def main() -> int:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    recs = old["records"]
    scenes, labels = split_scenes(recs)
    old_body = [r for r in recs if r["kind"] in BODY_KINDS]
    old_chars = sum(len(r["text"]) for r in old_body)
    label_by_num = {}
    for lab in labels:
        m = re.search(r"SEEN(\d{4})", lab)
        label_by_num[int(m.group(1))] = lab

    # 结构表必须恰好覆盖全部场景，不多不少
    used = [n for _, nums in STRUCT for n in nums]
    assert len(used) == len(set(used)), f"场景重复: {[n for n, c in Counter(used).items() if c > 1]}"
    missing = sorted(set(scenes) - set(used))
    extra = sorted(set(used) - set(scenes))
    assert not missing, f"记录里有但结构表没收录: {missing}"
    assert not extra, f"结构表里有但记录没有: {extra}"

    records: list[dict] = []
    for title, nums in STRUCT:
        records.append({"kind": "part", "speaker": "", "text": title})
        for n in nums:
            lab = label_by_num.get(n, f"SEEN{n:04d}")
            tail = date_of(lab)
            tag = INSERT_TAG.get(n) or ROUTE_TAG.get(n, "")
            text = f"SEEN{n:04d}" + (f" · {tail}" if tail else "") + (f" · {tag}線" if tag else "")
            if n == 1999:
                text = "SEEN1999 · 永遠の世界"
            records.append({"kind": "section", "speaker": "", "text": text})
            records.extend(scenes[n])

    # ---------------------------------------------------------------- 自检
    new_body = [r for r in records if r["kind"] in BODY_KINDS]
    new_chars = sum(len(r["text"]) for r in new_body)
    assert len(new_body) == len(old_body), (len(new_body), len(old_body))
    assert new_chars == old_chars, (new_chars, old_chars)
    assert Counter((r["kind"], r["speaker"], r["text"]) for r in new_body) == \
        Counter((r["kind"], r["speaker"], r["text"]) for r in old_body), "正文多重集不一致"
    # 每个场景内部顺序不许变（按新记录重新切一次，逐段比对）
    new_scenes, _ = split_scenes(records)
    assert set(new_scenes) == set(scenes)
    for n, rows in scenes.items():
        a = [(r["kind"], r["speaker"], r["text"]) for r in rows]
        b = [(r["kind"], r["speaker"], r["text"]) for r in new_scenes[n]]
        assert a == b, f"SEEN{n:04d} 场景内顺序/内容变了"

    print(f"场景 {len(scenes)}，正文 {len(new_body)} 段 / {new_chars} 字 "
          f"（旧 {len(old_body)} 段 / {old_chars} 字，差 {new_chars - old_chars}）")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} / "
          f"section {sum(1 for r in records if r['kind'] == 'section')}"
          f"（旧 8 / {sum(1 for r in recs if r['kind'] == 'section')}）")
    for title, nums in STRUCT:
        ch = sum(len(r["text"]) for n in nums for r in scenes[n])
        print(f"  {title:<44} {len(nums):>3} 场景 {ch:>7,} 字")

    # 把结构判定写回证据文件（场景清单由 build_one_probe.py 产出，这里追加 tree 段）
    ev = DATA / "engine_trials" / "struct_one.json"
    payload = json.loads(ev.read_text(encoding="utf-8")) if ev.exists() else {"root": ROOT}
    payload["tree"] = {
        "note": "场景号千位块 + 场景内人物密度 + 日期标签判定；字节码无跨场景跳转",
        "parts": [
            {"title": title, "scenes": nums,
             "lines": sum(len(scenes[n]) for n in nums),
             "chars": sum(len(r["text"]) for n in nums for r in scenes[n])}
            for title, nums in STRUCT
        ],
        "total": {"scenes": len(scenes), "lines": len(new_body), "chars": new_chars},
        "confidence": {
            "common": "高（1xxx 日期连续 11/30–1/3）",
            "mio": "高（澪 55–139 次/场景）",
            "mayu_mizuka_misaki": "中高（同日期多变体 + 人物密度 + 结局形态；脚本无路线注释）",
            "rumi": "高（4xxx 七瀬 28–142 次/场景），7xxx 九场为推定",
            "akane": "高（茜 72–145 次/场景）",
            "insert": "低（5xxx/6xxx 跨多线，单列插话）",
        },
    }
    ev.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {ev.name}（tree 段已更新）")

    write_book(
        root=ROOT,
        records=records,
        file="g00/SEEN####.TXT (142 scenes → 113 kept)",
        codec="cp932",
        engine="reallive-1.x",
        title="ONE ～輝く季節へ～（路線樹）",
        note=("由 096 平铺记录重排：只搬整场景、重发 part/section，正文段数与字数与旧记录"
              "完全一致（断言通过）。结构判据：场景号千位块（1=共通 / 1999=永遠の世界序章 / "
              "2=上月澪 / 3=12月21日起三线分岔 / 4=七瀬留美 / 5-6=日付插话 / 7=七瀬插话 / "
              "8=里村茜）+ 场景内人物名密度 + 日期标签；字节码无跨场景跳转（goto 操作数全是"
              "场景内偏移），故引擎场景链不可从脚本还原，3xxx 变体号按人物密度判定路线。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
