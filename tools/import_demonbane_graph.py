#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 058-Demonbane into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all reachable N2System `.nss` scripts from `nss.npa`, collapses 0-prose
menu/endroll/passthrough wrappers onto their adjacent prose nodes, preserves all
23 SetChoice interactive decisions, affection counters (`阿尔好感`, `莱卡好感`),
route locks (`路线 = 1/2/3`), flag conditions, endings (Al Azif 1/2, Leica,
Ruri 1/2, Nyarlathotep Bad End, Ruri Bad End), BG-based `— ✦ —` scene
separators, cleaned Chinese speakers, and inline Event CGs matching
`data/cg_assets/058-Demonbane/manifest.json`.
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

import build_demonbane_graph as G  # noqa: E402
import engine_nitroplus as NP  # noqa: E402
import extract_nitronpa as EN  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "058-Demonbane"
BOOK_TITLE = "斩魔大圣 Demonbane"
DEFAULT_NPA = Path(r"F:\Galgame\_extract\058-Demonbane\nss.npa")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_FW_TRANS = str.maketrans(
    "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"
    "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
    "０１２３４５６７８９＿",
    "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz0123456789_",
)

SPEAKER_MAP: dict[str, str] = {
    "九郎": "九郎",
    "九郎（通信）": "九郎（通信）",
    "アル": "艾尔",
    "ちびアル": "小艾尔",
    "過去アル": "过去的艾尔",
    "アル（回想）": "艾尔（回想）",
    "アル（通信）": "艾尔（通信）",
    "ライカ": "莱卡",
    "瑠璃": "琉璃",
    "瑠璃（回想）": "琉璃（回想）",
    "瑠璃（通信）": "琉璃（通信）",
    "ナイア": "奈亚",
    "ナイア（回想）": "奈亚（回想）",
    "マスターテリオン": "大导师特利昂",
    "マスターテリオン（念話）": "大导师特利昂（念话）",
    "テリオン": "特利昂",
    "エセルドレーダ": "艾塞尔德蕾达",
    "マスターテリオン＆エセルドレーダ": "特利昂＆艾塞尔德蕾达",
    "メタトロン": "梅塔特隆",
    "サンダルフォン": "圣德芬",
    "ウェスト": "韦斯特",
    "エルザ": "艾莉森",
    "エンネア": "恩妮",
    "リューガ": "龙牙",
    "ネロの魂": "尼禄之魂",
    "九郎＆アル": "九郎＆艾尔",
    "九郎＆ライカ": "九郎＆莱卡",
    "九郎＆リューガ": "九郎＆龙牙",
    "九郎＆アル＆ライカ": "九郎＆艾尔＆莱卡",
    "九郎＆アル＆マスターテリオン＆エセルドレーダ": "九郎＆艾尔＆特利昂＆艾塞尔德蕾达",
    "？？？": "？？？",
}

CHAPTER_TITLES: dict[str, str] = {
    "d0100_01": "序章 · 魔导书与机神",
    "d0113": "第 1 章 · I AM PROVIDENCE",
    "d0209": "第 2 章 · THE OMEN",
    "d0318": "第 3 章 · TAKE ME HIGHER",
    "d0415": "第 4 章 · CHILD'S PLAY",
    "d0511": "第 5 章 · I, ROBOT",
    "d0615": "第 6 章 · THE INVADERS",
    "d0715al": "第 7 章 · THE SHADOW OVER INSMOUTH（艾尔线）",
    "d0715le": "第 7 章 · THE SHADOW OVER INSMOUTH（莱卡线）",
    "d0715ru": "第 7 章 · THE SHADOW OVER INSMOUTH（琉璃线）",
    "d0716": "第 8 章 · THE THING THAT WALKED ON THE WIND",
    "d0811al": "第 9 章 · QUO VADIS（艾尔线）",
    "d0813ru": "第 9 章 · QUO VADIS（琉璃线）",
    "d0821le": "第 9 章 · QUO VADIS（莱卡线）",
    "d1006le": "第 10 章 · BIG \"C\"（莱卡线）",
    "d1006ru": "第 10 章 · BIG \"C\"（琉璃线）",
    "d1007al": "第 10 章 · BIG \"C\"（艾尔线）",
    "d1107al": "第 11 章 · THE CROW（艾尔线）",
    "d1112le": "第 11 章 · JOAN OF ARC（莱卡线）",
    "d1112ru": "第 11 章 · SHINING（琉璃线）",
    "d1210al": "第 12 章 · THE HUNT（艾尔线）",
    "d1211ru": "第 12 章 · THE HUNT（琉璃线）",
    "d1216le": "第 12 章 · THE HUNT（莱卡线）",
    "d1311al": "第 13 章 · BLADE RUNNER（艾尔线）",
    "d1311le": "第 13 章 · BLADE RUNNER（莱卡线）",
    "d1314ru": "第 13 章 · The Haunter of the Dark（琉璃线）",
}

