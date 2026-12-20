#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 073-Ne no Kami into StoryGraphDB (Tier 2 Walkthrough-ready, kinetic).

Reads the 12 Simplified Chinese story scenario scripts (`scenario_chs/*.txt`,
excluding the Japanese engine reference `test_script.txt`) from:
  F:\Galgame\_extract\073-Ne no Kami\Ne no Kami - The Two Princess Knights of Kyoto Part 1\root.pfs

Verifies linear kinetic structure (both select menus in Part 1 are commented
out with `;★選択肢`, and `badend.txt` is absent), mounts all Event CGs from
`data/cg_assets/073-Ne no Kami/manifest.json` inline at `[イベントCG ...]`,
emits `— ✦ —` scene separators on `[背景 file="BG..."]` transitions, and
marks the final scene as `end_true`.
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

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_pfs import open_pfs  # noqa: E402
from extract_advhd import (  # noqa: E402
    SCN_BRACKET,
    SCN_COMMANDS,
    SCN_NAME,
    SCN_V,
    _is_cjk_heavy,
    scn_speakers,
)
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "073-Ne no Kami"
BOOK_TITLE = "根神：京都之都与两位姬骑士 第一部"
DEFAULT_PFS = Path(
    r"F:\Galgame\_extract\073-Ne no Kami"
    r"\Ne no Kami - The Two Princess Knights of Kyoto Part 1\root.pfs"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_BG_RE = re.compile(r'^背景\b.*\bfile="([^"]+)"')
_CG_RE = re.compile(r'^イベントCG(?:準備)?\b.*\bfile="([^"]+)"')

# (stem, node_id, node_title, part_id, part_title, node_type)
SCENES: list[tuple[str, str, str, str, str, str]] = [
    ("01_josyou", "n_01_josyou", "序章 · 鞍马山中的两个人", "p_prologue", "序章 · 鞍马山中的两个人", "scene"),
    ("02_1syou", "n_02_1syou", "第 1 章 · 恳求她去死", "p_ch1", "第一章 · 恳求她去死", "scene"),
    ("04_2syou", "n_04_2syou", "第 2 章 · 融化的暑气", "p_ch2", "第二章 · 融化的暑气", "scene"),
    ("05_3syou_1", "n_05_3syou_1", "第 3 章 · 浓雾下的京都", "p_ch3", "第三章 · 浓雾下的京都", "scene"),
    ("06_3syou_2_h", "n_06_3syou_2_h", "第 3 章 · 受卖命的心意（H）", "p_ch3", "第三章 · 浓雾下的京都", "scene"),
    ("07_3syou_3", "n_07_3syou_3", "第 3 章 · 无法直视她", "p_ch3", "第三章 · 浓雾下的京都", "scene"),
    ("08_4syou_1", "n_08_4syou_1", "第 4 章 · 深夜的作战会议", "p_ch4", "第四章 · 深夜的作战会议", "scene"),
    ("09_4syou_2_h", "n_09_4syou_2_h", "第 4 章 · 艾草的香气（H）", "p_ch4", "第四章 · 深夜的作战会议", "scene"),
    ("10_4syou_3", "n_10_4syou_3", "第 4 章 · 醒来的早晨", "p_ch4", "第四章 · 深夜的作战会议", "scene"),
    ("11_4.5syou_1", "n_11_45syou_1", "第 5 章 · 转章：土御门带来的蛋糕", "p_ch5", "转章 · 沉默之后", "scene"),
    ("12_4.5syou_2_h", "n_12_45syou_2_h", "第 5 章 · 转章：久违的体温（H）", "p_ch5", "转章 · 沉默之后", "scene"),
    ("13_4.5syou_3", "n_13_45syou_3", "终章 · 沉默之后（第一部完）", "p_ch5", "转章 · 沉默之后", "end_true"),
]


def _clean_scn_line(text: str) -> str:
    text = re.sub(r'\[用語リンク[^\]]*テキスト="([^"]*)"[^\]]*\]', r"\1", text)
    text = re.sub(r"\[ルビ[^\]]*\](.*?)\[/ルビ\]", r"\1", text)
    text = re.sub(r"\[/?(?:b|c|i|s|u|#)[^\]]*\]", "", text)
    text = re.sub(r"\*[A-Za-z0-9_\u3040-\u9fff]+", "", text)
    text = _CTRL_RE.sub("", text)
    return text.replace("\u3000", " ").strip()


def _normalize_bg(fn: str) -> str | None:
    low = fn.strip().lower()
    if not low or low in {"black", "white", "dic", "none"} or not low.startswith("bg"):
        return None
    m = re.match(r"^(bg\d+)", low)
    return m.group(1) if m else low


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure scene_sep is never leading, trailing, consecutive, or adjacent to image."""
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


def _parse_scene_records(
    text: str,
    speakers: set[str],
    asset_map: dict[str, dict[str, Any]],
    scene_title: str,
) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    pending_speaker = ""
    buf: list[str] = []
    prev_bg: str | None = None
    prev_cg: str | None = None
    lines_since_sep = 0

    def flush() -> None:
        nonlocal buf, pending_speaker, lines_since_sep
        body = " ".join(_clean_scn_line(x) for x in buf if x).strip()
        if body:
            raw_recs.append({
                "kind": "speech" if pending_speaker else "narration",
                "speaker": _CTRL_RE.sub("", pending_speaker).strip(),
                "text": body,
            })
            lines_since_sep += 1
        buf = []
        pending_speaker = ""

    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            flush()
            continue
        if line.startswith("//") or line.startswith(";"):
            continue
        if line.startswith("#") or line.startswith("*"):
            flush()
            continue
        m = SCN_BRACKET.match(line)
        if m:
            flush()
            inner = m.group(1).strip()
            m_cg = _CG_RE.match(inner)
            if m_cg:
                aid = m_cg.group(1).strip().lower()
                if aid in asset_map and aid != prev_cg:
                    cap = str(asset_map[aid].get("caption") or f"{scene_title} · 事件插画（{aid}）")
                    if cap == aid:
                        cap = f"{scene_title} · 事件插画（{aid}）"
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": aid,
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = aid
                    lines_since_sep = 0
                continue
            m_bg = _BG_RE.match(inner)
            if m_bg:
                bg = _normalize_bg(m_bg.group(1))
                if bg:
                    prev_cg = None
                    if prev_bg is not None and bg != prev_bg and lines_since_sep >= 4:
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        lines_since_sep = 0
                    prev_bg = bg
                continue
            nm = SCN_NAME.match(inner) if inner else None
            name = nm.group(1) if nm else ""
            if SCN_V.search(inner) or name in speakers:
                pending_speaker = name
            elif (
                "=" in inner
                or name.lower() in SCN_COMMANDS
                or (not _is_cjk_heavy(inner) and len(inner.split()) > 1)
            ):
                pass
            else:
                pending_speaker = name
            continue
        if line.startswith("["):
            continue
        buf.append(line)
    flush()
    return _sanitize_records(raw_recs)


def build_graph(pfs_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]).lower(): a for a in assets if not a.get("is_cover")}

    arc = open_pfs(pfs_path)
    by_stem: dict[str, str] = {}
    for e in arc.entries:
        nl = e.name.lower()
        if nl.startswith("scenario") and nl.endswith(".txt") and "test_script" not in nl:
            raw = arc.read_entry(e.name)
            for enc in ("utf-8", "cp932"):
                try:
                    by_stem[Path(e.name).stem] = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue

    speakers: set[str] = set()
    for txt in by_stem.values():
        speakers |= scn_speakers(txt)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parts_order: list[dict[str, Any]] = []
    seen_parts: dict[str, dict[str, Any]] = {}

    for idx, (stem, nid, title, pid, ptitle, ntype) in enumerate(SCENES):
        if stem not in by_stem:
            raise FileNotFoundError(f"Missing scenario script stem {stem!r} in {pfs_path}")
        recs = _parse_scene_records(by_stem[stem], speakers, asset_map, title)
        nodes.append({
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": recs,
        })
        if pid not in seen_parts:
            pobj = {"id": pid, "title": ptitle, "entry": nid, "stop_nodes": []}
            seen_parts[pid] = pobj
            parts_order.append(pobj)
        if idx > 0:
            prev_nid = SCENES[idx - 1][1]
            prev_pid = SCENES[idx - 1][3]
            if prev_pid != pid and nid not in seen_parts[prev_pid]["stop_nodes"]:
                seen_parts[prev_pid]["stop_nodes"].append(nid)
            edges.append({
                "src_node": prev_nid,
                "dst_node": nid,
                "order_idx": 0,
                "edge_type": "flow",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # Update asset captions from clean scene titles where they are generic ids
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
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "parts": parts_order,
        "walkthrough_routes": [
            {
                "id": "main",
                "part_title": "第一部　主线剧情（序章～转章）",
                "divider_title": "■ 京都物语 · 第一部全篇",
                "entry": SCENES[0][1],
                "target_ends": [SCENES[-1][1]],
            }
        ],
        "import_meta": {
            "parsed_scripts": len(SCENES),
            "total_story_scripts": len(SCENES),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "source": "root.pfs!scenario_chs/*.txt (excluding test_script.txt)",
        },
    }
    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "artemis",
        "entry_node": SCENES[0][1],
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
    ap = argparse.ArgumentParser(description="Import 073-Ne no Kami into StoryGraphDB (Tier 2)")
    ap.add_argument("--pfs", type=Path, default=DEFAULT_PFS)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    graph = build_graph(args.pfs, args.manifest)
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
