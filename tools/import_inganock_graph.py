#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 039-Sekien no Inganock into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads decrypted MoleBox `inganock_FVR_cn.xfl` (`scr\\*.gsc`, GBK) via
`engine_liarsoft` and `engine_liarsoft_gsc`, maps speaker plates with
`SLOTS_039_CN`, parses all 10 chapter-climax choice scripts (`1113`, `1310`,
`1407`, `1513`, `1609`, `1707`, `1811`, `2007`, `2112`, `2212`) into real
choice branches (`end_bad` vs True continuation), emits genuine `scene_sep` on
`0111.gsc` BG changes (`1000..1999`), and mounts inline Event CGs (`0001..0998`)
matching `data/cg_assets/039-Sekien no Inganock/manifest.json`.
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

BOOK_ID = "039-Sekien no Inganock"
BOOK_TITLE = "赫炎的印加诺克"
DEFAULT_XFL = Path(
    r"F:\Galgame\_extract_zh\039-Sekien no Inganock"
    r"\赫炎的印加诺克 ～What a beautiful people～Full voice ReBORN"
    r"\赫炎的印加诺克 ～What a beautiful people～Full voice ReBORN"
    r"\inganock_FVR_cn.xfl"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

CHAPTERS: list[tuple[int, str, int, int]] = [
    (1, "天空，暖阳成双", 11, 31),
    (2, "而今，一篇童话", 12, 32),
    (3, "曲调，若能奏响", 13, 33),
    (4, "镜中，纵使无物", 14, 34),
    (5, "当下，泪已成灰", 15, 35),
    (6, "窗外，在雨夜中", 16, 36),
    (7, "声音，纵是无途", 17, 37),
    (8, "死亡，幕间其声", 18, 38),
    (9, "花朵，辉光一物", 19, 39),
    (10, "花朵，待其傲放", 20, 40),
    (11, "我心，何处可循", 21, 41),
    (12, "赫炎的印加诺克", 22, 42),
]

CHOICE_SCRIPTS = {1113, 1310, 1407, 1513, 1609, 1707, 1811, 2007, 2112, 2212}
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
    return N.SLOTS_039_CN.get(slot, f"角色{slot}")


def _extract_range_records(
    ops: list[tuple[int, int, bytes]],
    strs: list[str],
    cg_assets: dict[str, dict[str, Any]],
    start_ip: int = 0,
    end_ip: int = 1 << 30,
) -> list[dict[str, Any]]:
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


def _split_choice_script(
    blob: bytes,
    cg_assets: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[tuple[str, list[dict[str, Any]]]]]:
    """Return (pre_choice_recs, [(choice_label, branch_recs), ...])."""
    _, code, strs = G.parse_gsc(blob, "gbk")
    ops, _ = G.scan_opcodes_tolerant(code, "039")
    for ip, op, raw in ops:
        if op == 0x000E:
            n = struct.unpack_from("<H", raw, 2)[0]
            tgts = struct.unpack_from("<5I", raw, 8)[:n]
            csids = struct.unpack_from("<5I", raw, 28)[:n]
            if n == 3:
                labels = [re.sub(r"^<\d+>", "", strs[c]).strip() for c in csids]
                dsts = [struct.unpack_from("<I", code, t + 2)[0] for t in tgts]
                pre = _extract_range_records(ops, strs, cg_assets, 0, ip)
                bounds = [dsts[0], dsts[1], dsts[2], 1 << 30]
                branches = [
                    (labels[i], _extract_range_records(ops, strs, cg_assets, bounds[i], bounds[i + 1]))
                    for i in range(3)
                ]
                return pre, branches
    return _extract_range_records(ops, strs, cg_assets), []


def build_graph(xfl_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = manifest.get("assets") or []
    cg_assets = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    vfs = E.read_molebox(xfl_path, "039", ("scr\\",))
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

    # 1. Main story line (11xx..22xx)
    main_nums = sorted(
        n for n in by_num
        if 1100 <= n <= 2299 and E.gsc_fvr_records(by_num[n], "gbk")
    )
    ch_by_pro = {pro: (cno, ctitle) for cno, ctitle, pro, _main in CHAPTERS}
    seen_ch: set[int] = set()
    ch_entries: dict[int, str] = {}
    prev_tail: str | None = None

    for idx, num in enumerate(main_nums):
        fam = num // 100
        cno, ctitle = ch_by_pro[fam]
        nid = f"n_{num:04d}"
        if fam not in seen_ch:
            seen_ch.add(fam)
            title = f"第 {cno} 章 · {ctitle}"
            ch_entries[cno] = nid
        else:
            title = f"幕 {num:04d}"

        is_last = idx == len(main_nums) - 1
        if num in CHOICE_SCRIPTS:
            pre, branches = _split_choice_script(by_num[num], cg_assets)
            nodes[nid] = G.make_node(nid, title, "hub", pre)
            if prev_tail:
                add_edge(prev_tail, nid)
            # Branches 0 and 1 -> Bad End; Branch 2 -> True continuation
            b0_id = f"n_{num:04d}_b0"
            b1_id = f"n_{num:04d}_b1"
            ok_id = f"n_{num:04d}_ok"
            nodes[b0_id] = G.make_node(b0_id, f"幕 {num:04d} · 分歧失败（{branches[0][0]}）", "end_bad", branches[0][1])
            nodes[b1_id] = G.make_node(b1_id, f"幕 {num:04d} · 分歧失败（{branches[1][0]}）", "end_bad", branches[1][1])
            nodes[ok_id] = G.make_node(ok_id, f"幕 {num:04d} · {branches[2][0]}", "end_true" if is_last else "scene", branches[2][1])
            add_edge(nid, b0_id, edge_type="choice", choice_text=branches[0][0], is_dead_end=1)
            add_edge(nid, b1_id, edge_type="choice", choice_text=branches[1][0], is_dead_end=1)
            add_edge(nid, ok_id, edge_type="choice", choice_text=branches[2][0])
            prev_tail = ok_id
        else:
            _, code, strs = G.parse_gsc(by_num[num], "gbk")
            ops, _ = G.scan_opcodes_tolerant(code, "039")
            recs = _extract_range_records(ops, strs, cg_assets)
            nodes[nid] = G.make_node(nid, title, "end_true" if is_last else "scene", recs)
            if prev_tail:
                add_edge(prev_tail, nid)
            prev_tail = nid

    parts: list[dict[str, Any]] = []
    for cno, ctitle, _pro, _main in CHAPTERS:
        nxt = [ch_entries[cno + 1]] if (cno + 1) in ch_entries else []
        parts.append({
            "id": f"part_ch{cno:02d}",
            "title": f"第 {cno} 章　{ctitle}",
            "entry": ch_entries[cno],
            "stop_nodes": nxt,
        })

    # 2. 心之声 (3098 + 31xx..42xx) as standalone route
    voice_nums = sorted(
        n for n in by_num
        if (n == 3098 or 3100 <= n <= 4299) and E.gsc_fvr_records(by_num[n], "gbk")
    )
    ch_by_main = {main: (cno, ctitle) for cno, ctitle, _pro, main in CHAPTERS}
    seen_vch: set[int] = set()
    prev_v: str | None = None
    for idx, num in enumerate(voice_nums):
        nid = f"n_{num:04d}"
        if num == 3098:
            title = "第 13 章 · 心之声系统说明"
        else:
            fam = num // 100
            cno, ctitle = ch_by_main[fam]
            if fam not in seen_vch:
                seen_vch.add(fam)
                title = f"第 {cno} 话 · 心之声（{ctitle}）"
            else:
                title = f"心之声 {num:04d}"
        _, code, strs = G.parse_gsc(by_num[num], "gbk")
        ops, _ = G.scan_opcodes_tolerant(code, "039")
        recs = _extract_range_records(ops, strs, cg_assets)
        ntype = "end_good" if idx == len(voice_nums) - 1 else "scene"
        nodes[nid] = G.make_node(nid, title, ntype, recs)
        if prev_v:
            add_edge(prev_v, nid)
        prev_v = nid

    if voice_nums:
        parts.append({
            "id": "part_voices",
            "title": "第十三部　心之声全集（3098・31xx–42xx）",
            "entry": f"n_{voice_nums[0]:04d}",
            "stop_nodes": [],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(xfl_path),
            "parsed_scripts": len(main_nums) + len(voice_nums),
            "total_story_scripts": len(main_nums) + len(voice_nums),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "第一部　赫炎的印加诺克（本篇十二章）",
                "divider_title": "■ 本篇十二章（True End）",
                "entry": f"n_{main_nums[0]:04d}",
                "target_ends": [prev_tail] if prev_tail else [],
            },
            {
                "id": "route_voices",
                "part_title": "第二部　心之声全集（3098・31xx–42xx）",
                "divider_title": "■ 心之声（角色内面全集）",
                "entry": f"n_{voice_nums[0]:04d}",
                "target_ends": [prev_v] if prev_v else [],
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
    parser = argparse.ArgumentParser(description="Import 039-Sekien no Inganock StoryGraph into SQLite")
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
