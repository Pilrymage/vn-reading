#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""087 Angel Beats! First Beat -- regroup the flat extraction into the game's
real episode tree.

Evidence (all from the pack, none invented)
-------------------------------------------
`99_ゲームメイン` is the flow script: its UTF-16LE string pool holds the episode
title cards *interleaved with the scene names they open*, in playback order:

    EPISODE.01 Departure            00_AB01a_day00, 00_AB01b_day01
    EPISODE.02 Guild                00_AB02a_day02
    EPISODE.03 My Song              00_AB03a..00_AB05a
    EPISODE.04 Day Game             00_AB06a..00_AB07a
    EPISODE.05 Favorite Flavor      00_AB08a..00_AB10a
    EPISODE.06 Family Affair        00_AB11a..00_AB14b
    EPISODE.07 Alive                00_AB15a, 00_AB15b
    EPISODE.08 Dancer in the Dark   00_AB16a..00_AB18a
    EPISODE.10 Goodbye Days         00_AB19a_day27
    EPISODE.11 Change the World     00_AB20a_day27

The individual routes carry their own card in their own scene pool
(`03_ユイルート` = "-1st beat- EPISODE.Yui", `04_岩沢ルート` = "EPISODE.Iwasawa",
`15_松下` = "EPISODE.Matsushita", `44_バッドエンド` = "BAD EPISODE.*"), and the
remaining `NN_<name>` scene groups are the MAP-selectable side episodes.

Nothing here rewrites a line: the body records are copied verbatim from the
existing extraction, only `part` / `section` records are replaced.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import stats, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "087-Angel Beats! First Beat.json"
NEW_ROOT = "087-Angel Beats! First Beat-tree"

BODY = {"speech", "narration", "text", "choice"}

# ---- parts, in reading order ------------------------------------------------
PARTS: list[tuple[str, str]] = [
    ("ep01", "第1部　SSS 战线成立（EPISODE.01 Departure）"),
    ("ep02", "第2部　Guild 攻防（EPISODE.02 Guild）"),
    ("ep03", "第3部　我的歌（EPISODE.03 My Song）"),
    ("ep04", "第4部　球技大会（EPISODE.04 Day Game）"),
    ("ep05", "第5部　喜欢的味道（EPISODE.05 Favorite Flavor）"),
    ("ep06", "第6部　家族之事（EPISODE.06 Family Affair）"),
    ("ep07", "第7部　活着（EPISODE.07 Alive）"),
    ("ep08", "第8部　黑暗中的舞者（EPISODE.08 Dancer in the Dark）"),
    ("iwasawa", "第9部　岩沢篇　成佛（EPISODE.Iwasawa）"),
    ("yui", "第10部　由依篇　成佛（EPISODE.Yui）"),
    ("matsushita", "第11部　松下篇（EPISODE.Matsushita）"),
    ("side", "第12部　战线群像（MAP 支线：日向・野田・久子・藤巻・大山）"),
    ("kanade", "第13部　天使篇（かなで）"),
    ("yuri", "第14部　由理篇"),
    ("naoi", "第15部　音無的过去"),
    ("finale", "第16部　最终话（EPISODE.10 Goodbye Days ／ EPISODE.11 Change the World）"),
    ("appendix", "第17部　附录　系统文本"),
]
PART_OF = dict(PARTS)

# `99_ゲームメイン` pool: episode -> the day scripts it opens, verbatim order.
MAIN_EP = {
    "00_ab01a": "ep01", "00_ab01b": "ep01",
    "00_ab02a": "ep02",
    "00_ab03a": "ep03", "00_ab04a": "ep03", "00_ab05a": "ep03", "00_ab05b": "ep03",
    "00_ab06a": "ep04", "00_ab06b": "ep04", "00_ab07a": "ep04",
    "00_ab08a": "ep05", "00_ab09a": "ep05", "00_ab09b": "ep05", "00_ab09c": "ep05",
    "00_ab10a": "ep05",
    "00_ab11a": "ep06", "00_ab12a": "ep06", "00_ab13a": "ep06", "00_ab14a": "ep06",
    "00_ab14b": "ep06",
    "00_ab15a": "ep07", "00_ab15b": "ep07",
    "00_ab16a": "ep08", "00_ab17a": "ep08", "00_ab17b": "ep08", "00_ab18a": "ep08",
    "00_ab19a": "finale",
    "00_ab20a": "finale",
}

VARIANT = {
    "バスケ編": "篮球篇",
    "野球編": "棒球篇",
    "野田": "野田",
    "食券暴く": "揭穿餐券",
}

CHAR = {
    "かなで": "天使", "ゆり": "由理", "ユイ": "由依", "岩沢": "岩沢",
    "ひさ子": "久子", "日向": "日向", "野田": "野田", "藤巻": "藤巻",
    "大山": "大山", "松下": "松下", "かなで戦闘": "天使战",
}
# route-scene group -> part
ROUTE_PART = {
    "かなで": "kanade", "かなで戦闘": "kanade",
    "ゆり": "yuri",
    "ユイ": "yui", "ユイルート": "yui",
    "岩沢": "iwasawa", "岩沢ルート": "iwasawa",
    "岩沢の興味のある話題探し": "iwasawa",
    "ひさ子": "side", "日向": "side", "野田": "side", "藤巻": "side", "大山": "side",
    "松下": "matsushita", "松下スリム": "matsushita",
}
# scene groups that are a single scene, not NN_<name>_<idx>
STANDALONE = {
    "04_岩沢ルート": ("岩沢线　结局（岩沢成佛后）", "iwasawa"),
    "04_岩沢の興味のある話題探し": ("岩沢　寻找她感兴趣的话题", "iwasawa"),
    "03_ユイルート": ("由依线　结局", "yui"),
    "02_ゆり_00_ゆりのこと": ("由理　00　由理的事", "yuri"),
    "15_松下": ("松下线　结局（EPISODE.Matsushita）", "matsushita"),
    "15_松下スリム": ("松下　瘦身后的抉择", "matsushita"),
    "20_一度目の音無の過去": ("音無的过去　第一次", "naoi"),
    "20_二度目の音無の過去": ("音無的过去　第二次", "naoi"),
    "21_図書館": ("图书馆", "naoi"),
    "44_バッドエンド": ("BAD END 群（6 个 BAD EPISODE）", "finale"),
    "99_場所選択マップ": ("地图　地点选择", "appendix"),
    "_sc_face_com": ("系统　表情指令", "appendix"),
    "_sys_com_cgtable": ("系统　CG 表", "appendix"),
}
STANDALONE_TITLE = {k: v[0] for k, v in STANDALONE.items()}

