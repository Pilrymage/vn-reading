#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 040-Ourai no Gahkthun into StoryGraphDB (Tier 2 Walkthrough-ready, kinetic).

Reads `scr.xfl` overlaid with patched loose `scr/*.gsc` from
`F:\\Galgame\\_extract\\040-Ourai no Gahkthun\\黄雷的伽克苏恩`, decodes `.gsc`
bytecode via `engine_liarsoft_gsc`, recovers character speakers (`^gNNN`) from
`0x0051`/`0x0052` code-segment fields using the transcribed `gfNNN.wcg` plates,
emits genuine `scene_sep` on `0121.gsc` (`grpo_bg`) transitions, and mounts
inline Event CGs from `0111.gsc` (`grpe`) matching `manifest.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_gsc as G  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "040-Ourai no Gahkthun"
BOOK_TITLE = "黄雷的伽克苏恩"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\040-Ourai no Gahkthun\黄雷的伽克苏恩")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

# Transcribed directly from grps.xfl gfNNN.wcg plates
SLOTS_040: dict[str, str] = {
    "001": "テスラ",
    "002": "ネオン",
    "003": "アナベス",
    "004": "キザイア",
    "005": "ヴァルター",
    "006": "ベルタ",
    "007": "エミリー",
    "008": "ジョウ",
    "009": "ナイチンゲール",
    "010": "ライヒ",
    "011": "ロボ",
    "012": "テオドール",
    "013": "オディール",
    "014": "エーリッヒ",
    "015": "サティ",
    "016": "アンヌ",
    "017": "シャルル",
    "018": "ロダン",
    "019": "ミリー",
    "020": "エイミー",
    "021": "メイザース",
    "022": "ＪＪ",
    "023": "イズミ",
    "024": "アルベール",
    "104": "女子学生",
    "105": "男子学生",
    "106": "事務官学生",
    "107": "生鮮野菜部員",
    "108": "畜肉部員",
    "109": "風紀学生",
    "111": "親衛隊女子",
    "118": "報道部員",
    "119": "特殊治安官",
    "121": "親衛隊女子Ａ",
    "122": "親衛隊女子Ｂ",
    "123": "親衛隊女子Ｃ",
    "124": "犬",
    "126": "全自動女中機",
}

CHAPTERS: list[tuple[int, int, str]] = [
    (1, 11, "四月・入学与雷電王"),
    (2, 12, "犬与学园导览"),
    (3, 13, "大机关二号机的地下"),
    (4, 14, "姐弟与小提琴"),
    (5, 15, "临海公邸的二泊三日"),
    (6, 16, "九月・杀人道化师"),
    (7, 17, "学园祭的三天"),
    (8, 18, "十一月・统治会的影子"),
    (9, 19, "巨人的门与圣诞节"),
    (10, 20, "一月・姐妹"),
    (11, 21, "二月十六日、二十二小时前"),
    (12, 22, "三月・最终决战与尾声"),
]

_SLOT_RE = re.compile(r"\^g(\d{2,4})")


def _parse_script(blob: bytes, cg_assets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    _, code, strs = G.parse_gsc(blob, "cp932")
    ops, _ = G.scan_opcodes_tolerant(code, "040")
    recs: list[dict[str, Any]] = []
    prev_bg: int | None = None
    last_cg: str | None = None
    has_text_since_sep = False

    def resolve_speaker(sp_sid: int) -> str:
        if 0 < sp_sid < len(strs):
            m = _SLOT_RE.search(strs[sp_sid])
            if m:
                slot = m.group(1).zfill(3)
                if slot != "999":
                    return SLOTS_040.get(slot, f"キャラ{slot}")
        return ""

    for _ip, op, raw in ops:
        if op in (0x0051, 0x0052):
            if op == 0x0051:
                sp_sid, tx_sid = struct.unpack_from("<II", raw, 18)
            else:
                sp_sid, tx_sid = struct.unpack_from("<II", raw, 14)
            if 0 < tx_sid < len(strs):
                text = G.clean_text(strs[tx_sid], fvr=True)
                if not text:
                    continue
                spk = resolve_speaker(sp_sid)
                if spk:
                    recs.append({"kind": "speech", "speaker": spk, "text": text})
                else:
                    recs.append({"kind": "narration", "speaker": "", "text": text})
                has_text_since_sep = True
        elif op == 0x000F:
            fn, _a0, a1 = struct.unpack_from("<III", raw, 2)
            if fn == 121:
                if prev_bg is not None and a1 != prev_bg and has_text_since_sep:
                    recs.append({"kind": "section", "speaker": "", "text": "— ✦ —", "role": "scene_sep"})
                    has_text_since_sep = False
                prev_bg = a1
            elif fn == 111:
                cid = f"{a1:04d}"
                if cid in cg_assets and cid != last_cg:
                    recs.append({"kind": "image", "asset_id": cid, "caption": f"CG {cid}"})
                    last_cg = cid
                    has_text_since_sep = False

    return G.sanitize_records(recs)


def build_graph(game_dir: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = manifest.get("assets") or []
    cg_assets = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    vfs = E.read_xfl(game_dir / "scr.xfl")
    loose = {f.name: f.read_bytes() for f in sorted((game_dir / "scr").glob("*.gsc"))}
    merged = {**vfs, **loose}

    # Extract main flow order from 1000.gsc
    _, c1000, _ = G.parse_gsc(merged["1000.gsc"], "cp932")
    ops1000, _ = G.scan_opcodes_tolerant(c1000, "040")
    main_nums: list[int] = []
    for _ip, op, raw in ops1000:
        if op == 0x000F:
            fn = struct.unpack_from("<I", raw, 2)[0]
            if 1100 <= fn <= 2299 and f"{fn:04d}.gsc" in merged:
                main_nums.append(fn)

    side_nums = sorted(
        int(k[:4])
        for k in merged
        if k[:4].isdigit() and 2300 <= int(k[:4]) <= 2499
    )

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    edge_id = 0

    def add_edge(src: str, dst: str) -> None:
        nonlocal edge_id
        edge_id += 1
        edges.append({
            "edge_id": f"e_{edge_id:05d}",
            "src_node": src,
            "dst_node": dst,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
            "order_idx": edge_id,
        })

    # Build main chapter nodes
    ch_map = {fam: (cno, ctitle) for cno, fam, ctitle in CHAPTERS}
    seen_ch: set[int] = set()
    parts: list[dict[str, Any]] = []
    ch_entries: dict[int, str] = {}

    for idx, num in enumerate(main_nums):
        fam = num // 100
        cno, ctitle = ch_map[fam]
        nid = f"n_{num:04d}"
        if fam not in seen_ch:
            seen_ch.add(fam)
            title = f"第 {cno} 章 · {ctitle}"
            ch_entries[cno] = nid
        else:
            title = f"幕 {num:04d}"
        ntype = "end_true" if idx == len(main_nums) - 1 else "scene"
        recs = _parse_script(merged[f"{num:04d}.gsc"], cg_assets)
        nodes[nid] = G.make_node(nid, title, ntype, recs)
        if idx > 0:
            add_edge(f"n_{main_nums[idx - 1]:04d}", nid)

    for cno, fam, ctitle in CHAPTERS:
        nxt_entry = [ch_entries[cno + 1]] if (cno + 1) in ch_entries else []
        parts.append({
            "id": f"part_{cno:02d}",
            "title": f"第 {cno} 章　{ctitle}",
            "entry": ch_entries[cno],
            "stop_nodes": nxt_entry,
        })

    # Side stories (standalone)
    for idx, num in enumerate(side_nums):
        nid = f"n_{num:04d}"
        title = "第 13 章 · 番外篇" if idx == 0 else f"番外 {num:04d}"
        ntype = "end_good" if idx == len(side_nums) - 1 else "scene"
        recs = _parse_script(merged[f"{num:04d}.gsc"], cg_assets)
        nodes[nid] = G.make_node(nid, title, ntype, recs)
        if idx > 0:
            add_edge(f"n_{side_nums[idx - 1]:04d}", nid)

    if side_nums:
        parts.append({
            "id": "part_side",
            "title": "第十三部　番外篇（23xx–24xx）",
            "entry": f"n_{side_nums[0]:04d}",
            "stop_nodes": [],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(game_dir),
            "parsed_scripts": len(main_nums) + len(side_nums),
            "total_story_scripts": len(main_nums) + len(side_nums),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "第一部　黄雷的伽克苏恩（本篇十二章）",
                "divider_title": "■ 本篇十二章（True End）",
                "entry": f"n_{main_nums[0]:04d}",
                "target_ends": [f"n_{main_nums[-1]:04d}"],
            },
            {
                "id": "route_side",
                "part_title": "第二部　番外篇（23xx–24xx 十八篇）",
                "divider_title": "■ 番外篇十八幕",
                "entry": f"n_{side_nums[0]:04d}",
                "target_ends": [f"n_{side_nums[-1]:04d}"],
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "liarsoft",
        "entry_node": f"n_{main_nums[0]:04d}",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 040-Ourai no Gahkthun StoryGraph into SQLite")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.game_dir, args.manifest)
    db = StoryGraphDB(args.db)
    G.db_replace_with_retry(
        db,
        book_id=book["book_id"],
        title=book["title"],
        engine=book["engine"],
        entry_node=book["entry_node"],
        config=book["config"],
        nodes=book["nodes"],
        edges=book["edges"],
        assets=book["assets"],
    )
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
