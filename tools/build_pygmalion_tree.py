#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076 願いの欠片と白銀の契約者（Pygmalion）：按 `.msc` 头部标签重排章节。

## 依据（全部可回查）

`_mpk\\*.msc` 是 ShiiraRio 字节码，字符串为 `u32 长度 + Shift-JIS`，对白前置
`05 00 00`。文件**开头**还有三类非对白串，正好是结构信息：

* `Episode.00` … `Episode.14` — `agreement_*` 的 15 个本篇章节号
* `麗羅ルート` / `共闘の裏側` — `raira.msc` 的路线名与章名
* `Scenario\\Agreement_010.msc` 之类的下一场景引用 —— 场景跳转链

跳转链实测（`build_pygmalion_probe.py` 可复查）：

    000→010→011→020→021→030→040→041→042→050→051→052→060→061→062→063→064
    →065→070→071→080→090→091→092→100→101→102→103→104→110→111→112→113
    →114→115→116→120→121→122→123→130→131→132→140→141→142→143
    agreement_143 → {Jessica_000, Yan_000, riko_000, mina_000, raira}
    各线尾 → Agreement_end

所以这是一棵标准树：本篇（共通）+ 五条女主角线，分支点唯一（143）。
`mina_062` 另有一条 `minawa-toko`（光奈・永遠編）支线，`mina-sub` 无引用（补录）。

## 硬约束

正文一个字不动：只重发 `part`/`section`，正文段/字数与旧记录逐项断言相等。
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")
from emit import write_book  # noqa: E402
import extract_pygmalion as X  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "076-Pygmalion of Overlapping Shadows.json"
ROOT = "076-Pygmalion of Overlapping Shadows-tree"
BODY_KINDS = ("speech", "narration", "choice", "text")
EPISODE = re.compile(r"^Episode\.([A-Za-z0-9]+)$")
MSK = r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\_mpk"

# 部：(标题, 归属判定, 说明)
PARTS = [
    ("第一部　本編（Agreement）", lambda s: s.startswith("agreement_"),
     "47 场景・Episode.00–14"),
    ("第二部　ジェシカ編（Jessica）", lambda s: s.startswith("jessica_"), "12 场景"),
    ("第三部　光奈編（Mina）", lambda s: s.startswith(("mina_", "mina-sub", "minawa-toko")),
     "13 场景・含补录 mina-sub 与 光奈・永遠編"),
    ("第四部　ライラ編（Raira）", lambda s: s == "raira",
     "单场景・头部自带「麗羅ルート／共闘の裏側」"),
    ("第五部　璃子編（Riko）", lambda s: s.startswith("riko_"), "5 场景"),
    ("第六部　ヤン編（Yang）", lambda s: s.startswith("yan_"), "12 场景"),
]


def scan(path: Path) -> dict:
    """取一个 .msc 的 Episode 号 + 场景跳转引用。"""
    raw = path.read_bytes()
    ep, refs, msgs = "", [], 0
    for off, s in X.decode_strings(raw):
        if off >= 7 and raw[off - 7:off - 4] == X.MSG_MARK:
            msgs += 1
            continue
        m = EPISODE.match(s)
        if m and not ep:
            ep = m.group(1)
            continue
        m = re.match(r"^Scenario\\(.+?)\.msc$", s, re.I)
        if m:
            refs.append(m.group(1).lower())
    return {"episode": ep, "refs": refs, "msgs": msgs}


def split_by_part(recs: list[dict]) -> tuple[dict[str, list[dict]], list[str]]:
    """按 `part` 标签把平铺记录切成 文件名 -> 正文段。"""
    scenes: dict[str, list[dict]] = {}
    cur = None
    for r in recs:
        if r["kind"] == "part":
            stem = r["text"].rsplit(" — ", 1)[-1].strip()
            cur = stem
            scenes.setdefault(stem, [])
            continue
        if r["kind"] == "section":
            continue
        if cur is not None:
            scenes[cur].append(r)
    return scenes, list(scenes)


