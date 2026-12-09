#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Simplified Chinese 088-Trinoline (v2.0 patch) into 088-Trinoline-tree.json.

Sources under `F:\\Galgame\\_extract_zh\\088-Trinoline\\Trinoline v2.0\\`:
  - `cnscr.paz`  decryptable with key ("Trinoline (jp)", "scr"); contains all
                 134 .sc files (including all 13 un-cut *H.sc scenes), with
                 Shift-JIS speaker columns and GBK Simplified Chinese prose.
  - `cnname.acr` 70-entry Shift-JIS -> GBK character speaker table.

Every `#include <X>H.sc` is inlined at its exact `#include` position inside the
host scene, and all 99 top-level scenes + 13 inlined *H scenes (112 non-empty
scenes total) are emitted once each in route-tree order with strict prose
conservation.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, write_book  # noqa: E402
from engine_paz import PazArchive, load_keys  # noqa: E402
from extract_paz import parse_select  # noqa: E402

ROOT = "088-Trinoline"
TREE = "088-Trinoline-tree"
ZH_DIR = Path(r"F:\Galgame\_extract_zh\088-Trinoline\Trinoline v2.0")
ARCHIVE = ZH_DIR / "cnscr.paz"
CNNAME_ACR = ZH_DIR / "cnname.acr"
KEY = ("Trinoline (jp)", "scr")
EXISTING_TREE = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / f"{TREE}.json"

CTRL_RE = re.compile(r"\\[a-zA-Z]")
SPACE_RE = re.compile(r"[ \t\u3000]{2,}")

# Route tree mirroring build_trinoline_tree.py, updated for JP/CN scene names
# (no _STEAM suffixes; the 13 *H.sc scenes are inlined at #include in hosts).
PARTS: list[tuple[str, str, list[str]]] = [
    ("第一部　共通线（K00–K16）", "共通",
     ["K00", "K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08", "K09_PRE",
      "K09", "K10", "K11", "K12", "K13", "K14", "K15", "K16"]),
    ("第二部　共通线后篇・新循环（K50–K55）", "共通后篇",
     ["K50", "K51", "K52", "K53", "K54", "K55_PRE", "K55"]),
    ("第三部　沙罗线（A00–A18）", "沙罗",
     ["K09_2", "A00", "A01", "A02", "A03", "A04", "A05", "A06", "A07",
      "A08", "A09", "A10", "A11", "A12", "A13", "A13_2", "A14",
      "A15", "A16_1", "A16_2", "A17", "A18"]),
    ("第四部　白音线（B00–B19）", "白音",
     ["K55_B", "B00", "B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08",
      "B09", "B10", "B11", "B12", "B13", "B14", "B15", "B16", "B17",
      "B18", "B19"]),
    ("第五部　夕梨线（C01–C30）", "夕梨",
     ["K55_C", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09",
      "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C17",
      "C18", "C19", "C20", "C21", "C22", "C23", "C24", "C25", "C26",
      "C27", "C28", "C29", "C30"]),
    ("第六部　附加・新循环分歧（K60–K61）", "附加",
     ["K60", "K61"]),
]

