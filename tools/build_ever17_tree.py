#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""019-Ever 17: re-lay the flat book on the script's own scene ids.

What is actually in `019-Ever 17.json`
--------------------------------------
`script.dat` is a KID `LNK` container.  Its entry table is
`{name[24], u32 a, u32 b}`; the earlier extractor read `a` as a *size* and walked
the payload by accumulating it, which happens to land on a **contiguous** run of
the archive: every record of the flat book is found, in order, at increasing
byte offsets inside `script.dat`, from the start of the `s_1a` script region to
`EOF`.  So the book is the *tail* of the archive in script order, cut into six
windows whose names (`s_1a`, `s_1a2`, `s_1b`, `s_1c`, `s_2a`, `s_2b`) are the
extractor's ORDER list, **not** narrative chapters.  `--probe` prints the six
windows' first/last offsets, and they are contiguous.

The structure that *is* in the scripts
--------------------------------------
Every prose record is prefixed in the archive by a scene label

    T2C068   【武】「空？不吃我做的东西吗？」
    C3A092   【可可】「呜哇……呜哇……呜哇……」

i.e. `<side><day><block><line>`: side T (武視点), S (少年視点), C (可可編),
Y (優編); day 1–7; block A/B/C plus L/T for the day-6/7 branch blocks of the
武 side.  14,527 labels exist in `script.dat`, 8,184 of them inside the book's
byte range, so nearly every record can be given the label it is printed under.

    part    = a contiguous run of one side  (武視点 / 少年視点 / 可可編 / 優編)
    section = every label block change       (第2日 C 块 T2C …)

The archive interleaves some branches line-by-line (`C6A000`, `T6B017`,
`C6A002` …), so a strict side split would create hundreds of one-line parts: a
run shorter than `MIN_RUN` records stays inside the surrounding part and is
announced by its own section instead.  The record order is never changed, and
no prose is added, dropped or rewritten:

    python build_ever17_tree.py            # conservation + structure census
    python build_ever17_tree.py --probe    # windows, label runs, samples
    python build_ever17_tree.py --write    # persist tree book + evidence pack
