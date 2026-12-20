#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 031-Leyline into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads SoftPal `data.pac` (`SCRIPT.SRC`, `TEXT.DAT`, `FILE.DAT`) from:
  F:\Galgame\_extract\031-Leyline\時計仕掛けのレイライン-黄昏時の境界線-\data.pac
Uses the embedded `S01..S05` scene table in `TEXT.DAT`, extracts all 64
interactive `op 0x06` choice menus (140 choice items), splits the post-S05 tail
into Ushio finale (`12546..14540`), Neko Route (`14541..17374`, `end_good`),
and Tsubaki Route (`17375..19642`, `end_true`), mounts inline Event CGs (`EV`
and `SD`) matching `data/cg_assets/031-Leyline/manifest.json`, and emits
`— ✦ —` scene separators on `BK*` background changes.
"""
from __future__ import annotations

import argparse
import bisect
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

from build_leyline_tree import scene_table  # noqa: E402
from engine_pac import PacArchive, pal_decrypt  # noqa: E402
from extract_advhd import CLEAN_PAL, SELECT_OPS, parse_text_dat  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "031-Leyline"
BOOK_TITLE = "時計仕掛けのレイライン －黄昏時の境界線－"
DEFAULT_GAME_DIR = Path(
    r"F:\Galgame\_extract\031-Leyline\時計仕掛けのレイライン-黄昏時の境界線-"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_CGBK_PAT1 = re.compile(
    rb"\x01\x00\x01\x00\x01\x00\x00\x40(.{4})\x1f\x00\x01\x00\x01\x00\x00\x40",
    re.S,
)
_CGBK_PAT2 = re.compile(
    rb"\x1f\x00\x01\x00(.{4})\x17\x00\x01\x00\x0d\x00\x12\x00",
    re.S,
)

CHAPTER_NUM = {
    "S01": 1,
    "S02": 2,
    "S03": 3,
    "S04": 4,
    "S05": 5,
}


def _clean_text(s: str) -> str:
    for pat, rep in CLEAN_PAL:
        s = pat.sub(rep, s)
    s = _CTRL_RE.sub("", s)
    return s.replace("\u3000", " ").strip()


def _dec_cp932(raw: bytes) -> str:
    for enc in ("cp932", "gbk"):
        try:
            return _clean_text(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return _clean_text(raw.decode("cp932", "replace"))


def _cg_group_id(fn: str) -> str | None:
    m = re.match(r"^((?:ev|sd)\d+)", fn.strip().lower())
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
) -> tuple[list[dict[str, Any]], list[tuple[int, str, str, str, str]]]:
    arc = PacArchive(game_dir / "data.pac")
    script = arc.read("SCRIPT.SRC")
    textdat = bytes(pal_decrypt(arc.read("TEXT.DAT")))
    fdat = bytes(pal_decrypt(arc.read("FILE.DAT")))
    fcnt = struct.unpack_from("<I", fdat, 12)[0]
    files = {
        idx: fdat[16 + idx * 32 : 16 + (idx + 1) * 32].split(b"\x00")[0].decode("cp932", "replace")
        for idx in range(fcnt)
    }

    table = parse_text_dat(textdat)
    scenes = scene_table(table)
    scene_ids = [s[0] for s in scenes]
    last_scene_off = scenes[-1][0]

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
            body = _dec_cp932(raw)
            if not body:
                continue
            speaker = ""
            if noff is not None and table.get(noff):
                speaker = _dec_cp932(table[noff])
            if first_text_off is None:
                first_text_off = i
            sid = -1 if toff > last_scene_off else (bisect.bisect_right(scene_ids, toff) - 1)
            events.append((
                i,
                "text",
                {"kind": "speech" if speaker else "narration", "speaker": speaker, "text": body, "sid": sid},
            ))
        elif hi == 6 and lo == 2:
            block = script[i - 8 : i + 8]
            if len(block) < 16:
                continue
            toff = struct.unpack_from("<I", block, 4)[0]
            raw = table.get(toff)
            if raw is None:
                continue
            body = _dec_cp932(raw)
            if not body:
                continue
            if first_text_off is None:
                first_text_off = i
            sid = -1 if toff > last_scene_off else (bisect.bisect_right(scene_ids, toff) - 1)
            events.append((
                i,
                "choice",
                {"kind": "choice", "speaker": "", "text": body, "sid": sid},
            ))

    if first_text_off is None:
        raise RuntimeError("No text records extracted from 031 SCRIPT.SRC")

    # Visual EV/SD/BK pushes
    seen_vis_pos: set[int] = set()
    for pat in (_CGBK_PAT1, _CGBK_PAT2):
        for m in pat.finditer(script):
            pos = m.start()
            if pos % 4 != 0 or pos < first_text_off or pos in seen_vis_pos:
                continue
            seen_vis_pos.add(pos)
            fid = struct.unpack("<I", m.group(1))[0]
            fn = files.get(fid, "")
            if not fn:
                continue
            gid = _cg_group_id(fn)
            if gid and gid in asset_by_group:
                events.append((pos, "cg", {"asset": asset_by_group[gid]}))
            elif pat is _CGBK_PAT1:
                bk = _normalize_bk(fn)
                if bk:
                    events.append((pos, "bg", {"bg": bk}))

    events.sort(key=lambda x: (x[0], 0 if x[1] in ("bg", "cg") else 1))

    flat_items: list[dict[str, Any]] = []
    pending_vis: list[tuple[str, Any]] = []
    for _, etype, payload in events:
        if etype in ("bg", "cg"):
            pending_vis.append((etype, payload))
        else:
            flat_items.append({
                "rec": {"kind": payload["kind"], "speaker": payload["speaker"], "text": payload["text"]},
                "sid": payload["sid"],
                "vis": pending_vis,
            })
            pending_vis = []
    return flat_items, scenes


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
                        "caption": f"{scene_title} · {aid}",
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

    flat_items, scenes = _extract_stream(game_dir, asset_by_group)
    n_total = len(flat_items)

    # Identify choice clusters in flat_items
    c_idxs = [i for i, it in enumerate(flat_items) if it["rec"]["kind"] == "choice"]
    menus: list[tuple[int, int, list[str]]] = []
    for i in c_idxs:
        if menus and i == menus[-1][1] + 1:
            s0, _, opts = menus[-1]
            opts.append(flat_items[i]["rec"]["text"])
            menus[-1] = (s0, i, opts)
        else:
            menus.append((i, i, [flat_items[i]["rec"]["text"]]))

    # Find chapter transitions and split at choice menus + chapter boundaries + route splits
    tail_start = next(i for i, it in enumerate(flat_items) if it["sid"] < 0)
    neko_start = 14541
    tsubaki_start = 17375

    def chapter_of(idx: int) -> tuple[str, str]:
        if idx >= tsubaki_start:
            return ("R_TSU", "第 7 章 · 鍔姫ルート")
        if idx >= neko_start:
            return ("R_NEK", "第 6 章 · 眠子ルート")
        if idx >= tail_start:
            return ("S05T", "第 5 章 · 憂緒篇（終盤）")
        sid = flat_items[idx]["sid"]
        _, s, bb, zz, stitle = scenes[sid]
        cnum = CHAPTER_NUM[s]
        if s == "S01" and bb == "00" and zz == "00":
            return ("S01", "序章 · プロローグ")
        st = stitle or f"{s}_{bb}_{zz}"
        return (s, f"第 {cnum} 章 · {st}")

    # Build linear segments between choice menus, chapter changes, and route splits
    menu_by_start = {m[0]: m for m in menus}
    cut_points = {0, tail_start, neko_start, tsubaki_start, n_total}
    for m0, m1, _ in menus:
        cut_points.add(m0)
        cut_points.add(m1 + 1)
    # Also add chapter boundaries S01..S05
    prev_ch = None
    for i in range(tail_start):
        s = scenes[flat_items[i]["sid"]][1]
        if prev_ch is not None and s != prev_ch:
            cut_points.add(i)
        prev_ch = s

    sorted_cuts = sorted(cut_points)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    edge_orders: dict[str, int] = {}
    vis_state: dict[str, Any] = {"prev_bg": None, "prev_cg": None, "lines_since_sep": 0}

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

    # Group contiguous non-choice spans into nodes; record outgoing menu if segment ends at a menu
    seg_nodes: list[dict[str, Any]] = []
    idx = 0
    node_seq = 0
    while idx < len(sorted_cuts) - 1:
        a, b = sorted_cuts[idx], sorted_cuts[idx + 1]
        if a in menu_by_start:
            idx += 1
            continue
        # Check if immediately followed by a choice menu
        menu_opts: list[str] | None = None
        if b in menu_by_start:
            _, _, menu_opts = menu_by_start[b]

        ch_key, title = chapter_of(a)
        # Disambiguate prologue title vs S01
        if a == 0:
            title = "序章 · プロローグ"
        node_seq += 1
        nid = f"n_{node_seq:03d}_{ch_key.lower()}"
        ntype = "scene"
        if a == neko_start:
            title = "第 6 章 · 眠子ルート（END）"
            ntype = "end_good"
        elif a == tsubaki_start:
            title = "第 7 章 · 鍔姫ルート（TRUE END）"
            ntype = "end_true"

        recs = _slice_to_records(flat_items[a:b], title, vis_state)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": "……"}]
        nobj = {"node_id": nid, "title": title, "node_type": ntype, "records": recs}
        nodes.append(nobj)
        seg_nodes.append({
            "nid": nid,
            "a": a,
            "b": b,
            "ch_key": ch_key,
            "menu_opts": menu_opts,
        })
        idx += 1

    # Wire edges across segments, branching cleanly at tail_end -> Neko vs Tsubaki
    ushio_last = next(i for i, s in enumerate(seg_nodes) if s["a"] < neko_start and s["b"] >= neko_start)
    neko_idx = next(i for i, s in enumerate(seg_nodes) if s["a"] == neko_start)
    tsubaki_idx = next(i for i, s in enumerate(seg_nodes) if s["a"] == tsubaki_start)

    for i in range(len(seg_nodes) - 1):
        cur = seg_nodes[i]
        if i == ushio_last:
            add_edge(
                cur["nid"],
                seg_nodes[neko_idx]["nid"],
                edge_type="cond",
                condition="若眠子ルート選択 ≥ 1",
            )
            add_edge(
                cur["nid"],
                seg_nodes[tsubaki_idx]["nid"],
                edge_type="cond",
                condition="否则",
            )
            continue
        if i == neko_idx:
            # end_good terminal for Neko route
            continue
        nxt = seg_nodes[i + 1]
        if cur["menu_opts"]:
            for opt in cur["menu_opts"]:
                eff = {"眠子ルート選択": "+1"} if opt == "憂緒ちゃんにキスしたい" else {}
                add_edge(cur["nid"], nxt["nid"], edge_type="choice", choice_text=opt, effects=eff)
        else:
            add_edge(cur["nid"], nxt["nid"])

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

    # Build parts & walkthrough_routes
    first_of_ch: dict[str, str] = {}
    for s in seg_nodes:
        first_of_ch.setdefault(s["ch_key"], s["nid"])

    parts = [
        {"id": "part_s01", "title": "第一部　第一話", "entry": first_of_ch["S01"], "stop_nodes": [first_of_ch["S02"]]},
        {"id": "part_s02", "title": "第二部　第二話", "entry": first_of_ch["S02"], "stop_nodes": [first_of_ch["S03"]]},
        {"id": "part_s03", "title": "第三部　第三話", "entry": first_of_ch["S03"], "stop_nodes": [first_of_ch["S04"]]},
        {"id": "part_s04", "title": "第四部　第四話", "entry": first_of_ch["S04"], "stop_nodes": [first_of_ch["S05"]]},
        {"id": "part_s05", "title": "第五部　第五話（憂緒篇）", "entry": first_of_ch["S05"], "stop_nodes": [first_of_ch["R_NEK"], first_of_ch["R_TSU"]]},
        {"id": "part_neko", "title": "第六部　眠子ルート", "entry": first_of_ch["R_NEK"], "stop_nodes": []},
        {"id": "part_tsubaki", "title": "第七部　鍔姫ルート", "entry": first_of_ch["R_TSU"], "stop_nodes": []},
    ]

    walkthrough_routes = [
        {
            "id": "route_neko",
            "part_title": "第一部　本編＆眠子ルート",
            "divider_title": "■ 本編（第一話～第五話）＆ 眠子ルート",
            "entry": first_of_ch["R_NEK"],
            "target_ends": [first_of_ch["R_NEK"]],
            "clear_effects": {"眠子ルート通关": 1},
        },
        {
            "id": "route_tsubaki",
            "part_title": "第二部　鍔姫ルート（True End）",
            "divider_title": "■ 鍔姫ルート（True End）",
            "entry": first_of_ch["R_TSU"],
            "target_ends": [first_of_ch["R_TSU"]],
            "clear_effects": {"鍔姫ルート通关": 1},
        },
    ]

    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": walkthrough_routes,
        "import_meta": {
            "parsed_scripts": 1,
            "total_story_scripts": 1,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "source": "data.pac!SCRIPT.SRC+TEXT.DAT+FILE.DAT",
        },
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "softpal",
        "entry_node": seg_nodes[0]["nid"],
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
    ap = argparse.ArgumentParser(description="Import 031-Leyline into StoryGraphDB (Tier 2)")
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