BEFORE = {"K09_PRE": "K09"}
NO_PARENT = {"K50", "K60", "K61", "K09_PRE"}
ED_MOVIE = {
    "A17": "ED ed_sara",
    "A18": "EP ep_sara",
    "B18": "ED ed_shirone",
    "C30": "ED ed_yuri",
    "K16": "OP op.avi",
}
CLEAR_FLAG = {
    "A17": "A17_CLEAR",
    "A18": "A18_CLEAR・A_CLEAR・ALL_CLEAR",
    "B18": "B18_CLEAR・B_CLEAR",
    "C30": "C30_CLEAR・C_CLEAR",
    "K16": "K16_CLEAR",
}
ENTRY_NOTE = {
    "共通": ("▸ 入口：K00 是共通线首幕（A50／B50／C50 三个 `.set route=1/2/3` 的 stub "
             "只把它各自接到 A00／B00／C01，本作没有任何 .sc 以 .chain 指向它们，"
             "启动由 .sc 层之外决定）。K16 播 op.avi 并置 K16_CLEAR，.chain K51。"),
    "共通后篇": ("▸ 本段为 B／C 两条线共用的后篇：K16 之后 .chain 进来，K50 是另一个无上游"
                 "连接的入口（新循环开场，与 K61 首段大量重合），两者都 .chain K51。"),
    "沙罗": ("▸ 入口：共通线 K09 的菜单「想接近沙罗的想法」→ .chain K09_2 → A00。"
             "A18 无正文，只播 ep_sara 并置 A18_CLEAR／A_CLEAR／ALL_CLEAR。"),
    "白音": ("▸ 入口：K55 菜单 label1（「在房间睡觉」）置 route=2 → #include K55_B → .chain B00。"
             "另有无正文入口 B50（set route=2 → B00）与 K60_B（#include K60+K55_PRE+"
             "K55_B → .chain B50），二者都不被任何 .sc 以 .chain 指向。"),
    "夕梨": ("▸ 入口：K55 菜单 label2（「去海边散步」）置 route=3 → #include K55_C → .chain C01。"
             "另有无正文入口 C50（set route=3 → C01）与 K60_C（#include K60+K55_PRE+"
             "K55_C → .chain C50），二者都不被任何 .sc 以 .chain 指向。"),
    "附加": ("▸ 本部收录另一套无上游连接的开场／结局分歧 K60／K61（仅可从标题／鉴赏菜单进入）。"
             "全部 13 个 *H 场景已按原版 `#include` 位置直接内嵌在各自宿主幕中。"),
}


def load_name_map(path: Path) -> dict[str, str]:
    """Read cnname.acr into a Shift-JIS speaker -> Simplified Chinese speaker map."""
    blob = path.read_bytes()
    cnt, _, _ = struct.unpack_from("<QII", blob, 0)
    out: dict[str, str] = {}
    for i in range(cnt):
        _, o1, l1, o2, l2 = struct.unpack_from("<5I", blob, 16 + i * 20)
        s_jp = blob[o1 : o1 + l1].decode("cp932", errors="replace")
        s_zh = blob[o2 : o2 + l2].decode("gbk", errors="replace")
        out[s_jp] = s_zh
    return out


def clean_speaker(raw_jp: bytes, name_map: dict[str, str]) -> str:
    if not raw_jp:
        return ""
    jp = raw_jp.decode("cp932", errors="replace")
    mapped = name_map.get(jp, jp)
    s = mapped.replace("\u3000", " ").strip()
    while s and s[0] in "@#":
        s = s[1:].strip()
    s = s.replace(" ", "")
    if not s or s.isdigit() or len(s) > 24:
        return ""
    return s


def clean_body_lines(raw_gbk: bytes) -> list[str]:
    text = raw_gbk.decode("gbk", errors="replace")
    text = text.replace("\\n", "\n").replace("\\N", "\n")
    out: list[str] = []
    for chunk in text.split("\n"):
        chunk = CTRL_RE.sub("", chunk)
        chunk = chunk.replace("\u3000", " ")
        chunk = SPACE_RE.sub(" ", chunk).strip()
        chunk = chunk.strip("\u200b\ufeff")
        if chunk and not chunk.isdigit():
            out.append(chunk)
    return out


