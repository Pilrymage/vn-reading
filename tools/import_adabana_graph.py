#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 038-Adabana Odd Tales into StoryGraphDB (Tier 2 Walkthrough-ready).

Combines:
- `data.arc` (`NAME_CS.MAP` character roster + 39 `S*_CS.MAP` UTF-16LE StringMaps)
- `script.arc` (39 `S*.MES` bytecode streams for exact speaker attribution via
  `NAME_CS.MAP` IDs, inline Event CGs `ev*.akb`, `bg*.akb` scene transitions, and
  branching CFG including the 夢/現 choice in `S05_06`)
- `data/cg_assets/038-Adabana Odd Tales/manifest.json`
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

import engine_liarsoft_gsi as gsi  # noqa: E402
from extract_adabana import clean as ada_clean  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "038-Adabana Odd Tales"
BOOK_TITLE = "徒花异谭（Adabana Odd Tales）"
DEFAULT_GAME = Path(r"F:\Galgame\_extract\038-Adabana Odd Tales\Adabana Odd Tales")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_BG_RE = re.compile(r"^bg(\d{2}_\d{2})")

SCENE_ORDER = [
    "S00_01", "S01_01", "S01_02",
    "S02_01", "S02_02", "S02_03", "S02_04", "S02_05", "S02_06", "S02_07", "S02_08",
    "S03_01", "S03_02", "S03_03", "S03_04", "S03_05", "S03_06", "S03_07", "S03_08",
    "S04_01", "S04_02", "S04_03", "S04_04", "S04_05", "S04_06", "S04_07", "S04_08",
    "S05_01", "S05_02", "S05_03", "S05_04", "S05_05", "S05_06",
    "S05_07", "S05_08", "S05_09", "S05_10", "S05_11", "S05_12",
]

CHAPTER_TITLES: dict[str, str] = {
    "S00_01": "序章 · 夜行列车",
    "S01_01": "序章 · 深秋的森林与旧仓库",
    "S02_01": "第 1 章 · 开花爷爷",
    "S03_01": "第 2 章 · 龙宫",
    "S04_01": "第 3 章 · 瓜子姬",
    "S05_01": "第 4 章 · 桃太郎",
    "S05_09": "结局 · 徒花 Bad End（未尽之梦）",
    "S05_10": "结局 · 梦境结局（Dream End）",
    "S05_11": "终章 · 大风暴与重逢",
    "S05_12": "终章 · 徒花（True End）",
}


def _dec_name(raw_name: str | bytes) -> str:
    if isinstance(raw_name, str):
        raw_bytes = raw_name.encode("latin-1")
    else:
        raw_bytes = raw_name
    nl = len(raw_bytes)
    return bytes((b + (nl - i)) & 0xFF for i, b in enumerate(raw_bytes)).decode("cp932", "replace")


def _clean_text(s: str) -> str:
    return _CTRL_RE.sub("", ada_clean(s)).strip()


def _strip_outer_quotes(text: str) -> str:
    t = text.strip()
    for oq, cq in (("“", "”"), ("「", "」"), ("『", "』")):
        if t.startswith(oq) and t.endswith(cq) and len(t) > 2:
            inner = t[1:-1]
            if oq not in inner and cq not in inner:
                return inner.strip()
    return t


def _strip_spoken_quotes(text: str) -> str:
    """Strip outer quotes (including quote-typo lines like leading/trailing ” or mismatched “...」)."""
    t = _strip_outer_quotes(text)
    if t.startswith("“") and t.endswith(("”", "」")) and "”" not in t[1:-1]:
        return t[1:-1].strip()
    if t.startswith("“") and t.endswith("）") and "（" not in t and "”" not in t:
        return t[1:-1].strip()
    if t.startswith("“") and "”" not in t:
        return t[1:].strip()
    if t.endswith("”") and "“" not in t:
        t = t[:-1].strip()
    if t.startswith("”") and "“" not in t:
        t = t[1:].strip()
    return t


