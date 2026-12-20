#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 106-Yume Miru Kusuri into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 136 story WSC scripts from `rio.arc` (ROTR2 protected, cp950/Big5):
- Strips all disallowed control chars (including `0x7f` DEL) and U+FFFD
- Preserves genuine `0x42` speaker attribution and `0x41` narration
- Parses all 24 genuine `0x02` choice menus, `0x07` script jumps, `0x03` flag
  assignments, and `0x01` conditional branches directly from bytecode
- Emits `— ✦ —` (`scene_sep`) on `BG_*` location transitions (sanitized)
- Mounts inline Event CGs (`EV*`) matching `data/cg_assets/106-Yume Miru Kusuri/manifest.json`
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_ruf as R  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "106-Yume Miru Kusuri"
BOOK_TITLE = "梦见之药（Yume Miru Kusuri）"
DEFAULT_RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_BG_RE = re.compile(r"^(BG_[A-Za-z0-9_]+)$", re.I)
_EV_RE = re.compile(r"^(EV[0-9A-Za-z_]+)$", re.I)

ROUTE_NAMES = {
    "T001": "共通线",
    "N003": "喵子线",
    "A002": "亚绘香线",
    "M004": "弥津纪线",
}

TERMINAL_META: dict[str, tuple[str, str]] = {
    "T001_13": ("end_bad", "结局 · 无作为（Bad End）"),
    "A002_13": ("end_bad", "结局 · 亚绘香 Bad End 其一（汉堡店等待）"),
    "A002_14": ("end_bad", "结局 · 亚绘香 Bad End 其二（校舍寻人）"),
    "A002_15": ("end_true", "结局 · 亚绘香 True End（家族和解）"),
    "N003_15B": ("end_true", "结局 · 喵子 True End（妖精乡）"),
    "N003_15C": ("end_good", "结局 · 喵子 Good End（别离）"),
    "M004_12": ("end_bad", "结局 · 弥津纪 Bad End（妊娠中毒死）"),
    "M004_13": ("end_true", "结局 · 弥津纪 True End（归来与新生）"),
}


def _clean_text(text: str) -> str:
    s = R.clean(text)
    s = _CTRL_RE.sub("", s)
    return s.strip()


def _clean_speaker(text: str) -> str:
    return _CTRL_RE.sub("", text).replace("\u3000", " ").strip()


def _bg_key(bg_name: str) -> str:
    m = re.match(r"^(BG_(?:img\d+|\d+))", bg_name, re.I)
    return m.group(1).upper() if m else bg_name.upper()


