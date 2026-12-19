#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 064-Hanachirasu into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses the 5 main chapter scripts (`cn_刃鸣_01..05.nps`), the 5 branch ending
scripts (`cn_刃鸣_ed02..06.nps`), and the `尼子野望` prologue (`cn_游戏开始.nps`
`#プロローグ`), preserving all 6 genuine player choices, conditions, endings
(ED01..ED06 + 戒严的野望), BG-based `— ✦ —` scene separators, cleaned speakers,
and inline Event CGs matching `data/cg_assets/064-Hanachirasu/manifest.json`.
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

BOOK_ID = "064-Hanachirasu"
BOOK_TITLE = "刃鸣散（刃鳴散らす）"
DEFAULT_SCRIPT_DIR = Path(r"F:\Galgame\_extract\064-Hanachirasu\script")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

SPEAKER_CLEAN_MAP: dict[str, str] = {
    "\ue2c2": "笙",
    "ホテルマン": "酒店服务员",
    "テレビの声（久留米）": "电视里的声音（久留米）",
    "テレビの声（教授）": "电视里的声音（教授）",
    "三十鈴": "三十铃",
    "若い男": "年轻男子",
    "若い衛士": "年轻卫士",
    "看護婦": "护士",
    "医者": "医生",
    "衛士Ａ": "卫士A",
    "衛士Ｂ": "卫士B",
    "会士Ａ": "会士A",
    "会士Ｂ": "会士B",
    "会士Ｃ": "会士C",
}


def _clean_speaker(raw: str) -> str:
    s = raw.strip()
    if s in SPEAKER_CLEAN_MAP:
        return SPEAKER_CLEAN_MAP[s]
    return _CTRL_RE.sub("", s)


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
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


