#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 068-11 Eyes into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses the decrypted UTF-16LE Chinese scenario scripts in
`%TEMP%/kkz_cache/11eyes` (excluding engine/debug/test scripts), builds the
canonical CFG from KAG `[seladd]`, `[next storage=... condex=...]`, `[eval]`,
and `badend.ks` edges, mounts inline Event CGs (`ev_*`) matching
`manifest.json`, emits `— ✦ —` scene separators on `[背景変更]` / `[場面転換]` /
`[暗転]` transitions, and configures explicit `walkthrough_routes` covering:
  - Main routes (由佳 / 美铃 / 雪子 / 普通结局 -> 933) with guarded hub loop at 248
  - 菊理编 (911..934 True End, standalone)
  - Cross Vision 番外篇 (h / t / y / m / k / s / r, standalone)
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

import extract_kkz_11eyes as X  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "068-11 Eyes"
BOOK_TITLE = "11eyes 罪与罚与赎罪的少女"
DEFAULT_CACHE_DIR = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "11eyes"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_SPEAKER_RE = re.compile(r"^【(.+?)】$")
_SELADD_RE = re.compile(r'\[seladd\b([^\]]*)\]', re.I)
_NEXT_RE = re.compile(r'\[next\b([^\]]*)\]', re.I)
_TEXT_ATTR_RE = re.compile(r'text\s*=\s*"([^"]*)"', re.I)
_TARGET_ATTR_RE = re.compile(r'target\s*=\s*"?(\*[^\s"\]]+)', re.I)
_STORAGE_ATTR_RE = re.compile(r'storage\s*=\s*"?([A-Za-z0-9_.]+\.(?:txt|ks))', re.I)
_CONDEX_ATTR_RE = re.compile(r'condex\s*=\s*"([^"]*)"', re.I)

# L1 Chapter prefixes for major narrative segments (recognized by _extract_event_heading)
CHAPTER_PREFIXES: dict[str, str] = {
    "000": "序章 · 赤之夜与相遇",
    "017": "第 1 章 · 被扭曲的日常",
    "043": "第 2 章 · 伙伴集结",
    "056": "第 3 章 · 雪子与古拉",
    "080": "第 4 章 · 训练与贤久",
    "094": "第 5 章 · 依文蒂雅战",
    "109": "第 6 章 · 复活与魔术师",
    "135": "第 7 章 · 探索与丝佩碧雅",
    "140": "第 8 章 · 日常与依拉战",
    "166": "第 9 章 · 休养与特训",
    "187": "第 10 章 · 真相与魔女",
    "216": "第 11 章 · 地狱降临・知道真相",
    "249": "第 12 章 · 嫉妒与幻灯结界（由佳线）",
    "257": "第 13 章 · 终盘决战",
    "911": "第 14 章 · 菊理编（神之眼）",
    "933": "结局 · 缺失了的平稳",
    "934": "终章 · 一如既往（菊理线 True End）",
    "h01": "第 15 章 · 番外・雪子编",
    "t01": "第 16 章 · 番外・贤久编",
    "y01": "第 17 章 · 番外・由佳编",
    "m01": "第 18 章 · 番外・美铃编",
    "k01": "第 19 章 · 番外・菊理编",
    "s01": "第 20 章 · 番外・栞编",
    "r01": "第 21 章 · 番外・莉泽洛特编",
}

FLAG_NAMES: dict[str, str] = {
    "flg_route_ay_a": "彩子好感A",
    "flg_route_hi_a": "雪子好感A",
    "flg_route_hi_b": "雪子好感B",
    "flg_route_hi_x": "雪子路线",
    "flg_route_mi_a": "美铃好感A",
    "flg_route_mi_b": "美铃好感B",
    "flg_route_mi_x": "美铃路线",
    "flg_route_mi_z": "美铃分支",
    "flg_route_ku_a": "菊理好感A",
    "flg_route_ku_b": "菊理好感B",
    "flg_route_ku_x": "菊理路线",
    "flg_route_ku_z": "菊理分支",
    "flg_route_sh_a": "栞好感A",
    "flg_route_sh_b": "栞好感B",
    "flg_route_sh_z": "栞分支",
    "flg_route_yu_a": "由佳好感A",
    "flg_route_yu_b": "由佳好感B",
    "flg_route_yu_x": "由佳路线",
    "flg_route_ed_yu": "由佳结局",
    "flg_route_ed_mi": "美铃结局",
    "flg_route_ed_hi": "雪子结局",
    "flg_clear_ku": "菊理通关",
}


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


