#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 094-Atri My Dear Moments into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 34 unencrypted `.scn` PSB scenario banks from the non-Steam KiriKiriZ
archive `vol1.xp3`, following the canonical story order:
  Prologue (b999) -> Ch.1 (b101..b124) -> Ch.2 (b200..b207)
  -> Ch.3 (b301..b304) -> Ch.4 (b401..b407)
  -> Bad End (b601, if f.sen_flag != 11) vs Happy End (b501) -> True End (b701)

Extracts Simplified Chinese prose (`t[2][2]`), explicit `choice` and `cond` edges
with `夏生的选择标记` (`f.sen_flag`), inline Event CGs matching `manifest.json`,
and `— ✦ —` scene separators from PSB background transitions.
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

import engine_kirikiri_xp3z as xp3z  # noqa: E402
from engine_cxdec_psb import Psb  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "094-Atri My Dear Moments"
BOOK_TITLE = "ATRI -My Dear Moments-"
DEFAULT_VOL1 = Path(
    r"F:\Galgame\_extract\094-Atri My Dear Moments_nonsteam\unpacked\ATRI -My Dear Moments-\vol1.xp3"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_MARKUP_RE = re.compile(r"%[a-z][^;%]{0,40};", re.I)
_TAG_RE = re.compile(r"\[[^\[\]]{0,120}\]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

FLAG_VAR = "夏生的选择标记"

# Ordered linear scene banks; split banks (b102, b207, b402, b403) are handled explicitly.
CHAPTER_TITLES: dict[str, str] = {
    "b999": "序章 · 沉没的星星",
    "b101": "第 1 章 · 打捞作业",
    "b124": "尾声",
    "b200": "第 2 章 · 序章",
    "b301": "第 3 章 · 序章",
    "b401": "第 4 章 · 日渐崩塌的生活",
    "b501": "结局一 · Happy Ending",
    "b601": "结局二 · Bad Ending",
    "b701": "终章 · 约定之日（六十年后）",
}

OUTLINE_GROUPS: list[tuple[str, list[str]]] = [
    ("prologue", ["b999"]),
    ("ch1", ["b101", "b102", "b103", "b111", "b112", "b113", "b114", "b121", "b122", "b123", "b124"]),
    ("ch2", ["b200", "b201", "b202", "b203", "b204", "b205", "b206", "b207"]),
    ("ch3", ["b301", "b302", "b303", "b304"]),
    ("ch4", ["b401", "b402", "b403", "b404", "b405", "b406", "b407"]),
    ("endings", ["b501", "b601", "b701"]),
]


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
    """Return (active_cg_asset_id, normalized_bg_location) from PSB text snapshot."""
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
        if item[1] == "event" and img.startswith(("ev", "sd")):
            base = img[:-1] if (img.endswith("l") and img[:-1] in asset_map) else img
            if base in asset_map and cur_ev is None:
                cur_ev = base
        elif item[1] == "stage" and img.startswith("bg") and not img.startswith("bgi_"):
            m = re.match(r"^(bg\d+)", img)
            if m:
                cur_bg = m.group(1)
    return cur_ev, cur_bg


def _scene_records(
    scenes: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert one or more PSB sub-scenes into cleaned records with CGs and scene_seps."""
    raw_recs: list[dict[str, Any]] = []
    prev_ev: str | None = None
    prev_bg: str | None = None
    lines_since_sep = 0

    for s in scenes:
        for t in s.get("texts") or []:
            slots = t[2] if len(t) >= 3 else None
            if not isinstance(slots, list) or len(slots) < 3 or not isinstance(slots[2], list):
                continue
            raw_spk = slots[2][0] if len(slots[2]) >= 1 else None
            raw_txt = slots[2][1] if len(slots[2]) >= 2 else None
            if not raw_txt or not isinstance(raw_txt, str):
                continue

            body = _clean_text(raw_txt)
            if not body:
                continue
            speaker = _clean_speaker(raw_spk)

            cur_ev, cur_bg = _extract_visual_state(t, asset_map)

            if cur_bg and cur_bg != prev_bg and cur_ev is None:
                if lines_since_sep >= 4:
                    raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                    lines_since_sep = 0

            if cur_ev and cur_ev != prev_ev:
                cap = str(asset_map[cur_ev].get("caption") or f"事件插画 {cur_ev}")
                raw_recs.append({
                    "kind": "image",
                    "asset_id": cur_ev,
                    "caption": cap,
                    "speaker": "",
                    "text": "",
                })
                lines_since_sep = 0

            raw_recs.append({
                "kind": "speech" if speaker else "narration",
                "speaker": speaker,
                "text": body,
            })
            lines_since_sep += 1

            prev_ev = cur_ev
            if cur_bg is not None:
                prev_bg = cur_bg

    # Sanitize scene_seps: never leading, never trailing, never consecutive, never adjacent to image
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


def _choice_sc_text(sel: dict[str, Any]) -> str:
    lang = sel.get("language") or []
    if len(lang) > 2 and isinstance(lang[2], dict) and lang[2].get("text"):
        return _clean_text(str(lang[2]["text"]))
    return _clean_text(str(sel.get("text") or ""))


def _scene_sc_title(scenes: list[dict[str, Any]]) -> str:
    for s in scenes:
        t = s.get("title")
        if isinstance(t, list) and len(t) > 2 and t[2]:
            return _clean_text(str(t[2]))
    return ""


def build_graph(
    vol1_path: Path = DEFAULT_VOL1,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    if not vol1_path.is_file():
        raise FileNotFoundError(f"vol1.xp3 not found: {vol1_path}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]): a for a in assets if a.get("asset_id") and not a.get("is_cover")}

    entries = {e["name"]: e for e in xp3z.read_index(vol1_path)}
    scns = sorted(k for k in entries if k.lower().endswith(".scn"))

    parsed: dict[str, list[dict[str, Any]]] = {}
    for name in scns:
        stem = name.split(".", 1)[0]
        raw = xp3z.read_entry(vol1_path, entries[name])
        psb = Psb(raw)
        root = psb.parse(psb.entrypoint)[0]
        parsed[stem] = list(root.get("scenes") or [])

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(node_id: str, title: str, scenes: list[dict[str, Any]], node_type: str = "scene") -> None:
        recs = _scene_records(scenes, asset_map)
        nodes[node_id] = {
            "node_id": node_id,
            "title": title,
            "node_type": node_type,
            "records": recs,
        }

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, str] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges),
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Build nodes per script bank
    split_banks = {"b102", "b207", "b402", "b403"}
    for stem, scenes in parsed.items():
        if stem in split_banks:
            continue
        ntype = "scene"
        if stem == "b701":
            ntype = "end_true"
        elif stem == "b501":
            ntype = "end_good"
        elif stem == "b601":
            ntype = "end_bad"
        title = CHAPTER_TITLES.get(stem) or _scene_sc_title(scenes) or stem
        add_node(stem, title, scenes, node_type=ntype)

    # b102: *start, *102_a, *102_b, *102_c (+ *end)
    b102 = parsed["b102"]
    b102_by_lbl = {s.get("label"): s for s in b102}
    add_node("b102_start", _scene_sc_title(b102) or "成为你的右腿！", [b102_by_lbl["*start"]])
    add_node("b102_a", "选择：把亚托莉交出去", [b102_by_lbl["*102_a"]])
    add_node("b102_b", "选择：亚托莉先放在我这", [b102_by_lbl["*102_b"]])
    add_node("b102_c", "成为你的右腿（合流）", [b102_by_lbl["*102_c"], b102_by_lbl["*end"]])

    b102_sels = b102_by_lbl["*dummyselect1"]["selects"]
    add_edge("b102_start", "b102_a", edge_type="choice", choice_text=_choice_sc_text(b102_sels[0]))
    add_edge("b102_start", "b102_b", edge_type="choice", choice_text=_choice_sc_text(b102_sels[1]), effects={FLAG_VAR: "+1"})
    add_edge("b102_a", "b102_c")
    add_edge("b102_b", "b102_c")

    # b207: *start, *207_a, *207_b, *207_c (+ *end)
    b207 = parsed["b207"]
    b207_by_lbl = {s.get("label"): s for s in b207}
    add_node("b207_start", _scene_sc_title(b207) or "日志", [b207_by_lbl["*start"]])
    add_node("b207_a", "选择：静静地看她", [b207_by_lbl["*207_a"]])
    add_node("b207_b", "选择：吻她", [b207_by_lbl["*207_b"]])
    add_node("b207_c", "日志（合流）", [b207_by_lbl["*207_c"], b207_by_lbl["*end"]])

    b207_sels = b207_by_lbl["*dummyselect1"]["selects"]
    add_edge("b207_start", "b207_a", edge_type="choice", choice_text=_choice_sc_text(b207_sels[0]))
    add_edge("b207_start", "b207_b", edge_type="choice", choice_text=_choice_sc_text(b207_sels[1]), effects={FLAG_VAR: "+10"})
    add_edge("b207_a", "b207_c")
    add_edge("b207_b", "b207_c")

    # b402: *start, *402_a (if f.sen_flag==11), *402_b (f.sen_flag=0), *402_c (+ *end)
    b402 = parsed["b402"]
    b402_by_lbl = {s.get("label"): s for s in b402}
    add_node("b402_start", _scene_sc_title(b402) or "被占据的学校", [b402_by_lbl["*start"]])
    add_node("b402_a", "选择：捡起鞋子", [b402_by_lbl["*402_a"]])
    add_node("b402_b", "选择：放着不管", [b402_by_lbl["*402_b"]])
    add_node("b402_c", "被占据的学校（合流）", [b402_by_lbl["*402_c"], b402_by_lbl["*end"]])

    b402_sels = b402_by_lbl["*dummyselect1"]["selects"]
    # b402_sels[0] = active when f.sen_flag==11; b402_sels[1] = disabled duplicate; b402_sels[2] = Leave the shoe
    add_edge(
        "b402_start",
        "b402_a",
        edge_type="choice",
        choice_text=_choice_sc_text(b402_sels[0]),
        condition=f"若{FLAG_VAR} = 11",
    )
    add_edge(
        "b402_start",
        "b402_b",
        edge_type="choice",
        choice_text=_choice_sc_text(b402_sels[2]),
        effects={FLAG_VAR: "=0"},
    )
    add_edge("b402_a", "b402_c")
    add_edge("b402_b", "b402_c")

    # b403: *start -> (cond f.sen_flag!=11 -> b601 Bad End) vs (fallback -> *dummy1 + *end -> b404)
    b403 = parsed["b403"]
    b403_by_lbl = {s.get("label"): s for s in b403}
    add_node("b403_start", _scene_sc_title(b403) or "亚托莉", [b403_by_lbl["*start"]])
    add_node("b403_main", "亚托莉（真结局分歧后）", [b403_by_lbl["*dummy1"], b403_by_lbl["*end"]])

    add_edge(
        "b403_start",
        "b601",
        edge_type="cond",
        condition=f"若{FLAG_VAR} ≠ 11",
        is_dead_end=1,
    )
    add_edge(
        "b403_start",
        "b403_main",
        edge_type="cond",
        condition=f"否则（{FLAG_VAR} = 11）",
    )

    # Linear spine edges
    spine_pairs = [
        ("b999", "b101"),
        ("b101", "b102_start"),
        ("b102_c", "b103"),
        ("b103", "b111"),
        ("b111", "b112"),
        ("b112", "b113"),
        ("b113", "b114"),
        ("b114", "b121"),
        ("b121", "b122"),
        ("b122", "b123"),
        ("b123", "b124"),
        ("b124", "b200"),
        ("b200", "b201"),
        ("b201", "b202"),
        ("b202", "b203"),
        ("b203", "b204"),
        ("b204", "b205"),
        ("b205", "b206"),
        ("b206", "b207_start"),
        ("b207_c", "b301"),
        ("b301", "b302"),
        ("b302", "b303"),
        ("b303", "b304"),
        ("b304", "b401"),
        ("b401", "b402_start"),
        ("b402_c", "b403_start"),
        ("b403_main", "b404"),
        ("b404", "b405"),
        ("b405", "b406"),
        ("b406", "b407"),
        ("b407", "b501"),
        ("b501", "b701"),
    ]
    for src, dst in spine_pairs:
        add_edge(src, dst)

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(vol1_path),
            "parsed_scripts": len(parsed),
            "total_story_scripts": len(scns),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_prologue", "title": "序章　沉没的星星", "entry": "b999", "stop_nodes": ["b101"]},
            {"id": "part_ch1", "title": "第 1 章", "entry": "b101", "stop_nodes": ["b200"]},
            {"id": "part_ch2", "title": "第 2 章", "entry": "b200", "stop_nodes": ["b301"]},
            {"id": "part_ch3", "title": "第 3 章", "entry": "b301", "stop_nodes": ["b401"]},
            {"id": "part_ch4", "title": "第 4 章", "entry": "b401", "stop_nodes": ["b501", "b601"]},
            {"id": "part_end1", "title": "结局一　Happy Ending", "entry": "b501", "stop_nodes": ["b701"]},
            {"id": "part_true", "title": "终章　约定之日", "entry": "b701", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_true",
                "part_title": "第一部　亚托莉线（True End）",
                "divider_title": "■ 亚托莉线（True End）",
                "entry": "b999",
                "target_ends": ["b701"],
            }
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kirikiri",
        "entry_node": "b999",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 094-Atri My Dear Moments StoryGraph into SQLite")
    parser.add_argument("--vol1", type=Path, default=DEFAULT_VOL1)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.vol1, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(2):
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
            if attempt == 0 and "locked" in str(exc).lower():
                time.sleep(2.0)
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
