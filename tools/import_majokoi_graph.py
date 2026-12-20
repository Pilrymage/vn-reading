#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 099-Majo Koi Nikki into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads SoftPal `MAJOKOI_CHS/SCRIPT.SRC` + `TEXT.DAT` + `CHS.TBL` + `data.pac!FILE.DAT`
from:
  F:\Galgame\_extract\099-Majo Koi Nikki\魔女恋爱日记\
Fixes all Tier 0 defects (strips 157 NUL `\x00` bytes and any disallowed control
chars, eliminates 14 raw untitled hard pagebreaks), extracts all 7 interactive
`op 0x06` choice menus as real CFG branches, mounts all 83 canonical Event CGs
from `data/cg_assets/099-Majo Koi Nikki/manifest.json` inline, emits `— ✦ —`
scene separators on `BK*` background changes, and marks `end_true`.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import struct
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_pac import (  # noqa: E402
    PacArchive,
    decode_sjis_to_gbk,
    load_chs_table,
    pal_decrypt,
)
from extract_advhd import CLEAN_PAL, SELECT_OPS, parse_text_dat  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "099-Majo Koi Nikki"
BOOK_TITLE = "魔女恋爱日记（魔女こいにっき）"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\099-Majo Koi Nikki\魔女恋爱日记")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_CGBK_PAT = re.compile(
    rb"\x01\x00\x01\x00\x01\x00\x00\x40(.{4})\x1f\x00\x01\x00\x01\x00\x00\x40",
    re.S,
)


def _clean_text(s: str) -> str:
    for pat, rep in CLEAN_PAL:
        s = pat.sub(rep, s)
    s = _CTRL_RE.sub("", s)
    return s.replace("\u3000", " ").strip()


def _cg_group_id(fn: str) -> str | None:
    m = re.match(r"^(ev\d+)", fn.strip().lower())
    return m.group(1) if m else None


def _normalize_bk(fn: str) -> str | None:
    low = fn.strip().lower()
    if not low.startswith("bk") or low in {"bk", "bk_black", "bk_white"}:
        return None
    m = re.match(r"^(bk\d+)", low)
    return m.group(1) if m else low


