#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""036-Robotics;Notes -- rebuild the flat record as a chapter/scene tree.

Why this exists
---------------
`extract_sc3_rn.py` already decoded the SC3 glyph text, but it glued every scene
of a chapter into one blob: the only structure it kept was `第 N 章` + a
pagebreak.  The scene boundary was right there in the bank name all along --
``RN07_14A_00.msb`` is chapter 7, scene 14, kind ``A`` -- so this script re-parses
the same 308 ``.msb`` banks and re-emits them with

    part     one per PHASE (RN01..RN12) + the four appendix banks
    section  one per scene bank  (RN07_14A = 第 7 章 第 14 場 本編)
    pagebreak  closes each part

Text is **not re-decoded differently**: the parser is imported from
`extract_sc3_rn` (``fix_text``/``SKIP``/``STORY``/``EXTRA_PARTS``) and
`engine_sc3`, so the glyph->unicode mapping, the U+2014->一 repair and the
bank-selection rules are byte-identical to the flat record.  The script proves
that by replaying the flat record from the banks and comparing element by
element before writing anything.

Chapter identity (PHASE 05-08 are the four heroine routes) is evidenced by the
speaker census per chapter and by the published walkthrough; see
``data/剧情结构_RoboticsNotes.md``.

Run::

    python build_rn_tree.py            # verify + write the -tree record
    python build_rn_tree.py --check    # verify only, write nothing
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, normalise, write_book           # noqa: E402
from engine_sc3 import FontTable, parse_msb                  # noqa: E402
from extract_sc3_rn import EXTRA_PARTS, SKIP, STORY, fix_text  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "036-Robotics;Notes.json"
STRUCT = DATA / "engine_trials" / "struct_rn.json"
ROOT = "036-Robotics;Notes"
FONT = Path(r"F:\sc3work\036\FONT_.bin")
MSB = Path(r"F:\sc3work\036\msb")

# PHASE -> label.  01-04 共通 / 05 綯 / 06 淳和 / 07 芙勞 / 08 愛理 /
# 09-12 トゥルー.  Evidence: per-chapter speaker census (see the doc) plus the
# published chart (gameline.jp/robotics-notes/kouryaku).
PHASE_LABEL = {
    1: "共通", 2: "共通", 3: "共通", 4: "共通",
    5: "綯線", 6: "淳和線", 7: "芙勞線", 8: "愛理線",
    9: "トゥルー", 10: "トゥルー", 11: "トゥルー", 12: "トゥルー",
}
KIND_LABEL = {"A": "本編", "I": "幕間",
              "B": "分歧", "C": "分歧", "D": "分歧", "E": "分歧",
              "J": "分歧", "K": "分歧", "L": "分歧"}
# RN12_15B..15L: the seven scenes the final PHASE forks into.  Letter order is
# the only ordering the data itself carries, so the labels stay neutral and the
# reading of each branch lives in the doc.
FORK_SCENES = {f"RN12_15{c}": i for i, c in enumerate("BCDEJKL", start=1)}
# The Twipo bank is not a timeline: it is a handle roster, then the game's own
# `正文` marker, then the posts, then a block of テスト placeholders.  The split
# points are read out of the bank at run time (see `twipo_chunks`).
TWIPO_TITLE = "附錄：Ｔｗｉｐｏ（使用者名冊與貼文）"


def twipo_chunks(recs: list[dict]) -> list[tuple[str, list[dict]]]:
    """Split the Twipo bank at the two markers the bank itself carries."""
    texts = [r["text"] for r in recs]
    body_at = texts.index("正文") if "正文" in texts else 0
    test_at = texts.index("テスト") if "テスト" in texts else len(recs)
    test_at = max(test_at, body_at)
    out = [("▸ 使用者名冊（handle ↔ 顯示名）", recs[:body_at])]
    out.append(("▸ 貼文（原文以「正文」為界）", recs[body_at:test_at]))
    if test_at < len(recs):
        out.append(("▸ 測試字串", recs[test_at:]))
    return [x for x in out if x[1]]


def scene_records(path: Path, font: FontTable) -> list[dict]:
    out: list[dict] = []
    for msg in parse_msb(path, font):
        text = fix_text(msg["text"])
        if not text:
            continue
        if msg["speaker"]:
            out.append({"kind": "speech", "speaker": msg["speaker"], "text": text})
        else:
            out.append({"kind": "narration", "speaker": "", "text": text})
    return out


