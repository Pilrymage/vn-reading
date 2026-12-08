#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""044-IO -- rebuild the flat record as a route tree.

The flat record is in *archive* order: ``Rio.arc`` stores the scenario scripts as
``AA00, AA01, … AA53, AD01, … AD10, BA00, …`` and `extract_io.py` simply walked
that index, so the book has no route markers at all even though the scripts are
already grouped by route letter.

What the bytecode says
----------------------
Every scenario is an AdvHD/WS2 bytecode stream.  Two opcode shapes carry the
control flow and both are literal, so no VM is needed:

* ``07 <name>\\0`` -- transfer to another script (the successor).
* the whole chain is linear, one successor per script, e.g.
  ``AA00→AA01→…→AA53``, ``AD01→…→AD10→(MAINMENU)``.

Walking ``07`` references gives the structure:

* ``PA00 -> AA00, BA00, CA00, DA00``   (route select, base versions)
* ``PD00 -> AD01, BD01, CD01, DD01``   (route select, extended versions)
* ``GAME -> MAINMENU, EA00, PD00, PA00``
* ``SHORTCUT`` (the in-game checkpoint jump list) enumerates, in menu order,
  ``AA…, BA…, CA…, DA…, EA…, DD…, CD…, BD…, AD…, ED02``.

So the tree is: ``part`` = one route half (序章 P / A–D 0.1 / 中幕 P / A–D 1.0 /
E 0.1 / E 1.0), ``section`` = one script id.  The 0.1 vs 1.0 split is the game's
own design (each route ships a base version and an extended-ending version);
``xAnnn`` is 0.1, ``xDnnn`` is 1.0 -- the ``D`` half of a route is its ending,
which is why the flat book's ``AD`` block starts with 「全部都终结了」 and
``BD20`` ends with 「……完。」.

Text is untouched: the parser is imported from `extract_io` (same regexes, same
``%K%P`` gate, same speaker inheritance), and the script proves the replay equals
the flat record before writing.

Run::

    python build_io_tree.py            # verify + write the -tree record
    python build_io_tree.py --check    # verify only
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_io_probe import collect_grouped, read_index, unrot     # noqa: E402
from emit import TEXT_KINDS, normalise, stats, write_book         # noqa: E402
from extract_io import RIO                                        # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "044-IO.json"
ROOT = "044-IO-tree"

ROUTE = {"A": "Ａ", "B": "Ｂ", "C": "Ｃ", "D": "Ｄ", "E": "Ｅ"}
PART_OF = {
    "A": ("第一部", "Ａ 線　0.1 版"), "B": ("第二部", "Ｂ 線　0.1 版"),
    "C": ("第三部", "Ｃ 線　0.1 版"), "D": ("第四部", "Ｄ 線　0.1 版"),
}
PART_OF_10 = {
    "A": ("第五部", "Ａ 線　1.0 版"), "B": ("第六部", "Ｂ 線　1.0 版"),
    "C": ("第七部", "Ｃ 線　1.0 版"), "D": ("第八部", "Ｄ 線　1.0 版"),
}
SCRIPT = re.compile(r"^([A-EP])([AD])\d{2}[A-C]?$")


def part_plan(scripts: list[str]) -> list[tuple[str, list[str]]]:
    """Reading order: 序章 -> A–D 0.1 -> 中幕 -> A–D 1.0 -> E 0.1 -> E 1.0."""
    by: dict[str, list[str]] = {}
    for s in scripts:
        by.setdefault(s[:2], []).append(s)
    for v in by.values():
        v.sort()
    plan: list[tuple[str, list[str]]] = []
    plan.append(("序章　Ｐ（路線選單・0.1）", by.pop("PA", [])))
    for r in "ABCD":
        plan.append((f"{PART_OF[r][0]}　{PART_OF[r][1]}", by.pop(r + "A", [])))
    plan.append(("中幕　Ｐ（路線選單・1.0）", by.pop("PD", [])))
    for r in "ABCD":
        plan.append((f"{PART_OF_10[r][0]}　{PART_OF_10[r][1]}", by.pop(r + "D", [])))
    plan.append(("第九部　Ｅ 線　0.1 版", by.pop("EA", [])))
    plan.append(("第十部　Ｅ 線　1.0 版", by.pop("ED", [])))
    left = {k: v for k, v in by.items() if v}
    if left:
        raise SystemExit(f"未归类的脚本: {left}")
    return plan


def successors() -> dict[str, list[str]]:
    data = RIO.read_bytes()
    names = {n for n, _s, _o in read_index(data)}
    tally = {n: (s, o) for n, s, o in read_index(data)}
    out: dict[str, list[str]] = {}
    for name, (size, off) in tally.items():
        raw = unrot(data[off:off + size])
        out[name] = [m.group(1).decode() for m in re.finditer(rb"\x07([A-Z0-9]{2,9})\x00", raw)
                     if m.group(1).decode() in names and m.group(1).decode() != name]
    return out


def build() -> tuple[list[dict], dict]:
    groups = collect_grouped()
    scripts = [n for n, recs in groups if recs]
    recmap = {n: recs for n, recs in groups if recs}
    stray = [n for n, _r in groups if not SCRIPT.match(n) and n in recmap]
    if stray:
        raise SystemExit(f"有正文但不是场景脚本: {stray}")
    plan = part_plan(scripts)
    records: list[dict] = []
    meta: dict = {"parts": []}
    for i, (title, names) in enumerate(plan, start=1):
        records.append({"kind": "part", "speaker": "", "text": title})
        p_rec = p_ch = 0
        rows = []
        for j, name in enumerate(names, start=1):
            records.append({"kind": "section", "speaker": "",
                            "text": f"第 {j} 節　{name}"})
            recs = recmap[name]
            records.extend(recs)
            n, c = len(recs), sum(len(r["text"]) for r in recs)
            p_rec += n
            p_ch += c
            rows.append({"id": name, "records": n, "chars": c})
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        meta["parts"].append({"part": title, "scripts": len(names),
                              "records": p_rec, "chars": p_ch, "scenes": rows})
        print(f"  {title:26s} {len(names):3d} 節 {p_rec:5d} 段 {p_ch:7d} 字")
    return records, meta


