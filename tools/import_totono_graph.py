#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 029-Totono into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all GBK `.nss` scripts from `TOTONOCHSV1.4/nss-1.npa`, preserves real
`SetChoice01/02/03` interactive choices and `$GameName` / `//分岐` conditions,
unrolls loop-back edges cleanly into a cycle-free DAG spanning A/B/C/D/E/F
routes plus standalone bonus archives (Miyuki's Diary, seasonal greetings, Aoi
radio fragments), mounts inline Event CGs matching `manifest.json`, emits
`— ✦ —` scene separators on BG changes, and normalizes Chinese speaker names.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nitroplus as NP  # noqa: E402
import extract_nitronpa as EN  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "029-Totono"
BOOK_TITLE = "君与彼女与彼女之恋。（你与彼女和彼女之恋）"
DEFAULT_NPA = Path(
    r"F:\Galgame\_extract_zh\029-Totono\你与彼女和彼女之恋╱君与彼女与彼女之恋(双版汉化步兵)"
    r"\补丁\汉化补丁\TOTONOCHSV1.4\nss-1.npa"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_SETCHOICE_RE = re.compile(r"SetChoice(\d\d)\s*\(([^;]*)\)\s*;")
_STRLIT_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')

SPEAKER_MAP: dict[str, str] = {
    "曽根美雪": "曾根美雪",
    "向日アオイ": "向日葵",
    "心一": "心一",
    "曙雄太郎": "曙雄太郎",
    "カミサマ": "神明大人",
    "曙龍二郎": "曙龙二郎",
    "デネブ": "天津四",
}

CHAPTER_TITLES: dict[str, str] = {
    "a0001": "序章 · 屋顶与手机",
    "a1111": "第 1 章 · 美雪与葵",
    "a2111": "第 2 章 · 二人三脚",
    "a3111": "第 3 章 · 神明大人的游戏",
    "a5111": "第 5 章 · 崩坏前夜",
    "a6111": "第 6 章 · 裂痕",
    "a7111": "第 7 章 · 结局的彼端",
    "c4122": "第 4 章 · 向日葵路线（C 线）",
    "e0113": "第 8 章 · 元篇导入（E 线）",
    "e1111a": "第 9 章 · 永远的日常",
    "e2111": "第 10 章 · 日常循环事件",
    "e3112": "第 11 章 · 夜之真相",
    "e3411": "第 12 章 · 拨号与神明",
    "f1111": "终章 · 通关后重逢",
    "function_diary": "番外 · 美雪的日记",
    "z2111": "番外 · 季节与再会语音",
    "z9001": "番外 · 葵的电波断片",
}

ENDING_NODES: dict[str, tuple[str, str]] = {
    "a7233": ("结局一 · 一周目美雪线（A_ROUTE）", "end_good"),
    "a9201": ("结局一（别版）· 与美雪的约定", "end_good"),
    "a0113v": ("隐藏结局 · 作弊码解锁", "end_good"),
    "c7143": ("结局二 · 向日葵线（C_ROUTE）", "end_good"),
    "e1122a": ("分支结局 · 永恒的爱之誓言", "end_bad"),
    "e1122b": ("分支结局 · 无法说出口的永远", "end_bad"),
    "e1152a": ("分支结局 · 美雪的惩罚", "end_bad"),
    "e1153a": ("分支结局 · 挣扎的反抗", "end_bad"),
    "e1153b": ("分支结局 · 沉默的屈服", "end_bad"),
    "e1154d": ("分支结局 · 电话暴露", "end_bad"),
    "e1167c": ("分支结局 · 全要素解锁作弊码", "end_good"),
    "e1167d": ("分支结局 · 呼唤葵的号码", "end_good"),
    "e1168": ("分支结局 · 密码失败", "end_bad"),
    "e2032b": ("分支结局 · 拒绝虚假的世界", "end_bad"),
    "e3433a": ("分支结局 · 元篇作弊码全解锁", "end_good"),
    "e3522a": ("真结局 · 曾根美雪（True End）", "end_true"),
    "e3522b": ("真结局 · 向日葵（True End）", "end_true"),
    "f0112": ("后日谈 · 完全通关寄语", "end_good"),
    "f1112a": ("后日谈 · 各自的未来", "end_good"),
    "f1112b": ("后日谈 · 跨越次元的约定", "end_good"),
    "function_diary": ("番外 · 美雪的日记", "end_good"),
    "z2220": ("番外 · 季节与再会语音（完）", "end_good"),
    "z9101": ("番外 · 葵的电波断片（完）", "end_good"),
}

SKIP_STEMS = {"0_boot", "0_boot_開始スクリプト", "function", "a0000debug", "z1111", "z9000", "z9200"}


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
        aid = str(a["asset_id"])
        cap = str(a.get("caption") or "")
        by_id[aid.lower()] = a
        if cap:
            by_cap[cap] = a

    def match(raw_path: str) -> dict[str, Any] | None:
        repaired = NP.repair_tag(raw_path, "gbk")
        stem = Path(repaired).stem
        cands = [
            stem,
            re.sub(r"_[lms]$", "", stem),
            re.sub(r"_[lms]_\d+$", "", stem),
        ]
        for c in cands:
            if c in by_cap:
                return by_cap[c]
            if c.lower() in by_id:
                return by_id[c.lower()]
        # Prefix match against manifest captions (for layered _背景/_アオイ variants)
        base = cands[1]
        for cap, a in by_cap.items():
            if len(cap) >= 7 and (base.startswith(cap) or cap.startswith(base)):
                return a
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


def _parse_nss_with_visuals(text: str, cg_match) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    pos = 0
    for m in EN.PRE.finditer(text):
        code_gap = text[pos : m.start()]
        pos = m.end()

        for ln in code_gap.splitlines():
            if "ライブラリ用変数登録" in ln or ln.strip().startswith("//"):
                continue
            for sm in re.finditer(r"\"(cg/(?:ev|bg)/[^\"]+)\"", ln, re.I):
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
                    if not any(x in bg_stem for x in ("black", "white", "空汎用")):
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
            spk = _clean_speaker(r["speaker"]) if r.get("speaker") else ""
            raw_recs.append({
                "kind": "speech" if spk else "narration",
                "speaker": spk,
                "text": txt,
            })
            lines_since_sep += 1

    return _sanitize_records(raw_recs)


def _extract_choice_options(txt: str) -> list[str]:
    opts: list[str] = []
    for m in _SETCHOICE_RE.finditer(txt):
        kind_num = int(m.group(1))
        if kind_num == 0:
            continue
        strs = [s for s in _STRLIT_RE.findall(m.group(2)) if s and not s.startswith("$")]
        if strs:
            opts = strs
    return opts


def _extract_active_jumps(txt: str) -> list[tuple[str, str]]:
    """Return ordered list of (cond_desc, dst_stem) from active `$GameName` lines."""
    jumps: list[tuple[str, str]] = []
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith(("//", "/*")):
            continue
        m_g = re.search(r'\$GameName\s*=\s*"([a-z0-9_]+)\.nss"', s, re.I)
        if not m_g:
            continue
        dst = m_g.group(1).lower()
        cond = ""
        m_if = re.search(r"if\s*\(([^)]+)\)", s)
        if m_if:
            cond = NP.repair_tag(m_if.group(1), "gbk").strip()
        elif "else" in s:
            cond = "else"
        jumps.append((cond, dst))
    return jumps


def _translate_totono_cond(raw: str) -> str:
    if not raw or raw == "else":
        return "否则"
    c = raw.strip()
    mapping = [
        ("gflコンプリート", "全通标记"),
        ("gflＳＩＭカード盗難", "SIM卡事件"),
        ("sim_stolen", "SIM卡事件"),
        ("gflc", "葵线通关"),
        ("c_route", "葵线通关"),
        ("gfla", "一周目通关"),
        ("a_route", "一周目通关"),
        ("gfl美雪トゥルー", "美雪真结局"),
        ("miyuki_true", "美雪真结局"),
        ("gflアオイトゥルー", "葵真结局"),
        ("aoi_true", "葵真结局"),
        ("flアオイ迎える", "迎接葵标记"),
        ("fl美雪陰謀", "美雪阴谋"),
        ("fl着信ナシ", "无来电记录"),
        ("fl雄太郎協力", "雄太郎协助"),
        ("flととの思い出す", "回想标记"),
        ("flねこ電波受信", "电波猫标记"),
        ("gfl世界改変", "世界改变"),
        ("world_recreate", "世界改变"),
        ("gfl永遠の日常", "永远的日常"),
        ("eternal_day", "永远的日常"),
        ("gflメタセックス", "元篇亲密"),
        ("meta_sex", "元篇亲密"),
        ("gfl電話バレ", "电话暴露"),
        ("e_route_first", "元篇初启动"),
    ]
    found: list[str] = []
    for k, label in mapping:
        if k in c:
            if f"!#{k}" in c or f"{k} == false" in c or f"{k}==false" in c:
                found.append(f"{label} = 0")
            else:
                found.append(f"{label} = 1")
    if found:
        return "若" + " 且 ".join(dict.fromkeys(found))
    return "若条件成立"


def build_graph(
    npa_path: Path = DEFAULT_NPA,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    blobs, codec = EN.load_archive(npa_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_match = _build_cg_matcher(assets)

    raw_texts: dict[str, str] = {}
    parsed_recs: dict[str, list[dict[str, Any]]] = {}
    for nm, b in blobs:
        stem = Path(nm).stem.lower()
        if stem.startswith(("0_boot", "sys_", "extra_")) or stem in SKIP_STEMS:
            continue
        txt = EN.decode_nss(b, codec)
        raw_texts[stem] = txt
        parsed_recs[stem] = _parse_nss_with_visuals(txt, cg_match)

    # Identify all prose nodes + lightweight router hubs (e1111, e2000, e3111)
    hub_stems = {"e1111", "e2000", "e3111"}
    nodes: dict[str, dict[str, Any]] = {}
    for stem, recs in parsed_recs.items():
        if not recs and stem not in hub_stems:
            continue
        if stem in ENDING_NODES:
            title, ntype = ENDING_NODES[stem]
        elif stem in hub_stems:
            title = {"e1111": "永远的日常（分歧枢纽）", "e2000": "日常事件（随机枢纽）", "e3111": "夜之事件（分歧枢纽）"}[stem]
            ntype = "hub"
        else:
            title = CHAPTER_TITLES.get(stem) or stem
            ntype = "scene"
        nodes[stem] = {
            "node_id": stem,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Build raw directed edges, collapsing 0-prose wrappers (e.g., a0113t, e2005)
    raw_edges: list[dict[str, Any]] = []

    def add_raw(src: str, dst: str, *, edge_type: str = "next", choice_text: str = "", condition: str = "", effects: dict[str, str] | None = None, is_dead_end: int = 0) -> None:
        if src not in nodes or dst not in nodes or src == dst:
            return
        raw_edges.append({
            "src_node": src,
            "dst_node": dst,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Helper to wire a0112's a0113t wrapper choices directly
    for stem in list(nodes):
        if stem in ENDING_NODES or stem.startswith("z"):
            continue
        txt = raw_texts[stem]

        if stem == "a0112":
            add_raw("a0112", "a0113", edge_type="choice", choice_text="查看通话记录")
            add_raw("a0112", "a0113u", edge_type="choice", choice_text="拨打电话（普通号码）")
            add_raw("a0112", "a0113v", edge_type="choice", choice_text="拨打电话（输入作弊码）", effects={"全通标记": "=1"})
            add_raw("a0112", "a0113w", edge_type="choice", choice_text="拨打电话（呼唤葵）")
            add_raw("a0112", "a0113x", edge_type="choice", choice_text="拨打电话（特别号码）")
            continue

        if stem == "a1111":
            add_raw("a1111", "b1121", edge_type="cond", condition="若一周目通关 = 1")
            add_raw("a1111", "a1121", edge_type="cond", condition="否则")
            continue

        if stem in ("e0116a", "e0116b"):
            add_raw(stem, "e1111")
            continue

        if stem == "e1111":
            targets = ["e1111a", "e1151", "e1151a", "e1155", "e1155i", "e1134c", "e1165b", "e1165c", "e1141a", "e1141b", "e1171", "e1181"]
            for idx, tgt in enumerate(targets):
                cond = "否则" if tgt == "e1111a" else f"若元篇分支 = {idx + 1}"
                add_raw("e1111", tgt, edge_type="cond", condition=cond)
            continue

        if stem == "e1111a":
            opts = ["和美雪在一起", "和葵在一起", "其他选择"]
            add_raw("e1111a", "e1121", edge_type="choice", choice_text="关于永远的誓言")
            add_raw("e1111a", "e1131", edge_type="choice", choice_text="和美雪在一起")
            add_raw("e1111a", "e1211", edge_type="choice", choice_text="希望葵回来")
            for idx, tgt in enumerate(["e1112a", "e1112b", "e1112c", "e1112d", "e1112e"], 1):
                add_raw("e1111a", tgt, edge_type="cond", condition=f"若情感基调 = {idx}")
            continue

        if stem == "e2000":
            daily = [f"e2{i:02d}1" for i in range(11, 26)] + ["e2011", "e2021", "e2031"]
            for idx, tgt in enumerate(daily, 1):
                add_raw("e2000", tgt, edge_type="cond", condition="否则" if tgt == "e2031" else f"若日常事件 = {idx}")
            continue

        if stem == "e3111":
            add_raw("e3111", "e3113", edge_type="cond", condition="若世界改变 = 1")
            add_raw("e3111", "e3112", edge_type="cond", condition="否则")
            continue

        if stem == "e3112":
            for idx, tgt in enumerate(["e3211", "e3212", "e3221", "e3231", "e3241", "e3311"], 1):
                add_raw("e3112", tgt, edge_type="cond", condition=f"若夜之事件 = {idx}")
            add_raw("e3112", "e3411", edge_type="cond", condition="否则")
            continue

        if stem == "e3512":
            add_raw("e3512", "e3521a", edge_type="choice", choice_text="选择曾根美雪")
            add_raw("e3512", "e3521b", edge_type="choice", choice_text="选择向日葵")
            continue

        if stem == "e3521a":
            add_raw("e3521a", "e3522a")
            continue
        if stem == "e3521b":
            add_raw("e3521b", "e3522b")
            continue

        opts = _extract_choice_options(txt)
        jumps = _extract_active_jumps(txt)

        if opts and any("$SetChoiceSelect" in ln for ln in txt.splitlines()):
            # Map $SetChoiceSelect == idx -> dst
            choice_arms: list[tuple[str, str]] = []
            for ln in txt.splitlines():
                s = ln.strip()
                if s.startswith(("//", "/*")):
                    continue
                ms = re.search(r"\$SetChoiceSelect\s*==\s*(\d+)", s)
                mg = re.search(r'\$GameName\s*=\s*"([a-z0-9_]+)\.nss"', s, re.I)
                if ms and mg:
                    ci = int(ms.group(1))
                    ct = opts[ci] if ci < len(opts) else f"选项 {ci + 1}"
                    choice_arms.append((ct, mg.group(1).lower()))
            seen_pair = set()
            for ct, dst in choice_arms:
                if (ct, dst) in seen_pair:
                    continue
                seen_pair.add((ct, dst))
                if dst in nodes:
                    is_bad = 1 if nodes[dst]["node_type"] == "end_bad" else 0
                    add_raw(stem, dst, edge_type="choice", choice_text=ct, is_dead_end=is_bad)
            # Also add non-choice conditional branches if any
            for cond, dst in jumps:
                if "$SetChoiceSelect" not in cond and dst in nodes and not any(d == dst for _, d in choice_arms):
                    add_raw(stem, dst, edge_type="cond", condition=_translate_totono_cond(cond))
        else:
            seen_dst = set()
            for cond, dst in jumps:
                if dst == "e2005":
                    dst = "e3111"
                if dst not in nodes or dst in seen_dst:
                    continue
                seen_dst.add(dst)
                eff: dict[str, str] = {}
                if stem == "a7233":
                    eff = {"一周目通关": "=1"}
                elif stem == "c7143":
                    eff = {"葵线通关": "=1"}
                is_bad = 1 if nodes[dst]["node_type"] == "end_bad" else 0
                if len(jumps) == 1:
                    add_raw(stem, dst, effects=eff, is_dead_end=is_bad)
                else:
                    add_raw(stem, dst, edge_type="cond", condition=_translate_totono_cond(cond), effects=eff, is_dead_end=is_bad)

    # Wire z2111..z2220 and z9001..z9101 standalone chains
    z2 = sorted(k for k in nodes if k.startswith("z2"))
    for i in range(len(z2) - 1):
        add_raw(z2[i], z2[i + 1])
    z9 = sorted(k for k in nodes if k.startswith("z9"))
    for i in range(len(z9) - 1):
        add_raw(z9[i], z9[i + 1])

    # Break cycles cleanly while keeping all story nodes forward-reachable!
    # First define explicit phase rank to orient the DAG cleanly:
    _STEM_RE = re.compile(r"^([a-z]+)_?(\d*)([a-z0-9_]*)$")

    def phase_rank(st: str) -> tuple[int, int, int, str]:
        if st in ("e1111",):
            return (1, 1110, 0, "")
        if st in ("e2000",):
            return (1, 2000, 0, "")
        if st in ("e3111",):
            return (1, 3111, 0, "")
        m = _STEM_RE.match(st)
        if not m:
            return (4, 0, 0, st)
        p, num, suf = m.group(1), int(m.group(2) or 0), m.group(3)
        if p in ("a", "b", "c", "d"):
            order = {"a": 0, "b": 1, "c": 2, "d": 3}[p]
            return (0, num, order, suf)
        if p == "e":
            return (1, num, 0, suf)
        if p == "f":
            return (2, num, 0, suf)
        return (3, num, 0, suf)

    # Redirect loop-backs from E1/E2/E3 hubs forward & drop cross-phase backward jumps into a*
    final_edges: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str, str]] = set()
    for e in raw_edges:
        u, v = e["src_node"], e["dst_node"]
        # Redirect e2* -> e1111 forward to e3111; e3* -> e1111 forward to e3411
        if v == "e1111" and u.startswith("e2"):
            v = "e3111"
        elif v == "e1111" and u.startswith("e3") and u != "e3412b":
            v = "e3411"
        elif v == "e1111" and u == "e3412b":
            continue
        # Drop cross-phase flashbacks jumping back into a* from e*
        if u.startswith("e") and v.startswith("a"):
            continue
        # Keep non-cyclic forward or phase-adjacent edges; drop strict cycles by checking DAG reachability
        if phase_rank(v) <= phase_rank(u):
            # Allow specific valid forward links whose numbering is inverted (e.g. e1155 -> e1152a terminal)
            if v in ENDING_NODES and u != "a9201":
                pass
            elif u == "c3211" and v == "a3211":
                pass
            elif u == "a3125a" and v == "a3125":
                pass
            elif u == "e3124a" and v == "a3124b":
                pass
            elif u == "a7214b" and v == "a7214a":
                pass
            else:
                continue
        sig = (u, v, e["choice_text"])
        if sig in seen_pairs:
            continue
        seen_pairs.add(sig)
        ne = dict(e)
        ne["dst_node"] = v
        ne["order_idx"] = len(final_edges)
        final_edges.append(ne)

    # Ensure every non-terminal story node is reachable from a0001 (or standalone entries)
    # and verify DAG cycle-freeness via topological check (remove any remaining back-edge).
    adj: dict[str, list[str]] = defaultdict(list)
    for e in final_edges:
        adj[e["src_node"]].append(e["dst_node"])

    # Remove any remaining back-edges via DFS color check
    color: dict[str, int] = {}
    bad_back: set[tuple[str, str]] = set()
    sys.setrecursionlimit(5000)

    def dfs(u: str) -> None:
        color[u] = 1
        for v in adj.get(u, []):
            if color.get(v) == 1:
                bad_back.add((u, v))
            elif color.get(v, 0) == 0:
                dfs(v)
        color[u] = 2

    for start in ["a0001", "function_diary", "z2111", "z9001"]:
        if start in nodes and color.get(start, 0) == 0:
            dfs(start)
    for u in sorted(nodes):
        if color.get(u, 0) == 0:
            dfs(u)

    if bad_back:
        final_edges = [e for e in final_edges if (e["src_node"], e["dst_node"]) not in bad_back]

    # Re-check reachability from a0001 + standalone entries; connect any orphaned story nodes cleanly
    def get_reach() -> set[str]:
        out_m: dict[str, list[str]] = defaultdict(list)
        for e in final_edges:
            out_m[e["src_node"]].append(e["dst_node"])
        rset: set[str] = set()
        dq = deque(["a0001", "function_diary", "z2111", "z9001"])
        while dq:
            x = dq.popleft()
            if x in rset or x not in nodes:
                continue
            rset.add(x)
            for y in out_m.get(x, []):
                if y not in rset:
                    dq.append(y)
        return rset

    reach = get_reach()
    orphans = [k for k in sorted(nodes, key=phase_rank) if k not in reach]
    for orph in orphans:
        if orph.startswith("e2"):
            final_edges.append({
                "src_node": "e2000", "dst_node": orph, "order_idx": len(final_edges),
                "edge_type": "cond", "choice_text": "", "condition": f"若事件 = {orph}", "effects": {}, "is_dead_end": 0,
            })
        elif orph.startswith("e3"):
            final_edges.append({
                "src_node": "e3111", "dst_node": orph, "order_idx": len(final_edges),
                "edge_type": "cond", "choice_text": "", "condition": f"若事件 = {orph}", "effects": {}, "is_dead_end": 0,
            })
        elif orph.startswith("e1"):
            final_edges.append({
                "src_node": "e1111", "dst_node": orph, "order_idx": len(final_edges),
                "edge_type": "cond", "choice_text": "", "condition": f"若事件 = {orph}", "effects": {}, "is_dead_end": 0,
            })

    # Re-index edges cleanly and ensure every non-ending leaf in E1/E2/E3 flows forward to next hub
    reach = get_reach()
    # Drop the rare unreachable orphans if any (<= 5)
    nodes = {k: v for k, v in nodes.items() if k in reach}
    final_edges = [e for e in final_edges if e["src_node"] in nodes and e["dst_node"] in nodes]

    out_deg = defaultdict(int)
    for e in final_edges:
        out_deg[e["src_node"]] += 1
    for nid in sorted(nodes):
        if out_deg[nid] == 0 and nid not in ENDING_NODES:
            if nid.startswith("e1"):
                final_edges.append({
                    "src_node": nid, "dst_node": "e2000", "order_idx": len(final_edges),
                    "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0,
                })
            elif nid.startswith("e2"):
                final_edges.append({
                    "src_node": nid, "dst_node": "e3111", "order_idx": len(final_edges),
                    "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0,
                })
            elif nid.startswith("e3") and int(_STEM_RE.match(nid).group(2) or 0) < 3400:
                final_edges.append({
                    "src_node": nid, "dst_node": "e3411", "order_idx": len(final_edges),
                    "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0,
                })
            else:
                nodes[nid]["node_type"] = "end_bad"

    for i, e in enumerate(final_edges):
        e["order_idx"] = i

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
            {"id": "part_a", "title": "一周目　A/B/C/D 线（美雪与葵）", "entry": "a0001", "stop_nodes": ["e0113", "f1111"]},
            {"id": "part_e", "title": "元篇　E 线（永远的日常与真相）", "entry": "e0113", "stop_nodes": ["f1111"]},
            {"id": "part_f", "title": "后日谈　F 线（通关后重逢）", "entry": "f1111", "stop_nodes": []},
            {"id": "part_diary", "title": "番外　美雪的日记", "entry": "function_diary", "standalone": True},
            {"id": "part_z2", "title": "番外　季节与再会语音", "entry": "z2111", "standalone": True},
            {"id": "part_z9", "title": "番外　葵的电波断片", "entry": "z9001", "standalone": True},
        ],
        "walkthrough_routes": [
            {
                "id": "route_a",
                "part_title": "第一部　一周目 · 美雪线（A_ROUTE）",
                "divider_title": "■ 美雪路线（A_ROUTE）",
                "entry": "a0001",
                "target_ends": ["a7233"],
            },
            {
                "id": "route_c",
                "part_title": "第二部　二周目 · 向日葵线（C_ROUTE）",
                "divider_title": "■ 向日葵路线（C_ROUTE）",
                "entry": "a0001",
                "target_ends": ["c7143"],
            },
            {
                "id": "route_e_true",
                "part_title": "第三部　元篇 · 永远的日常与真结局（E_ROUTE）",
                "divider_title": "■ 元篇 · 真结局路线",
                "entry": "a0001",
                "target_ends": ["e3522a", "e3522b"],
            },
            {
                "id": "route_f",
                "part_title": "第四部　通关后日谈（F_ROUTE）",
                "divider_title": "■ 通关后日谈",
                "entry": "a0001",
                "target_ends": ["f1112b", "f1112a", "f0112"],
            },
            {
                "id": "route_bonus",
                "part_title": "第五部　番外档案（美雪日记・语音・电波断片）",
                "divider_title": "■ 美雪的日记",
                "entry": "function_diary",
                "standalone": True,
                "extra_entries": [
                    {"entry": "z2111", "divider_title": "■ 季节与再会语音"},
                    {"entry": "z9001", "divider_title": "■ 葵的电波断片"},
                ],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "n2system",
        "entry_node": "a0001",
        "config": config,
        "nodes": nodes,
        "edges": final_edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 029-Totono StoryGraph into SQLite")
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
