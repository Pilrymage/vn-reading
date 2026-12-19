#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 063-Kikokugai into StoryGraphDB (Tier 2 Walkthrough-ready, kinetic).

Reads all 9 story scripts (index records 1..9) from `script.chs` paired 1:1
with `SCRIPT.PK2` (for uncorrupted CP932 bustup/background tag names), emits
clean Chinese dialogue/narration with mapped Chinese speaker names, genuine
`— ✦ —` scene separators on background changes, and inline Event CGs matching
`data/cg_assets/063-Kikokugai/manifest.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nitroplus as NP  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "063-Kikokugai"
BOOK_TITLE = "鬼哭街 The Cyber Slayer"
DEFAULT_CHS = Path(r"F:\Galgame\_extract\063-Kikokugai\script.chs")
DEFAULT_JP = Path(r"F:\Galgame\_extract\063-Kikokugai\SCRIPT.PK2")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

SPEAKER_MAP: dict[str, str] = {
    "昔タオロー": "孔涛罗",
    "タオロー": "孔涛罗",
    "昔リュウ": "刘豪军",
    "リュウ": "刘豪军",
    "大人ルイリー": "孔瑞丽",
    "ルイリー": "孔瑞丽",
    "ジャン": "樟贾宝",
    "チュウ": "朱笑嫣",
    "ツェイーター": "谢逸达",
    "ツェ": "谢逸达",
    "ビン": "斌伟信",
    "ングロック": "吴荣成",
    "ン": "吴荣成",
    "スチュグレフ": "斯求格列夫",
    "ペトルーシュカ": "彼得鲁什卡",
    "ベネトナシュ": "贝内特纳什",
    "マーチェ": "玛琪",
    "ラースヤ": "拉斯雅",
    "リャン": "梁力为",
    "兄": "元家英",
    "弟": "元尚英",
    "方天檄": "方天檄",
    "医者２": "医生",
    "警備員": "警卫",
}

# (node_id, chs_idx, node_title, node_type)
SCRIPTS_META: list[tuple[str, int, str, str]] = [
    ("kiko_1", 1, "第 1 章", "scene"),
    ("kiko_2a", 2, "第 2 章", "scene"),
    ("kiko_2b", 3, "第 2 章", "scene"),
    ("kiko_3", 4, "第 3 章", "scene"),
    ("kiko_4a", 5, "第 4 章", "scene"),
    ("kiko_4b", 6, "第 4 章", "scene"),
    ("kiko_5a", 7, "第 5 章", "scene"),
    ("kiko_5b", 8, "第 5 章", "scene"),
    ("kiko_6", 9, "第 6 章 · 紫电终局", "end_true"),
]


def _map_speaker(raw_bustup: str) -> str:
    stem = NP.sprite_name(raw_bustup)
    for k in sorted(SPEAKER_MAP, key=len, reverse=True):
        if stem.startswith(k):
            return SPEAKER_MAP[k]
    return stem


def _clean_chunk_text(raw: str) -> str:
    s = _HTML_COMMENT_RE.sub("", raw)
    # Strip commented-out tags like <!--<bgm ...>> that have an extra trailing '>'
    s = re.sub(r"<!--[^>]*>+?", "", s)
    s = NP.strip_comments(s)
    s = NP.RUBY.sub(lambda m: m.group(2), s)
    s = NP.TAG.sub("", s)
    s = _CTRL_RE.sub("", s)
    s = s.replace("\r", "").replace("\u3000", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def _split_lines_with_box(chunk_chs: str, box: str, active_speaker: str) -> list[dict[str, Any]]:
    """Split a cleaned <k> chunk into speech/narration records."""
    # First check raw lines for leading \u3000 (narration indent) before stripping
    s = _HTML_COMMENT_RE.sub("", chunk_chs)
    s = re.sub(r"<!--[^>]*>+?", "", s)
    s = NP.strip_comments(s)
    s = NP.RUBY.sub(lambda m: m.group(2), s)
    s = NP.TAG.sub("", s)
    s = _CTRL_RE.sub("", s)
    s = s.replace("\r", "")

    out: list[dict[str, Any]] = []
    # Rejoin wrapped lines within the chunk according to nitroplus conventions
    lines = [ln for ln in s.splitlines() if ln.strip()]
    if not lines:
        return out

    # Fix stray leading '[' in dialogue typo: `[事实上……` -> `「事实上……`
    fixed_lines: list[str] = []
    for ln in lines:
        stripped = ln.lstrip("\u3000 ")
        if stripped.startswith("[") and "]" not in stripped:
            ln = ln.replace("[", "「", 1)
        fixed_lines.append(ln)

    parts = NP.split_run("\n".join(fixed_lines))
    for kind_hint, body in parts:
        body = NP.tidy_text(body)
        if not body or NP.is_noise(body) or NP.TAG_REMNANT.match(body):
            continue
        if kind_hint == "narration" or box == "0":
            out.append({"kind": "narration", "speaker": "", "text": body})
        else:
            is_speech = box in ("2", "3") or "「" in body or "『" in body
            if is_speech:
                out.append({"kind": "speech", "speaker": active_speaker, "text": body})
            else:
                out.append({"kind": "narration", "speaker": "", "text": body})
    return out


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge sentence continuations and sanitize scene_sep placement."""
    # First merge continuations across adjacent text records of same kind/speaker
    merged: list[dict[str, Any]] = []
    for rec in raw_recs:
        if rec["kind"] in ("image", "section"):
            merged.append(rec)
            continue
        if (
            merged
            and merged[-1]["kind"] == rec["kind"]
            and merged[-1].get("speaker", "") == rec.get("speaker", "")
            and not re.search(r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", merged[-1]["text"].rstrip())
            and not rec["text"].startswith(("「", "『", "【"))
        ):
            merged[-1]["text"] = merged[-1]["text"] + rec["text"]
        else:
            merged.append(dict(rec))

    # Sanitize scene_sep: never leading, never trailing, never consecutive, never adjacent to image
    cleaned: list[dict[str, Any]] = []
    for rec in merged:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _parse_script_pair(
    jp_blob: bytes,
    chs_blob: bytes,
    cg_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    jp_text = jp_blob.decode("cp932", "replace")
    chs_text = NP.decode_mixed_gbk(chs_blob)

    jp_chunks = NP.BREAK.split(jp_text)
    chs_chunks = NP.BREAK.split(chs_text)
    if len(jp_chunks) != len(chs_chunks):
        # Fallback if <k> count ever differed: align chunk-by-chunk on chs only
        jp_chunks = chs_chunks

    raw_recs: list[dict[str, Any]] = []
    box = "0"
    active_speaker = ""
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    for jc, cc in zip(jp_chunks, chs_chunks):
        # Track background & CG transitions in order of appearance within the chunk
        if re.search(r"<clear\b", jc, re.I):
            active_speaker = ""

        for m in re.finditer(r"<background\s+src=\"([^\"]+)\"", jc, re.I):
            src = m.group(1).strip()
            stem = Path(src).stem.lower()
            if stem in cg_map:
                active_speaker = ""
                if stem != prev_cg:
                    cap = str(cg_map[stem].get("caption") or stem)
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": cg_map[stem]["asset_id"],
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = stem
                    lines_since_sep = 0
            elif not src.startswith("#"):
                active_speaker = ""
                prev_cg = ""
                if prev_bg and src != prev_bg and lines_since_sep >= 4:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = src

        # Track BOX type and bustup speaker
        for bm in NP.BOX.finditer(cc):
            box = bm.group(1)

        ons = [m for m in NP.BUSTUP.finditer(jc) if not NP.BUSTUP_OFF.match(jc, m.start())]
        if ons:
            active_speaker = _map_speaker(ons[-1].group(1))

        recs = _split_lines_with_box(cc, box, active_speaker)
        for r in recs:
            raw_recs.append(r)
            lines_since_sep += 1

    return _sanitize_records(raw_recs)


def build_graph(
    chs_path: Path = DEFAULT_CHS,
    jp_path: Path = DEFAULT_JP,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    docs_chs = NP.load_scripts(chs_path)
    docs_jp = NP.load_scripts(jp_path)
    if len(docs_chs) != 10 or len(docs_jp) != 10:
        raise RuntimeError(f"Expected 10 ARCVE records, got chs={len(docs_chs)}, jp={len(docs_jp)}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_map = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for nid, idx, title, ntype in SCRIPTS_META:
        recs = _parse_script_pair(docs_jp[idx], docs_chs[idx], cg_map)
        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    for i in range(len(SCRIPTS_META) - 1):
        edges.append({
            "src_node": SCRIPTS_META[i][0],
            "dst_node": SCRIPTS_META[i + 1][0],
            "order_idx": i,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(chs_path),
            "parsed_scripts": 9,
            "total_story_scripts": 9,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "ch1", "title": "第 1 章", "entry": "kiko_1", "stop_nodes": ["kiko_2a"]},
            {"id": "ch2", "title": "第 2 章", "entry": "kiko_2a", "stop_nodes": ["kiko_3"]},
            {"id": "ch3", "title": "第 3 章", "entry": "kiko_3", "stop_nodes": ["kiko_4a"]},
            {"id": "ch4", "title": "第 4 章", "entry": "kiko_4a", "stop_nodes": ["kiko_5a"]},
            {"id": "ch5", "title": "第 5 章", "entry": "kiko_5a", "stop_nodes": ["kiko_6"]},
            {"id": "ch6", "title": "第 6 章 · 紫电终局", "entry": "kiko_6", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "main",
                "part_title": "第一部　鬼哭街 本篇（全六章）",
                "divider_title": "■ 鬼哭街 The Cyber Slayer",
                "entry": "kiko_1",
                "target_ends": ["kiko_6"],
            }
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nitroplus",
        "entry_node": "kiko_1",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 063-Kikokugai StoryGraph into SQLite")
    parser.add_argument("--chs", type=Path, default=DEFAULT_CHS)
    parser.add_argument("--jp", type=Path, default=DEFAULT_JP)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.chs, args.jp, args.manifest)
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
                time.sleep(2.0 * (attempt + 1))
                continue
            raise

    total_chars = sum(
        sum(len((r.get("text") or "").strip()) for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
        for n in book["nodes"].values()
    )
    speech_total = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "speech")
    named_speech = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "speech" and r.get("speaker"))
    inline_cgs = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "image")
    scene_seps = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, "
        f"named_speech={named_speech}/{speech_total} ({named_speech/max(speech_total,1):.1%}), chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