def verify(records: list[dict]) -> bool:
    """Same per-script content as the flat record, only whole blocks moved."""
    flat = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    flat_txt = [r for r in flat if r.get("kind") in TEXT_KINDS]
    body, _ = normalise(records)
    mine = [r for r in body if r.get("kind") in TEXT_KINDS]
    fc = sum(len(r["text"]) for r in flat_txt)
    mc = sum(len(r["text"]) for r in mine)
    print(f"  新记录: {len(mine)} 段 / {mc} 字   原记录: {len(flat_txt)} 段 / {fc} 字   "
          f"差 {mc - fc:+d} 字")
    if len(mine) != len(flat_txt) or mc != fc:
        return False
    # per-script blocks must be identical: rebuild both sides as script->list
    groups = collect_grouped()
    recmap = {n: recs for n, recs in groups if recs}
    flat_by_script = {}
    pos = 0
    for name in recmap:                    # archive order, proven by build_io_probe
        k = len(recmap[name])
        flat_by_script[name] = flat_txt[pos:pos + k]
        pos += k
    ok = pos == len(flat_txt)
    new_by_script, cur, sname = {}, [], None
    for rec in body:                       # normalised, so 「Null」-> '' as in the record
        if rec["kind"] == "part":
            continue
        if rec["kind"] == "section":
            if sname is not None:
                new_by_script[sname] = cur
            sname = rec["text"].split("　")[-1].strip()
            cur = []
            continue
        if rec["kind"] in TEXT_KINDS and sname is not None:
            cur.append(rec)
    if sname is not None:
        new_by_script[sname] = cur
    for name, recs in new_by_script.items():
        got = [(r["kind"], r["speaker"], r["text"]) for r in recs]
        want = [(r["kind"], r["speaker"], r["text"]) for r in flat_by_script.get(name, [])]
        if got != want:
            print(f"  ✗ 脚本 {name} 内容不符 ({len(got)} vs {len(want)})")
            ok = False
    print(f"  逐脚本比对: {len(new_by_script)} 个脚本 "
          f"{'✓ 与原记录逐段一致' if ok else '✗'}")
    return ok


def dump_struct() -> int:
    """Print the layer table of the written record (the doc's numbers)."""
    d = json.loads((DATA / "nitro_records" / f"{ROOT}.json").read_text(encoding="utf-8"))
    parts: list[dict] = []
    for rec in d["records"]:
        if rec["kind"] == "part":
            parts.append({"part": rec["text"], "sections": [], "records": 0, "chars": 0})
        elif rec["kind"] == "section" and parts:
            parts[-1]["sections"].append({"id": rec["text"].split("　")[-1],
                                          "records": 0, "chars": 0})
        elif rec["kind"] in TEXT_KINDS and parts:
            parts[-1]["records"] += 1
            parts[-1]["chars"] += len(rec["text"])
            if parts[-1]["sections"]:
                parts[-1]["sections"][-1]["records"] += 1
                parts[-1]["sections"][-1]["chars"] += len(rec["text"])
    tot_r = tot_c = 0
    for p in parts:
        ids = [s["id"] for s in p["sections"]]
        print(f'{p["part"]:26s} {len(ids):3d} 節 {p["records"]:6d} 段 {p["chars"]:7d} 字  '
              f'{ids[0]}..{ids[-1]}')
        tot_r += p["records"]
        tot_c += p["chars"]
    print(f'合计 {tot_r} 段 / {tot_c} 字    stats={d["stats"]}')
    return 0


def main() -> int:
    check_only = "--check" in sys.argv
    if "--dump" in sys.argv:
        return dump_struct()
    records, meta = build()
    ok = verify(records)
    if not ok:
        print("  比对失败，拒绝写盘")
        return 1
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    body, _ = normalise(records)
    print(f"  原记录 stats: {flat['stats']}")
    print(f"  新记录 stats: {stats([r for r in body if r['kind'] in TEXT_KINDS])}")
    if check_only:
        return 0
    write_book(
        root=ROOT,
        records=records,
        file="Rio.arc",
        codec="gbk",
        engine="advhd/wsc (rot-2 protected)",
        note=("在 044-IO 之上重排为路线树：part=序章 P／A–D 線 0.1 版／中幕 P／A–D 線 1.0 版／"
              "E 線 0.1／E 線 1.0，section=每个 WS2 场景脚本（AA00、AD07…）。"
              "边界取自字节码里的 `07 <脚本名>` 转移：PA00→AA00/BA00/CA00/DA00、"
              "PD00→AD01/BD01/CD01/DD01、GAME→EA00/PD00/PA00，SHORTCUT 检查点表按 "
              "AA…BA…CA…DA…EA…DD…CD…BD…AD…ED02 排列；每条线内部 xA00→xA01→…→xD01→… 单链。"
              "xAnnn=该线 0.1 版、xDnnn=同一条线的 1.0 版（加长结局，AD01「全部都终结了」、"
              "BD20「……完。」）。正文与 044-IO.json 逐脚本逐段一致，字数差 0。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