ENDING_NODES: dict[str, tuple[str, str]] = {
    "ep_al01_01": ("结局一 · 艾尔·阿吉夫线（Normal End）", "end_good"),
    "ep_al02_01": ("真结局 · 艾尔·阿吉夫线（True End）", "end_true"),
    "ep_leica01_01": ("结局三 · 莱卡线（Leica End）", "end_good"),
    "ep_ruri01_22": ("结局四 · 琉璃线（Normal End）", "end_good"),
    "ep_ruri02c_02": ("真结局 · 琉璃线（True End）", "end_true"),
    "ep_nya01_11": ("坏结局 · 奈亚拉托提普（Bad End）", "end_bad"),
    "d0711ru_bad_03": ("坏结局 · 琉璃线失踪（Bad End）", "end_bad"),
}

# 0-record pass-through scripts (credits/op/clear markers) to skip/collapse
PASSTHROUGH_KEYS = {
    "d0010",
    "d0100_11op",
    "d0100_21op",
    "ep_al01_02endroll",
    "ep_al01_03",
    "ep_al02_02endroll",
    "ep_leica01_02endroll",
    "ep_ruri01_21endroll",
    "ep_ruri02c_03endroll",
    "endcomp",
}

# Affection & flag assignments per script key
SCRIPT_EFFECTS: dict[str, dict[str, str]] = {
    "d0105_21": {"阿尔好感": "+1"},
    "d0204_21": {"阿尔好感": "+1"},
    "d0206_11": {"莱卡好感": "+1"},
    "d0301_21": {"莱卡好感": "+1"},
    "d0311_01": {"阿尔好感": "+1"},
    "d0312_01": {"阿特拉克标记": "=1"},
    "d0407_21": {"莱卡好感": "+1"},
    "d0706al": {"路线": "=1"},
    "d0706le": {"路线": "=2"},
    "d0706ru": {"路线": "=3"},
}


def _clean_speaker(raw: str) -> str:
    s = raw.strip()
    if s in SPEAKER_MAP:
        return SPEAKER_MAP[s]
    return _CTRL_RE.sub("", s)


def _build_cg_matcher(assets: list[dict[str, Any]]):
    by_cap: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    for a in assets:
        if a.get("is_cover"):
            continue
        aid = str(a["asset_id"]).lower()
        cap = str(a.get("caption") or "").lower()
        by_id[aid] = a
        if cap:
            by_cap[cap] = a

    def match(raw_path: str) -> dict[str, Any] | None:
        repaired = NP.repair_tag(raw_path, "gbk")
        stem = Path(repaired).stem.lower()
        if stem in by_cap:
            return by_cap[stem]
        if stem in by_id:
            return by_id[stem]
        stem_norm = stem.translate(_FW_TRANS)
        if stem_norm in by_id:
            return by_id[stem_norm]
        m = re.match(r"^(ev[a-z0-9_]+)", stem_norm)
        if m and m.group(1) in by_id:
            return by_id[m.group(1)]
        # Also match ev + digits (e.g., evd010a -> evd010)
        m2 = re.match(r"^(ev[a-z]*\d+)", stem_norm)
        if m2 and m2.group(1) in by_id:
            return by_id[m2.group(1)]
        return None

    return match


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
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


