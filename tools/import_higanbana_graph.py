#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 052 (Higanbana Dai Ichi Ya) & 52001 (Dai Ni Ya) into StoryGraphDB at Tier 2.

- Both are Kinetic VNs (`is_kinetic=True`): 0 `select` statements in nscript.dat.
- Reorders episodes from archive byte order into canonical `%scenario_Number`
  menu order (1->7, plus `ry` fallthrough in 52001 ep3 and `higan_extra_opning+da`
  for 52001 epilogue).
- Strips `TAIL_LABELS` engine/UI debris (`$tmp`, `Me_Play_Channel`, etc.) and raw
  untitled `pagebreak`s.
- Mounts real Event CGs inline from `data/cg_assets/<book_id>/manifest.json` and
  emits `— ✦ —` `scene_sep` markers at genuine background location transitions.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nscripter as NS  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
LABEL_RE = re.compile(r"^\*([A-Za-z0-9_]+)")
STRALIAS_RE = re.compile(r'^stralias\s+([^,\s]+)\s*,\s*"([^"]+)"', re.I)
BG_CMD_RE = re.compile(r"^(?:bg|mbg|bg2)\s+([^,\s]+)", re.I)
LSP_CMD_RE = re.compile(r"^(?:lsp2?|lsph)\s+\d+\s*,\s*([^,\s]+)", re.I)

TAIL_LABELS = {
    "eye1", "eye2", "eye11", "eye12", "r_exit2_ep5",
    "introduction_flg", "jump_start", "bgm_mode",
}

BOOKS: dict[str, dict[str, Any]] = {
    "052": {
        "book_id": "052-Higanbana no Saku Yoru ni",
        "title": "彼岸花の咲く夜に　第一夜",
        "part_title": "第一部　第一夜",
        "script_path": Path(r"F:\Galgame\_extract\052-Higanbana no Saku Yoru ni\彼岸花盛开之夜 第一夜\nscript.dat"),
        "episodes": [
            ("第 1 话", ["higan1_opning"]),
            ("第 2 话", ["higan2_opning"]),
            ("第 3 话", ["higan3_opning"]),
            ("第 4 话", ["higan4_opning"]),
            ("第 5 话", ["higan5_opning"]),
            ("第 6 话", ["higan6_opning"]),
            ("第 7 话", ["higan7_opning"]),
        ],
    },
    "52001": {
        "book_id": "52001-Higanbana no Saku Yoru ni - Dai Ni Ya",
        "title": "彼岸花の咲く夜に　第二夜",
        "part_title": "第一部　第二夜",
        "script_path": Path(r"F:\Galgame\_extract\52001-Higanbana no Saku Yoru ni - Dai Ni Ya\彼岸花盛开之夜 第二夜\nscript.dat"),
        "episodes": [
            ("第 1 话", ["higan1_opning"]),
            ("第 2 话", ["higan2_opning"]),
            ("第 3 话", ["higan3_opning", "ry"]),
            ("第 4 话", ["higan4_opning"]),
            ("第 5 话", ["higan5_opning"]),
            ("第 6 话", ["higan6_opning"]),
            ("第 7 话", ["higan7_opning"]),
            ("终章 · 番外編 鏡のキョウさま", ["higan_extra_opning", "da"]),
        ],
    },
}


def _norm_img_path(raw: str) -> str:
    s = raw.strip().strip('"')
    if ";" in s:
        s = s.split(";", 1)[1]
    return s.replace("/", "\\").lstrip("\\").lower()