def _parse_scene(
    sc: str,
    sm: list[str],
    mes_data: bytes,
    c7d: dict[int, str],
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Align MES bytecode tokens with `S*_CS.MAP` to extract speakers, CGs, and scene_seps."""
    _, _, _, toks = gsi.mes_tokens(mes_data)

    raw_recs: list[dict[str, Any]] = []
    cur_spk = ""
    cur_li: int | None = None
    emitted_li: set[int] = set()
    prev_ev: str | None = None
    prev_bg: str | None = None
    lines_since_sep = 0
    saw_content = False

    for j in range(len(toks)):
        op = toks[j][1]
        val = toks[j][3]

        # CALL 29 (0x18) setup calls before 0x32 <gk>, 0x32 3, 0x17:
        #   arg2 == 1 -> speaker ID into NAME_CS.MAP
        #   arg2 == 0 -> exact 0-based index into S*_CS.MAP
        if (
            j + 5 < len(toks)
            and op == 0x32
            and toks[j + 1][1] == 0x32
            and toks[j + 2][1] == 0x32
            and toks[j + 2][3] == 10
            and toks[j + 3][1] == 0x32
            and toks[j + 3][3] == 13
        ):
            is_call29 = (
                toks[j + 4][1] == 0x32 and toks[j + 4][3] == 29 and toks[j + 5][1] == 0x18
            ) or (
                j + 6 < len(toks)
                and toks[j + 4][1] == 0x34
                and toks[j + 5][1] == 0x32
                and toks[j + 5][3] == 29
                and toks[j + 6][1] == 0x18
            )
            if is_call29:
                arg2 = toks[j + 1][3]
                if arg2 == 1:
                    cur_spk = _clean_text(c7d.get(val, ""))
                    continue
                if arg2 == 0:
                    cur_li = val
                    continue

        # Image / Background PUSHSTR
        if op == 0x33 and isinstance(val, (bytes, bytearray)) and val.lower().endswith(b".akb"):
            fname = val.decode("cp932", "replace").lower()
            stem = Path(fname).stem
            if stem.startswith("ev") and stem in asset_map and stem != prev_ev:
                cap = str(asset_map[stem].get("caption") or f"事件插画 {stem.upper()}")
                raw_recs.append({
                    "kind": "image",
                    "asset_id": stem,
                    "caption": cap,
                    "speaker": "",
                    "text": "",
                })
                prev_ev = stem
                saw_content = True
            else:
                m_bg = _BG_RE.match(stem)
                if m_bg:
                    bgk = m_bg.group(1)
                    if (
                        bgk != "00_00"
                        and prev_bg is not None
                        and bgk != prev_bg
                        and lines_since_sep >= 12
                    ):
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        lines_since_sep = 0
                    prev_bg = bgk
                    prev_ev = None
                elif stem in ("black", "white") and saw_content and lines_since_sep >= 18:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
            continue

        # StringMap display call: 0x32 <gk>, 0x32 3, 0x17
        if j >= 2 and op == 0x17 and toks[j - 1][1] == 0x32 and toks[j - 1][3] == 3 and toks[j - 2][1] == 0x32:
            li = cur_li
            if li is not None and 0 <= li < len(sm) and li not in emitted_li:
                emitted_li.add(li)
                body = _clean_text(sm[li])
                # Filter out S00_01_CS.MAP[57] leftover font-test string
                if body and not (sc == "S00_01" and li == 57) and body != "０１２３４５６７８９—":
                    if body.startswith("【") and body.endswith("】"):
                        raw_recs.append({"kind": "text", "speaker": "", "text": body})
                    elif cur_spk:
                        # Keep voiced inner monologues wrapped in （…） as clean narration
                        if body.startswith("（") and body.endswith("）"):
                            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
                        else:
                            raw_recs.append({
                                "kind": "speech",
                                "speaker": cur_spk,
                                "text": _strip_spoken_quotes(body),
                            })
                    elif body.startswith(("“", "「")) and body.endswith(("”", "」")) and len(body) > 2:
                        raw_recs.append({"kind": "speech", "speaker": "", "text": body})
                    else:
                        raw_recs.append({"kind": "narration", "speaker": "", "text": body})
                    lines_since_sep += 1
                    saw_content = True
            cur_spk = ""
            cur_li = None

    # Include the final prompt line at the end of S05_06 right before the 夢/現 choice
    if sc == "S05_06" and len(sm) >= 3 and (len(sm) - 3) not in emitted_li:
        prompt_body = _clean_text(sm[-3])
        if prompt_body == "应该要写下的文字是──":
            raw_recs.append({"kind": "narration", "speaker": "", "text": prompt_body})

    # Sanitize scene_seps: never leading/trailing, never consecutive, never adjacent to image,
    # and never within 3 prose lines of a node boundary.
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image" or (prev.get("kind") == "section" and prev.get("role") == "scene_sep"):
                continue
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()

    # Drop intra-scene seps too close (< 4 lines) to the start or end of a node
    final_recs: list[dict[str, Any]] = []
    for idx, rec in enumerate(cleaned):
        if rec.get("kind") == "section" and rec.get("role") == "scene_sep":
            before_cnt = sum(1 for r in final_recs if r.get("kind") in ("speech", "narration", "text"))
            after_cnt = sum(1 for r in cleaned[idx + 1 :] if r.get("kind") in ("speech", "narration", "text"))
            if before_cnt < 4 or after_cnt < 4:
                continue
        final_recs.append(rec)
    return final_recs


def build_graph(game_dir: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    d_entries, d_blob = gsi.read_arc(game_dir / "data.arc")
    c7d: dict[int, str] = {}
    sms: dict[str, list[str]] = {}
    for raw_name, sz, dsz, off in d_entries:
        dn = _dec_name(raw_name)
        if dn == "NAME_CS.MAP":
            raw = gsi.lzss_decompress(d_blob[off : off + sz], capacity=dsz)
            cnt = int.from_bytes(raw[0:4], "little")
            for i in range(cnt):
                k, o = struct.unpack_from("<II", raw, 4 + i * 8)
                e = o
                while e + 1 < len(raw) and raw[e : e + 2] != b"\x00\x00":
                    e += 2
                c7d[k] = raw[o:e].decode("utf-16-le")
        elif dn.endswith("_CS.MAP") and dn.startswith("S"):
            raw = gsi.lzss_decompress(d_blob[off : off + sz], capacity=dsz)
            sm = gsi.parse_stringmap(raw)
            if sm:
                sms[dn[:-7].upper()] = sm

    s_entries, s_blob = gsi.read_arc(game_dir / "script.arc")
    mes_map: dict[str, bytes] = {}
    for raw_name, sz, dsz, off in s_entries:
        dn = _dec_name(raw_name)
        if dn.startswith("S") and dn.endswith(".MES"):
            mes_map[dn[:-4].upper()] = gsi.lzss_decompress(s_blob[off : off + sz], capacity=dsz)

    nodes: dict[str, dict[str, Any]] = {}

    for sc in SCENE_ORDER:
        recs = _parse_scene(sc, sms[sc], mes_map[sc], c7d, asset_map)
        ntype = "scene"
        if sc == "S05_09":
            ntype = "end_bad"
        elif sc == "S05_10":
            ntype = "end_good"
        elif sc == "S05_12":
            ntype = "end_true"
        nodes[sc] = {
            "title": CHAPTER_TITLES.get(sc, sc),
            "node_type": ntype,
            "records": recs,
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
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Spine + volume branches + S05_06 夢/現 choice
    linear_pairs = [
        ("S00_01", "S01_01"),
        ("S01_01", "S01_02"),
        ("S01_02", "S02_01"),
        ("S02_01", "S02_02"),
        ("S02_02", "S02_03"),
        ("S02_03", "S02_04"),
        ("S02_04", "S02_05"),
        ("S02_05", "S02_06"),
        ("S02_07", "S03_01"),
        ("S02_08", "S03_01"),
        ("S03_01", "S03_02"),
        ("S03_02", "S03_03"),
        ("S03_03", "S03_04"),
        ("S03_04", "S03_05"),
        ("S03_05", "S03_06"),
        ("S03_07", "S04_01"),
        ("S03_08", "S04_01"),
        ("S04_01", "S04_02"),
        ("S04_02", "S04_03"),
        ("S04_03", "S04_04"),
        ("S04_04", "S04_05"),
        ("S04_05", "S04_06"),
        ("S04_07", "S05_01"),
        ("S04_08", "S05_01"),
        ("S05_01", "S05_02"),
        ("S05_02", "S05_03"),
        ("S05_03", "S05_04"),
        ("S05_04", "S05_05"),
        ("S05_05", "S05_06"),
        ("S05_11", "S05_12"),
    ]
    for s, d in linear_pairs:
        add_edge(s, d)

    # Fairy tale branches (reality/truth variants vs dream variants, verified from script.arc):
    #   Ch.1: var[112]==1 (「……」) && var[123]==1 (「想看看原本的故事发展」) -> S02_07 (var[191]=1), else -> S02_08 (var[199]=1)
    #   Ch.2: var[212]==1 (「我为公主担心」) && var[221]==1 (「感觉到了死心」) -> S03_07 (var[291]=1), else -> S03_08 (var[299]=1)
    #   Ch.3: var[312]==1 (「强行介入」) && var[322]==1 (「侧耳聆听」) -> S04_07 (var[391]=1), else -> S04_08 (var[399]=1)
    add_edge(
        "S02_06",
        "S02_07",
        edge_type="choice",
        choice_text="第一卷·现实分支（选「……」＋「想看看原本的故事发展」）",
        effects={"真相进度": "+1"},
    )
    add_edge(
        "S02_06",
        "S02_08",
        edge_type="choice",
        choice_text="第一卷·梦境分支（其余选项组合）",
        effects={"梦境进度": "+1"},
    )

    add_edge(
        "S03_06",
        "S03_07",
        edge_type="choice",
        choice_text="第二卷·现实分支（选「我为公主担心」＋「感觉到了死心」）",
        effects={"真相进度": "+1"},
    )
    add_edge(
        "S03_06",
        "S03_08",
        edge_type="choice",
        choice_text="第二卷·梦境分支（其余选项组合）",
        effects={"梦境进度": "+1"},
    )

    add_edge(
        "S04_06",
        "S04_07",
        edge_type="choice",
        choice_text="第三卷·现实分支（选「强行介入」＋「侧耳聆听」）",
        effects={"真相进度": "+1"},
    )
    add_edge(
        "S04_06",
        "S04_08",
        edge_type="choice",
        choice_text="第三卷·梦境分支（其余选项组合）",
        effects={"梦境进度": "+1"},
    )

    # S05_06 genuine choice: 夢 / 現
    add_edge("S05_06", "S05_07", edge_type="choice", choice_text="夢（梦境）")
    add_edge("S05_06", "S05_08", edge_type="choice", choice_text="現（现实）")

    # S05_07 / S05_08 conditional ending gates
    add_edge("S05_07", "S05_10", edge_type="cond", condition="若梦境进度 ≥ 3")
    add_edge("S05_07", "S05_09", edge_type="cond", condition="否则（未集齐全部梦境分支）", is_dead_end=1)

    add_edge("S05_08", "S05_11", edge_type="cond", condition="若真相进度 ≥ 3")
    add_edge("S05_08", "S05_09", edge_type="cond", condition="否则（未集齐全部现实分支）", is_dead_end=1)

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "soft_pagebreak_scene_sep": True,
        "import_meta": {
            "source": str(game_dir),
            "parsed_scripts": len(SCENE_ORDER),
            "total_story_scripts": len(SCENE_ORDER),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_pro", "title": "序章 · 夜行列车与前史", "entry": "S00_01", "stop_nodes": ["S02_01"]},
            {"id": "part_v1", "title": "第一卷 · 开花爷爷", "entry": "S02_01", "stop_nodes": ["S03_01"]},
            {"id": "part_v2", "title": "第二卷 · 龙宫", "entry": "S03_01", "stop_nodes": ["S04_01"]},
            {"id": "part_v3", "title": "第三卷 · 瓜子姬", "entry": "S04_01", "stop_nodes": ["S05_01"]},
            {"id": "part_v4", "title": "第四卷 · 桃太郎", "entry": "S05_01", "stop_nodes": ["S05_09", "S05_10", "S05_11"]},
            {"id": "part_end", "title": "终章 · 徒花", "entry": "S05_11", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_dream",
                "part_title": "第一部　梦境结局路线（Dream End）",
                "divider_title": "■ 梦境结局路线（Dream End）",
                "entry": "S05_07",
                "target_ends": ["S05_10"],
                "avoid_nodes": ["S02_07", "S03_07", "S04_07", "S05_08", "S05_11", "S05_12", "S05_09"],
            },
            {
                "id": "route_true",
                "part_title": "第二部　现实结局路线（True End）",
                "divider_title": "■ 现实结局路线（True End）",
                "entry": "S05_08",
                "target_ends": ["S05_12"],
                "avoid_nodes": ["S02_08", "S03_08", "S04_08", "S05_07", "S05_10", "S05_09"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "gsiwin-silkys-plus (arc + lzss + stringmap + mes)",
        "entry_node": "S00_01",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 038-Adabana Odd Tales StoryGraph into SQLite")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.game_dir, args.manifest)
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
    sp_count = sum(
        sum(1 for r in n["records"] if r.get("kind") == "speech" and r.get("speaker"))
        for n in book["nodes"].values()
    )
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, speakers={sp_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
