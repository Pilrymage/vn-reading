#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 069-9 Nine (はるいろはるこいはるのかぜ) into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 48 decrypted `.scn` PSB scenario banks from `%TEMP%/kkz_cache/nine_psb`
(including `scn__c06a` and `scn__c11c`, now cleanly decrypted via CXDEC),
following the canonical chapter order `c01a..c15`:
  - Sets `config["is_kinetic"] = True` (all in-game `selects` are 1-option dramatic prompts)
  - Models `sf.age_version==0` (18+ vs All-Ages) conditional branches at `c13d`, `c14a`, `c14c`
  - Mounts inline Event CGs (`ev*`) matching `manifest.json`
  - Emits `— ✦ —` scene separators on PSB `stage` background transitions (`bg*`)
  - Marks `c15` as `end_true` (Epilogue) and cleans `%...;` markup & raw untitled pagebreaks
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_cxdec_psb import Psb  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "069-9 Nine"
BOOK_TITLE = "9-nine-はるいろはるこいはるのかぜ"
DEFAULT_PSB_DIR = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "nine_psb"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_MARKUP_RE = re.compile(r"%[^;\n]{1,40};")
_TAG_RE = re.compile(r"\[[^\[\]]{0,120}\]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

# Ordered c01..c15 main spine (excluding c13e / c14a_all / c14c_all age-version alts)
MAIN_SPINE = [
    "c01a", "c01b", "c01c", "c01d",
    "c02a", "c02b", "c02c",
    "c03a", "c03b", "c03c", "c03d",
    "c04a", "c04b", "c04c", "c04d",
    "c05a", "c05b",
    "c06a", "c06b", "c06c",
    "c07a", "c07b", "c07c",
    "c08a", "c08b",
    "c09",
    "c10a", "c10b",
    "c11a1", "c11a2", "c11a3", "c11a4", "c11b", "c11c",
    "c12a", "c12b",
    "c13a", "c13b", "c13c", "c13d",
]

CHAPTER_TITLES: dict[str, str] = {
    "c01a": "序章 · 第 1 章（c01a）",
    "c02a": "第 2 章 · c02a",
    "c03a": "第 3 章 · c03a",
    "c04a": "第 4 章 · c04a",
    "c05a": "第 5 章 · c05a",
    "c06a": "第 6 章 · c06a",
    "c07a": "第 7 章 · c07a",
    "c08a": "第 8 章 · c08a",
    "c09": "第 9 章 · c09",
    "c10a": "第 10 章 · c10a",
    "c11a1": "第 11 章 · c11a1",
    "c12a": "第 12 章 · c12a",
    "c13a": "第 13 章 · c13a",
    "c14a": "第 14 章 · c14a",
    "c15": "终章 · 第 15 章（エピローグ）",
}


def _clean_text(text: str) -> str:
    text = _MARKUP_RE.sub("", text)
    text = _TAG_RE.sub("", text)
    text = _CTRL_RE.sub("", text)
    text = text.replace("\\n", " ").replace("\u3000", " ").strip()
    for open_q, close_q in (("「", "」"), ("『", "』"), ('"', '"'), ("“", "”")):
        if text.startswith(open_q) and text.endswith(close_q) and len(text) > 2:
            inner = text[1:-1]
            if open_q not in inner and close_q not in inner:
                text = inner.strip()
                break
    return text


def _clean_speaker(raw_speaker: Any) -> str:
    if not raw_speaker or not isinstance(raw_speaker, str):
        return ""
    s = _CTRL_RE.sub("", raw_speaker).replace("\u3000", " ").strip()
    if len(s) > 16:
        return ""
    return s


def _extract_visual_state(
    t: list[Any],
    asset_map: dict[str, dict[str, Any]],
) -> tuple[str | None, str | None]:
    if len(t) < 6 or not isinstance(t[5], dict):
        return None, None
    data = t[5].get("data") or []
    cur_ev: str | None = None
    cur_bg: str | None = None
    for item in data:
        if not isinstance(item, list) or len(item) < 3 or not isinstance(item[2], dict):
            continue
        redraw = item[2].get("redraw") or {}
        img = ((redraw.get("imageFile") or {}).get("file") or "").strip().lower()
        if not img:
            continue
        if item[1] == "event" and img.startswith("ev"):
            if img in asset_map and cur_ev is None:
                cur_ev = img
        elif item[1] == "stage":
            norm = re.sub(r"^large_", "", img)
            m = re.match(r"^(bg\d+)", norm)
            if m:
                cur_bg = m.group(1)
    return cur_ev, cur_bg


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev_rec = cleaned[-1]
            if prev_rec.get("kind") == "image":
                continue
            if prev_rec.get("kind") == "section" and prev_rec.get("role") == "scene_sep":
                continue
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _scene_records(
    scenes: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    prev_ev_group: str | None = None
    prev_bg: str | None = None
    lines_since_sep = 0

    for sc in scenes:
        for t in sc.get("texts") or []:
            if not isinstance(t, list) or len(t) < 3 or not isinstance(t[2], str):
                continue
            body = _clean_text(t[2])
            if not body:
                continue
            speaker = _clean_speaker(t[0])

            cur_ev, cur_bg = _extract_visual_state(t, asset_map)
            if cur_bg and cur_bg != prev_bg and cur_ev is None and lines_since_sep >= 5:
                raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                lines_since_sep = 0

            if cur_ev:
                ev_gid = str(asset_map[cur_ev].get("group_id") or cur_ev)
                if ev_gid != prev_ev_group:
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": cur_ev,
                        "caption": str(asset_map[cur_ev].get("caption") or f"イベントCG {cur_ev}"),
                        "speaker": "",
                        "text": "",
                    })
                    lines_since_sep = 0
                prev_ev_group = ev_gid
            else:
                prev_ev_group = None

            raw_recs.append({
                "kind": "speech" if speaker else "narration",
                "speaker": speaker,
                "text": body,
            })
            lines_since_sep += 1

            if cur_bg is not None:
                prev_bg = cur_bg

        # Include single-option dramatic prompts inline
        for sel in sc.get("selects") or []:
            stxt = _clean_text(str(sel.get("text") or ""))
            if stxt:
                raw_recs.append({"kind": "choice", "speaker": "", "text": stxt})

    return _sanitize_records(raw_recs)