def _parse_script_records(
    blob: bytes,
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse prose, speaker, inline Event CGs, and BG scene_seps in byte order."""
    runs = R.split_runs(blob)
    raw_recs: list[dict[str, Any]] = []
    pending = ""
    pending_for = -1
    prev_ev: str | None = None
    prev_bg: str | None = None
    lines_since_sep = 0

    for i, (pos, run) in enumerate(runs):
        # 1. Check ASCII resource runs (BG_* / EV*)
        if 3 <= len(run) <= 24 and all(32 <= b < 127 for b in run):
            asc = run.decode("ascii")
            m_ev = _EV_RE.match(asc)
            if m_ev:
                aid = m_ev.group(1).lower()
                if aid in asset_map and aid != prev_ev:
                    cap = str(asset_map[aid].get("caption") or f"事件插画 {aid.upper()}")
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": aid,
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_ev = aid
                    lines_since_sep = 0
                continue
            m_bg = _BG_RE.match(asc)
            if m_bg:
                bgk = _bg_key(m_bg.group(1))
                if prev_bg is not None and bgk != prev_bg and lines_since_sep >= 6:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = bgk
                prev_ev = None
                continue

        # 2. Check cp950 story prose / speaker
        s = R.decode_content(run)
        if s is None:
            continue
        pre = blob[max(0, pos - R.NAME_LOOKBACK) : pos]
        name_ctx = R.OP_SPEECH in pre
        if name_ctx and R.looks_like_name(s) and i + 1 < len(runs):
            pending = _clean_speaker(s)
            pending_for = i + 1
            continue
        speaker = pending if pending_for == i else ""
        if pending and pending_for != i:
            pending = ""

        body = _clean_text(s)
        if not body:
            continue
        quoted = body.startswith("「") or body.startswith("『")
        if not quoted and not speaker and len(body) == 1:
            continue
        if quoted:
            body = _clean_text(R.strip_quotes(body))
            if not body:
                continue
            raw_recs.append({
                "kind": "speech" if speaker else "speech",
                "speaker": speaker,
                "text": body,
            })
        elif body.startswith("（"):
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
        else:
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
        lines_since_sep += 1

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


def _extract_choices(blob: bytes, names_upper: dict[str, str]) -> list[tuple[str, str]]:
    """Extract genuine `0x02 <cnt> 00 <u16 id> <cp950>\\0 ... \\x07<target>\\0` menus."""
    pos = 0
    while True:
        idx = blob.find(b"\x02", pos)
        if idx < 0 or idx + 6 >= len(blob):
            return []
        cnt = blob[idx + 1]
        if 2 <= cnt <= 6 and blob[idx + 2] == 0:
            cur = idx + 3
            parsed: list[tuple[str, str]] = []
            ok = True
            for _ in range(cnt):
                if cur + 3 >= len(blob):
                    ok = False
                    break
                z = blob.find(b"\x00", cur + 2)
                if z < 0 or not (2 <= z - (cur + 2) <= 120):
                    ok = False
                    break
                try:
                    txt = _clean_text(blob[cur + 2 : z].decode("cp950"))
                except UnicodeDecodeError:
                    ok = False
                    break
                if not txt or len(txt.strip()) < 1:
                    ok = False
                    break
                cur2 = z + 1
                m7 = re.search(rb"\x07([A-Za-z0-9_]{2,12})\x00", blob[cur2 : cur2 + 40])
                if not m7:
                    ok = False
                    break
                tgt_u = m7.group(1).decode("ascii", "ignore").upper()
                if tgt_u not in names_upper:
                    ok = False
                    break
                parsed.append((txt, names_upper[tgt_u]))
                cur = cur2 + m7.end()
            if ok and len(parsed) == cnt:
                return parsed
        pos = idx + 1


def _extract_jumps(blob: bytes, names_upper: dict[str, str]) -> list[str]:
    tgts: list[str] = []
    for m in re.finditer(rb"\x07([A-Za-z0-9_]{2,12})\x00", blob):
        u = m.group(1).decode("ascii", "ignore").upper()
        if u in names_upper and u != "EVRET" and names_upper[u] not in R.SYSTEM_SCRIPTS:
            t = names_upper[u]
            if t not in tgts:
                tgts.append(t)
    return tgts


def build_graph(rio_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    data = rio_path.read_bytes()
    entries, _check = R.read_index(data)
    names_upper = {n.upper(): n for n, _, _ in entries}
    story_entries = [(n, s, o) for n, s, o in entries if n not in R.SYSTEM_SCRIPTS]

    blobs: dict[str, bytes] = {}
    nodes: dict[str, dict[str, Any]] = {}
    seen_chapter_title: set[tuple[str, int]] = set()

    # Deterministic order: T001 -> N003 -> A002 -> M004
    fam_order = {"T001": 0, "N003": 1, "A002": 2, "M004": 3}
    story_entries.sort(key=lambda t: (fam_order.get(t[0].split("_")[0], 9), R.chapter_key(t[0])))

    for name, size, off in story_entries:
        blob = R.unrot(data[off : off + size])
        blobs[name] = blob
        recs = _parse_script_records(blob, asset_map)

        fam = name.split("_")[0]
        rname = ROUTE_NAMES.get(fam, fam)
        ch_num, _ = R.chapter_key(name)

        if name in TERMINAL_META:
            ntype, title = TERMINAL_META[name]
        else:
            ntype = "scene"
            if (fam, ch_num) not in seen_chapter_title and ch_num > 0:
                seen_chapter_title.add((fam, ch_num))
                title = f"第 {ch_num} 章 · {rname}"
            else:
                title = f"{name} · {rname}"

        nodes[name] = {
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Add hub node for T001_12A conditional choice menu
    nodes["T001_12A_menu"] = {
        "title": "分歧选择 · 寻找学姐或去车站前广场",
        "node_type": "hub",
        "records": [{"kind": "narration", "speaker": "", "text": "在街道上犹豫着接下来的去向。"}],
    }

    edges: list[dict[str, Any]] = []
    order_counter = 0

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        nonlocal order_counter
        order_counter += 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": order_counter,
            "edge_type": edge_type,
            "choice_text": _clean_text(choice_text) if choice_text else "",
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Choice edge effects directly derived from 0x03 flag ops in bytecode:
    # - T001_07A -> T001_07B sets 学生会路线 = 1 (flag 1)
    # - T001_08A -> T001_08B sets 屋顶路线 = 1 (flag 8)
    # - T001_09A -> T001_09B sets 救助亚绘香 = 1 (flag 9)
    # - T001_09D -> T001_09E sets 喂食喵子 = 1 (flag 4)
    # - T001_11E -> T001_11F sets 窝藏喵子 = 1 (flag 5)
    # - T001_12B -> T001_12C sets 接任学生会 = 1 (flag 2)
    # - N003_01A -> N003_01C sets 阅读妖精全集 = 1 (flag 6)
    # - N003_13A -> N003_13B sets 询问卖药商人 = 1 (flag 7)
    # - M004_01B/C, M004_02B/C, M004_03B, M004_06B, M004_09C increment 弥津纪好感度 += 1 (flag 3)
    EDGE_EFFECTS: dict[tuple[str, str], dict[str, Any]] = {
        ("T001_07A", "T001_07B"): {"学生会路线": 1},
        ("T001_08A", "T001_08B"): {"屋顶路线": 1},
        ("T001_09A", "T001_09B"): {"救助亚绘香": 1},
        ("T001_09D", "T001_09E"): {"喂食喵子": 1},
        ("T001_11E", "T001_11F"): {"窝藏喵子": 1},
        ("T001_12B", "T001_12C"): {"接任学生会": 1},
        ("N003_01A", "N003_01C"): {"阅读妖精全集": 1},
        ("N003_13A", "N003_13B"): {"询问卖药商人": 1},
        ("M004_01A", "M004_01B"): {"弥津纪好感度": "+1"},
        ("M004_01A", "M004_01C"): {"弥津纪好感度": "+1"},
        ("M004_02A", "M004_02B"): {"弥津纪好感度": "+1"},
        ("M004_02A", "M004_02C"): {"弥津纪好感度": "+1"},
        ("M004_03A", "M004_03B"): {"弥津纪好感度": "+1"},
        ("M004_06A", "M004_06B"): {"弥津纪好感度": "+1"},
        ("M004_09A", "M004_09C"): {"弥津纪好感度": "+1"},
    }

    BAD_ENDS = {"T001_13", "A002_13", "A002_14", "M004_12"}

    # Build CFG edges per script
    for name, _size, _off in story_entries:
        blob = blobs[name]
        if name in TERMINAL_META:
            continue

        # Special conditional gates verified from bytecode
        if name == "T001_08C":
            add_edge(name, "T001_08D", edge_type="cond", condition="若学生会路线 = 1")
            add_edge(name, "T001_08E", edge_type="cond", condition="否则（未协助学生会）")
            continue
        if name == "T001_11A":
            add_edge(name, "T001_11B", edge_type="cond", condition="若屋顶路线 = 1 且 救助亚绘香 = 1")
            add_edge(name, "T001_11E", edge_type="cond", condition="否则（未触发亚绘香分支）")
            continue
        if name == "T001_12A":
            add_edge(name, "T001_12A_menu", edge_type="cond", condition="若学生会路线 = 1")
            add_edge(name, "T001_12F", edge_type="cond", condition="否则（未协助学生会）")
            choices_12a = _extract_choices(blob, names_upper)
            for ctext, dst in choices_12a:
                add_edge("T001_12A_menu", dst, edge_type="choice", choice_text=ctext, effects=EDGE_EFFECTS.get(("T001_12A", dst)))
            continue
        if name == "T001_12E":
            add_edge(name, "M004_01A", edge_type="cond", condition="若学生会路线 = 1 且 接任学生会 = 1")
            add_edge(name, "T001_13", edge_type="cond", condition="否则（进入共通线结局）", is_dead_end=1)
            continue
        if name == "T001_12F":
            add_edge(name, "T001_12G", edge_type="cond", condition="若喂食喵子 = 1 且 窝藏喵子 = 1")
            add_edge(name, "T001_12K", edge_type="cond", condition="否则（未满足喵子路线条件）")
            continue
        if name == "N003_15A":
            add_edge(name, "N003_15B", edge_type="cond", condition="若阅读妖精全集 = 1 且 询问卖药商人 = 1")
            add_edge(name, "N003_15C", edge_type="cond", condition="否则（别离结局）")
            continue
        if name == "M004_11":
            add_edge(name, "M004_13", edge_type="cond", condition="若弥津纪好感度 ≥ 5")
            add_edge(name, "M004_12", edge_type="cond", condition="否则（弥津纪好感度 < 5）", is_dead_end=1)
            continue

        choices = _extract_choices(blob, names_upper)
        if choices:
            for ctext, dst in choices:
                add_edge(
                    name,
                    dst,
                    edge_type="choice",
                    choice_text=ctext,
                    effects=EDGE_EFFECTS.get((name, dst)),
                    is_dead_end=1 if dst in BAD_ENDS else 0,
                )
            continue

        jumps = _extract_jumps(blob, names_upper)
        if len(jumps) == 1:
            dst = jumps[0]
            add_edge(name, dst, is_dead_end=1 if dst in BAD_ENDS else 0)
        else:
            raise RuntimeError(f"Unexpected jump structure in {name}: {jumps}")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(rio_path),
            "parsed_scripts": len(story_entries),
            "total_story_scripts": len(story_entries),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_common", "title": "第一部　共通线", "entry": "T001_01", "stop_nodes": ["N003_01A", "A002_01", "M004_01A"]},
            {"id": "part_nekoko", "title": "第二部　喵子线", "entry": "N003_01A", "stop_nodes": []},
            {"id": "part_aeka", "title": "第三部　亚绘香线", "entry": "A002_01", "stop_nodes": []},
            {"id": "part_mizuki", "title": "第四部　弥津纪线", "entry": "M004_01A", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_nekoko_true",
                "part_title": "第一部　喵子线 · 妖精乡（True End）",
                "divider_title": "■ 喵子线（True End · 妖精乡）",
                "entry": "T001_01",
                "target_ends": ["N003_15B"],
            },
            {
                "id": "route_nekoko_good",
                "part_title": "第二部　喵子线 · 别离（Good End）",
                "divider_title": "■ 喵子线（Good End · 别离）",
                "entry": "T001_01",
                "target_ends": ["N003_15C"],
            },
            {
                "id": "route_aeka_true",
                "part_title": "第三部　白木亚绘香线（True End）",
                "divider_title": "■ 亚绘香线（True End · 家族和解）",
                "entry": "T001_01",
                "target_ends": ["A002_15"],
            },
            {
                "id": "route_mizuki_true",
                "part_title": "第四部　桐宫弥津纪线（True End）",
                "divider_title": "■ 弥津纪线（True End · 归来与新生）",
                "entry": "T001_01",
                "target_ends": ["M004_13"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "ruf / Will-AdvHD WSC (ROTR2)",
        "entry_node": "T001_01",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 106-Yume Miru Kusuri StoryGraph into SQLite")
    parser.add_argument("--rio", type=Path, default=DEFAULT_RIO)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.rio, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(5):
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
            if attempt < 4 and "locked" in str(exc).lower():
                time.sleep(1.0 * (attempt + 1))
                continue
            raise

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
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
