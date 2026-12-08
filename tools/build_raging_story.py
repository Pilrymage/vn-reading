#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `030-Raging Loop` as 輪廻 → 第N日 → 場景 (no text touched).

Why this shape
--------------
The flat book is a straight read of the eight scenario TextAssets, so it shows a
970,137-character wall with no structure. The structure is not invented here:
the game ships its own flowchart, and `build_raging_probe.py` proves that the
flat book is exactly the replay of the scripts cut at their `#L(...)` labels
(36,914 records, identical record by record).

    part     = 輪廻   one pass through the calendar, which is what one of the
                      game's own Scenario Chart segments is: when 房石 dies the
                      world rewinds — the 4th chapter literally opens with
                      `#L(惨劇前夜に戻った)` and every chapter but the first
                      restarts the dates instead of moving forward
    section  = 第N日  the in-story date of the scenes (5月11日 … 5月20日), read
                      from the chart cells; N counts the days inside the loop
    section  = 場景   one `#L` scene, titled as the script titles it, marked when
                      the chart calls it a choice (選択) or an ending (K01…K20)

Every record is moved, none edited or dropped: the markers are added around a
body of 36,914 records / 970,137 characters that is compared to the flat book in
order *and* as a multiset before anything is written.

Output: data/nitro_records/030-Raging Loop-story.json  (new file; the flat
original stays untouched.)
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book, TEXT_KINDS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "030-Raging Loop.json"
TRIAL = DATA / "engine_trials" / "struct_loop.json"
ROOT = "030-Raging Loop-story"

# 章名沿用平铺本的既有译名（由 asset 名 start/victim/chiemi/… 意译而来，
# 脚本与流程图里都没有文字章名，见 md §5-①）。
CHAPTER_TITLES = {
    "scenario01_start": "教程",
    "scenario02_victim": "犠牲者",
    "scenario03_chiemi": "千惠美",
    "scenario04_immigrate": "移民",
    "scenario05_rikako": "理佳子",
    "scenario06_haru": "春",
    "scenario07_last": "最終",
    "scenario08_bad": "BAD END",
}
# 外伝没有文字标题（只以 asset 名标注），不猜汉字写法，原样保留 asset 名。
EXTRA_ORDER = ["extra01_haruchie", "extra02_kiyorika", "extra03_hisayasu",
               "extra04_chikaharu", "extra05_mitsuji"]
KANJI = "〇一二三四五六七八九十"
FEAST = re.compile(r"^宴(\d+)-(\d+)-(\d+)$")
MD = re.compile(r"^(\d+)月(\d+)日")


def kanji(n: int) -> str:
    return KANJI[n] if 0 < n < len(KANJI) else str(n)


def date_key(d: str) -> tuple[int, int]:
    """Chronological key for a chart date; `某日…` (unknown day) sorts last."""
    m = MD.match(d)
    return (int(m.group(1)), int(m.group(2))) if m else (99, 0)


def span_of(dates: list[str]) -> str:
    """`5月11日(日)〜5月12日(月)`; a single day is not written as `A〜A`, and a
    chapter whose scenes are not in date order says so instead of faking a range.
    """
    ds = [d for d in dates if d]
    if not ds:
        return ""
    uniq = sorted(set(ds), key=date_key)
    if len(uniq) == 1:
        return uniq[0]
    txt = f"{uniq[0]}〜{uniq[-1]}"
    if [date_key(d) for d in ds] != sorted(date_key(d) for d in ds):
        txt += "・順不同"
    return txt


def scene_cell(cells: list[dict], asset: str, title: str) -> dict:
    for c in cells:
        if c["asset"] == asset and c["title"] == title:
            return c
    return {}


