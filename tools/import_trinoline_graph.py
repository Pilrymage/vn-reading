#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 088-Trinoline (Simplified Chinese v2.0) into StoryGraphDB (Tier 2).

Reads `cnscr.paz` + `cnname.acr`, inlines `#include *H.sc` at exact positions,
builds the genuine CFG with K09 (BC_CLEAR gate -> Sara True End choice) and
K55 (Shirone / Yuuri route choice), mounts inline Event CGs from
`data/cg_assets/088-Trinoline/manifest.json`, and inserts `— ✦ —` scene_sep.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from Crypto.Cipher import Blowfish as _CBlowfish

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_paz as _EP  # noqa: E402
from engine_paz import PazArchive, load_keys  # noqa: E402
from extract_trinoline_cg import base_group_id, subgroup_id  # noqa: E402
from extract_trinoline_zh import clean_body_lines, clean_speaker, load_name_map  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402


def _swap4(b: bytes) -> bytes:
    ba = bytearray(b)
    ba[0::4], ba[1::4], ba[2::4], ba[3::4] = b[3::4], b[2::4], b[1::4], b[0::4]
    return bytes(ba)


class _FastBlowfish:
    def __init__(self, key: bytes):
        self._c = _CBlowfish.new(key, _CBlowfish.MODE_ECB)

    def decrypt(self, data: bytes) -> bytes:
        n = len(data) - (len(data) % 8)
        if n == 0:
            return data
        out = _swap4(self._c.decrypt(_swap4(data[:n])))
        return out + data[n:] if n < len(data) else out


_EP.Blowfish = _FastBlowfish

BOOK_ID = "088-Trinoline"
BOOK_TITLE = "TRINOLINE"
DEFAULT_ZH_DIR = Path(r"F:\Galgame\_extract_zh\088-Trinoline\Trinoline v2.0")
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_TAG_PREFIX_RE = re.compile(r"^\[[^\]]+\]")

COMMON_1 = [
    "K00", "K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08", "K09_PRE", "K09"
]
COMMON_2 = [
    "K10", "K11", "K12", "K13", "K14", "K15", "K16",
    "K51", "K52", "K53", "K54", "K55_PRE"
]
SARA_ROUTE = [
    "K09_2", "A00", "A01", "A02", "A03", "A04", "A05", "A06", "A07",
    "A08", "A09", "A10", "A11", "A12", "A13", "A13_2", "A14",
    "A15", "A16_1", "A16_2", "A17"
]
SHIRONE_ROUTE = [
    "K55_B", "B00", "B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08",
    "B09", "B10", "B11", "B12", "B13", "B14", "B15", "B16", "B17", "B18", "B19"
]
YURI_ROUTE = [
    "K55_C", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09",
    "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C17", "C18", "C19",
    "C20", "C21", "C22", "C23", "C24", "C25", "C26", "C27", "C28", "C29", "C30"
]
EXTRA_ROUTE = ["K50", "K60", "K61"]