def _sanitize_node_records(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for r in recs:
        if r.get("kind") == "pagebreak" and not r.get("soft") and not str(r.get("chapter_title") or "").strip():
            continue
        cleaned.append(r)

    def is_sep(rec: dict[str, Any]) -> bool:
        return rec.get("kind") == "section" and rec.get("role") == "scene_sep"

    changed = True
    while changed:
        changed = False
        out: list[dict[str, Any]] = []
        for idx, r in enumerate(cleaned):
            if is_sep(r):
                if out and (is_sep(out[-1]) or out[-1].get("kind") == "image"):
                    changed = True
                    continue
                if idx + 1 < len(cleaned) and cleaned[idx + 1].get("kind") == "image":
                    changed = True
                    continue
            out.append(r)
        while out and is_sep(out[0]):
            out.pop(0)
            changed = True
        while out and is_sep(out[-1]):
            out.pop()
            changed = True
        cleaned = out
    return cleaned


def parse_higanbana(book_cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    book_id = book_cfg["book_id"]
    manifest_path = REPO_ROOT / "data" / "cg_assets" / book_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cg_by_src: dict[str, dict[str, Any]] = {}
    for a in manifest.get("assets") or []:
        if not a.get("is_cover") and a.get("source_path"):
            cg_by_src[a["source_path"].lower()] = a

    full_text = NS.decode_nsc(book_cfg["script_path"].read_bytes())
    aliases: dict[str, str] = {}
    for raw in full_text.splitlines():
        m = STRALIAS_RE.match(raw.strip())
        if m:
            aliases[m.group(1).lower()] = _norm_img_path(m.group(2))

    story_text = NS.trim_leading_system(full_text)
    wanted_labels = {lab for _t, labs in book_cfg["episodes"] for lab in labs}

    by_label: dict[str, list[dict[str, Any]]] = {}
    cur_label = ""
    in_define = False
    pending_cg: dict[str, Any] | None = None
    pending_sep = False
    last_bg = ""
    lines_since_sep = 0
    recent_cgs: list[str] = []

    def emit_cg_if_ready(tlist: list[dict[str, Any]]) -> None:
        nonlocal pending_cg, pending_sep, lines_since_sep
        if pending_cg is not None:
            aid = pending_cg["asset_id"]
            if aid not in recent_cgs[-3:]:
                tlist.append({
                    "kind": "image",
                    "asset_id": aid,
                    "caption": pending_cg.get("caption") or "",
                })
                recent_cgs.append(aid)
                pending_sep = False
                lines_since_sep = 0
            pending_cg = None

    def emit_sep_if_ready(tlist: list[dict[str, Any]]) -> None:
        nonlocal pending_sep, lines_since_sep
        if pending_sep and tlist and lines_since_sep >= 8:
            if tlist[-1].get("kind") != "image":
                tlist.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
            lines_since_sep = 0
        pending_sep = False

    for raw in story_text.splitlines():
        s = raw.rstrip("\r").strip()
        if "\ufffd" in s:
            continue
        if not s or s.startswith(";") or s.startswith("//"):
            continue
        if s.startswith("*"):
            ml = LABEL_RE.match(s)
            if ml:
                cur_label = ml.group(1)
                in_define = cur_label.lower() in ("define", "config", "header")
                if cur_label in wanted_labels:
                    # Reset BG state on each episode opening (not on fallthrough ry/da)
                    if cur_label.endswith("_opning"):
                        last_bg = ""
                        pending_sep = False
                        pending_cg = None
                        lines_since_sep = 0
            continue

        if in_define or cur_label not in wanted_labels or cur_label in TAIL_LABELS:
            continue

        if s == "\\":
            continue

        m_bg = BG_CMD_RE.match(s)
        if m_bg:
            arg = m_bg.group(1).strip('"').lower()
            img_path = aliases.get(arg, _norm_img_path(arg))
            if img_path in cg_by_src:
                pending_cg = cg_by_src[img_path]
                last_bg = img_path
            elif img_path and img_path not in ("black", "white", "aka1", "aka2", "aka3", "red1", "blue1") and not img_path.startswith("#"):
                if "keikoku" not in img_path and "blood_" not in img_path and "punch_" not in img_path:
                    if last_bg and img_path != last_bg:
                        pending_sep = True
                    last_bg = img_path
            continue

        m_lsp = LSP_CMD_RE.match(s)
        if m_lsp:
            arg = m_lsp.group(1).strip('"').lower()
            img_path = aliases.get(arg, _norm_img_path(arg))
            if img_path in cg_by_src:
                pending_cg = cg_by_src[img_path]
            continue

        cm = NS.CMD.match(s)
        if cm:
            continue

        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body = CTRL_CHAR_RE.sub("", NS.strip_inline(s))
        if (
            not body
            or body in NS.UI_LINES
            or NS.UI_PAT.match(body)
            or NS.UI_SKIP_PAT.match(body)
            or NS.JUNK_PAT.match(body)
        ):
            continue

        tlist = by_label.setdefault(cur_label, [])
        emit_cg_if_ready(tlist)
        emit_sep_if_ready(tlist)
        kind = "speech" if body.startswith(("「", "『")) else "narration"
        tlist.append({"kind": kind, "speaker": "", "text": body})
        lines_since_sep += 1

    return by_label


def import_book(key: str, db_path: Path = DEFAULT_DB_PATH) -> None:
    cfg = BOOKS[key]
    book_id = cfg["book_id"]
    manifest = json.loads((REPO_ROOT / "data" / "cg_assets" / book_id / "manifest.json").read_text(encoding="utf-8"))
    by_label = parse_higanbana(cfg)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    ep_count = len(cfg["episodes"])
    for idx, (ep_title, labs) in enumerate(cfg["episodes"], 1):
        recs: list[dict[str, Any]] = []
        for lab in labs:
            recs.extend(by_label.get(lab) or [])
        recs = _sanitize_node_records(recs)
        if not recs:
            raise RuntimeError(f"{book_id}: empty records for {ep_title} ({labs})")
        nid = f"n_{idx:05d}"
        nodes.append({
            "node_id": nid,
            "title": ep_title,
            "node_type": "end_true" if idx == ep_count else "scene",
            "records": recs,
        })

    for a, b in zip(nodes, nodes[1:]):
        edges.append({
            "src_node": a["node_id"],
            "dst_node": b["node_id"],
            "order_idx": 0,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": False,
        })

    config = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "parts": [
            {"id": "main", "title": cfg["part_title"], "entry": "n_00001", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "main",
                "part_title": cfg["part_title"],
                "divider_title": f"■ {cfg['part_title']}",
                "entry": "n_00001",
                "standalone": True,
            },
        ],
    }

    db_assets = [
        {
            "asset_id": a["asset_id"],
            "group_id": a["group_id"],
            "variant_idx": int(a.get("variant_idx") or 0),
            "rel_path": a["rel_path"],
            "mime": a.get("mime") or "image/jpeg",
            "width": int(a.get("width") or 0),
            "height": int(a.get("height") or 0),
            "caption": a.get("caption") or "",
            "is_cover": bool(a.get("is_cover")),
        }
        for a in (manifest.get("assets") or [])
    ]

    db = StoryGraphDB(db_path)
    db.replace_book(
        book_id=book_id,
        title=cfg["title"],
        engine="nscripter",
        entry_node="n_00001",
        config=config,
        nodes=nodes,
        edges=edges,
        assets=db_assets,
    )
    in_cgs = sum(1 for n in nodes for r in n["records"] if r.get("kind") == "image")
    seps = sum(1 for n in nodes for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    chars = sum(len(r["text"]) for n in nodes for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
    print(f"Imported {book_id}: {len(nodes)} nodes, {len(edges)} edges, {chars:,} chars, {in_cgs} inline CGs, {seps} scene_seps, {len(db_assets)} assets")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", choices=["052", "52001", "all"], default="all")
    args = ap.parse_args()
    keys = ["052", "52001"] if args.book == "all" else [args.book]
    for k in keys:
        import_book(k)


if __name__ == "__main__":
    main()