def main() -> int:
    trial = json.loads(TRIAL.read_text(encoding="utf-8"))
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_body = [r for r in orig["records"] if r["kind"] in TEXT_KINDS]
    body_c = sum(len(r["text"]) for r in orig_body)
    print(f"平铺原书：{len(orig['records'])} 条记录，其中正文 {len(orig_body)} 段 / {body_c} 字")

    # --- 说话人：按脚本自己的 `#MesName` 修正 --------------------------------
    # 平铺本有两处同源缺陷：(1) 一句话的 `「…」` 之后 `in_str` 没关，下一段旁白被并进
    # 上一句的缓冲、连人名一起继承；(2) 人名带 ruby 标记（`%rbs房石{ふさいし}%rbe…`），
    # 被 emit.normalise() 一刀切清空。probe 的 `fixes` 是修正后的 (kind, speaker)，
    # 这里只换字段，text 一字不动。
    fixes = {i: (kind, spk) for i, kind, spk in trial.get("fixes", [])}
    body = []
    n_kind = n_spk = 0
    for i, r in enumerate(orig_body):
        kind, spk = fixes.get(i, (r["kind"], r["speaker"]))
        if kind != r["kind"]:
            n_kind += 1
        if spk != r["speaker"]:
            n_spk += 1
        body.append({"kind": kind, "speaker": spk, "text": r["text"]})
    before = sum(1 for r in orig_body if r["speaker"])
    after = sum(1 for r in body if r["speaker"])
    print(
        f"说话人：{before} → {after} 段有名（speaker 改 {n_spk} 条 / kind 改 {n_kind} 条，text 未动）"
    )

    cells = trial["cells"]
    chs = trial["chapters"]
    print(f"流程图单元格 {len(cells)} 条，覆盖 {len(set(c['asset'] for c in cells))} 个章节")

    expect = sum(s["n"] for segs in chs.values() for s in segs)
    if expect != len(body):
        raise SystemExit(f"场景表段数 {expect} 与原书正文 {len(body)} 不符，拒绝重排")

    out: list[dict] = []
    pos = 0
    part_rows: list[tuple[str, int, int, str]] = []
    chapter_stems = [s for s in chs if s in CHAPTER_TITLES]
    extra_stems = [s for s in chs if s not in CHAPTER_TITLES]

    for idx, stem in enumerate(chapter_stems, 1):
        segs = chs[stem]
        n_total = sum(s["n"] for s in segs)
        recs = body[pos : pos + n_total]
        pos += len(recs)

        dates = [s["date"] for s in segs if s["date"]]
        span = span_of(dates)
        labels = [s["label"] for s in segs]
        feasts = sorted({int(m.group(1)) for m in (FEAST.match(x) for x in labels) if m})
        subtitle = f"第{kanji(idx)}章　{CHAPTER_TITLES[stem]}"
        if feasts:
            subtitle += "　第" + "・".join(kanji(f) for f in feasts) + "の宴"
        title = f"第{kanji(idx)}輪廻　{subtitle}　（{span}）"
        out.append({"kind": "part", "speaker": "", "text": title})

        # --- 章首无日期的场景（第一章的教程菜单）单列一节 -------------------
        pending: list[dict] = []
        if stem == chapter_stems[0]:
            for s in segs:
                if s["date"]:
                    break
                pending.append(s)
        if pending:
            out.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": "◇ 教程　操作说明（剧情日期之前，非正文主线）",
                }
            )
        # 日期回跳的章（脚本把不同轮的结局分支排在一起）先说明一句，
        # 免得读者以为「第5日」后面又出现「第4日」是排错了。
        seq = [date_key(s["date"]) for s in segs if s["date"]]
        if seq != sorted(seq):
            ends = [
                (c.get("labelref"), c.get("date"))
                for c in (scene_cell(cells, stem, s["label"]) for s in segs)
                if re.fullmatch(r"K\d+", (c.get("labelref") or ""))
            ]
            keys = "・".join(f"{k}({d})" for k, d in ends)
            note = (
                "◇ 本章构成：脚本把不同轮的结局分支连续排列，所以日期会回跳"
                + (f"（本章结局键 {len(ends)} 个：{keys}）" if ends else "（本章结局节点没有 K 编号）")
            )
            out.append({"kind": "section", "speaker": "", "text": note})
        # --- 按日期切日 -----------------------------------------------------
        # 「第N日」按历法先后编号（不是出现先后）：分支回插时日号会倒退，
        # 那正是脚本把同一天的几条支线排在一起的证据，见 md §5-④。
        day_seq = sorted({s["date"] for s in segs if s["date"]}, key=date_key)
        skip = {id(s) for s in pending}
        groups: list[dict] = []
        cur = None
        for s in segs:
            if id(s) in skip:
                continue
            d = s["date"]
            if not d and groups:
                d = groups[-1]["date"]  # 无日期的尾巴（如第七章 ED 提示）随上一日
            if cur is None or d != cur["date"]:
                cur = {"date": d, "segs": [], "repeat": any(g["date"] == d for g in groups)}
                groups.append(cur)
            cur["segs"].append(s)

        rows: list[tuple[str, int, int]] = []
        cursor = 0

        def emit_scene(stem_key: str, s: dict) -> None:
            nonlocal cursor
            cell = scene_cell(cells, stem_key, s["label"])
            mark = ""
            if cell.get("kind") == "select":
                mark = "　〔選択〕"
            elif cell.get("kind") == "end":
                ref = cell.get("labelref") or ""
                mark = f"　〔エンド {ref}〕" if re.fullmatch(r"K\d+", ref) else "　〔エンド〕"
            out.append({"kind": "section", "speaker": "", "text": f"▸ {s['label']}{mark}"})
            n = s["n"]
            chunk = recs[cursor : cursor + n]
            if len(chunk) != n:
                raise SystemExit(f"{stem_key} / {s['label']}: 段数不足")
            out.extend(chunk)
            cursor += n
            rows.append((s["label"], n, s["chars"]))

        for s in pending:
            emit_scene(stem, s)
        for g in groups:
            di = day_seq.index(g["date"]) + 1 if g["date"] in day_seq else 0
            head_txt = f"第{di}日　{g['date']}" if g["date"] else "本編"
            if g["repeat"]:
                head_txt += "（分岐の続き）"
            out.append({"kind": "section", "speaker": "", "text": f"◆ {head_txt}"})
            for s in g["segs"]:
                emit_scene(stem, s)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})

        if cursor != len(recs):
            raise SystemExit(f"{stem}: 场景表未覆盖全部记录（{cursor}/{len(recs)}）")
        pn, pc = sum(r[1] for r in rows), sum(r[2] for r in rows)
        part_rows.append((title, pn, pc, f"{len(day_seq)}日 {len(rows)}景"))
        print(f"  {stem:<22} {pn:>6} 段 {pc:>8} 字  {len(day_seq)}日 {len(rows)}景  {span}")

    # --- 外伝：无日期，按作品分节 ------------------------------------------
    if extra_stems:
        out.append({"kind": "part", "speaker": "", "text": "外伝（番外篇）"})
        for i, stem in enumerate(extra_stems, 1):
            segs = chs[stem]
            n_total = sum(s["n"] for s in segs)
            recs = body[pos : pos + n_total]
            pos += len(recs)
            out.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"◆ 外伝{kanji(i)}　（{stem}）",
                }
            )
            cursor = 0
            rows = []
            for s in segs:
                n = s["n"]
                out.extend(recs[cursor : cursor + n])
                cursor += n
                rows.append((s["label"], n, s["chars"]))
            if cursor != len(recs):
                raise SystemExit(f"{stem}: 未覆盖全部记录")
            pn, pc = sum(r[1] for r in rows), sum(r[2] for r in rows)
            part_rows.append((stem, pn, pc, f"{len(rows)}景"))
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            print(f"  {stem:<22} {pn:>6} 段 {pc:>8} 字  {len(rows)}景  (外伝)")

    if pos != len(body):
        raise SystemExit(f"切分未覆盖全书：{pos} / {len(body)}")

    # --- 守恒校验：顺序 + 多重集（speaker 已按 `#MesName` 修正，故比 kind/text）---
    new_body = [r for r in out if r["kind"] in TEXT_KINDS]
    new_c = sum(len(r["text"]) for r in new_body)
    print(f"\n正文：新 {len(new_body)} 段 / {new_c} 字   原 {len(orig_body)} 段 / {body_c} 字   差 {new_c - body_c:+d}")
    if len(new_body) != len(orig_body) or new_c != body_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")
    if not all(a["text"] == b["text"] for a, b in zip(new_body, orig_body)):
        raise SystemExit("正文顺序与原书不一致")
    if collections.Counter(r["text"] for r in new_body) != collections.Counter(
        r["text"] for r in orig_body
    ):
        raise SystemExit("正文多重集与原书不一致")
    print("正文逐条（text 顺序 + 多重集）与原书一致 ✓（kind/speaker 已按脚本修正）")

    print("\n部 / 节明细：")
    for title, pn, pc, extra in part_rows:
        print(f"  {title:<52} {pn:>6} 段 {pc:>8} 字  {extra}")
    parts = sum(1 for r in out if r["kind"] == "part")
    secs = sum(1 for r in out if r["kind"] == "section")
    pb = sum(1 for r in out if r["kind"] == "pagebreak")
    print(f"\n新增标记：part {parts} / section {secs} / pagebreak {pb}")

    p = write_book(
        root=ROOT,
        records=out,
        file="ragingloop_Data/resources.assets",
        codec="utf-8",
        engine="unity-textasset",
        tag="生肉",
        title="レイジングループ（輪廻×日×場景 重排）",
        note=(
            "从平铺本重排：部=輪廻（1 章＝1 輪廻，即游戏自带 Scenario Chart 的段落），"
            "节=第N日（剧情日期，取自游戏自带流程图 C00_01..C07_01）与各個場景（脚本 #L 标签）。"
            "正文逐条搬移、一字未删；只新增 part/section/pagebreak 标记。"
            "场景边界由 build_raging_probe.py 回放校验确定（36,914 段逐条与原书一致）。"
            "说话人按脚本 #MesName 取回并去掉 ruby 标记（平铺本被 emit.normalise 清空），text 未动。"
        ),
    )
    d = json.loads(p.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - body_c:+d}")
    assert len(got) == len(orig_body) and got_c == body_c
    assert all(a["text"] == b["text"] for a, b in zip(got, orig_body)), "落盘后正文顺序变化"
    got_named = sum(1 for r in got if r["speaker"])
    print(f"落盘正文逐条一致 ✓  有名 {got_named} 段（{got_named/len(got):.1%}）")
    print(f"stats（emit 只统计正文）：{d['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
