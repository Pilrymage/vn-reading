#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 086-Eden (eden* They Were Only Two, On The Planet.) into StoryGraphDB (Tier 2, kinetic).

Reads `scr_cn.paz` (`eden* (jp)` / `pmscr`), follows the unbroken `.chain`
order `A001 -> B001..B006 -> C001..C013 -> D001`, normalizes speaker names to
match the Chinese prose, mounts inline Event CGs from
`data/cg_assets/086-Eden/manifest.json`, and inserts `— ✦ —` scene separators
at genuine `.stage` fade/BG transitions.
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

from engine_paz import PazArchive, load_keys  # noqa: E402
from extract_eden_cg import base_group_id, subgroup_id  # noqa: E402
from extract_paz import _scene_key, clean_text, decode_script, norm_speaker  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "086-Eden"
BOOK_TITLE = "eden* They Were Only Two, On The Planet."
DEFAULT_SCRIPT_ARC = Path(r"F:\Galgame\_extract\086-Eden\eden\scr_cn.paz")
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_TAG_PREFIX_RE = re.compile(r"^\[[^\]]+\]")

SPEAKER_MAP = {
    "シオン": "诗音",
    "エリカ": "艾莉卡",
    "ラヴィ": "拉维",
    "ナツメ": "夏目",
    "真 夜": "真夜",
    "稲 葉": "稻叶",
    "本部長": "本部长",
    "兵士Ａ": "士兵A",
    "兵士Ｂ": "士兵B",
    "兵士Ｃ": "士兵C",
    "亮": "亮",
}

PART_GROUPS: list[tuple[str, str, list[str]]] = [
    ("part_a", "第一部　序章", ["A001"]),
    ("part_b", "第二部　７０３研究所", [f"B{i:03d}" for i in range(1, 7)]),
    ("part_c", "第三部　湖畔的两年", [f"C{i:03d}" for i in range(1, 14)]),
    ("part_d", "第四部　终章", ["D001"]),
]


def _load_manifest(manifest_path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(doc.get("assets") or [])
    by_id: dict[str, dict[str, Any]] = {}
    for a in assets:
        aid = str(a.get("asset_id") or "").strip().lower()
        if aid and not a.get("is_cover"):
            by_id[aid] = a
    return assets, by_id


def _clean_speaker(raw_name: str) -> str:
    sp = norm_speaker(raw_name)
    if not sp:
        return ""
    sp = SPEAKER_MAP.get(sp, sp).replace(" ", "")
    return _CTRL_RE.sub("", sp)


def _decode_message_line(line_b: bytes, codec: str) -> tuple[str, str] | None:
    if not line_b.startswith(b".message"):
        return None
    if b"\t" in line_b:
        f = line_b.split(b"\t", 4)
    else:
        f = line_b.split(b" ", 3)
    if len(f) < 5:
        return None
    from extract_paz import decode_field  # noqa: E402

    name = decode_field(f[3], "cp932")
    body = decode_field(f[4], codec)
    return _clean_speaker(name), body


def _parse_scene_records(
    blob: bytes,
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    text, codec = decode_script(blob, None)
    lines_b = blob.split(b"\r\n")
    lines_s = text.splitlines()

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
        out.append({
            "kind": kind,
            "speaker": speaker,
            "text": txt,
        })
        prose_since_sep += 1
        prose_since_img += 1

    # Walk byte lines and text lines in lockstep where possible; fall back to bytes
    for idx, line_b in enumerate(lines_b):
        if line_b.startswith(b".message"):
            msg = _decode_message_line(line_b, codec)
            if msg is None:
                continue
            speaker, body = msg
            if not body.strip():
                continue
            for para in clean_text(body):
                p = _CTRL_RE.sub("", para).strip()
                if not p:
                    continue
                emit_prose("speech" if speaker else "narration", speaker, p)
            continue

        st = line_b.decode(codec, "replace").strip()
        if st.startswith(".stage"):
            parts = st.split()
            if len(parts) < 3:
                continue
            fn = _TAG_PREFIX_RE.sub("", parts[2]).lower()
            if fn in ("black.png", "white.png") or fn.startswith("mozi_"):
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

    # Final cleanup: never leave leading/trailing/adjacent scene_sep
    while out and out[0].get("kind") == "section" and out[0].get("role") == "scene_sep":
        out.pop(0)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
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


def _node_title(stem: str, act_idx: int) -> str:
    if stem == "A001":
        return "序章　军港"
    if stem == "D001":
        return "终章　Eden"
    return f"第 {act_idx} 幕　{stem}"


def build_eden_graph(
    script_arc: Path = DEFAULT_SCRIPT_ARC,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, Any]:
    assets, cg_by_id = _load_manifest(manifest_path)
    key = load_keys()["eden* (jp)"]["pmscr"]
    arc = PazArchive(script_arc, key)
    entries = {
        Path(e.name).stem.upper(): e
        for e in arc.entries
        if e.name.lower().endswith(".sc") and e.name.lower() != "test.sc"
    }

    ordered_stems: list[str] = []
    for _pid, _ptitle, stems in PART_GROUPS:
        ordered_stems.extend(stems)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    act_idx = 0
    for stem in ordered_stems:
        ent = entries[stem]
        blob = arc.read(ent)
        recs = _parse_scene_records(blob, cg_by_id)
        if stem not in ("A001", "D001"):
            act_idx += 1
        ntype = "end_true" if stem == "D001" else "scene"
        nodes[stem] = {
            "node_id": stem,
            "title": _node_title(stem, act_idx),
            "node_type": ntype,
            "records": recs,
        }

    for a, b in zip(ordered_stems, ordered_stems[1:]):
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

    parts_cfg: list[dict[str, Any]] = []
    for idx, (pid, ptitle, stems) in enumerate(PART_GROUPS):
        item: dict[str, Any] = {
            "id": pid,
            "title": ptitle,
            "entry": stems[0],
        }
        if idx + 1 < len(PART_GROUPS):
            item["stop_nodes"] = [PART_GROUPS[idx + 1][2][0]]
        parts_cfg.append(item)

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "parts": parts_cfg,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "eden* 正篇",
                "divider_title": "■ eden* 全篇主线",
                "entry": ordered_stems[0],
                "target_ends": ["D001"],
                "clear_effects": {},
            }
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "minori-paz",
        "entry_node": ordered_stems[0],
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
    parser = argparse.ArgumentParser(description="Import 086-Eden into StoryGraphDB")
    parser.add_argument("--script-arc", type=Path, default=DEFAULT_SCRIPT_ARC)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    payload = build_eden_graph(args.script_arc, args.manifest)
    stats = _replace_with_retry(args.db, payload)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