def main() -> int:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    recs = old["records"]
    scenes, stems = split_by_part(recs)
    old_body = [r for r in recs if r["kind"] in BODY_KINDS]
    old_chars = sum(len(r["text"]) for r in old_body)

    work = Path(MSK)
    meta = {p.stem: scan(p) for p in work.glob("*.msc")} if work.is_dir() else {}

    # 部归属
    def part_of(stem: str) -> int:
        for i, (_t, pred, _n) in enumerate(PARTS):
            if pred(stem):
                return i
        return len(PARTS)

    buckets: dict[int, list[str]] = {i: [] for i in range(len(PARTS) + 1)}
    for st in stems:
        buckets[part_of(st)].append(st)
    if buckets[len(PARTS)]:
        print("!! 未归属:", buckets[len(PARTS)])

    # 本篇：按 Episode 号分组（没有编号的按文件名顺序自成一组）
    def episode_groups(sts: list[str]) -> list[tuple[str, list[str]]]:
        out: list[tuple[str, list[str]]] = []
        for st in sts:
            ep = meta.get(st, {}).get("episode", "")
            if out and out[-1][0] == ep:
                out[-1][1].append(st)
            else:
                out.append((ep, [st]))
        return out

    records: list[dict] = []
    for i, (title, _pred, desc) in enumerate(PARTS):
        sts = buckets[i]
        if not sts:
            continue
        ch = sum(len(r["text"]) for st in sts for r in scenes[st])
        records.append({"kind": "part", "speaker": "", "text": f"{title}　{desc}"})
        print(f"{title:<38} {len(sts):>3} 场景 {ch:>7,} 字")
        if i == 0:
            for ep, group in episode_groups(sts):
                names = "／".join(group)
                if len(group) == 1:
                    # 单场景 Episode：章标题即场景标题，不重复发两条
                    records.append({"kind": "section", "speaker": "",
                                    "text": f"Episode.{ep}　{names}"})
                    records.extend(scenes[group[0]])
                    continue
                records.append({"kind": "section", "speaker": "",
                                "text": f"Episode.{ep}　{names}"})
                for st in group:
                    records.append({"kind": "section", "speaker": "", "text": f"・{st}"})
                    records.extend(scenes[st])
        else:
            for st in sts:
                ep = meta.get(st, {}).get("episode", "")
                label = st + (f"　（Episode.{ep}）" if ep else "")
                records.append({"kind": "section", "speaker": "", "text": label})
                records.extend(scenes[st])

    # ---------------------------------------------------------------- 自检
    new_body = [r for r in records if r["kind"] in BODY_KINDS]
    new_chars = sum(len(r["text"]) for r in new_body)
    assert len(new_body) == len(old_body), (len(new_body), len(old_body))
    assert new_chars == old_chars, (new_chars, old_chars)
    assert Counter((r["kind"], r["speaker"], r["text"]) for r in new_body) == \
        Counter((r["kind"], r["speaker"], r["text"]) for r in old_body), "正文多重集不一致"
    # 本篇不改顺序：正文序列必须与旧记录逐段完全相同（最强校验）
    a = [(r["kind"], r["speaker"], r["text"]) for r in old_body]
    b = [(r["kind"], r["speaker"], r["text"]) for r in new_body]
    assert a == b, "正文序列变了"

    print(f"\n场景 {len(scenes)}，正文 {len(new_body)} 段 / {new_chars} 字 "
          f"（旧 {len(old_body)} 段 / {old_chars} 字，差 {new_chars - old_chars}）")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} / "
          f"section {sum(1 for r in records if r['kind'] == 'section')}"
          f"（旧 {sum(1 for r in recs if r['kind'] == 'part')} / "
          f"{sum(1 for r in recs if r['kind'] == 'section')}）")

    write_book(
        root=ROOT,
        records=records,
        file="Scenario.mpk → _mpk/*.msc (115)",
        codec="shift_jis",
        engine="propeller / ShiinaRio-MPK",
        title="願いの欠片と白銀の契約者（路線樹）",
        note=("由 076 平铺记录重排：只重发 part/section，正文段数与字数与旧记录完全一致"
              "（断言通过）。结构判据：.msc 文件头部的 Episode.NN 标签、路线名串、以及"
              "Scenario\\Xxx.msc 场景跳转链 —— 本篇 agreement_000→…→143 后一次分岔到"
              " Jessica/Yan/riko/mina/raira 五线，各线收束于 Agreement_end。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