def _parse_segment(
    lines: list[str],
    cg_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse a slice of `.nps` lines into cleaned records with CGs and scene_seps."""
    text = "\n".join(lines)
    raw_recs: list[dict[str, Any]] = []
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0
    box = "0"
    speaker = ""

    for chunk in NP.BREAK.split(text):
        # Inspect visual tags in this chunk before stripping
        for m in re.finditer(r"<(?:BACKGROUND|GLASS)\s+[^>]*SRC=\"([^\"]+)\"", chunk, re.I):
            src = NP.repair_tag(m.group(1), "gbk").strip()
            stem = Path(src).stem.lower()
            if stem in cg_map:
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
            elif stem.startswith("bg") or stem in ("basemap",):
                prev_cg = ""
                if prev_bg and stem != prev_bg and lines_since_sep >= 4:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = stem

        # Parse prose in this chunk using nitroplus rules
        cue_names = [nm.group(1).strip() for nm in NP.NAME_TAG.finditer(chunk)]
        voices = [vm.group(1).strip() for vm in NP.VOICE.finditer(chunk)]
        clean_chunk = NP.strip_comments(chunk)
        for bm in NP.BOX.finditer(clean_chunk):
            box = bm.group(1)

        run_speaker = speaker
        if voices:
            run_speaker = _clean_speaker(NP.resolve_speaker(voices[-1], "gbk"))
        else:
            ons = [m for m in NP.BUSTUP.finditer(clean_chunk) if not NP.BUSTUP_OFF.match(clean_chunk, m.start())]
            offs = list(NP.BUSTUP_OFF.finditer(clean_chunk))
            if ons and (not offs or ons[-1].start() > offs[-1].start()):
                run_speaker = _clean_speaker(NP.resolve_speaker(ons[-1].group(1), "gbk"))
            elif cue_names:
                run_speaker = _clean_speaker(NP.resolve_speaker(cue_names[-1], "gbk"))

        parts = NP.split_run(clean_chunk)
        for kind_hint, body in parts:
            body = _CTRL_RE.sub("", body)
            if not body or NP.is_noise(body):
                continue
            verdict = NP.classify_line(body)
            if verdict in ("junk", "status"):
                continue
            if verdict == "speaker":
                m_sp = NP.SPEAKER_LINE.match(body)
                if m_sp:
                    speaker = _clean_speaker(NP.resolve_speaker(m_sp.group(1), "gbk"))
                continue
            t = NP.tidy_text(body)
            if not t:
                continue
            if kind_hint == "narration":
                raw_recs.append({"kind": "narration", "speaker": "", "text": t})
            else:
                is_speech = ("「" in t or "『" in t) or (box in NP.SPEECH_BOX)
                use = run_speaker if is_speech else ""
                raw_recs.append({
                    "kind": "speech" if is_speech else "narration",
                    "speaker": use,
                    "text": t,
                })
            lines_since_sep += 1

    return _sanitize_records(raw_recs)


def _find_line(lines: list[str], pattern: str, start: int = 0) -> int:
    rx = re.compile(pattern, re.I)
    for i in range(start, len(lines)):
        if rx.search(lines[i]):
            return i
    raise RuntimeError(f"Pattern not found in script: {pattern!r}")


def build_graph(
    script_dir: Path = DEFAULT_SCRIPT_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_map = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    def read_lines(fname: str) -> list[str]:
        return NP.decode_mixed_gbk((script_dir / fname).read_bytes()).splitlines()

    s1 = read_lines("cn_刃鸣_01.nps")
    s2 = read_lines("cn_刃鸣_02.nps")
    s3 = read_lines("cn_刃鸣_03.nps")
    s4 = read_lines("cn_刃鸣_04.nps")
    s5 = read_lines("cn_刃鸣_05.nps")
    ed02 = read_lines("cn_刃鸣_ed02.nps")
    ed03 = read_lines("cn_刃鸣_ed03.nps")
    ed04 = read_lines("cn_刃鸣_ed04.nps")
    ed05 = read_lines("cn_刃鸣_ed05.nps")
    ed06 = read_lines("cn_刃鸣_ed06.nps")
    yabou = read_lines("cn_游戏开始.nps")

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(nid: str, title: str, lines: list[str], node_type: str = "scene", fallback_text: str = "") -> None:
        recs = _parse_segment(lines, cg_map)
        if not recs and fallback_text:
            recs = [{"kind": "narration", "speaker": "", "text": fallback_text}]
        nodes[nid] = {
            "node_id": nid,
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

    # --- Ch 1 ---
    c1_split = _find_line(s1, r"<MARKER\s+NAME=\"#桂葉ＥＤ分岐終了\"")
    add_node("ch1_a", "第 1 章 · 花之刻", s1[:c1_split])
    add_node("ch1_b", "第 1 章 · 花之刻（续）", s1[c1_split:])
    add_node("ed04", "结局四 · 桂叶（ED04）", ed04, node_type="end_bad")

    add_edge("ch1_a", "ch1_b", edge_type="choice", choice_text="吵死了，四眼")
    add_edge("ch1_a", "ed04", edge_type="choice", choice_text="没有说明的必要", condition="若二周目通关 = 1", is_dead_end=1)

    # --- Ch 2 ---
    c2_cond = _find_line(s2, r"<A\s+HREF=\"#戒厳演説無声\"")
    c2_yabou = _find_line(s2, r"<MARKER\s+NAME=\"#戒厳の野望へ\"")
    c2_silent = _find_line(s2, r"<MARKER\s+NAME=\"#戒厳演説無声\"")
    c2_end = _find_line(s2, r"<MARKER\s+NAME=\"#戒厳演説終了\"")
    add_node("ch2_a", "第 2 章 · 火炎阵", s2[:c2_cond])
    add_node("ch2_voiced", "第 2 章 · 戒严演说", s2[c2_cond:c2_yabou])
    add_node("ch2_silent", "第 2 章 · 戒严演说（无声）", s2[c2_silent:c2_end])
    add_node("ch2_b", "第 2 章 · 火炎阵（续）", s2[c2_end:])
    add_node(
        "ed_yabou",
        "番外分支 · 戒严的野望",
        s2[c2_yabou:c2_silent],
        node_type="end_bad",
        fallback_text="开启战略模式「戒严的野望」。",
    )

    add_edge("ch1_b", "ch2_a")
    add_edge("ch2_a", "ch2_voiced", edge_type="cond", condition="若二周目通关 = 1")
    add_edge("ch2_a", "ch2_silent", edge_type="cond", condition="否则")
    add_edge("ch2_voiced", "ch2_b", edge_type="choice", choice_text="不是")
    add_edge("ch2_voiced", "ed_yabou", edge_type="choice", choice_text="是", effects={"野望解放": "=1"}, is_dead_end=1)
    add_edge("ch2_silent", "ch2_b")

    # --- Ch 3 ---
    c3_split = _find_line(s3, r"<MARKER\s+NAME=\"#弓ＥＤ分岐終了\"")
    add_node("ch3_a", "第 3 章 · 昼之月", s3[:c3_split])
    add_node("ch3_b", "第 3 章 · 昼之月（续）", s3[c3_split:])
    add_node("ed02", "结局二 · 弓（ED02）", ed02, node_type="end_bad")

    add_edge("ch2_b", "ch3_a")
    add_edge("ch3_a", "ch3_b", edge_type="choice", choice_text="不回去")
    add_edge("ch3_a", "ed02", edge_type="choice", choice_text="回去", is_dead_end=1)

    # --- Ch 4 ---
    c4_split = _find_line(s4, r"<MARKER\s+NAME=\"#一輪ＥＤ分岐終了\"")
    add_node("ch4_a", "第 4 章 · 鬼哭街", s4[:c4_split])
    add_node("ch4_b", "第 4 章 · 鬼哭街（续）", s4[c4_split:])
    add_node("ed03", "结局三 · 一轮（ED03）", ed03, node_type="end_bad")

    add_edge("ch3_b", "ch4_a")
    add_edge("ch4_a", "ch4_b", edge_type="choice", choice_text="不拜托她")
    add_edge("ch4_a", "ed03", edge_type="choice", choice_text="拜托她", is_dead_end=1)

    # --- Ch 5 + Endings ---
    c5_s1 = _find_line(s5, r"<MARKER\s+NAME=\"#笙ＥＤ分岐終了\"")
    c5_s2 = _find_line(s5, r"<MARKER\s+NAME=\"#ハナチラスＥＤ分岐終了\"")
    add_node("ch5_a", "终章 · 风之塔", s5[:c5_s1])
    add_node("ch5_b", "终章 · 宿命终决", s5[c5_s1:c5_s2])
    add_node("ch5_c", "结局一 · 刀鬼终局（ED01）", s5[c5_s2:], node_type="end_good")
    add_node("ed05", "结局五 · 笙（ED05）", ed05, node_type="end_bad")
    add_node("ed06", "真结局 · 刃鸣散（ED06）", ed06, node_type="end_true")

    add_edge("ch4_b", "ch5_a")
    add_edge("ch5_a", "ch5_b", edge_type="choice", choice_text="不阻止")
    add_edge("ch5_a", "ed05", edge_type="choice", choice_text="阻止", condition="若二周目通关 = 1", is_dead_end=1)
    add_edge("ch5_b", "ch5_c", edge_type="choice", choice_text="我嫉妒你")
    add_edge("ch5_b", "ed06", edge_type="choice", choice_text="我嫉妒她", condition="若二周目通关 = 1")

    # --- Standalone bonus: 尼子野望 prologue ---
    yp_start = _find_line(yabou, r"<MARKER\s+NAME=\"#プロローグ\"")
    yp_end = _find_line(yabou, r"<A\s+HREF=\"#スタート\"", yp_start)
    add_node("yabou_prologue", "番外序章 · 尼子野望", yabou[yp_start:yp_end], node_type="end_good")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(script_dir),
            "parsed_scripts": 11,
            "total_story_scripts": 11,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "ch1", "title": "第 1 章　花之刻", "entry": "ch1_a", "stop_nodes": ["ch2_a"]},
            {"id": "ch2", "title": "第 2 章　火炎阵", "entry": "ch2_a", "stop_nodes": ["ch3_a"]},
            {"id": "ch3", "title": "第 3 章　昼之月", "entry": "ch3_a", "stop_nodes": ["ch4_a"]},
            {"id": "ch4", "title": "第 4 章　鬼哭街", "entry": "ch4_a", "stop_nodes": ["ch5_a"]},
            {"id": "ch5", "title": "终章　风之塔", "entry": "ch5_a", "stop_nodes": ["ch5_c", "ed06"]},
            {"id": "ed01", "title": "结局一　刀鬼终局（ED01）", "entry": "ch5_c", "stop_nodes": []},
            {"id": "ed06", "title": "真结局　刃鸣散（ED06）", "entry": "ed06", "stop_nodes": []},
            {"id": "yabou", "title": "番外序章　尼子野望", "entry": "yabou_prologue", "stop_nodes": [], "standalone": True},
        ],
        "walkthrough_routes": [
            {
                "id": "route_main",
                "part_title": "第一部　本篇主线（ED01 / ED06）",
                "divider_title": "■ 本篇主线（第一章～终章）",
                "entry": "ch1_a",
                "target_ends": ["ed06", "ch5_c"],
            },
            {
                "id": "route_yabou",
                "part_title": "第二部　番外「尼子野望」序幕",
                "divider_title": "■ 战略模式「尼子野望」序幕",
                "entry": "yabou_prologue",
                "target_ends": ["yabou_prologue"],
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nitroplus",
        "entry_node": "ch1_a",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 064-Hanachirasu StoryGraph into SQLite")
    parser.add_argument("--script-dir", type=Path, default=DEFAULT_SCRIPT_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.script_dir, args.manifest)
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
    inline_cgs = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "image")
    scene_seps = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