def build_graph(
    psb_dir: Path = DEFAULT_PSB_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    if not psb_dir.is_dir():
        raise FileNotFoundError(f"Decrypted PSB dir not found: {psb_dir}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]): a for a in assets if a.get("asset_id") and not a.get("is_cover")}

    parsed: dict[str, list[dict[str, Any]]] = {}
    for p in sorted(psb_dir.glob("scn__c*.scn")):
        stem = p.name.split(".")[0].replace("scn__", "")
        psb = Psb(p.read_bytes())
        root = psb.parse(psb.entrypoint)[0]
        parsed[stem] = list(root.get("scenes") or [])

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(nid: str, title: str, scenes: list[dict[str, Any]], ntype: str = "scene") -> None:
        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": _scene_records(scenes, asset_map),
        }

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        condition: str = "",
        effects: dict[str, str] | None = None,
    ) -> None:
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges),
            "edge_type": edge_type,
            "choice_text": "",
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": 0,
        })

    # Standard single-bank nodes
    split_banks = {"c14a", "c14c"}
    for stem, scenes in parsed.items():
        if stem in split_banks:
            continue
        ntype = "end_true" if stem == "c15" else "scene"
        title = CHAPTER_TITLES.get(stem) or f"シーン {stem}"
        add_node(stem, title, scenes, ntype=ntype)

    # Split c14a and c14c into *start and *All_ages_version
    for sb in ("c14a", "c14c"):
        by_lbl = {sc.get("label"): sc for sc in parsed[sb]}
        add_node(sb, CHAPTER_TITLES.get(sb) or sb, [by_lbl["*start"]])
        add_node(f"{sb}_all", f"{sb}（全年齢版）", [by_lbl["*All_ages_version"]])

    # Linear spine c01a .. c13d
    for a, b in zip(MAIN_SPINE, MAIN_SPINE[1:]):
        add_edge(a, b)

    # Age-version conditional splits (default 18+ path -> c13f, c14b, c14d)
    add_edge("c13d", "c13e", edge_type="cond", condition="若全年龄模式 = 1")
    add_edge("c13d", "c13f", edge_type="cond", condition="否则")
    add_edge("c13e", "c14a")
    add_edge("c13f", "c14a")

    add_edge("c14a", "c14a_all", edge_type="cond", condition="若全年龄模式 = 1")
    add_edge("c14a", "c14b", edge_type="cond", condition="否则")
    add_edge("c14a_all", "c14c")
    add_edge("c14b", "c14c")

    add_edge("c14c", "c14c_all", edge_type="cond", condition="若全年龄模式 = 1")
    add_edge("c14c", "c14d", edge_type="cond", condition="否则")
    add_edge("c14c_all", "c14e")
    add_edge("c14d", "c14e")

    add_edge("c14e", "c15")

    parts = [
        {"id": "part_c01", "title": "第 1 章（c01）", "entry": "c01a", "stop_nodes": ["c02a"]},
        {"id": "part_c02", "title": "第 2 章（c02）", "entry": "c02a", "stop_nodes": ["c03a"]},
        {"id": "part_c03", "title": "第 3 章（c03）", "entry": "c03a", "stop_nodes": ["c04a"]},
        {"id": "part_c04", "title": "第 4 章（c04）", "entry": "c04a", "stop_nodes": ["c05a"]},
        {"id": "part_c05", "title": "第 5 章（c05）", "entry": "c05a", "stop_nodes": ["c06a"]},
        {"id": "part_c06", "title": "第 6 章（c06）", "entry": "c06a", "stop_nodes": ["c07a"]},
        {"id": "part_c07", "title": "第 7 章（c07）", "entry": "c07a", "stop_nodes": ["c08a"]},
        {"id": "part_c08", "title": "第 8 章（c08）", "entry": "c08a", "stop_nodes": ["c09"]},
        {"id": "part_c09", "title": "第 9 章（c09）", "entry": "c09", "stop_nodes": ["c10a"]},
        {"id": "part_c10", "title": "第 10 章（c10）", "entry": "c10a", "stop_nodes": ["c11a1"]},
        {"id": "part_c11", "title": "第 11 章（c11）", "entry": "c11a1", "stop_nodes": ["c12a"]},
        {"id": "part_c12", "title": "第 12 章（c12）", "entry": "c12a", "stop_nodes": ["c13a"]},
        {"id": "part_c13", "title": "第 13 章（c13）", "entry": "c13a", "stop_nodes": ["c14a"]},
        {"id": "part_c14", "title": "第 14 章（c14）", "entry": "c14a", "stop_nodes": ["c15"]},
        {"id": "part_c15", "title": "第 15 章（エピローグ）", "entry": "c15", "stop_nodes": []},
    ]

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(psb_dir),
            "parsed_scripts": len(parsed),
            "total_story_scripts": len(parsed),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "第一部　ＥＰＩＳＯＤＥ ３　はるいろはるこいはるのかぜ",
                "divider_title": "■ はるいろはるこいはるのかぜ（本編・True End）",
                "entry": "c01a",
                "target_ends": ["c15"],
            }
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kirikiri",
        "entry_node": "c01a",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 069-9 Nine StoryGraph into SQLite")
    parser.add_argument("--psb-dir", type=Path, default=DEFAULT_PSB_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.psb_dir, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(4):
        try:
            db.replace_book(
                book_id=book["book_id"],
                title=book["title"],
                engine=book["engine"],
                entry_node=book["entry_node"],
                config=book["config"],
                nodes=book["nodes"],
                edges=book["edges"],
                assets=book["assets"],
            )
            break
        except Exception as exc:
            if attempt < 3 and "locked" in str(exc).lower():
                time.sleep(1.5 * (attempt + 1))
                continue
            raise

    total_chars = sum(
        sum(len((r.get("text") or "").strip()) for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
        for n in book["nodes"].values()
    )
    inline_cgs = sum(
        sum(1 for r in n["records"] if r.get("kind") == "image")
        for n in book["nodes"].values()
    )
    scene_seps = sum(
        sum(1 for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
        for n in book["nodes"].values()
    )
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