def parse_sc_records(
    stem: str,
    entries_by_stem: dict[str, bytes],
    name_map: dict[str, str],
    inlined_stems: list[str],
    inline_h: bool = True,
) -> tuple[list[dict], dict]:
    """Parse one .sc file into records, inlining `#include *H.sc` at exact position."""
    blob = entries_by_stem[stem]
    recs: list[dict] = []
    selects: list[str] = []
    chains: list[str] = []
    flags: list[str] = []
    movies: list[str] = []
    included_h: list[str] = []
    msg_count = 0

    for line_b in blob.split(b"\r\n"):
        if line_b.startswith(b".message"):
            parts = line_b.split(b" ", 4)
            if len(parts) < 5:
                continue
            msg_count += 1
            spk = clean_speaker(parts[3], name_map)
            for para in clean_body_lines(parts[4]):
                recs.append({
                    "kind": "speech" if spk else "narration",
                    "speaker": spk,
                    "text": para,
                })
            continue

        line = line_b.decode("gbk", errors="replace").strip()
        if not line:
            continue
        if inline_h and line.startswith("#include "):
            inc_name = line.split(None, 1)[1].strip()
            inc_stem = Path(inc_name).stem
            if inc_stem.endswith("H") and inc_stem in entries_by_stem:
                inlined_stems.append(inc_stem)
                included_h.append(inc_stem)
                sub_recs, sub_facts = parse_sc_records(
                    inc_stem, entries_by_stem, name_map, inlined_stems, inline_h=False
                )
                recs.extend(sub_recs)
                msg_count += sub_facts["msgs"]
        elif line.startswith(".select "):
            selects.append(line)
            for opt in parse_select(line):
                recs.append({"kind": "choice", "speaker": "", "text": opt})
        elif line.startswith(".chain "):
            chains.append(line.split(None, 1)[1].strip())
        elif line.startswith(".setGlobal "):
            flags.append(line.split(None, 1)[1].strip())
        elif line.startswith(".movie "):
            toks = line.split()
            if len(toks) >= 3:
                movies.append(toks[2])

    facts = {
        "msgs": msg_count,
        "chain": chains,
        "select": selects,
        "flags": flags,
        "movies": movies,
        "included_h": included_h,
    }
    return recs, facts


def chars(recs: list[dict]) -> int:
    return sum(len(r["text"]) for r in recs if r["kind"] in TEXT_KINDS)


def scene_section(idx: int, stem: str, facts: dict, nrec: int) -> str:
    f = facts.get(stem, {})
    tags: list[str] = []
    if f.get("included_h"):
        tags.append("含 " + "・".join(f["included_h"]))
    if stem in ED_MOVIE:
        tags.append(ED_MOVIE[stem])
    if stem in CLEAR_FLAG:
        tags.append("通关标记 " + CLEAR_FLAG[stem])
    if stem in BEFORE:
        tags.append(f"先于 {BEFORE[stem]} 播放（#include）")
    elif stem in NO_PARENT:
        tags.append("无上游连接")
    if f.get("select"):
        tags.append("菜单分歧")
    if f.get("msgs") == 0:
        tags.append("无正文，仅流程")
    head = f"第 {idx} 幕　{stem}"
    tail = "　· ".join(tags)
    return f"{head}（{nrec} 段）" + (f"　· {tail}" if tail else "")