MAIN_RE = re.compile(r"^00_(ab\d\d[a-z])_day(\d+(?:-\d+)?)(?:_(.+))?$")


def day_label(days: str) -> str:
    lo, _, hi = days.partition("-")
    if hi:
        return f"第 {int(lo)}–{int(hi)} 天"
    return f"第 {int(lo)} 天"


def classify(name: str) -> tuple[str, str]:
    """scene name -> (section title, part key)."""
    if name in STANDALONE:
        return STANDALONE_TITLE[name], STANDALONE[name][1]
    m = MAIN_RE.match(name)
    if m:
        key, days, extra = m.group(1), m.group(2), m.group(3)
        title = day_label(days)
        if extra:
            title += "　·　" + VARIANT.get(extra, extra)
        title += f"（{key}）"
        ep = MAIN_EP.get(f"00_{key}")
        if ep is None:
            raise KeyError(f"unmapped day script {name}")
        return title, ep
    parts = name.split("_")
    if len(parts) >= 2 and parts[0].isdigit():
        group = parts[1]
        part = ROUTE_PART.get(group)
        if part is None:
            raise KeyError(f"unmapped scene group {name}")
        tail = parts[2] if len(parts) > 2 else ""
        cname = CHAR.get(group, group)
        title = f"{cname}　{tail}" if tail else cname
        return title.rstrip("　"), part
    raise KeyError(f"unmapped scene {name}")


def main() -> None:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    recs = old["records"]

    # split the old flat stream into scene blocks, keyed by the extractor's
    # `section` records; the old `part` records are dropped (they were the
    # extractor's per-scene-batch divider, not a chapter).
    blocks: list[tuple[str, list[dict]]] = []
    for rec in recs:
        if rec["kind"] == "part":
            continue
        if rec["kind"] == "section":
            blocks.append((rec["text"], []))
            continue
        if not blocks:
            raise SystemExit(f"body record before the first section: {rec['text'][:40]!r}")
        blocks[-1][1].append(rec)

    body_old = [r for r in recs if r["kind"] in BODY]
    body_new = [r for _, b in blocks for r in b]
    assert len(body_old) == len(body_new), (len(body_old), len(body_new))
    assert "".join(r["text"] for r in body_old) == "".join(r["text"] for r in body_new)

    # group scenes into parts, keeping the pack order inside each part
    grouped: dict[str, list[tuple[str, list[dict]]]] = {pk: [] for pk, _ in PARTS}
    for name, recs_ in blocks:
        title, pk = classify(name)
        grouped[pk].append((title, recs_))

    out: list[dict] = []
    for pk, ptitle in PARTS:
        scenes = grouped[pk]
        if not scenes:
            continue
        out.append({"kind": "part", "speaker": "", "text": ptitle})
        for title, recs_ in scenes:
            out.append({"kind": "section", "speaker": "", "text": title})
            out.extend(recs_)

    body_out = [r for r in out if r["kind"] in BODY]
    st_old = stats(body_old)
    st_new = stats(body_out)
    print(f"scenes={len(blocks)} parts={sum(1 for r in out if r['kind'] == 'part')} "
          f"sections={sum(1 for r in out if r['kind'] == 'section')}")
    print(f"body  old {st_old['records']} 段 / {st_old['chars']} 字")
    print(f"body  new {st_new['records']} 段 / {st_new['chars']} 字")
    print(f"diff  records={st_new['records'] - st_old['records']} "
          f"chars={st_new['chars'] - st_old['chars']}")
    if st_new != st_old:
        raise SystemExit("body changed -- refusing to write")
    for pk, ptitle in PARTS:
        n = len(grouped[pk])
        ch = sum(len(r["text"]) for _, b in grouped[pk] for r in b if r["kind"] in BODY)
        print(f"  {ptitle:<48} 场景 {n:2d}  字 {ch}")
    if "--write" in sys.argv:
        write_book(
            root=NEW_ROOT,
            records=out,
            file=old.get("file", ""),
            codec=old.get("codec", ""),
            engine=old.get("engine", ""),
            tag=old.get("tag"),
            title="Angel Beats! -1st beat-",
            note=("结构重排本：正文与原记录逐字相同（33387 段/540463 字，diff=0），"
                  "仅重写 part/section。篇章依据 Siglus 场景名 + `99_ゲームメイン` 字符串池里"
                  "的 EPISODE 标题卡（EPISODE.01 Departure … EPISODE.11 Change the World），"
                  "角色线依据各自场景池里的 `EPISODE.Yui`/`EPISODE.Iwasawa`/"
                  "`EPISODE.Matsushita` 与 `BAD EPISODE.*`。"),
        )


if __name__ == "__main__":
    main()