def _extract_stream(
    game_dir: Path,
    asset_by_group: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract ordered stream of text/choice records plus inline EV/BK events."""
    arc = PacArchive(game_dir / "data.pac")
    fdat = bytes(pal_decrypt(arc.read("FILE.DAT")))
    fcnt = struct.unpack_from("<I", fdat, 12)[0]
    files = {
        idx: fdat[16 + idx * 32 : 16 + (idx + 1) * 32].split(b"\x00")[0].decode("cp932", "replace")
        for idx in range(fcnt)
    }

    chs_dir = game_dir / "MAJOKOI_CHS"
    script = (chs_dir / "SCRIPT.SRC").read_bytes()
    textdat = bytes(pal_decrypt((chs_dir / "TEXT.DAT").read_bytes()))
    chs_table = load_chs_table(game_dir / "CHS.TBL")
    table = parse_text_dat(textdat)

    def dec(raw: bytes) -> str:
        return _clean_text(decode_sjis_to_gbk(raw, chs_table))

    # Collect text/choice events with script offsets
    events: list[tuple[int, str, dict[str, Any]]] = []
    first_text_off: int | None = None
    for i in range(0, len(script) - 8, 4):
        if script[i:i + 4] != b"\x17\x00\x01\x00":
            continue
        lo, hi = struct.unpack_from("<HH", script, i + 4)
        if hi == 2 and lo in SELECT_OPS:
            block = script[i - 24 : i + 8]
            if len(block) < 32:
                continue
            toff = struct.unpack_from("<I", block, 4)[0]
            nraw_bytes = block[12:16]
            noff = None if nraw_bytes == b"\xff\xff\xff\x0f" else struct.unpack("<I", nraw_bytes)[0]
            raw = table.get(toff)
            if raw is None:
                continue
            body = dec(raw)
            if not body:
                continue
            speaker = ""
            if noff is not None and table.get(noff):
                speaker = dec(table[noff])
            if first_text_off is None:
                first_text_off = i
            events.append((
                i,
                "text",
                {"kind": "speech" if speaker else "narration", "speaker": speaker, "text": body},
            ))
        elif hi == 6 and lo == 2:
            block = script[i - 8 : i + 8]
            if len(block) < 16:
                continue
            toff = struct.unpack_from("<I", block, 4)[0]
            raw = table.get(toff)
            if raw is None:
                continue
            body = dec(raw)
            if not body:
                continue
            if first_text_off is None:
                first_text_off = i
            events.append((i, "choice", {"kind": "choice", "speaker": "", "text": body}))

    if first_text_off is None:
        raise RuntimeError("No text records extracted from MAJOKOI_CHS/SCRIPT.SRC")

    # Collect visual EV/BK pushes within the story range
    for m in _CGBK_PAT.finditer(script):
        pos = m.start()
        if pos % 4 != 0 or pos < first_text_off:
            continue
        fid = struct.unpack("<I", m.group(1))[0]
        fn = files.get(fid, "")
        if not fn:
            continue
        gid = _cg_group_id(fn)
        if gid and gid in asset_by_group:
            events.append((pos, "cg", {"asset": asset_by_group[gid]}))
        else:
            bk = _normalize_bk(fn)
            if bk:
                events.append((pos, "bg", {"bg": bk}))

    events.sort(key=lambda x: (x[0], 0 if x[1] in ("bg", "cg") else 1))

    # Attach visual events preceding each text/choice item
    flat_items: list[dict[str, Any]] = []
    pending_vis: list[tuple[str, Any]] = []
    for _, etype, payload in events:
        if etype in ("bg", "cg"):
            pending_vis.append((etype, payload))
        else:
            flat_items.append({
                "rec": payload,
                "vis": pending_vis,
            })
            pending_vis = []
    return flat_items


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if (prev.get("kind") == "section" and prev.get("role") == "scene_sep") or prev.get("kind") == "image":
                continue
            cleaned.append(rec)
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
        else:
            cleaned.append(rec)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _slice_to_records(
    items: list[dict[str, Any]],
    scene_title: str,
    vis_state: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    prev_bg = vis_state.get("prev_bg")
    prev_cg = vis_state.get("prev_cg")
    lines_since_sep = int(vis_state.get("lines_since_sep") or 0)

    for it in items:
        for etype, payload in it["vis"]:
            if etype == "bg":
                bg = payload["bg"]
                prev_cg = None
                if prev_bg is not None and bg != prev_bg and lines_since_sep >= 4:
                    raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                    lines_since_sep = 0
                prev_bg = bg
            elif etype == "cg":
                asset = payload["asset"]
                aid = asset["asset_id"]
                if aid != prev_cg:
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": aid,
                        "caption": f"{scene_title} · 事件插画（{aid}）",
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = aid
                    lines_since_sep = 0

        rec = it["rec"]
        if rec["kind"] != "choice":
            raw_recs.append(dict(rec))
            lines_since_sep += 1

    vis_state["prev_bg"] = prev_bg
    vis_state["prev_cg"] = prev_cg
    vis_state["lines_since_sep"] = lines_since_sep
    return _sanitize_records(raw_recs)


def build_graph(game_dir: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_by_group = {
        str(a["group_id"]).lower(): a for a in assets if not a.get("is_cover")
    }

    flat_items = _extract_stream(game_dir, asset_by_group)
    n_total = len(flat_items)

    # Locate the 7 choice clusters in flat_items
    c_idxs = [i for i, it in enumerate(flat_items) if it["rec"]["kind"] == "choice"]
    menus: list[tuple[int, int, list[str]]] = []
    for i in c_idxs:
        if menus and i == menus[-1][1] + 1:
            s0, _, opts = menus[-1]
            opts.append(flat_items[i]["rec"]["text"])
            menus[-1] = (s0, i, opts)
        else:
            menus.append((i, i, [flat_items[i]["rec"]["text"]]))
    if len(menus) != 7:
        raise RuntimeError(f"Expected 7 choice menus in 099, found {len(menus)}")

    # Verified heroine-block cuts (matching build_majokoi_tree.py + exact choice boundaries)
    m0_s, m0_e, m0_opts = menus[0]  # 5869..5872: 梢老师 / 栗原 / 柏原 / 卡尔博纳拉
    m1_s, m1_e, m1_opts = menus[1]  # 9471..9472: 「请就这样前进着」 / 「想起她来吧」
    m2_s, m2_e, m2_opts = menus[2]  # 10743..10745: 柏原 / 周防 / 昆仑
    m3_s, m3_e, m3_opts = menus[3]  # 14048..14049: 「就这样继续前行」 / 「我想起来了」
    m4_s, m4_e, m4_opts = menus[4]  # 21335..21336: 是喜欢射在脸上吗。 / 还是说喜欢射在嘴里。
    m5_s, m5_e, m5_opts = menus[5]  # 34030..34031: 「继续前进」 / 「回想起来」
    m6_s, m6_e, m6_opts = menus[6]  # 37174..37175: 「继续前进」 / 「想起来」

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    edge_orders: dict[str, int] = {}
    vis_state: dict[str, Any] = {"prev_bg": None, "prev_cg": None, "lines_since_sep": 0}

    def add_node(nid: str, title: str, lo: int, hi: int, ntype: str = "scene") -> None:
        recs = _slice_to_records(flat_items[lo:hi], title, vis_state)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": "……"}]
        nodes.append({"node_id": nid, "title": title, "node_type": ntype, "records": recs})

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "flow",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
    ) -> None:
        idx = edge_orders.get(src, 0)
        edge_orders[src] = idx + 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": idx,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": 0,
        })

    # Prologue (0..4000)
    add_node("n_prologue", "序章 · 魔女恋爱日记", 0, 4000)

    # Ch.1 School Common (4000..m2_e+1..12000)
    add_node("n_ch1_start", "第 1 章 · 碧方学园的日常", 4000, m0_s)
    # Split 5873..9471 across the 4 MAP episodes (verified speaker windows)
    add_node("n_ch1_kozue", "第 1 章 · MAP：南乃梢老师", m0_e + 1, 6873)
    add_node("n_ch1_kurihara", "第 1 章 · MAP：栗原", 6873, 7623)
    add_node("n_ch1_kashiwabara", "第 1 章 · MAP：柏原美衣", 7623, 8623)
    add_node("n_ch1_carbo", "第 1 章 · MAP：卡尔博纳拉与昆仑", 8623, m1_s)
    add_node("n_ch1_recall_1", "第 1 章 · 樱花下的追忆", m1_e + 1, m2_s)
    # Split 10746..12000 across 4/20 MAP episodes
    add_node("n_ch1_m2_kashiwa", "第 1 章 · 4/20 MAP：柏原与泳池", m2_e + 1, 11146)
    add_node("n_ch1_m2_suou", "第 1 章 · 4/20 MAP：周防圣", 11146, 11546)
    add_node("n_ch1_m2_konron", "第 1 章 · 4/20 MAP：昆仑与时计坂", 11546, 12000)

    # Ch.2-3 Alice I & II (12000..21335)
    add_node("n_ch2_alice1", "第 2 章 · 爱丽丝篇（上）", 12000, m3_s)
    add_node("n_ch2_alice1_post", "第 2 章 · 钟楼与回忆", m3_e + 1, 16000)
    add_node("n_ch3_alice2", "第 3 章 · 爱丽丝篇（下）", 16000, m4_s)

    # Ch.4 Hijiri (21337..28000)
    add_node("n_ch4_h_face", "第 4 章 · 爱丽丝余韵与圣篇序幕", m4_e + 1, 21450)
    add_node("n_ch4_hijiri", "第 4 章 · 周防圣篇", 21450, 28000)

    # Ch.5 Kanon & Jabberwock (28000..30000)
    add_node("n_ch5_kanon", "第 5 章 · 时计坂歌音与杰伯沃基", 28000, 30000)

    # Ch.6 Mii (30000..34030)
    add_node("n_ch6_mii", "第 6 章 · 柏原美衣篇", 30000, m5_s)

    # Ch.7 Konron (34032..37174)
    add_node("n_ch7_konron", "第 7 章 · 昆仑篇", m5_e + 1, m6_s)

    # Ch.8 Kozue (37176..39000)
    add_node("n_ch8_kozue", "第 8 章 · 南乃梢篇", m6_e + 1, 39000)

    # Epilogue / True End (39000..n_total)
    add_node("n_epilogue", "终章 · 魔女恋爱日记（TRUE END）", 39000, n_total, ntype="end_true")

    # Edges
    add_edge("n_prologue", "n_ch1_start")

    # Menu 0: 4/14 School MAP
    add_edge("n_ch1_start", "n_ch1_kozue", edge_type="choice", choice_text=m0_opts[0])
    add_edge("n_ch1_start", "n_ch1_kurihara", edge_type="choice", choice_text=m0_opts[1])
    add_edge("n_ch1_start", "n_ch1_kashiwabara", edge_type="choice", choice_text=m0_opts[2])
    add_edge("n_ch1_start", "n_ch1_carbo", edge_type="choice", choice_text=m0_opts[3])
    add_edge("n_ch1_kozue", "n_ch1_kurihara")
    add_edge("n_ch1_kurihara", "n_ch1_kashiwabara")
    add_edge("n_ch1_kashiwabara", "n_ch1_carbo")

    # Menu 1: 前进 / 想起她来吧
    add_edge("n_ch1_carbo", "n_ch1_recall_1", edge_type="choice", choice_text=m1_opts[0])
    add_edge("n_ch1_carbo", "n_ch1_recall_1", edge_type="choice", choice_text=m1_opts[1], effects={"记忆碎片": "+1"})

    # Menu 2: 4/20 School MAP
    add_edge("n_ch1_recall_1", "n_ch1_m2_kashiwa", edge_type="choice", choice_text=m2_opts[0])
    add_edge("n_ch1_recall_1", "n_ch1_m2_suou", edge_type="choice", choice_text=m2_opts[1])
    add_edge("n_ch1_recall_1", "n_ch1_m2_konron", edge_type="choice", choice_text=m2_opts[2])
    add_edge("n_ch1_m2_kashiwa", "n_ch1_m2_suou")
    add_edge("n_ch1_m2_suou", "n_ch1_m2_konron")
    add_edge("n_ch1_m2_konron", "n_ch2_alice1")

    # Menu 3
    add_edge("n_ch2_alice1", "n_ch2_alice1_post", edge_type="choice", choice_text=m3_opts[0])
    add_edge("n_ch2_alice1", "n_ch2_alice1_post", edge_type="choice", choice_text=m3_opts[1], effects={"记忆碎片": "+1"})
    add_edge("n_ch2_alice1_post", "n_ch3_alice2")

    # Menu 4
    add_edge("n_ch3_alice2", "n_ch4_h_face", edge_type="choice", choice_text=m4_opts[0])
    add_edge("n_ch3_alice2", "n_ch4_h_face", edge_type="choice", choice_text=m4_opts[1])
    add_edge("n_ch4_h_face", "n_ch4_hijiri")
    add_edge("n_ch4_hijiri", "n_ch5_kanon")
    add_edge("n_ch5_kanon", "n_ch6_mii")

    # Menu 5
    add_edge("n_ch6_mii", "n_ch7_konron", edge_type="choice", choice_text=m5_opts[0])
    add_edge("n_ch6_mii", "n_ch7_konron", edge_type="choice", choice_text=m5_opts[1], effects={"记忆碎片": "+1"})

    # Menu 6
    add_edge("n_ch7_konron", "n_ch8_kozue", edge_type="choice", choice_text=m6_opts[0])
    add_edge("n_ch7_konron", "n_ch8_kozue", edge_type="choice", choice_text=m6_opts[1], effects={"记忆碎片": "+1"})
    add_edge("n_ch8_kozue", "n_epilogue")

    # Update asset captions from inline occurrences
    used_captions: dict[str, str] = {}
    for n in nodes:
        for r in n["records"]:
            if r.get("kind") == "image":
                used_captions.setdefault(r["asset_id"], r.get("caption") or "")
    for a in assets:
        aid = str(a.get("asset_id") or "").lower()
        if not a.get("is_cover") and aid in used_captions and used_captions[aid]:
            a["caption"] = used_captions[aid]

    config = {
        "long_fork_chars": 100000,
        "parts": [
            {"id": "part_prologue", "title": "第1部　序章", "entry": "n_prologue", "stop_nodes": ["n_ch1_start"]},
            {"id": "part_ch1", "title": "第2部　学园共通", "entry": "n_ch1_start", "stop_nodes": ["n_ch2_alice1"]},
            {"id": "part_ch2", "title": "第3部　爱丽丝编", "entry": "n_ch2_alice1", "stop_nodes": ["n_ch4_h_face"]},
            {"id": "part_ch4", "title": "第4部　周防圣编", "entry": "n_ch4_h_face", "stop_nodes": ["n_ch5_kanon"]},
            {"id": "part_ch5", "title": "第5部　歌音与杰伯沃基", "entry": "n_ch5_kanon", "stop_nodes": ["n_ch6_mii"]},
            {"id": "part_ch6", "title": "第6部　柏原美衣编", "entry": "n_ch6_mii", "stop_nodes": ["n_ch7_konron"]},
            {"id": "part_ch7", "title": "第7部　昆仑编", "entry": "n_ch7_konron", "stop_nodes": ["n_ch8_kozue"]},
            {"id": "part_ch8", "title": "第8部　南乃梢编", "entry": "n_ch8_kozue", "stop_nodes": ["n_epilogue"]},
            {"id": "part_epilogue", "title": "第9部　终章（TRUE END）", "entry": "n_epilogue", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_true",
                "part_title": "第一部　魔女恋爱日记（全篇攻略路线）",
                "divider_title": "■ 魔女恋爱日记 · True End",
                "entry": "n_prologue",
                "target_ends": ["n_epilogue"],
            }
        ],
        "import_meta": {
            "parsed_scripts": 1,
            "total_story_scripts": 1,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "source": "MAJOKOI_CHS/SCRIPT.SRC+TEXT.DAT + CHS.TBL",
        },
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "softpal",
        "entry_node": "n_prologue",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def write_db(graph: dict[str, Any], db_path: Path) -> None:
    for attempt in range(12):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(
                book_id=graph["book_id"],
                title=graph["title"],
                engine=graph["engine"],
                entry_node=graph["entry_node"],
                config=graph["config"],
                nodes=graph["nodes"],
                edges=graph["edges"],
                assets=graph["assets"],
            )
            return
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < 11:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 099-Majo Koi Nikki into StoryGraphDB (Tier 2)")
    ap.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    graph = build_graph(args.game_dir, args.manifest)
    total_chars = sum(
        len(r["text"])
        for n in graph["nodes"]
        for r in n["records"]
        if r.get("kind") in {"speech", "narration", "choice", "text"}
    )
    seps = sum(
        1
        for n in graph["nodes"]
        for r in n["records"]
        if r.get("kind") == "section" and r.get("role") == "scene_sep"
    )
    imgs = sum(1 for n in graph["nodes"] for r in n["records"] if r.get("kind") == "image")
    print(
        f"{BOOK_ID}: nodes={len(graph['nodes'])}, edges={len(graph['edges'])}, "
        f"chars={total_chars:,}, scene_seps={seps}, inline_cgs={imgs}, assets={len(graph['assets'])}"
    )
    if not args.dry_run:
        write_db(graph, args.db)
        print(f"Wrote {BOOK_ID} to {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