def main() -> int:
    key = load_keys()[KEY[0]][KEY[1]]
    arc = PazArchive(ARCHIVE, key)
    name_map = load_name_map(CNNAME_ACR)

    entries_by_stem: dict[str, bytes] = {}
    for e in arc.entries:
        lo = e.name.lower()
        if not lo.endswith(".sc") or lo.startswith("mem") or lo in ("test.sc", "movie.sc"):
            continue
        entries_by_stem[Path(e.name).stem] = arc.read(e)

    # Independent baseline count of every non-empty scene in cnscr.paz
    raw_scenes: dict[str, list[dict]] = {}
    for stem in sorted(entries_by_stem):
        r_raw, _ = parse_sc_records(stem, entries_by_stem, name_map, [], inline_h=False)
        if r_raw:
            raw_scenes[stem] = r_raw

    planned = [s for _, _, ids in PARTS for s in ids]
    dup = [s for s in planned if planned.count(s) > 1]
    unknown = [s for s in planned if s not in entries_by_stem]
    if dup or unknown:
        raise SystemExit(f"plan mismatch: dup={dup} unknown={unknown}")

    blocks: dict[str, list[dict]] = {}
    facts: dict[str, dict] = {}
    inlined_stems: list[str] = []
    for stem in planned:
        recs, f = parse_sc_records(stem, entries_by_stem, name_map, inlined_stems, inline_h=True)
        blocks[stem] = recs
        facts[stem] = f

    emitted_all = sorted(set(planned) | set(inlined_stems))
    missing_nonempty = [s for s in raw_scenes if s not in emitted_all]
    if missing_nonempty or len(inlined_stems) != len(set(inlined_stems)):
        raise SystemExit(
            f"coverage mismatch: missing={missing_nonempty} inlined={inlined_stems}"
        )

    records: list[dict] = []
    for part_title, label, ids in PARTS:
        body = [r for s in ids for r in blocks[s]]
        part_chars = chars(body)
        records.append({"kind": "part", "speaker": "", "text": part_title})
        first, last = ids[0], ids[-1]
        records.append({
            "kind": "section",
            "speaker": "",
            "text": (
                f"{label} {len(ids)} 幕 / {len(body)} 段 / {part_chars} 字"
                f"：{first} → {last}，按脚本 .chain 顺序；"
                f"幕标题带 H 场景／ED／OP／分歧标记。"
            ),
        })
        if label in ENTRY_NOTE:
            records.append({"kind": "section", "speaker": "", "text": ENTRY_NOTE[label]})
        n = 0
        for stem in ids:
            block = blocks[stem]
            if block:
                n += 1
                records.append({
                    "kind": "section",
                    "speaker": "",
                    "text": scene_section(n, stem, facts, len(block)),
                })
                records.extend(block)
            else:
                records.append({
                    "kind": "section",
                    "speaker": "",
                    "text": f"{stem}（无正文，仅流程）",
                })
            if stem == "K09":
                records.append({
                    "kind": "section",
                    "speaker": "",
                    "text": (
                        "▸ 分歧点 K09（共通线中途，仅当 B／C 已通关时出现）："
                        "① 想接近沙罗的想法 → .chain K09_2 → 第三部 沙罗线 A00"
                        "　② 想贯彻自己的意志（或 BC_CLEAR=0 时强制）→ .chain K10 → 继续共通线"
                    ),
                })
            if stem == "K55":
                records.append({
                    "kind": "section",
                    "speaker": "",
                    "text": (
                        "▸ 分歧点 K55：共通线后篇在此分入两条女主角线。"
                        "label1（「在房间睡觉」）置 route=2 后 #include K55_B 并 .chain B00（第四部 白音线），"
                        "label2（「去海边散步」）置 route=3 后 #include K55_C 并 .chain C01（第五部 夕梨线）。"
                    ),
                })

    # Conservation check against raw_scenes
    src_prose = sorted(
        (r["kind"], r["speaker"], r["text"])
        for recs in raw_scenes.values()
        for r in recs
        if r["kind"] in TEXT_KINDS
    )
    out_prose = sorted(
        (r["kind"], r["speaker"], r["text"])
        for r in records
        if r["kind"] in TEXT_KINDS
    )
    if src_prose != out_prose:
        raise SystemExit(
            f"conservation failed: src={len(src_prose)} recs vs out={len(out_prose)} recs"
        )

    cover = None
    if EXISTING_TREE.is_file():
        old = json.loads(EXISTING_TREE.read_text(encoding="utf-8"))
        cover = old.get("cover")

    out = write_book(
        root=TREE,
        records=records,
        file="cnscr.paz + cnname.acr",
        codec="cp932/gbk",
        engine="minori-paz",
        tag="熟肉",
        note=(
            "简体中文汉化补丁 v2.0（cnscr.paz + cnname.acr），含完整 13 个 *H 场景"
            "（按 #include 位置内嵌）；树状结构：共通 K00–K16 → 共通后篇 K50–K55 → "
            "沙罗 A／白音 B／夕梨 C + 附加 K60–K61"
        ),
        cover=cover,
    )
    print(f"done: {out} ({len(raw_scenes)} non-empty scenes, {len(inlined_stems)} *H inlined)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