"""
from __future__ import annotations

import bisect
import json
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402

ROOT = "019-Ever 17"
DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / f"{ROOT}.json"
OUT = DATA / "nitro_records" / f"{ROOT}-tree.json"
EVID = DATA / "engine_trials" / "struct_ever.json"
SCRIPT = Path(r"F:\Galgame\_extract\019-Ever 17\Ever17\script.dat")

LABEL = re.compile(rb"([TSCY])([1-7])([A-Z])(\d{3})")
MIN_RUN = 1200
MAX_GAP = 3000

SIDE_TITLE = {
    "T": "武視点（倉成武）",
    "S": "少年視点（少年／桑古木）",
    "C": "可可編（八神可可）",
    "Y": "優編（茜ヶ崎優）",
}
ORDINAL = ["第一部", "第二部", "第三部", "第四部", "第五部", "第六部"]
BLOCK_NOTE = {
    "L": "第6/7日 L 块＝空（Sora）编分支：段内【空】对话最多，对应 movie/end_so00.e17",
    "T": "第6/7日 T 块＝鸠（Tsugumi）编分支：段内【鸠】【月海】最多，对应 movie/end_tu00.e17",
}


def load_flat() -> tuple[list[dict], dict]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    return [r for r in d["records"] if r["kind"] != "part"], d


def label_index(blob: bytes) -> list[tuple[int, str]]:
    return [
        (m.start(), m.group(1).decode() + m.group(2).decode() + m.group(3).decode() + m.group(4).decode())
        for m in LABEL.finditer(blob)
    ]


TIGHT_BACK = 2000
TIGHT_FWD = 8000
LOOSE_FWD = 400_000


def offsets(recs: list[dict], blob: bytes) -> list[int | None]:
    """Where each record's text starts inside the archive.

    Consecutive records are contiguous in the archive (the flat book is one
    contiguous read), so the search starts in a tight window around the previous
    hit and only widens when the old extractor's window edge cut a line.  An
    unbounded forward search would resync onto the *other* copy of a repeated
    scene and lose the rest of the file.
    """
    out: list[int | None] = []
    cur = 0
    for r in recs:
        key = r["text"][:14].encode("gb18030", "ignore")
        if not key:
            out.append(None)
            continue
        pos = blob.find(key, max(0, cur - TIGHT_BACK), cur + TIGHT_FWD)
        if pos < 0:
            pos = blob.find(key, cur, cur + LOOSE_FWD)
        if pos < 0:
            out.append(None)
            continue
        out.append(pos)
        cur = pos
    return out


def annotate() -> tuple[list[dict], dict]:
    recs, meta = load_flat()
    blob = SCRIPT.read_bytes()
    labels = label_index(blob)
    starts = [o for o, _ in labels]
    offs = offsets(recs, blob)
    anno: list[dict] = []
    for r, off in zip(recs, offs):
        lab, gap = "", -1
        if off is not None:
            i = bisect.bisect_right(starts, off) - 1
            if i >= 0:
                loff, lab = labels[i]
                gap = off - loff
                if gap > MAX_GAP:
                    lab = ""
        anno.append({"rec": r, "off": off, "label": lab, "gap": gap})
    info = {
        "archive": str(SCRIPT),
        "archive_size": len(blob),
        "labels_in_archive": len(labels),
        "records": len(anno),
        "offset_found": sum(1 for o in offs if o is not None),
        "labelled": sum(1 for a in anno if a["label"]),
        "first_off": next((o for o in offs if o is not None), None),
        "last_off": max((o for o in offs if o is not None), default=None),
        "labels_in_book": sum(1 for o in starts if o <= (max((o for o in offs if o is not None), default=0))),
        "meta": {k: v for k, v in meta.items() if k not in ("records", "status")},
    }
    return anno, info


def segment(anno: list[dict]) -> list[dict]:
    """Contiguous runs of one label block; unlabelled records extend the run."""
    out: list[dict] = []
    for i, a in enumerate(anno):
        key = a["label"][:3] if a["label"] else ""
        if out and (out[-1]["key"] == key or not key) and key is not None:
            out[-1]["hi"] = i + 1
            out[-1]["n"] += 1
            out[-1]["chars"] += len(a["rec"]["text"])
            if a["label"]:
                out[-1]["last"] = a["label"]
            continue
        out.append(
            {
                "key": key,
                "side": key[:1],
                "lo": i,
                "hi": i + 1,
                "n": 1,
                "chars": len(a["rec"]["text"]),
                "first": a["label"],
                "last": a["label"],
            }
        )
    return out


def majority_sides(anno: list[dict], win: int = 120) -> list[str]:
    """Smoothed side per record: majority of the side labels within ±win.

    The archive interleaves two route variants line by line in places
    (`C6A000`, `T6B017`, `C6A002` …), so the raw label changes every few lines.
    The part a record belongs to is the side that dominates its neighbourhood;
    the alternating variant is announced by its own section marker.
    """
    sides = [a["label"][:1] if a["label"] else "" for a in anno]
    # forward-fill unlabelled records, then a moving window vote
    last = ""
    for i, s in enumerate(sides):
        if s:
            last = s
        else:
            sides[i] = last
    out: list[str] = []
    for i in range(len(sides)):
        lo = max(0, i - win)
        hi = min(len(sides), i + win + 1)
        cnt = Counter(sides[lo:hi])
        cnt.pop("", None)
        out.append(cnt.most_common(1)[0][0] if cnt else "")
    # second pass: fill any empty and drop one-record flips
    for i in range(len(out)):
        if not out[i]:
            out[i] = out[i - 1] if i else (out[i + 1] if i + 1 < len(out) else "")
    return out


def group_parts(anno: list[dict]) -> list[dict]:
    """Contiguous parts by smoothed dominant side."""
    smooth = majority_sides(anno)
    parts: list[dict] = []
    for i, side in enumerate(smooth):
        if parts and parts[-1]["side"] == side:
            p = parts[-1]
            p["hi"] = i + 1
            p["n"] += 1
            p["chars"] += len(anno[i]["rec"]["text"])
            continue
        parts.append(
            {
                "side": side,
                "lo": i,
                "hi": i + 1,
                "n": 1,
                "chars": len(anno[i]["rec"]["text"]),
                "blocks": 0,
            }
        )
    # absorb parts shorter than MIN_RUN into the previous one
    merged: list[dict] = []
    for p in parts:
        if merged and p["n"] < MIN_RUN:
            q = merged[-1]
            q["hi"] = p["hi"]
            q["n"] += p["n"]
            q["chars"] += p["chars"]
            q["absorbed"] = q.get("absorbed", 0) + 1
            continue
        merged.append(p)
    return merged


def build() -> tuple[list[dict], dict, dict]:
    anno, info = annotate()
    segs = segment(anno)
    parts = group_parts(anno)
    out: list[dict] = []
    for idx, p in enumerate(parts):
        side = p["side"] or "?"
        title = SIDE_TITLE.get(side, "未定侧")
        own = sorted({a["label"][:3] for a in anno[p["lo"]: p["hi"]] if a["label"] and a["label"][0] == p["side"]})
        days = sorted({int(k[1]) for k in own}) or [0]
        span = f"第{days[0]}–{days[-1]}日" if len(days) > 1 else (f"第{days[0]}日" if days[0] else "")
        blocks = f"{own[0]}…{own[-1]}" if own else ""
        ordn = ORDINAL[idx] if idx < len(ORDINAL) else f"第{idx + 1}部"
        out.append(
            {
                "kind": "part",
                "speaker": "",
                "text": f"{ordn}　{title}（{span}　{blocks}｜{p['n']} 段 / {p['chars']} 字）",
            }
        )
        cur_key = None
        run_n = 0
        run_key = ""
        for a in anno[p["lo"]: p["hi"]]:
            key = a["label"][:3] if a["label"] else ""
            if key and key != cur_key:
                cur_key = key
                run_key = key
                run_n = 0
            if key:
                run_n += 1
            if not key:
                out.append(a["rec"])
                continue
            # a section is printed when the block changes and the block is
            # either long enough to read as a scene or belongs to the *other*
            # side (those are the interleaved variant lines)
            first_of_block = run_n == 1
            if first_of_block:
                interleaved = key[0] != p["side"]
                if interleaved or True:
                    day, blk = key[1], key[2]
                    note = BLOCK_NOTE.get(blk, "")
                    tag = "▸ 交叉：" if interleaved else "▸ "
                    out.append(
                        {
                            "kind": "section",
                            "speaker": "",
                            "text": f"{tag}第{day}日 {blk} 块　{key}（{SIDE_TITLE.get(key[0], '')}）"
                            + (f"　{note}" if note else ""),
                        }
                    )
            out.append(a["rec"])
    body = [r for r in out if r["kind"] in emit.TEXT_KINDS]
    st = emit.stats(body)
    info["stats"] = st
    info["parts"] = [
        {"side": p["side"], "n": p["n"], "chars": p["chars"], "lo": p["lo"], "hi": p["hi"], "absorbed": p.get("absorbed", 0)}
        for p in parts
    ]
    info["label_hist"] = Counter(a["label"][:3] for a in anno if a["label"]).most_common()
    info["unlabelled"] = sum(1 for a in anno if not a["label"])
    info["unlabelled_examples"] = [
        {"off": a["off"], "gap": a["gap"], "text": a["rec"]["text"][:50]} for a in anno if not a["label"]
    ][:15]
    info["segments"] = len(segs)
    return out, info, {"anno": anno, "segs": segs, "parts": parts}


def windows(anno: list[dict]) -> list[dict]:
    """Report the six old part windows: their record range and byte range."""
    flat = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    bounds = []
    idx = 0
    for r in flat:
        if r["kind"] == "part":
            bounds.append({"name": r["text"], "lo": idx})
        else:
            idx += 1
    for i, b in enumerate(bounds):
        b["hi"] = bounds[i + 1]["lo"] if i + 1 < len(bounds) else idx
    for b in bounds:
        grp = anno[b["lo"]: b["hi"]]
        offs = [a["off"] for a in grp if a["off"] is not None]
        b["n"] = b["hi"] - b["lo"]
        b["chars"] = sum(len(a["rec"]["text"]) for a in grp)
        b["first_off"] = offs[0] if offs else None
        b["last_off"] = offs[-1] if offs else None
        b["missing"] = sum(1 for a in grp if a["off"] is None)
        b["labels"] = Counter(a["label"][:3] for a in grp if a["label"]).most_common(8)
    return bounds


def census() -> None:
    anno, info = annotate()
    print(f"archive        {info['archive_size']:,} bytes")
    print(f"book records   {info['records']:,}")
    print(f"offset found   {info['offset_found']:,}   first={info['first_off']:,}  last={info['last_off']:,}")
    print(f"labelled       {info['labelled']:,}  ({info['labelled']/info['records']:.1%})")
    print(f"labels         archive {info['labels_in_archive']:,} / in book range {info['labels_in_book']:,}")
    print("--- old six windows (extractor ORDER) ---")
    for b in windows(anno):
        print(
            f"  {b['name']:<7} {b['n']:>5} 段 {b['chars']:>7} 字  off {b['first_off']}..{b['last_off']}"
            f"  miss={b['missing']}  labels={b['labels'][:4]}"
        )
    print("--- label segments (first 40 of {}) ---".format(len(segment(anno))))
    segs = segment(anno)
    for s in segs[:40]:
        print(f"  {s['key'] or '??':<4} {s['n']:>5} 段 {s['chars']:>7} 字  {s['first']}～{s['last']}")
    print("--- parts ---")
    for p in group_parts(segs):
        print(f"  {p['side']} {p['n']:>5} 段 {p['chars']:>7} 字  blocks={p['blocks']}  lo={p['lo']} hi={p['hi']}")


def write_book() -> None:
    recs, info, ev = build()
    st = info["stats"]
    old = json.loads(RECORD.read_text(encoding="utf-8"))["stats"]
    print(f"原书  {old['records']} 段 / {old['chars']} 字")
    print(f"新书  {st['records']} 段 / {st['chars']} 字   差 {st['chars']-old['chars']:+d} 字")
    npart = sum(1 for r in recs if r["kind"] == "part")
    nsec = sum(1 for r in recs if r["kind"] == "section")
    print(f"part {npart} 条, section {nsec} 条；未定标签 {info['unlabelled']} 条")
    assert st["records"] == old["records"], "record count changed"
    assert st["chars"] == old["chars"], "char count changed"
    emit.write_book(
        root=f"{ROOT}-tree",
        records=recs,
        file=json.loads(RECORD.read_text(encoding="utf-8"))["file"],
        codec="gb18030",
        engine="kid-lnk",
        title="Ever 17（树状重排）",
        note="平铺本按 script.dat 内嵌场景编号 [TSCY][1-7][A-Z]nnn 重排：part=侧（武視点/少年視点/可可編/優編），"
        "section=标签块。正文未增删一字，仅插入 part/section。",
    )
    EVID.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "root": ROOT,
        "generated_by": "tools/build_ever17_tree.py",
        "info": {k: v for k, v in info.items() if k not in ("meta",)},
        "windows": windows(ev["anno"]),
        "label_segments": [
            {"key": s["key"], "n": s["n"], "chars": s["chars"], "first": s["first"], "last": s["last"]} for s in ev["segs"]
        ],
        "parts": info["parts"],
        "doubt": [
            "六个 part 名来自抽取器 ORDER，不是叙事章：实测为 script.dat 内一段连续字节区间切成 6 段",
            "标签块 L/T（T6L/T6T/T7L/T7T）语义未定：内容上 T6T 段出现空（Sora）的对话，疑似一种分支；未确认",
            "书中缺少 script.dat 前半（少年視点 S1/S2、優編 Y4-Y7 大部、武視点 T1 大部），因为平铺本只读到归档尾部",
            "平铺本漏掉每个文本记录里被 strip_opcodes 截断的尾部（原文仍在 payload，未进书），本树不补",
        ],
    }
    EVID.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  -> {EVID.name}")


if __name__ == "__main__":
    if "--probe" in sys.argv:
        census()
    elif "--write" in sys.argv:
        write_book()
    else:
        recs, info, ev = build()
        st = info["stats"]
        old = json.loads(RECORD.read_text(encoding="utf-8"))["stats"]
        print(f"原书 {old['records']} 段 / {old['chars']} 字")
        print(f"新书 {st['records']} 段 / {st['chars']} 字  差 {st['chars']-old['chars']:+d} 字")
        print(f"part {sum(1 for r in recs if r['kind']=='part')} 条, section {sum(1 for r in recs if r['kind']=='section')} 条, 未定标签 {info['unlabelled']}")
        for p in info["parts"]:
            print(f"  {p['side']} {p['n']:>5} 段 {p['chars']:>7} 字  lo={p['lo']} hi={p['hi']}")