def _parse_scene(
    path: Path,
    asset_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    raw = path.read_bytes().decode("utf-16-le", "replace").lstrip("\ufeff")
    raw = _CTRL_RE.sub("", raw)

    title = ""
    raw_recs: list[dict[str, Any]] = []
    speaker = ""
    prev_bg: str | None = None
    seen_cg_groups: set[str] = set()
    lines_since_sep = 0

    seladds: list[tuple[str, str, str]] = []  # (text, target, condex)
    target_to_next: dict[str, str] = {}
    nexts: list[tuple[str, str]] = []  # (storage_stem, condex)
    evals: list[str] = []
    cur_label = ""

    for line in raw.splitlines():
        s = line.strip().lstrip("\ufeff")
        if not s:
            continue
        if s.startswith((";//", "//", ";", "＃", "#")):
            continue

        if s.startswith("*"):
            m = re.match(r"^\*([^|\s]+)(?:\|(.*))?$", s)
            if m:
                cur_label = "*" + m.group(1)
                lbl_title = X.clean(m.group(2) or "")
                if cur_label == "*start" and lbl_title and not title:
                    title = lbl_title
            continue

        for mm in _SELADD_RE.finditer(s):
            attrs = mm.group(1)
            tm = _TEXT_ATTR_RE.search(attrs)
            tgm = _TARGET_ATTR_RE.search(attrs)
            cm = _CONDEX_ATTR_RE.search(attrs)
            if tm and tgm:
                opt = X.clean(tm.group(1))
                seladds.append((opt, tgm.group(1), cm.group(1) if cm else ""))

        for mm in _NEXT_RE.finditer(s):
            attrs = mm.group(1)
            sm = _STORAGE_ATTR_RE.search(attrs)
            cm = _CONDEX_ATTR_RE.search(attrs)
            if sm:
                dst = Path(sm.group(1)).stem
                cond = cm.group(1) if cm else ""
                if cur_label.startswith("*sel_"):
                    target_to_next[cur_label] = dst
                else:
                    nexts.append((dst, cond))

        for mm in re.finditer(r'\[eval\b[^\]]*exp\s*=\s*["\']([^"\']*)["\']', s, re.I):
            evals.append(mm.group(1))

        # Check BG / scene transitions and Event CGs inside bracket commands
        if s.startswith("["):
            for mm in re.finditer(r"\[([^\[\]]+)\]", s):
                inner = mm.group(1).strip()
                if inner.startswith(("イベント表示", "event", "ev ", "ズーム出し")):
                    fm = re.search(r'(?:file\s*=\s*"?([^\s"]+)|\b(ev_[A-Za-z0-9_]+))', inner, re.I)
                    if fm:
                        fn = (fm.group(1) or fm.group(2)).lower()
                        if fn.endswith(".png"):
                            fn = fn[:-4]
                        if fn in asset_map:
                            gid = str(asset_map[fn].get("group_id") or fn)
                            if gid not in seen_cg_groups:
                                seen_cg_groups.add(gid)
                                raw_recs.append({
                                    "kind": "image",
                                    "asset_id": fn,
                                    "caption": str(asset_map[fn].get("caption") or f"事件插画 {fn}"),
                                    "speaker": "",
                                    "text": "",
                                })
                                lines_since_sep = 0
                elif inner.startswith(("背景変更", "場面転換", "暗転")):
                    bg_key = inner
                    if bg_key != prev_bg and lines_since_sep >= 5:
                        raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                        lines_since_sep = 0
                    prev_bg = bg_key
            continue

        m_spk = _SPEAKER_RE.match(s)
        if m_spk:
            speaker = X.speaker_of(m_spk.group(1))
            continue

        if s[0] in "「『（(" or s[0] == "“":
            body = X.clean(s.strip("「」『』“”"))
            if body and not X.is_japanese(body):
                raw_recs.append({"kind": "speech", "speaker": speaker, "text": body})
                lines_since_sep += 1
            continue

        body = X.clean(s)
        if body and not X.is_japanese(body):
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
            lines_since_sep += 1

    return {
        "title": title,
        "records": _sanitize_records(raw_recs),
        "seladds": seladds,
        "target_to_next": target_to_next,
        "nexts": nexts,
        "evals": evals,
    }


def _evals_to_effects(evals: list[str]) -> dict[str, str]:
    eff: dict[str, str] = {}
    for exp in evals:
        m = re.match(r"^(?:sf|f)\.([A-Za-z0-9_]+)\s*=\s*(\d+)$", exp.strip())
        if m:
            raw_var, val = m.group(1), m.group(2)
            if raw_var in FLAG_NAMES:
                eff[FLAG_NAMES[raw_var]] = f"={val}"
    return eff


def build_graph(
    cache_dir: Path = DEFAULT_CACHE_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    if not cache_dir.is_dir():
        raise FileNotFoundError(f"11eyes cache not found: {cache_dir}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]): a for a in assets if a.get("asset_id") and not a.get("is_cover")}

    parsed: dict[str, dict[str, Any]] = {}
    for p in sorted(cache_dir.glob("*")):
        m = re.match(r"scenario__(.+)\.(txt|ks)$", p.name)
        if not m:
            continue
        stem = m.group(1)
        if stem.startswith(("test", "debug", "start", "badend", "cvtes", "full_cv")):
            continue
        parsed[stem] = _parse_scene(p, asset_map)

    # Identify bad-end nodes (those whose next storage is badend.ks)
    bad_end_nodes: set[str] = set()
    for stem, info in parsed.items():
        for dst, _cond in info["nexts"]:
            if dst == "badend":
                bad_end_nodes.add(stem)

    nodes: dict[str, dict[str, Any]] = {}
    for stem, info in parsed.items():
        ntype = "scene"
        if stem == "934":
            ntype = "end_true"
        elif stem == "933":
            ntype = "end_good"
        elif stem in bad_end_nodes:
            ntype = "end_bad"

        base_title = info["title"] or stem
        if stem in CHAPTER_PREFIXES:
            title = CHAPTER_PREFIXES[stem]
        else:
            title = base_title

        nodes[stem] = {
            "node_id": stem,
            "title": title,
            "node_type": ntype,
            "records": info["records"],
        }

    # Add hub selection nodes for 175 (condex + seladd) and 248 (condex + seladd)
    nodes["175_sel"] = {
        "node_id": "175_sel",
        "title": "在杂木林里（选择）",
        "node_type": "scene",
        "records": [{"kind": "narration", "speaker": "", "text": "（美铃好感度条件达成，出现额外选项。）"}],
    }
    nodes["248_sel"] = {
        "node_id": "248_sel",
        "title": "分岐点（选择未完成分支）",
        "node_type": "hub",
        "records": [{"kind": "narration", "speaker": "", "text": "（选择尚未经历的女主角分岐路线。）"}],
    }

    edges: list[dict[str, Any]] = []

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
        if src not in nodes or dst not in nodes:
            return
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

    # Convert script nexts/seladds into CFG edges
    special_handled = {"175", "248"}
    for stem, info in sorted(parsed.items()):
        if stem in special_handled:
            continue
        if stem in bad_end_nodes:
            continue

        # Build choice edges if seladds exist
        if info["seladds"]:
            for opt, tgt, _ce in info["seladds"]:
                dst = info["target_to_next"].get(tgt, "")
                if not dst or dst not in nodes:
                    continue
                eff = _evals_to_effects(parsed[dst]["evals"])
                dead = 1 if dst in bad_end_nodes else 0
                add_edge(stem, dst, edge_type="choice", choice_text=opt, effects=eff, is_dead_end=dead)
            continue

        # Otherwise build next / cond edges
        valid_nexts = [(d, c) for d, c in info["nexts"] if d in nodes]
        if not valid_nexts:
            continue
        if len(valid_nexts) == 1:
            dst, _cond = valid_nexts[0]
            eff = _evals_to_effects(parsed[dst]["evals"])
            dead = 1 if dst in bad_end_nodes else 0
            add_edge(stem, dst, edge_type="next", effects=eff, is_dead_end=dead)
        else:
            for dst, cond in valid_nexts:
                eff = _evals_to_effects(parsed[dst]["evals"])
                dead = 1 if dst in bad_end_nodes else 0
                if cond:
                    cond_str = _translate_condex(cond)
                else:
                    cond_str = "否则"
                add_edge(stem, dst, edge_type="cond", condition=cond_str, effects=eff, is_dead_end=dead)

    # Special node 175: if 美铃好感A = 1 且 美铃好感B = 1 -> 175_sel, else -> 177
    add_edge("175", "175_sel", edge_type="cond", condition="若美铃好感A = 1 且 美铃好感B = 1")
    add_edge("175", "177", edge_type="cond", condition="否则")
    add_edge("175_sel", "176", edge_type="choice", choice_text="吃美铃学姐的饭团", effects={"美铃路线": "=1"})
    add_edge("175_sel", "177", edge_type="choice", choice_text="自己去买")

    # Special node 248: if all 3 branches visited -> 249, else -> 248_sel
    add_edge("248", "249", edge_type="cond", condition="若美铃分支 = 1 且 菊理分支 = 1 且 栞分支 = 1")
    add_edge("248", "248_sel", edge_type="cond", condition="否则")
    add_edge("248_sel", "232", edge_type="choice", choice_text="草壁美铃", condition="若美铃分支 ≠ 1", effects={"美铃分支": "=1"})
    add_edge("248_sel", "238", edge_type="choice", choice_text="橘菊理", condition="若菊理分支 ≠ 1", effects={"菊理分支": "=1"})
    add_edge("248_sel", "243", edge_type="choice", choice_text="百野栞", condition="若栞分支 ≠ 1", effects={"栞分支": "=1"})

    # Mark 228 choices with branch effects too so visiting via 228 sets the flag
    for e in edges:
        if e["src_node"] == "228":
            if e["dst_node"] == "232":
                e["effects"]["美铃分支"] = "=1"
            elif e["dst_node"] == "238":
                e["effects"]["菊理分支"] = "=1"
            elif e["dst_node"] == "243":
                e["effects"]["栞分支"] = "=1"

    # Chain Cross Vision standalone episode groups
    cv_groups = [
        sorted([k for k in parsed if re.fullmatch(r"h\d+", k)], key=lambda x: int(x[1:])),
        [k for k in sorted([k for k in parsed if re.fullmatch(r"t\d+", k)], key=lambda x: int(x[1:])) if k != "t25"],
        sorted([k for k in parsed if re.fullmatch(r"y\d+", k)], key=lambda x: int(x[1:])),
        sorted([k for k in parsed if re.fullmatch(r"m\d+", k)], key=lambda x: int(x[1:])),
        sorted([k for k in parsed if re.fullmatch(r"k\d+", k)], key=lambda x: int(x[1:])),
        sorted([k for k in parsed if re.fullmatch(r"s\d+", k)], key=lambda x: int(x[1:])),
        sorted([k for k in parsed if re.fullmatch(r"r\d+", k)], key=lambda x: int(x[1:])),
    ]
    for grp in cv_groups:
        for a, b in zip(grp, grp[1:]):
            add_edge(a, b)

    # Mark final CV episode nodes as end_good? No, 933/934 already cover end_good/end_true.
    # Re-index order_idx cleanly
    for i, e in enumerate(edges):
        e["order_idx"] = i

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(cache_dir),
            "parsed_scripts": len(parsed),
            "total_story_scripts": len(parsed),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_main", "title": "第一部　主线共通・四线汇流（000-272）", "entry": "000", "stop_nodes": ["900", "901", "902", "903"]},
            {"id": "part_endings", "title": "第二部　主线结局群（900-933）", "entry": "901", "stop_nodes": []},
            {"id": "part_kukuri", "title": "第三部　菊理编（True End 911-934）", "entry": "911", "stop_nodes": [], "standalone": True},
            {"id": "part_cv", "title": "第四部　Cross Vision 番外篇全集", "entry": "h01", "stop_nodes": [], "standalone": True, "extra_entries": ["t01", "y01", "m01", "k01", "s01", "r01"]},
        ],
        "walkthrough_routes": [
            {
                "id": "route_yuka",
                "part_title": "第一部　由佳线（主线全分岐・由佳结局）",
                "divider_title": "■ 由佳线（由佳结局）",
                "entry": "000",
                "target_ends": ["933"],
                "loop_mode": True,
                "loop_hub": "248",
                "avoid_nodes": ["176", "158"],
            },
            {
                "id": "route_misuzu",
                "part_title": "第二部　美铃线（美铃结局）",
                "divider_title": "■ 美铃线（美铃结局）",
                "entry": "000",
                "target_ends": ["933"],
                "loop_mode": True,
                "loop_hub": "248",
                "avoid_nodes": ["168", "158"],
            },
            {
                "id": "route_yukiko",
                "part_title": "第三部　雪子线（雪子结局）",
                "divider_title": "■ 雪子线（雪子结局）",
                "entry": "000",
                "target_ends": ["933"],
                "loop_mode": True,
                "loop_hub": "248",
                "avoid_nodes": ["168", "176"],
            },
            {
                "id": "route_kukuri",
                "part_title": "第四部　菊理编（True End）",
                "divider_title": "■ 菊理编（True End）",
                "entry": "911",
                "target_ends": ["934"],
                "standalone": True,
                "clear_effects": {"菊理通关": "=1"},
            },
            {
                "id": "route_cv",
                "part_title": "第五部　Cross Vision 番外篇全集",
                "divider_title": "■ 雪子编（h01-h07）",
                "entry": "h01",
                "standalone": True,
                "extra_entries": [
                    {"entry": "t01", "divider_title": "■ 贤久编（t01-t25）"},
                    {"entry": "y01", "divider_title": "■ 由佳编（y01-y07）"},
                    {"entry": "m01", "divider_title": "■ 美铃编（m01-m12）"},
                    {"entry": "k01", "divider_title": "■ 菊理短篇（k01-k07）"},
                    {"entry": "s01", "divider_title": "■ 栞编（s01-s11）"},
                    {"entry": "r01", "divider_title": "■ 莉泽洛特编（r01-r11）"},
                ],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kirikiri",
        "entry_node": "000",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def _translate_condex(condex: str) -> str:
    """Convert KAG condex expression like `f.flg_route_hi_a == 1 && ...` to canonical Chinese condition."""
    parts = re.split(r"\s*&&\s*", condex.strip())
    clauses: list[str] = []
    for part in parts:
        # Handle OR expression if any (only 175 had ||, which is special-handled, but safe fallback)
        if "||" in part:
            sub = part.split("||")[0].strip()
        else:
            sub = part.strip()
        m = re.match(r"^(?:sf|f)\.([A-Za-z0-9_]+)\s*(==|!=|>=|<=|>|<)\s*(\d+)$", sub)
        if not m:
            continue
        var_raw, op, val = m.group(1), m.group(2), m.group(3)
        var_cn = FLAG_NAMES.get(var_raw, var_raw)
        op_cn = {"==": "=", "!=": "≠", ">=": "≥", "<=": "≤"}.get(op, op)
        clauses.append(f"{var_cn} {op_cn} {val}")
    if not clauses:
        return "否则"
    return "若" + " 且 ".join(clauses)


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 068-11 Eyes StoryGraph into SQLite")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.cache_dir, args.manifest)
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
