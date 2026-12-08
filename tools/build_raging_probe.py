#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe Raging Loop's own loop/day/scene table, and verify a replay of the book.

The flat book `030-Raging Loop.json` is a straight read of eight scenario
TextAssets, so it carries no structure at all.  The structure is not guessed
here: the game ships its own flowchart as further TextAssets.

    scenario01_start .. scenario08_bad      the eight chapters (one file each)
    extra01 .. extra05                      the five side stories
    C00_01 .. C07_01                        flowchart pages; every cell is
                                            `date|asset|title|labelref|kind|a|b`
    Clist00 .. Clist07                      the same cells reduced to
                                            `asset<TAB>title`, in reading order

A cell's `date` (5月11日(日), 某日…) is the in-story day the scene happens on, and
the `title` is the script's own `#L(...)` label, so a chapter's text can be cut
into scenes exactly, and its scenes grouped into days.  A day going *backwards*
inside one chapter is the loop rule the book shows on screen (the protagonist
dies and the three days replay), which is how 輪廻 boundaries are found.

This module does four things and prints the evidence for each:

  1. dumps every TextAsset and picks the Japanese copy of each (same `pick()` the
     extractor uses, so the text is byte-identical to the shipped book);
  2. parses the flowchart pages into (asset, title, date) cells;
  3. replays `parse_scenario()` with `#L` tracking, then compares the replay to
     the flat book record by record — the book is only re-cut if the replay is
     identical, so "which record belongs to which scene" is proven, not guessed;
  4. writes data/engine_trials/struct_loop.json with the whole table.

Usage::

    python build_raging_probe.py            # probe + verify + write struct json
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402
from engine_unity_ragingloop import dump  # noqa: E402
from extract_unity_ragingloop import EXTRA, CHAPTERS, MESNAME, INLINE, RUBY, pick  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "030-Raging Loop.json"
TRIAL = DATA / "engine_trials" / "struct_loop.json"
# the Japanese original: the patch's own 原版备份, the patched container has 64
# truncated TextAsset objects (see extract_unity_ragingloop.py)
SRC = Path(r"F:\Galgame\_extract\030-Raging Loop\レイジングループ\黄泉汉化之宴\Raging Loop\补丁\原版备份\resources.assets")

LABEL = re.compile(r"^#L\(([^)]*)\)")
CELL = re.compile(
    r"([^|,\n]*)\|((?:scenario|extra)\d\d_[A-Za-z0-9_]+)\|([^|,\n]*)\|([^|,\n]*)"
    r"\|(normal|select|end)\|(\d+)\|(\d+)"
)
DATE = re.compile(r"^(\d+)月(\d+)日")
PAGES = [f"C{i:02d}_01" for i in range(8)]
CLISTS = [f"Clist{i:02d}" for i in range(8)]


def jp_texts(pairs) -> dict[str, str]:
    """asset name -> Japanese copy (the same choice `pick()` makes)."""
    out = {}
    for stem, _title in CHAPTERS:
        t = pick(pairs, stem)
        if t:
            out[stem] = t
    for stem in EXTRA:
        t = pick(pairs, stem)
        if t:
            out[stem] = t
    for name in PAGES + CLISTS:
        t = pick(pairs, name)
        if t:
            out[name] = t
    return out


def chart_cells(texts: dict[str, str]) -> list[dict]:
    """Every flowchart cell that names a scenario asset, in page order."""
    cells: list[dict] = []
    for page in PAGES:
        body = texts.get(page)
        if not body:
            continue
        for m in CELL.finditer(body):
            cells.append(
                {
                    "page": page,
                    "date": m.group(1),
                    "asset": m.group(2),
                    "title": m.group(3),
                    "labelref": m.group(4),
                    "kind": m.group(5),
                }
            )
    return cells


def clist_rows(texts: dict[str, str]) -> list[dict]:
    rows = []
    for page in CLISTS:
        body = texts.get(page) or ""
        for line in body.replace("\r\n", "\n").split("\n"):
            if "\t" not in line:
                continue
            asset, title = line.split("\t", 1)
            rows.append({"page": page, "asset": asset.strip(), "title": title.strip()})
    return rows