def _load_manifest(manifest_path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(doc.get("assets") or [])
    by_id: dict[str, dict[str, Any]] = {}
    for a in assets:
        aid = str(a.get("asset_id") or "").strip().lower()
        if aid and not a.get("is_cover"):
            by_id[aid] = a
    return assets, by_id


def _parse_sc_events(
    stem: str,
    entries_by_stem: dict[str, bytes],
    name_map: dict[str, str],
    cg_by_id: dict[str, dict[str, Any]],
    *,
    inline_h: bool = True,
) -> list[dict[str, Any]]:
    """Parse one .sc (with inline #include *H.sc) into raw records + CGs + scene_sep."""
    blob = entries_by_stem[stem]
    out: list[dict[str, Any]] = []
    seen_groups: set[str] = set()
    seen_subgroups: set[str] = set()
    pending_sep = False
    pending_cg: str | None = None
    prose_since_sep = 0
    prose_since_img = 999
    last_stage_bg: str | None = None

    def flush_cg() -> None:
        nonlocal pending_cg, pending_sep, prose_since_sep, prose_since_img
        if pending_cg is None:
            return
        asset = cg_by_id.get(pending_cg)
        if asset is not None:
            pending_sep = False
            prose_since_sep = 0
            prose_since_img = 0
            out.append({
                "kind": "image",
                "asset_id": asset["asset_id"],
                "group_id": asset["group_id"],
                "src": asset["rel_path"],
                "caption": asset.get("caption") or "",
            })
        pending_cg = None

    def emit_prose(kind: str, speaker: str, txt: str) -> None:
        nonlocal pending_sep, prose_since_sep, prose_since_img
        flush_cg()
        if pending_sep:
            if out and out[-1].get("kind") != "image" and not (
                out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep"
            ):
                out.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
            pending_sep = False
            prose_since_sep = 0
        out.append({"kind": kind, "speaker": speaker, "text": txt})
        prose_since_sep += 1
        prose_since_img += 1

    def feed_blob(cur_blob: bytes, allow_h: bool) -> None:
        nonlocal pending_sep, pending_cg, prose_since_sep, last_stage_bg
        for line_b in cur_blob.split(b"\r\n"):
            if line_b.startswith(b".message"):
                parts = line_b.split(b" ", 4)
                if len(parts) < 5:
                    continue
                spk = _CTRL_RE.sub("", clean_speaker(parts[3], name_map))
                for para in clean_body_lines(parts[4]):
                    p = _CTRL_RE.sub("", para).strip()
                    if p:
                        emit_prose("speech" if spk else "narration", spk, p)
                continue

            line = line_b.decode("gbk", errors="replace").strip()
            if not line:
                continue
            if allow_h and line.startswith("#include "):
                inc_stem = Path(line.split(None, 1)[1].strip()).stem
                if inc_stem.endswith("H") and inc_stem in entries_by_stem:
                    if prose_since_sep >= 4:
                        pending_sep = True
                    feed_blob(entries_by_stem[inc_stem], False)
                    if prose_since_sep >= 4:
                        pending_sep = True
            elif line.startswith(".stage"):
                toks = line.split()
                if len(toks) < 3:
                    continue
                fn = _TAG_PREFIX_RE.sub("", toks[2]).lower()
                if fn in ("black.png", "white.png") or fn.startswith("black_") or fn.startswith("white_"):
                    if last_stage_bg != fn and prose_since_sep >= 4:
                        pending_sep = True
                    last_stage_bg = fn
                elif fn.startswith("ev") and fn.endswith(".png"):
                    sg = subgroup_id(fn)
                    bg = base_group_id(fn)
                    if sg in cg_by_id:
                        if bg not in seen_groups or (sg not in seen_subgroups and prose_since_img >= 4):
                            seen_groups.add(bg)
                            seen_subgroups.add(sg)
                            pending_cg = sg
                            last_stage_bg = bg
                        elif last_stage_bg != bg and prose_since_sep >= 5:
                            pending_sep = True
                            last_stage_bg = bg
                else:
                    bg_key = fn.rsplit("_", 1)[0]
                    if last_stage_bg != bg_key and prose_since_sep >= 5:
                        pending_sep = True
                    last_stage_bg = bg_key

    feed_blob(blob, inline_h)
    flush_cg()

    # Final hygiene pass
    cleaned: list[dict[str, Any]] = []
    for r in out:
        if r.get("kind") == "section" and r.get("role") == "scene_sep":
            if not cleaned or cleaned[-1].get("kind") == "image":
                continue
            if cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                continue
        if r.get("kind") == "image" and cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
            cleaned.pop()
        cleaned.append(r)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def build_trinoline_graph(
    zh_dir: Path = DEFAULT_ZH_DIR,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, Any]:
    assets, cg_by_id = _load_manifest(manifest_path)
    key = load_keys()["Trinoline (jp)"]["scr"]
    arc = PazArchive(zh_dir / "cnscr.paz", key)
    name_map = load_name_map(zh_dir / "cnname.acr")

    entries_by_stem: dict[str, bytes] = {}
    for e in arc.entries:
        lo = e.name.lower()
        if not lo.endswith(".sc") or lo.startswith("mem") or lo in ("test.sc", "movie.sc"):
            continue
        entries_by_stem[Path(e.name).stem] = arc.read(e)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_scene(stem: str, title: str, node_type: str = "scene") -> None:
        recs = _parse_sc_events(stem, entries_by_stem, name_map, cg_by_id)
        nodes[stem] = {
            "node_id": stem,
            "title": title,
            "node_type": node_type,
            "records": recs,
        }

    def add_chain(stems: list[str], title_fn, end_type: str | None = None, end_title: str | None = None) -> None:
        for i, s in enumerate(stems):
            is_last = i == len(stems) - 1
            if is_last and end_type and end_title:
                add_scene(s, end_title, end_type)
            else:
                add_scene(s, title_fn(i, s), "scene")
        for a, b in zip(stems, stems[1:]):
            edges.append({
                "src_node": a,
                "dst_node": b,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    add_chain(
        COMMON_1,
        lambda i, s: "序章　K00" if s == "K00" else f"第 {i} 幕　{s}",
    )
    add_chain(
        COMMON_2,
        lambda i, s: f"第 {11 + i} 幕　{s}",
    )
    add_chain(
        SARA_ROUTE,
        lambda i, s: f"第 {i + 1} 幕　沙罗线・{s}",
        end_type="end_true",
        end_title="终章　沙罗线 True End「沙罗」",
    )
    add_chain(
        SHIRONE_ROUTE,
        lambda i, s: f"第 {i + 1} 幕　白音线・{s}",
        end_type="end_good",
        end_title="终章　白音线 End「白音」",
    )
    add_chain(
        YURI_ROUTE,
        lambda i, s: f"第 {i + 1} 幕　夕梨线・{s}",
        end_type="end_good",
        end_title="终章　夕梨线 End「夕梨」",
    )
    add_chain(
        EXTRA_ROUTE,
        lambda i, s: f"第 {i + 1} 幕　附录・{s}",
        end_type="end_good",
        end_title="终章　新循环开场・变体（K61）",
    )

    # Hub at K09: unlocked after B_CLEAR == 1 and C_CLEAR == 1
    nodes["K09_choice"] = {
        "node_id": "K09_choice",
        "title": "分歧点　K09（沙罗线分歧）",
        "node_type": "hub",
        "records": [],
    }
    edges.extend([
        {
            "src_node": "K09",
            "dst_node": "K09_choice",
            "order_idx": 0,
            "edge_type": "cond",
            "choice_text": "",
            "condition": "B_CLEAR == 1 and C_CLEAR == 1",
            "effects": {},
            "is_dead_end": 0,
        },
        {
            "src_node": "K09",
            "dst_node": "K10",
            "order_idx": 1,
            "edge_type": "cond",
            "choice_text": "",
            "condition": "否则",
            "effects": {},
            "is_dead_end": 0,
        },
        {
            "src_node": "K09_choice",
            "dst_node": "K09_2",
            "order_idx": 0,
            "edge_type": "choice",
            "choice_text": "想接近沙罗的想法",
            "condition": "",
            "effects": {"route": 1},
            "is_dead_end": 0,
        },
        {
            "src_node": "K09_choice",
            "dst_node": "K10",
            "order_idx": 1,
            "edge_type": "choice",
            "choice_text": "想贯彻自己的意志",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        },
    ])

    # Choice at K55_PRE (Shirone vs Yuuri)
    edges.extend([
        {
            "src_node": "K55_PRE",
            "dst_node": "K55_B",
            "order_idx": 0,
            "edge_type": "choice",
            "choice_text": "在房间睡觉（白音线）",
            "condition": "",
            "effects": {"route": 2},
            "is_dead_end": 0,
        },
        {
            "src_node": "K55_PRE",
            "dst_node": "K55_C",
            "order_idx": 1,
            "edge_type": "choice",
            "choice_text": "去海边散步（夕梨线）",
            "condition": "",
            "effects": {"route": 3},
            "is_dead_end": 0,
        },
    ])

    # Clear effects on ending incoming edges
    for e in edges:
        if e["dst_node"] == "A17":
            e["effects"] = {"A_CLEAR": 1, "ALL_CLEAR": 1}
        elif e["dst_node"] == "B19":
            e["effects"] = {"B_CLEAR": 1}
        elif e["dst_node"] == "C30":
            e["effects"] = {"C_CLEAR": 1}

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "parts": [
            {"id": "part_common1", "title": "第一部　共通线（K00–K09）", "entry": "K00", "stop_nodes": ["K10", "K09_2"]},
            {"id": "part_common2", "title": "第二部　共通线后篇（K10–K55）", "entry": "K10", "stop_nodes": ["K55_B", "K55_C"]},
            {"id": "part_shirone", "title": "第三部　白音线（B00–B19）", "entry": "K55_B"},
            {"id": "part_yuri", "title": "第四部　夕梨线（C01–C30）", "entry": "K55_C"},
            {"id": "part_sara", "title": "第五部　沙罗线（A00–A18）", "entry": "K09_2"},
            {"id": "part_extra", "title": "附录　新循环开场变体（K50 / K60 / K61）", "entry": "K50", "standalone": True},
        ],
        "walkthrough_routes": [
            {
                "id": "route_shirone",
                "part_title": "第一部　白音线",
                "divider_title": "■ 共通线 ＋ 白音线",
                "entry": "K00",
                "target_ends": ["B19"],
                "clear_effects": {"B_CLEAR": 1},
            },
            {
                "id": "route_yuri",
                "part_title": "第二部　夕梨线",
                "divider_title": "■ 夕梨线",
                "entry": "K00",
                "target_ends": ["C30"],
                "clear_effects": {"C_CLEAR": 1},
            },
            {
                "id": "route_sara",
                "part_title": "第三部　沙罗线（True End）",
                "divider_title": "■ 沙罗线（True End）",
                "entry": "K00",
                "target_ends": ["A17"],
                "clear_effects": {"A_CLEAR": 1, "ALL_CLEAR": 1},
            },
            {
                "id": "route_extra",
                "part_title": "附录　新循环开场变体",
                "divider_title": "■ 附录 · 新循环开场变体（K50 / K60 / K61）",
                "entry": "K50",
                "target_ends": ["K61"],
                "standalone": True,
                "clear_effects": {},
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "minori-paz",
        "entry_node": "K00",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def _replace_with_retry(db_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(8):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(
                book_id=payload["book_id"],
                title=payload["title"],
                engine=payload["engine"],
                entry_node=payload["entry_node"],
                config=payload["config"],
                nodes=payload["nodes"],
                edges=payload["edges"],
                assets=payload["assets"],
            )
            return db.get_stats(payload["book_id"])
        except sqlite3.OperationalError as ex:
            if "locked" not in str(ex).lower() or attempt == 7:
                raise
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError("unreachable")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import 088-Trinoline into StoryGraphDB")
    parser.add_argument("--zh-dir", type=Path, default=DEFAULT_ZH_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    payload = build_trinoline_graph(args.zh_dir, args.manifest)
    stats = _replace_with_retry(args.db, payload)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