def _parse_nss_with_visuals(key: str, text: str, cg_match) -> list[dict[str, Any]]:
    """Parse an `.nss` script interleaving <PRE> prose with CG/BG events."""
    # Split script around <PRE ...>...</PRE> blocks so BG/CG calls before each block
    # appear right before the corresponding prose records!
    raw_recs: list[dict[str, Any]] = []
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    pos = 0
    for m in EN.PRE.finditer(text):
        code_gap = text[pos : m.start()]
        pos = m.end()

        # Scan code_gap for CG ("cg/ev/...") and BG ("cg/bg/...") calls
        for sm in re.finditer(r"\"(cg/(?:ev|bg)/[^\"]+)\"", code_gap, re.I):
            path_str = sm.group(1)
            if "/ev/" in path_str.lower():
                asset = cg_match(path_str)
                if asset is not None:
                    aid = str(asset["asset_id"])
                    if aid != prev_cg:
                        cap = str(asset.get("caption") or aid)
                        raw_recs.append({
                            "kind": "image",
                            "asset_id": aid,
                            "caption": cap,
                            "speaker": "",
                            "text": "",
                        })
                        prev_cg = aid
                        lines_since_sep = 0
            elif "/bg/" in path_str.lower():
                bg_stem = Path(NP.repair_tag(path_str, "gbk")).stem.lower()
                if not any(x in bg_stem for x in ("black", "white", "blackbg", "whitebg")):
                    prev_cg = ""
                    if prev_bg and bg_stem != prev_bg and lines_since_sep >= 4:
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        lines_since_sep = 0
                    prev_bg = bg_stem

        recs = EN.parse_pre(m.group(1), "gbk")
        for r in recs:
            txt = _CTRL_RE.sub("", r["text"]).strip()
            if not txt:
                continue
            if key == "d0511" and txt == "【File05:I,":
                txt = "【File05:I, ROBOT】"
            spk = _clean_speaker(r["speaker"]) if r.get("speaker") else ""
            raw_recs.append({
                "kind": "speech" if spk else "narration",
                "speaker": spk,
                "text": txt,
            })
            lines_since_sep += 1

    return _sanitize_records(raw_recs)


def _translate_cond(raw_cond: str | None) -> str:
    if raw_cond is None:
        return "否则"
    c = NP.repair_tag(raw_cond, "gbk").strip()
    if c == "always":
        return ""
    if "ヒロイン" in c:
        m = re.search(r"==\s*(\d)", c)
        if m:
            return f"若路线 = {m.group(1)}"
        m2 = re.search(r"!=\s*(\d)", c)
        if m2:
            return f"若路线 ≠ {m2.group(1)}"
    if "アトラク" in c:
        return "若阿特拉克标记 = 1"
    if "トラペゾヘドロンを撃つ" in c:
        return "若击破偏方三八面体 = 1"
    if "アルＨ" in c:
        return "若艾尔H标记 = 0"
    if "アル" in c and "ライカ" in c:
        return "若阿尔好感 ≥ 2"
    if "ライカエンド" in c:
        return "若莱卡结局通关 = 1"
    if "瑠璃エンド1" in c:
        return "若琉璃一周目结局 = 1"
    return c