def collect() -> tuple[dict[str, list[tuple[str, Path]]], list[tuple[str, Path]]]:
    """Same bucketing as extract_sc3_rn.main(), but keeping every bank."""
    chapters: dict[str, list[tuple[str, Path]]] = {}
    for p in sorted(MSB.glob("*.msb")):
        stem = p.stem
        if SKIP.match(stem):
            continue
        m = STORY.match(stem)
        if not m:
            continue                      # stray banks have no prose; see --check
        chapters.setdefault("RN" + m.group(1), []).append(
            ((int(m.group(1)), int(m.group(2)), m.group(3)), p))
    for v in chapters.values():
        v.sort(key=lambda x: x[0])
    extras = [(title, MSB / f"{head}_00.msb") for head, title in EXTRA_PARTS]
    return chapters, extras


def scene_id(path: Path) -> tuple[str, str, str]:
    """('RN07_14A', '本編', '') for a story bank; ('_TIPS', '附錄', ...) otherwise."""
    stem = path.stem[:-3] if path.stem.endswith("_00") else path.stem
    if re.fullmatch(r"RN\d\d_\d\d[A-Z]", stem):
        return stem, KIND_LABEL.get(stem[-1], "其他"), stem[-1]
    return stem, "附錄", ""


def build() -> tuple[list[dict], dict]:
    font = FontTable.load(FONT)
    chapters, extras = collect()
    records: list[dict] = []
    plan: dict = {"chapters": [], "appendix": [], "scenes": 0}

    for chap in sorted(chapters, key=lambda k: int(k[2:])):
        num = int(chap[2:])
        records.append({"kind": "part", "speaker": "",
                        "text": f"第 {num} 章　ＰＨＡＳＥ{num:02d}（{PHASE_LABEL[num]}）"})
        ch_rec = ch_n = ch_c = 0
        scene_rows = []
        for i, (_key, path) in enumerate(chapters[chap], start=1):
            sid, kind, letter = scene_id(path)
            if sid == "RN12_15B":
                records.append({"kind": "section", "speaker": "",
                                "text": "▸ 分歧點：ＰＨＡＳＥ１２ 結末群　15B–15L（依戰鬪指令分歧）"})
            records.append({"kind": "section", "speaker": "",
                            "text": f"第 {i} 節　{sid}（{kind}）"})
            recs = scene_records(path, font)
            n = len(recs)
            c = sum(len(r["text"]) for r in recs)
            records.extend(recs)
            scene_rows.append({"id": sid, "kind": kind, "file": path.name,
                               "records": n, "chars": c})
            ch_rec += n
            ch_c += c
            plan["scenes"] += 1
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        plan["chapters"].append({"part": f"第 {num} 章", "phase": f"PHASE{num:02d}",
                                 "label": PHASE_LABEL[num], "scripts": chap,
                                 "records": ch_rec, "chars": ch_c,
                                 "scenes": scene_rows})
        ch_n += 1
        print(f"  第{num:2d}章 {PHASE_LABEL[num]:5s} {len(scene_rows):3d} 場 "
              f"{ch_rec:6d} 段 {ch_c:7d} 字")

    for title, path in extras:
        sid, _kind, _l = scene_id(path)
        if sid == "_TWIPO":
            title = TWIPO_TITLE
        records.append({"kind": "part", "speaker": "", "text": title})
        recs = scene_records(path, font)
        chunks = (twipo_chunks(recs) if sid == "_TWIPO"
                  else [(f"全 1 節　{sid}（附錄）", recs)])
        n = c = 0
        for sub, part_recs in chunks:
            records.append({"kind": "section", "speaker": "", "text": sub})
            records.extend(part_recs)
            n += len(part_recs)
            c += sum(len(r["text"]) for r in part_recs)
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        plan["appendix"].append({"part": title, "bank": sid, "records": n, "chars": c,
                                 "sections": [s for s, _ in chunks]})
        print(f"  {title:24s} {n:6d} 段 {c:7d} 字  ({len(chunks)} 節)")

    return records, plan