def replay_named(text: str) -> list[dict]:
    """`replay()`, but decides the speaker of every message the way the game does.

    The linear parser keeps `in_str` open after a one-line quote (`「…」`), so the
    *next* message's text lines are appended to the finished quote's buffer and
    inherit its name — that is why 28,619 records claim a speaker and 11,322 of
    them are plain narration. Here a line that arrives with an empty buffer is
    treated as a fresh message and takes the message's **own** `#MesName`, which
    at that point is the one just read (empty for narration). Text and record
    boundaries are untouched: the same buffer/flush sequence is used.
    """
    recs: list[dict] = []
    speaker = ""
    in_str = False
    buf: list[str] = []
    buf_kind = ""
    buf_spk = ""

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        joined = "".join(buf)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 2:
            recs.append({"kind": buf_kind, "speaker": buf_spk, "text": joined})
        buf = []

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        m = MESNAME.match(line)
        if m:
            flush()
            speaker = m.group(1).strip()
            continue
        if line.startswith("#"):
            flush()
            continue
        line = INLINE.sub("", line)
        line = RUBY.sub("", line)
        line = line.replace("\u3000", " ").strip()
        if len(line) < 2:
            continue
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", line):
            continue
        if line.startswith("「"):
            flush()
            in_str = True
            body_s = line.strip("「」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            buf, buf_kind, buf_spk = [body_s], kind, spk
        elif in_str:
            closed = line.endswith("」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            if not buf:  # 空缓冲 = 上一段已被 #MesEnd 收走，这不是它的续行
                buf, buf_kind, buf_spk = [line.rstrip("」")], kind, spk
            else:
                buf.append(line.rstrip("」"))
            if closed:
                in_str = False
                flush()
        else:
            if buf and buf_kind == "narration":
                buf.append(line)
            else:
                flush()
                buf, buf_kind, buf_spk = [line], "narration", ""
    flush()
    return recs


def clean_name(raw: str) -> str:
    """Strip ruby markup from a `#MesName` value.

    Script names look like `%rbs房石{ふさいし}%rbe@s%rbs陽明{はるあき}%rbe`. The shared
    output filter (`emit.normalise`) drops any speaker that starts with `%` or is
    longer than 24 characters, which is why the flat book kept only 2,639 of the
    19,717 named messages. Keeping the kanji and dropping the markup is all this
    does: no reading is guessed, no character is changed.
    """
    if not raw:
        return ""
    s = re.sub(r"%rbs([^{}]*)\{[^{}]*\}%rbe", r"\1", raw)
    s = s.replace("@s", "").replace("\u3000", " ").strip()
    s = re.sub(r"%[a-z]{2,4}\d*", "", s)
    return s.strip()


def day_no(date: str) -> tuple[int, int] | None:
    m = DATE.match(date)
    return (int(m.group(1)), int(m.group(2))) if m else None


def replay(text: str) -> list[dict]:
    """`extract_unity_ragingloop.parse_scenario`, plus the current `#L` label.

    Copied deliberately rather than refactored: the record stream of the shipped
    book has to be reproduced exactly, and touching the extractor while doing so
    would defeat the point of the replay check.
    """
    recs: list[dict] = []
    label = ""
    speaker = ""
    in_str = False
    buf: list[str] = []
    buf_kind = ""
    buf_spk = ""

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        joined = "".join(buf)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 2:
            recs.append({"label": label, "kind": buf_kind, "speaker": buf_spk, "text": joined})
        buf = []

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        m = MESNAME.match(line)
        if m:
            flush()
            speaker = m.group(1).strip()
            continue
        m = LABEL.match(line)
        if m:
            flush()
            label = m.group(1).strip()
            continue
        if line.startswith("#"):
            flush()
            continue
        line = INLINE.sub("", line)
        line = RUBY.sub("", line)
        line = line.replace("\u3000", " ").strip()
        if len(line) < 2:
            continue
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", line):
            continue
        if line.startswith("「"):
            flush()
            in_str = True
            body_s = line.strip("「」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            buf, buf_kind, buf_spk = [body_s], kind, spk
        elif in_str:
            closed = line.endswith("」")
            buf.append(line.rstrip("」"))
            if closed:
                in_str = False
                flush()
        else:
            if buf and buf_kind == "narration":
                buf.append(line)
            else:
                flush()
                buf, buf_kind, buf_spk = [line], "narration", ""
    flush()
    return recs


def scene_of(label: str, by_title: dict[str, dict]) -> dict:
    """Chart cell for a script label; `X／前` maps onto scene `X`."""
    cell = by_title.get(label)
    if cell:
        return cell
    if label.endswith("／前"):
        cell = by_title.get(label[: -len("／前")])
        if cell:
            return {**cell, "prescene": True}
    return {}


def chapters_with_labels(texts: dict[str, str]) -> dict[str, list[dict]]:
    out = {}
    for stem, _title in CHAPTERS + [(e, e) for e in EXTRA]:
        body = texts.get(stem)
        if body:
            out[stem] = replay(body)
    return out


def segments(recs: list[dict]) -> list[dict]:
    """Cut one chapter's records at `#L` boundaries, preserving order."""
    out: list[dict] = []
    for r in recs:
        if not out or out[-1]["label"] != r["label"]:
            out.append({"label": r["label"], "recs": []})
        out[-1]["recs"].append(r)
    for i, seg in enumerate(out, 1):
        seg["ord"] = i
        seg["n"] = len(seg["recs"])
        seg["chars"] = sum(len(r["text"]) for r in seg["recs"])
    return out


def main() -> int:
    print(f"读取 TextAsset: {SRC.name} …")
    pairs = dump(str(SRC))
    texts = jp_texts(pairs)
    print(f"  {len(texts)} 个 asset 取到日文版")

    cells = chart_cells(texts)
    rows = clist_rows(texts)
    print(f"流程图单元格 {len(cells)} 条（{len(PAGES)} 页）；Clist 行 {len(rows)} 条")

    by_chart: dict[str, list[dict]] = collections.defaultdict(list)
    for c in cells:
        if c["title"] and not any(
            x["title"] == c["title"] and x["date"] == c["date"] for x in by_chart[c["asset"]]
        ):
            by_chart[c["asset"]].append(c)
    for asset, lst in by_chart.items():
        dates = [c["date"] for c in lst]
        print(f"  {asset:<22} {len(lst):>3} 场景  日期 {dates[0]} … {dates[-1]}")

    chs = chapters_with_labels(texts)
    total_n = total_c = 0
    table = {}
    for stem, recs in chs.items():
        segs = segments(recs)
        by_title = {c["title"]: c for c in by_chart.get(stem, [])}
        matched = 0
        for seg in segs:
            cell = scene_of(seg["label"], by_title)
            seg["date"] = cell.get("date", "")
            seg["chart"] = cell.get("title", "")
            seg["kind"] = cell.get("kind", "")
            seg["prescene"] = bool(cell.get("prescene"))
            matched += 1 if cell else 0
        n = sum(s["n"] for s in segs)
        c = sum(s["chars"] for s in segs)
        total_n += n
        total_c += c
        table[stem] = segs
        print(f"  {stem:<22} {len(segs):>3} 段场景  {n:>6} 段 {c:>8} 字  对齐 {matched}/{len(segs)}")
    print(f"\n正文合计 {total_n} 段 / {total_c} 字")

    # --- replay check against the shipped flat book -------------------------
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_body = [r for r in orig["records"] if r["kind"] in emit.TEXT_KINDS]
    flat = []
    for stem, _t in CHAPTERS:
        flat.extend(recs for recs in [chs[stem]])
    replay_all = []
    for stem, _t in CHAPTERS:
        replay_all.extend(chs[stem])
    for stem in EXTRA:
        if stem in chs:
            replay_all.extend(chs[stem])
    norm, _status = emit.normalise(replay_all)
    same = len(norm) == len(orig_body) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(norm, orig_body)
    )
    print(
        f"回放校验：{len(norm)} 段 vs 原书 {len(orig_body)} 段  "
        f"{'逐条一致 ✓' if same else '不一致 ✗'}"
    )
    if not same:
        for i, (a, b) in enumerate(zip(norm, orig_body)):
            if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
                print(f"  首处差异 #{i}")
                print(f"   replay={a}")
                print(f"   book  ={b}")
                break

    # --- day / loop table ---------------------------------------------------
    loops = {}
    for stem, segs in table.items():
        last = None
        runs: list[dict] = []
        for seg in segs:
            d = day_no(seg["date"])
            if runs and d and last and d < last:
                runs.append({"loop": len(runs) + 1, "segs": []})
            elif not runs:
                runs.append({"loop": 1, "segs": []})
            if not seg["date"] and runs[-1]["segs"]:
                seg["date"] = runs[-1]["segs"][-1]["date"]  # inherit
            runs[-1]["segs"].append(seg)
            if d:
                last = d
        loops[stem] = runs
        desc = " → ".join(
            f"輪廻{r['loop']}:{r['segs'][0]['date']}~{r['segs'][-1]['date']}({len(r['segs'])}幕)"
            for r in runs
        )
        print(f"  {stem:<22} 輪廻 {len(runs)} 个  {desc}")

    fixed = []
    for stem, _t in CHAPTERS:
        fixed.extend(replay_named(texts[stem]))
    for stem in EXTRA:
        if stem in chs:
            fixed.extend(replay_named(texts[stem]))
    if len(fixed) != len(norm):
        raise SystemExit(f"修正回放条数 {len(fixed)} 与平铺本 {len(norm)} 不符")
    if [r["text"] for r in fixed] != [r["text"] for r in norm]:
        raise SystemExit("修正回放的正文与平铺本不一致，拒绝输出 fixes")
    print(
        f"说话人修正：{sum(1 for r in fixed if clean_name(r['speaker']))} 段有名"
        f"（平铺本 {sum(1 for r in norm if r['speaker'])}）"
    )

    payload = {
        "book": "030-Raging Loop",
        "source": str(SRC),
        "chart_pages": PAGES,
        "clist_pages": CLISTS,
        "cells": cells,
        "clist": rows,
        # 每条正文的原始 `#MesName(...)` 值（带 ruby 标记，未清洗），按书的正文顺序编号。
        # 只存非空的，供 build_raging_story.py 清洗后写回 speaker。
        # 逐条说话人修正：只列与平铺本不同的 (序号, kind, 清洗后的名字)。
        # 平铺本把 11,322 条旁白错挂成 speech + 上一句的人名，并把 19,717 个带 ruby
        # 标记的人名交给 emit.normalise() 清空；这张表是修正后的结果。
        "fixes": [
            [i, r["kind"], clean_name(r["speaker"])]
            for i, r in enumerate(fixed)
            if (r["kind"], clean_name(r["speaker"])) != (norm[i]["kind"], norm[i]["speaker"])
        ],
        "chapters": {
            stem: [
                {
                    "ord": s["ord"],
                    "label": s["label"],
                    "date": s["date"],
                    "chart_title": s["chart"],
                    "kind": s["kind"],
                    "prescene": s["prescene"],
                    "n": s["n"],
                    "chars": s["chars"],
                }
                for s in segs
            ]
            for stem, segs in table.items()
        },
        "loops": {
            stem: [
                {
                    "loop": r["loop"],
                    "from": r["segs"][0]["date"],
                    "to": r["segs"][-1]["date"],
                    "labels": [s["label"] for s in r["segs"]],
                }
                for r in runs
            ]
            for stem, runs in loops.items()
        },
        "replay": {"records": len(norm), "chars": sum(len(r["text"]) for r in norm), "identical": same},
    }
    TRIAL.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n-> {TRIAL.relative_to(DATA.parent)}")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
