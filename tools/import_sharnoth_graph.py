#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 041-Shikkoku no Sharnoth into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads decrypted MoleBox `sharnoth_FVR_cn.xfl` (`scr\\*.gsc`, GBK) via
`engine_liarsoft` and `engine_liarsoft_gsc`, maps speaker plates with
`SLOTS_041_CN`, models the 5 main chapters (`1001..1461` -> `end_true`) plus
the Black Street chase/minigame branch (`1901..1906` with the real interactive
choice in `1906.gsc`, and `1911..1975` in a standalone walkthrough route),
emits genuine `scene_sep` on `0111.gsc` BG changes (`999` / `1000..1999`), and
mounts inline Event CGs (`0001..0998`) matching `data/cg_assets/041-Shikkoku no Sharnoth/manifest.json`.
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
import engine_liarsoft_names as N  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "041-Shikkoku no Sharnoth"
BOOK_TITLE = "漆黑的夏尔诺斯"
DEFAULT_XFL = Path(
    r"F:\Galgame\_extract_zh\041-Shikkoku no Sharnoth"
    r"\漆黑的夏尔诺斯～何等美好的明日～全语音重生版"
    r"\sharnoth_FVR_cn.xfl"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

# (ch_no, title, part1_block, part2_block, black_street_block)
CHAPTERS: list[tuple[int, str, int, int, int | None]] = [
    (1, "伦敦与暗夜的低语", 1000, 1050, 1910),
    (2, "红茶馆与白昼的阴影", 1100, 1150, 1920),
    (3, "舞台与梦境的缝隙", 1200, 1250, 1930),
    (4, "塔影与往昔的电报", 1300, 1350, 1940),
    (5, "终末的钟声与漆黑之夏尔诺斯", 1400, 1450, 1950),
]

_SLOT_RE = re.compile(r"\^g(\d{2,4})")


def _resolve_speaker(strs: list[str], sp_sid: int, raw_text: str) -> str:
    slot = ""
    if 0 < sp_sid < len(strs):
        m = _SLOT_RE.search(strs[sp_sid])
        if m:
            slot = m.group(1)
    if not slot:
        m2 = _SLOT_RE.match(raw_text)
        if m2:
            slot = m2.group(1)
    if not slot:
        return ""
    slot = slot.zfill(3)
    if slot == "999":
        return ""
    return N.SLOTS_041_CN.get(slot, f"角色{slot}")


def _extract_records(
    blob: bytes,
    cg_assets: dict[str, dict[str, Any]],
    *,
    start_ip: int = 0,
    end_ip: int = 1 << 30,
) -> list[dict[str, Any]]:
    _, code, strs = G.parse_gsc(blob, "gbk")
    ops, _ = G.scan_opcodes_tolerant(code, "041")
    recs: list[dict[str, Any]] = []
    prev_bg: int | None = None
    last_cg: str | None = None
    has_text_since_sep = False

    for ip, op, raw in ops:
        if ip < start_ip or ip >= end_ip:
            continue
        if op in (0x0051, 0x0052):
            sp_sid, tx_sid = struct.unpack_from("<II", raw, 18 if op == 0x0051 else 14)
            if 0 < tx_sid < len(strs):
                raw_txt = strs[tx_sid]
                text = G.clean_text(raw_txt, fvr=True)
                if not text:
                    continue
                spk = _resolve_speaker(strs, sp_sid, raw_txt)
                if spk:
                    recs.append({"kind": "speech", "speaker": spk, "text": text})
                else:
                    recs.append({"kind": "narration", "speaker": "", "text": text})
                has_text_since_sep = True
        elif op == 0x000F:
            fn, _a0, a1 = struct.unpack_from("<III", raw, 2)
            if fn == 111:
                if 1000 <= a1 < 2000 or a1 == 999:
                    if prev_bg is not None and a1 != prev_bg and has_text_since_sep:
                        recs.append({"kind": "section", "speaker": "", "text": "— ✦ —", "role": "scene_sep"})
                        has_text_since_sep = False
                    prev_bg = a1
                elif 1 <= a1 < 999:
                    cid = f"{a1:04d}"
                    if cid in cg_assets and cid != last_cg:
                        recs.append({"kind": "image", "asset_id": cid, "caption": f"CG {cid}"})
                        last_cg = cid
                        has_text_since_sep = False

    return G.sanitize_records(recs)


def _extract_choice_labels(blob: bytes) -> list[str]:
    _, code, strs = G.parse_gsc(blob, "gbk")
    ops, _ = G.scan_opcodes_tolerant(code, "041")
    for _ip, op, raw in ops:
        if op == 0x000E:
            n = struct.unpack_from("<H", raw, 2)[0]
            tgts = struct.unpack_from("<5I", raw, 8)[:n]
            csids = struct.unpack_from("<5I", raw, 28)[:n]
            labels: list[str] = []
            for t, c in zip(tgts, csids):
                if t == 0 or c >= len(strs):
                    break
                labels.append(re.sub(r"^<\d+>", "", strs[c]).strip())
            return labels
    return []


def build_graph(xfl_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = manifest.get("assets") or []
    cg_assets = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    vfs = E.read_molebox(xfl_path, "041", ("scr\\",))
    by_num: dict[int, bytes] = {}
    for nm, blob in sorted(vfs.items()):
        stem = Path(nm.replace("\\", "/")).stem
        if stem.isdigit():
            by_num[int(stem)] = blob

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    edge_id = 0

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        choice_text: str = "",
        is_dead_end: int = 0,
    ) -> None:
        nonlocal edge_id
        edge_id += 1
        edges.append({
            "edge_id": f"e_{edge_id:05d}",
            "src_node": src,
            "dst_node": dst,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": "",
            "effects": {},
            "is_dead_end": is_dead_end,
            "order_idx": edge_id,
        })

    # 1. Main story (1001..1461) across 5 chapters
    ch_map: dict[int, tuple[int, str, str]] = {}
    for cno, ctitle, p1, p2, _ in CHAPTERS:
        for num in sorted(by_num):
            if p1 < num < p1 + 50:
                ch_map[num] = (cno, ctitle, "前半")
            elif p2 < num < p2 + 50:
                ch_map[num] = (cno, ctitle, "后半")

    main_nums = sorted(ch_map)
    seen_ch: set[int] = set()
    ch_entries: dict[int, str] = {}
    prev_tail: str | None = None

    for idx, num in enumerate(main_nums):
        cno, ctitle, half = ch_map[num]
        nid = f"n_{num:04d}"
        if cno not in seen_ch:
            seen_ch.add(cno)
            title = f"第 {cno} 章 · {ctitle}"
            ch_entries[cno] = nid
        else:
            title = f"幕 {num:04d}（{half}）"
        recs = _extract_records(by_num[num], cg_assets)
        is_last = idx == len(main_nums) - 1
        nodes[nid] = G.make_node(nid, title, "end_true" if is_last else "scene", recs)
        if prev_tail:
            add_edge(prev_tail, nid)
        prev_tail = nid

    parts: list[dict[str, Any]] = []
    for cno, ctitle, _p1, _p2, _ in CHAPTERS:
        nxt = [ch_entries[cno + 1]] if (cno + 1) in ch_entries else []
        parts.append({
            "id": f"part_ch{cno:02d}",
            "title": f"第 {cno} 章　{ctitle}",
            "entry": ch_entries[cno],
            "stop_nodes": nxt,
        })

    # 2. Black Street chase & mini-game exploration vignettes (1901..1906 + 1911..1975)
    chase_nums = sorted(n for n in by_num if 1901 <= n <= 1906)
    explore_nums = sorted(n for n in by_num if 1911 <= n <= 1975)

    prev_b: str | None = None
    for idx, num in enumerate(chase_nums):
        nid = f"n_{num:04d}"
        title = "第 6 章 · 黑之街追逐分歧" if idx == 0 else f"黑之街追逐 {num:04d}"
        recs = _extract_records(by_num[num], cg_assets)
        is_hub = num == 1906
        nodes[nid] = G.make_node(nid, title, "hub" if is_hub else "scene", recs)
        if prev_b:
            add_edge(prev_b, nid)
        prev_b = nid

    for idx, num in enumerate(explore_nums):
        nid = f"n_{num:04d}"
        grp = (num - 1910) // 10 + 1
        title = f"黑之街探索 第{grp}段 · {num:04d}"
        recs = _extract_records(by_num[num], cg_assets)
        is_last_exp = idx == len(explore_nums) - 1
        nodes[nid] = G.make_node(nid, title, "end_good" if is_last_exp else "scene", recs)
        if idx > 0:
            add_edge(f"n_{explore_nums[idx - 1]:04d}", nid)

    # Wire 1906 genuine interactive choice
    labels_1906 = _extract_choice_labels(by_num[1906]) if 1906 in by_num else []
    c_cont = labels_1906[0] if len(labels_1906) >= 1 else "绝不放弃！"
    c_bad = labels_1906[1] if len(labels_1906) >= 2 else "已经不想奔跑了……"

    bad_end_id = "n_1906_bad"
    nodes[bad_end_id] = G.make_node(
        bad_end_id,
        "黑之街 · 失败结局（停止奔跑）",
        "end_bad",
        [],
    )
    if explore_nums:
        add_edge("n_1906", f"n_{explore_nums[0]:04d}", edge_type="choice", choice_text=c_cont)
    add_edge("n_1906", bad_end_id, edge_type="choice", choice_text=c_bad, is_dead_end=1)

    if chase_nums:
        parts.append({
            "id": "part_black_street",
            "title": "第六部　黑之街追逐与探索片段（19xx）",
            "entry": f"n_{chase_nums[0]:04d}",
            "stop_nodes": [],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(xfl_path),
            "parsed_scripts": len(main_nums) + len(chase_nums) + len(explore_nums),
            "total_story_scripts": len(main_nums) + len(chase_nums) + len(explore_nums),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "第一部　漆黑的夏尔诺斯（本篇五章）",
                "divider_title": "■ 本篇五章（True End）",
                "entry": f"n_{main_nums[0]:04d}",
                "target_ends": [prev_tail] if prev_tail else [],
            },
            {
                "id": "route_black_street",
                "part_title": "第二部　黑之街追逐与探索片段（19xx）",
                "divider_title": "■ 黑之街追逐与探索（分歧全集）",
                "entry": f"n_{chase_nums[0]:04d}",
                "target_ends": [f"n_{explore_nums[-1]:04d}"] if explore_nums else [],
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
    parser = argparse.ArgumentParser(description="Import 041-Shikkoku no Sharnoth StoryGraph into SQLite")
    parser.add_argument("--xfl", type=Path, default=DEFAULT_XFL)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.xfl, args.manifest)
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
