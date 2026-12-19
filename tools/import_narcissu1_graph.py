#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 98001-narcissu (Narcissu 1st) into StoryGraphDB (Tier 2, kinetic).

Verifies from `nscript.dat` that the main story is strictly kinetic (the only
`csel`/`select` calls are inside the `*tc12`/`*ns06` staff-note menu), sets
`config["is_kinetic"] = True`, and organizes the script into 4 clean routes:
  - Part 1: 正篇（无配音版）: image -> honpen2..honpen9 (end_true)
  - Part 2: 正篇（有配音版 VOICED, standalone): image_voice -> honpen2_voice..honpen9_voice (end_good)
  - Appendix 1: 原作制作创意·后记·鸣谢 (standalone)
  - Appendix 2: 汉化组 KFC 感言 (standalone)

Mounts inline Event CGs matching `data/cg_assets/98001-narcissu/manifest.json`
(excluding black/white fade screens `b`/`w` and collapsing rapid burst animations),
emits `— ✦ —` scene separators at fade/scene transitions, joins soft-wrapped
lines within `\\`-terminated blocks, and strips `!sd`/`!s`/`!w` engine tags.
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

BOOK_ID = "98001-narcissu"
BOOK_TITLE = "ナルキッソス（narcissu 1st）"
DEFAULT_SCRIPT_PATH = Path(
    r"F:\Galgame\_extract\98001-narcissu\ナルキッソス\nscript.dat"
)
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_LABEL_RE = re.compile(r"^\*([A-Za-z0-9_]+)\s*$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_BANG_CMD_RE = re.compile(r"^![a-zA-Z]+\d*$")
_INLINE_BANG_RE = re.compile(r"![a-zA-Z]+\d*")

# Black/white fade screens and credit splashes are not Event CGs
_FADE_STEMS = frozenset({"b", "w"})

MAIN_CHAPTERS: list[tuple[str, str]] = [
    ("image", "序章"),
    ("honpen2", "第1章　７Ｆ"),
    ("honpen3", "第2章　银色的酷派"),
    ("honpen4", "第3章　地图"),
    ("honpen5", "第4章　翡翠色的大海"),
    ("honpen6", "第5章　一号公路"),
    ("honpen7", "第6章　艾歌"),
    ("honpen8", "第7章　那耳喀索斯"),
    ("honpen9", "第8章　白石建筑公司"),
]

VOICED_CHAPTERS: list[tuple[str, str]] = [
    (f"{lab}_voice", f"{title}（有配音版）") for lab, title in MAIN_CHAPTERS
]

STAFF_CHAPTERS: list[tuple[str, str]] = [
    ("tc1", "标题画面署名"),
    ("ns01", "制作创意"),
    ("ns02", "制作后记"),
    ("ns03", "关于内容"),
    ("ns04", "鸣谢"),
]

KFC_CHAPTERS: list[tuple[str, str]] = [
    ("kfc01", "关于 KEY FANS CLUB"),
    ("kfc02", "关于策划／翻译"),
    ("kfc04", "关于润色"),
    ("kfc05", "关于美工"),
    ("kfc06", "关于繁体版制作"),
    ("kfc07", "关于 MAD／屏幕保护程序"),
    ("kfc08", "关于 MAD 插图"),
    ("kfc09", "关于系统主题套件"),
]


def _load_manifest_assets(manifest_path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(doc.get("assets") or [])
    by_id: dict[str, dict[str, Any]] = {}
    for a in assets:
        aid = str(a.get("asset_id") or "").strip().lower()
        if aid and not a.get("is_cover") and aid not in _FADE_STEMS:
            by_id[aid] = a
    return assets, by_id


def _slice_blocks(text: str) -> dict[str, list[str]]:
    blocks: dict[str, list[str]] = {}
    cur: str | None = None
    for raw in text.splitlines():
        ls = raw.strip()
        m = _LABEL_RE.match(ls)
        if m:
            cur = m.group(1)
            blocks.setdefault(cur, [])
            continue
        if cur is not None:
            blocks[cur].append(raw)
    return blocks


def _parse_narcissu_records(
    lines: list[str],
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse one block into clean joined paragraphs, inline CGs, and scene_sep."""
    # Step 1: tokenize into events: ("cg", stem), ("fade", stem), ("midasi", title), ("text", str, is_break)
    events: list[tuple[Any, ...]] = []
    in_select = False
    for raw in lines:
        s = raw.rstrip("\r").strip()
        if not s or s.startswith(";") or s.startswith("//") or s == "~":
            continue
        if in_select:
            if not s.endswith(","):
                in_select = False
            continue
        if _BANG_CMD_RE.match(s):
            continue

        m_bg = re.match(r'^bg\s+"([^"]+)"', s, re.I)
        if m_bg:
            p = m_bg.group(1).replace("\\", "/").lower()
            stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            if stem in _FADE_STEMS:
                events.append(("fade", stem))
            elif stem in cg_by_id:
                events.append(("cg", stem))
            else:
                events.append(("bg_other", stem))
            continue

        if "mov $sys_midasi" in s.lower():
            m_mid = re.search(r'"([^"]+)"', s)
            if m_mid:
                events.append(("midasi", m_mid.group(1).strip()))
            continue

        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if s.endswith(","):
                    in_select = True
            continue

        # Text line
        had_slash = "\\" in s
        cleaned = s.split("\\", 1)[0]
        cleaned = _INLINE_BANG_RE.sub("", cleaned)
        cleaned = cleaned.replace("@", "")
        cleaned = re.sub(r"/+\s*$", "", cleaned)
        cleaned = _CTRL_RE.sub("", cleaned).strip("\u3000 \t").rstrip()
        if not cleaned or cleaned in NS.UI_LINES or NS.UI_PAT.match(cleaned) or NS.JUNK_PAT.match(cleaned):
            if had_slash:
                events.append(("flush",))
            continue
        events.append(("text", cleaned, had_slash))

    # Step 2: walk events, collapse consecutive CG bursts, join soft-wrapped lines, emit scene_sep
    out: list[dict[str, Any]] = []
    text_buf: list[str] = []
    seen_cgs_in_node: set[str] = set()
    pending_sep = False
    prose_since_sep = 0
    pending_cg: str | None = None

    def flush_text() -> None:
        nonlocal pending_sep, prose_since_sep, pending_cg
        if pending_cg is not None:
            asset = cg_by_id.get(pending_cg)
            if asset is not None and pending_cg not in seen_cgs_in_node:
                seen_cgs_in_node.add(pending_cg)
                # Never emit scene_sep immediately adjacent to an image
                pending_sep = False
                prose_since_sep = 0
                out.append({
                    "kind": "image",
                    "asset_id": asset["asset_id"],
                    "group_id": asset["group_id"],
                    "src": asset["rel_path"],
                    "caption": "",
                })
            pending_cg = None

        if not text_buf:
            return
        para = "".join(text_buf).strip()
        text_buf.clear()
        if not para:
            return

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

        is_quote = (para.startswith("「") and para.endswith("」")) or (
            para.startswith("『") and para.endswith("』")
        )
        out.append({
            "kind": "speech" if is_quote else "narration",
            "speaker": "",
            "text": para,
        })
        prose_since_sep += 1

    for ev in events:
        etype = ev[0]
        if etype == "text":
            _, txt, had_slash = ev
            # Flush pending CG before adding text
            if pending_cg is not None:
                flush_text()
            text_buf.append(txt)
            if had_slash:
                flush_text()
        elif etype == "flush":
            flush_text()
        elif etype in ("fade", "bg_other", "midasi"):
            flush_text()
            if prose_since_sep >= 4:
                pending_sep = True
        elif etype == "cg":
            flush_text()
            stem = ev[1]
            # Keep the latest CG in a burst before prose; if already seen in this node, treat as beat transition
            if stem in seen_cgs_in_node:
                if prose_since_sep >= 4:
                    pending_sep = True
            else:
                pending_cg = stem

    flush_text()
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    while out and out[0].get("kind") == "section" and out[0].get("role") == "scene_sep":
        out.pop(0)
    return out


def build_narcissu1_graph(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, Any]:
    assets, cg_by_id = _load_manifest_assets(manifest_path)
    text = NS.decode_nsc(script_path.read_bytes())
    raw_blocks = _slice_blocks(text)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_group(items: list[tuple[str, str]], last_type: str) -> list[str]:
        nids: list[str] = []
        for idx, (lab, title) in enumerate(items):
            lines = raw_blocks.get(lab, [])
            recs = _parse_narcissu_records(lines, cg_by_id)
            ntype = last_type if idx == len(items) - 1 else "scene"
            nodes[lab] = {
                "node_id": lab,
                "title": title,
                "node_type": ntype,
                "records": recs,
            }
            nids.append(lab)
        for i in range(len(nids) - 1):
            edges.append({
                "src_node": nids[i],
                "dst_node": nids[i + 1],
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
        return nids

    main_nids = add_group(MAIN_CHAPTERS, "end_true")
    voiced_nids = add_group(VOICED_CHAPTERS, "end_good")
    staff_nids = add_group(STAFF_CHAPTERS, "end_good")
    kfc_nids = add_group(KFC_CHAPTERS, "end_good")

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "parts": [
            {"id": "part_main", "title": "第一部　正篇（无配音版）", "entry": main_nids[0]},
            {
                "id": "part_voiced",
                "title": "第二部　正篇（有配音版 VOICED）",
                "entry": voiced_nids[0],
                "standalone": True,
            },
            {
                "id": "part_staff",
                "title": "附录一　原作制作创意・后记・鸣谢",
                "entry": staff_nids[0],
                "standalone": True,
            },
            {
                "id": "part_kfc",
                "title": "附录二　汉化组「ＫＦＣ」感言",
                "entry": kfc_nids[0],
                "standalone": True,
            },
        ],
        "walkthrough_routes": [
            {
                "id": "part_main",
                "part_title": "第一部　正篇（无配音版）",
                "divider_title": "■ 正篇（无配音版）",
                "entry": main_nids[0],
                "target_ends": [main_nids[-1]],
                "clear_effects": {},
            },
            {
                "id": "part_voiced",
                "part_title": "第二部　正篇（有配音版 VOICED）",
                "divider_title": "■ 正篇（有配音版 VOICED）",
                "entry": voiced_nids[0],
                "target_ends": [voiced_nids[-1]],
                "standalone": True,
                "clear_effects": {},
            },
            {
                "id": "part_staff",
                "part_title": "附录一　原作制作创意・后记・鸣谢",
                "divider_title": "■ 原作制作创意・后记・鸣谢",
                "entry": staff_nids[0],
                "target_ends": [staff_nids[-1]],
                "standalone": True,
                "clear_effects": {},
            },
            {
                "id": "part_kfc",
                "part_title": "附录二　汉化组「ＫＦＣ」感言",
                "divider_title": "■ 汉化组「ＫＦＣ」感言",
                "entry": kfc_nids[0],
                "target_ends": [kfc_nids[-1]],
                "standalone": True,
                "clear_effects": {},
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nscripter",
        "entry_node": main_nids[0],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def import_to_db(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    payload = build_narcissu1_graph(script_path, manifest_path)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import 98001-narcissu into StoryGraphDB")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_PATH)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    stats = import_to_db(args.script, args.manifest, args.db)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