def verify(records: list[dict]) -> bool:
    """Replay must reproduce the flat record exactly (same texts, same order)."""
    flat = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    flat_txt = [r for r in flat if r.get("kind") in TEXT_KINDS]
    body, _status = normalise(records)
    mine = [r for r in body if r.get("kind") in TEXT_KINDS]
    ok = len(mine) == len(flat_txt)
    if ok:
        for i, (a, b) in enumerate(zip(mine, flat_txt)):
            if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
                print(f"  ✗ 第一处不同 @{i}: {a} != {b}")
                ok = False
                break
    flat_chars = sum(len(r["text"]) for r in flat_txt)
    mine_chars = sum(len(r["text"]) for r in mine)
    print(f"  重放: {len(mine)} 段 / {mine_chars} 字   "
          f"原记录: {len(flat_txt)} 段 / {flat_chars} 字   "
          f"差 {mine_chars - flat_chars:+d} 字   {'✓ 逐段同序' if ok else '✗'}")
    return ok


def layer_stats(body: list[dict]) -> dict:
    """Per-part / per-section counts *after* emit.normalise.

    The raw replay is bigger than the shipped record: `emit.normalise()` drops
    the Twipo posts that begin with an ASCII `@handle` (its @macro filter), 877
    of them here.  Every number in the doc has to come from the record the
    reader gets, so the layer table is rebuilt from the normalised body.
    """
    parts: list[dict] = []
    cur_part: dict | None = None
    cur_sec: dict | None = None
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


def dump_struct() -> int:
    """Print the layer table recorded in struct_rn.json (doc numbers)."""
    d = json.loads(STRUCT.read_text(encoding="utf-8"))
    print(f'{d["flat"]}  ->  {d["tree"]}   check={d["check"]}')
    for p in d["layers"]:
        print(f'{p["part"]:32s} {len(p["sections"]):3d} 節 {p["records"]:6d} 段 '
              f'{p["chars"]:7d} 字')
        if "\uff30\uff28\uff21\uff33\uff25\x31\x32" in p["part"] or "\uff34\uff57\uff49\uff50\uff4f" in p["part"]:
            for s in p["sections"]:
                print(f'      {s["title"]:34s} {s["records"]:5d} 段 {s["chars"]:6d} 字')
    return 0


def main() -> int:
    check_only = "--check" in sys.argv
    if "--dump" in sys.argv:
        return dump_struct()
    print(f"读 {FONT} + {MSB}")
    records, plan = build()
    ok = verify(records)
    if not ok:
        print("  重放与原记录不一致，拒绝写盘")
        return 1
    body, status = normalise(records)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    plan["flat"] = {"records": len([r for r in flat["records"] if r.get("kind") in TEXT_KINDS]),
                    "chars": sum(len(r["text"]) for r in flat["records"]
                                 if r.get("kind") in TEXT_KINDS)}
    layers = layer_stats(body)
    plan["tree"] = {"records": layers["records"], "chars": layers["chars"],
                    "parts": layers["parts_n"], "sections": layers["sections_n"],
                    "raw_replay_records": len([r for r in records
                                               if r.get("kind") in TEXT_KINDS])}
    plan["layers"] = layers["parts"]
    plan["check"] = {"char_delta": layers["chars"] - plan["flat"]["chars"],
                     "record_delta": layers["records"] - plan["flat"]["records"],
                     "method": "replay from .msb with extract_sc3_rn rules, element-wise equal"}
    STRUCT.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  -> {STRUCT.name}  (层表取自写盘后的记录：{layers['records']} 段 / {layers['chars']} 字)")
    if check_only:
        return 0
    write_book(
        root=ROOT + "-tree",
        records=records,
        file="s00.cpk (308 *.msb message banks)",
        codec="sc3-glyph-code -> FONT_.bin FNTB index",
        engine="MAGES/5pb SC3 (CPK + MES/MSB)",
        note=("在 036-Robotics;Notes 之上重排为树：part=PHASE01–12（PHASE05 綯／06 淳和／"
              "07 芙勞／08 愛理 四条角色線，01–04 共通，09–12 トゥルー），"
              "section=每个 .msb 场景（RN07_14A = 第 7 章第 14 場 本編，_??I = 幕間），"
              "PHASE12 的 15B–15L 以「▸ 分歧點」标出；TIPS／Twipo／郵件／地標保留为附錄。"
              "正文与 036-Robotics;Notes.json 逐段同序、字数差 0（build_rn_tree.py --check 可复算）。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