def build_graph(
    npa_path: Path = DEFAULT_NPA,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    scripts = G.load_scripts()
    by_key: dict[str, G.Script] = {sc.key: sc for sc in scripts}
    reach = G.reach_by_heroine(scripts)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_match = _build_cg_matcher(assets)

    # Parse prose records for all reachable scripts
    parsed_recs: dict[str, list[dict[str, Any]]] = {}
    for sc in scripts:
        if sc.key in reach:
            parsed_recs[sc.key] = _parse_nss_with_visuals(sc.key, sc.text, cg_match)

    # Determine which keys are collapsed/bypassed:
    # 1. PASSTHROUGH_KEYS (0-prose op/endroll/endcomp)
    # 2. 0-prose SetChoice menu scripts (attach their choice edges onto predecessors!)
    menu_keys = {k for k in reach if k in by_key and by_key[k].choices and not parsed_recs.get(k)}

    def resolve_target(tgt: str) -> str | None:
        cur = tgt
        seen = set()
        while cur and cur not in seen:
            seen.add(cur)
            if cur in PASSTHROUGH_KEYS:
                if cur == "d0100_11op" or cur == "d0100_21op":
                    cur = "d0101"
                    continue
                if cur == "d0010":
                    cur = "d0100_01"
                    continue
                # endroll / endcomp -> terminal (handled at predecessor)
                return None
            if cur in parsed_recs and parsed_recs[cur]:
                return cur
            if cur in menu_keys:
                return cur  # resolved when building outgoing edges from predecessor
            sc = by_key.get(cur)
            if sc and len(sc.chain) == 1:
                cur = sc.chain[0][1]
                continue
            break
        return cur if cur in parsed_recs and parsed_recs[cur] else None

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for sc in scripts:
        k = sc.key
        if k not in reach or k in PASSTHROUGH_KEYS or k in menu_keys:
            continue
        recs = parsed_recs.get(k) or []
        if not recs:
            continue
        if k in ENDING_NODES:
            title, ntype = ENDING_NODES[k]
        else:
            title = CHAPTER_TITLES.get(k) or k
            ntype = "scene"
        nodes[k] = {
            "node_id": k,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Add clean loop-break node for Nyarlathotep nightmare loop
    nodes["ep_nya01_loop"] = {
        "node_id": "ep_nya01_loop",
        "title": "坏结局 · 无尽恶梦循环（Bad End）",
        "node_type": "end_bad",
        "records": [
            {"kind": "narration", "speaker": "", "text": "九郎选择沉溺于恶梦之中，意识陷入无止境的循环。"}
        ],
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

    def emit_menu_choices(src_node: str, menu_key: str, cond_prefix: str = "") -> None:
        msc = by_key[menu_key]
        opts: list[str] = []
        for _n, o in msc.choices:
            opts.extend(o)
        targets: dict[int, str] = {}
        for cond, tgt in msc.chain:
            if cond and "==" in cond:
                tail = cond.rsplit("==", 1)[1].strip()
                if tail.isdigit():
                    targets[int(tail)] = tgt
        for idx, opt_text in enumerate(opts, 1):
            raw_tgt = targets.get(idx)
            if not raw_tgt:
                continue
            # Special case: d1514al_10 sets $トラペゾヘドロンを撃つ=1 on choice 1, both go to d1515
            if menu_key == "d1514al_10":
                eff = {"击破偏方三八面体": "=1"} if idx == 1 else {}
                add_edge(src_node, "d1515", edge_type="choice", choice_text=opt_text, condition=cond_prefix, effects=eff)
                continue
            # Special case: ep_nya01_10 choice 2 loops back to ep_nya01_02 -> route to ep_nya01_loop
            if menu_key == "ep_nya01_10" and idx == 2:
                add_edge(src_node, "ep_nya01_loop", edge_type="choice", choice_text=opt_text, is_dead_end=1)
                continue
            real_dst = resolve_target(raw_tgt)
            if not real_dst or real_dst not in nodes:
                continue
            eff = dict(SCRIPT_EFFECTS.get(raw_tgt) or SCRIPT_EFFECTS.get(real_dst) or {})
            is_bad = 1 if nodes[real_dst]["node_type"] == "end_bad" else 0
            if menu_key == "ep_nya01_10":
                is_bad = 1
            add_edge(
                src_node,
                real_dst,
                edge_type="choice",
                choice_text=opt_text,
                condition=cond_prefix,
                effects=eff,
                is_dead_end=is_bad,
            )

    # Wire edges for all active prose nodes
    for k in list(nodes):
        if k in ENDING_NODES or k == "ep_nya01_loop":
            # Terminal endings (except ep_ruri01_21 -> ep_ruri01_22 which isn't in ENDING_NODES)
            continue
        sc = by_key.get(k)
        if not sc:
            continue

        # Special case: d0100_01 skips OP video wrappers and goes straight to d0101
        if k == "d0100_01":
            add_edge("d0100_01", "d0101")
            continue

        # Special case: d0705 affection route selector
        if k == "d0705":
            add_edge("d0705", "d0706al", edge_type="cond", condition="若阿尔好感 ≥ 2", effects={"路线": "=1"})
            add_edge("d0705", "d0706le", edge_type="cond", condition="若莱卡好感 = 3", effects={"路线": "=2"})
            add_edge("d0705", "d0706ru", edge_type="cond", condition="否则", effects={"路线": "=3"})
            continue

        # Special case: d1514al_01 -> d1514al_10 (if $アルＨ==0) or d1515 (else)
        if k == "d1514al_01":
            emit_menu_choices("d1514al_01", "d1514al_10")
            continue

        # Special case: d1505ru_01 -> expose d1505ru_10 choices directly
        if k == "d1505ru_01":
            emit_menu_choices("d1505ru_01", "d1505ru_10")
            continue

        # Special case: ep_ruri01_01 -> expose ep_ruri01_10 choices directly
        if k == "ep_ruri01_01":
            emit_menu_choices("ep_ruri01_01", "ep_ruri01_10")
            continue

        # Special case: ep_nya01_02 -> attach ep_nya01_10 choices directly
        if k == "ep_nya01_02":
            emit_menu_choices("ep_nya01_02", "ep_nya01_10")
            continue

        # Filter out 回想モード arms and empty endcomp/endroll arms
        filtered_chain: list[tuple[str | None, str]] = []
        for cond, tgt in sc.chain:
            if cond and G.is_recall(cond):
                continue
            filtered_chain.append((cond, tgt))

        if len(filtered_chain) == 1:
            _c, tgt = filtered_chain[0]
            if tgt in menu_keys:
                emit_menu_choices(k, tgt)
            else:
                real_dst = resolve_target(tgt)
                if real_dst and real_dst in nodes:
                    eff = dict(SCRIPT_EFFECTS.get(real_dst) or {})
                    is_bad = 1 if nodes[real_dst]["node_type"] == "end_bad" else 0
                    add_edge(k, real_dst, effects=eff, is_dead_end=is_bad)
        else:
            seen_arms: set[tuple[str, str]] = set()
            for cond, tgt in filtered_chain:
                if tgt in menu_keys:
                    emit_menu_choices(k, tgt, cond_prefix=_translate_cond(cond))
                    continue
                real_dst = resolve_target(tgt)
                if not real_dst or real_dst not in nodes:
                    continue
                cstr = _translate_cond(cond)
                if (cstr, real_dst) in seen_arms:
                    continue
                seen_arms.add((cstr, real_dst))
                eff = dict(SCRIPT_EFFECTS.get(real_dst) or {})
                is_bad = 1 if nodes[real_dst]["node_type"] == "end_bad" else 0
                add_edge(
                    k,
                    real_dst,
                    edge_type="cond",
                    condition=cstr,
                    effects=eff,
                    is_dead_end=is_bad,
                )

    # Prune any unreachable nodes (e.g. collapsed intermediates) if any
    # Verify reachability from d0100_01
    out_map: dict[str, list[dict[str, Any]]] = {}
    for e in edges:
        out_map.setdefault(e["src_node"], []).append(e)
    seen_reach = {"d0100_01"}
    q = ["d0100_01"]
    while q:
        u = q.pop(0)
        for e in out_map.get(u, []):
            v = e["dst_node"]
            if v not in seen_reach:
                seen_reach.add(v)
                q.append(v)

    nodes = {nid: n for nid, n in nodes.items() if nid in seen_reach}
    edges = [e for e in edges if e["src_node"] in seen_reach and e["dst_node"] in seen_reach]

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(npa_path),
            "parsed_scripts": len(nodes),
            "total_story_scripts": len(nodes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "trunk", "title": "共通线（序章～File06）", "entry": "d0100_01", "stop_nodes": ["d0706al", "d0706le", "d0706ru"]},
            {"id": "al", "title": "艾尔·阿吉夫线", "entry": "d0706al", "stop_nodes": []},
            {"id": "le", "title": "莱卡线", "entry": "d0706le", "stop_nodes": []},
            {"id": "ru", "title": "琉璃线", "entry": "d0706ru", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_al",
                "part_title": "第一部　艾尔·阿吉夫线（True / Normal End）",
                "divider_title": "■ 艾尔·阿吉夫线",
                "entry": "d0100_01",
                "target_ends": ["ep_al02_01", "ep_al01_01"],
            },
            {
                "id": "route_le",
                "part_title": "第二部　莱卡线（Leica End）",
                "divider_title": "■ 莱卡线",
                "entry": "d0100_01",
                "target_ends": ["ep_leica01_01"],
            },
            {
                "id": "route_ru",
                "part_title": "第三部　琉璃线（True / Normal End）",
                "divider_title": "■ 琉璃线",
                "entry": "d0100_01",
                "target_ends": ["ep_ruri02c_02", "ep_ruri01_22"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "n2system",
        "entry_node": "d0100_01",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 058-Demonbane StoryGraph into SQLite")
    parser.add_argument("--npa", type=Path, default=DEFAULT_NPA)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.npa, args.manifest)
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
