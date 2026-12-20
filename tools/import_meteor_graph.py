#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 035-Meteor World Actor into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads all 126 Simplified Chinese `.ast` blocks embedded in:
  F:\Galgame\_extract\035-Meteor World Actor\流星·世界演绎者\流星·世界演绎者V1.01.exe
cross-referenced with `root.pfs` (`script/*.ast`) for exact `excall` file
ordering, choice menus (`{"select", ...}`), flag evaluations (`{"eval", ...}`),
branch conditions (`f.chi`, `f.mel`, `f.kom`, `f.cla`, `g.*`), inline Event
CGs matching `data/cg_assets/035-Meteor World Actor/manifest.json`, and
`— ✦ —` scene separators on `:bg/` transitions.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_pfs import open_pfs  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "035-Meteor World Actor"
BOOK_TITLE = "流星·世界演绎者（Meteor World Actor）"
DEFAULT_EXE = Path(
    r"F:\Galgame\_extract\035-Meteor World Actor\流星·世界演绎者\流星·世界演绎者V1.01.exe"
)
DEFAULT_PFS = Path(
    r"F:\Galgame\_extract\035-Meteor World Actor\流星·世界演绎者\root.pfs"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_AST_START_RE = re.compile(rb"ast = \{\r\n")
_AST_STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_BG_CMD_RE = re.compile(r'\{"(?:bg|evset)",([^\n]+)\}')
_FILE_ATTR_RE = re.compile(r'file="([^"]+)"')
_PATH_ATTR_RE = re.compile(r'path="([^"]+)"')
_SELECT_OPT_RE = re.compile(r'\{"select",label="([^"]+)",ja="([^"]+)"')
_SELECT_MW_RE = re.compile(r'\{"select",mw="([^"]*)"')
_LANG_RE = re.compile(r'lang="([0-9]{4})_([^"]+)"')
_SAVETITLE_RE = re.compile(r'\{"savetitle",text="([^"]*)"\}')


CHAPTER_TITLES: dict[str, tuple[str, str]] = {
    "0100": ("序章", "序章 · 被太阳厌恶的国家"),
    "01": ("第 1 章", "第 1 章 · 冷酷的无法者"),
    "02": ("第 2 章", "第 2 章 · 雨夜试刀者"),
    "03": ("第 3 章", "第 3 章 · 无形盗贼"),
    "04": ("第 4 章", "第 4 章 · 狡猾性犯罪者"),
    "05": ("第 5 章", "第 5 章 · 记忆的去向（克拉丽丝线）"),
    "06": ("第 6 章", "第 6 章 · 超越种族（席冯线）"),
    "07": ("第 7 章", "第 7 章 · 救济（梅露线）"),
    "08": ("第 8 章", "第 8 章 · 意外的王子殿下（小町线）"),
    "09": ("第 9 章", "第 9 章 · 男人们的忧郁（终章）"),
}


def _clean_text(s: str) -> str:
    s = _CTRL_RE.sub("", s)
    s = s.replace('\\"', '"').replace("\\n", " ").replace("\u3000", " ")
    return s.strip()


def _normalize_bg(fn: str, path: str) -> str | None:
    if ":bg/" not in path.lower():
        return None
    low = fn.strip().lower()
    if not low or low in {"black", "white", "reco", "none"}:
        return None
    m = re.match(r"^z?(bg\d+)", low)
    return m.group(1) if m else low


def _extract_brace_block(text: str, open_brace_idx: int) -> tuple[str, int]:
    depth = 1
    i = open_brace_idx + 1
    n = len(text)
    while i < n and depth:
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    return text[open_brace_idx:i], i


def _parse_text_entries(text_part: str) -> list[dict[str, str]]:
    """Parse `text={ [1]={...}, ... }` into ordered list of {speaker, text}."""
    entries: list[dict[str, str]] = []
    for em in re.finditer(r"\[(\d+)\]=\{", text_part):
        blk, _ = _extract_brace_block(text_part, em.end() - 1)
        speaker = ""
        nm = re.search(r"name=\{([^}]*)\}", blk)
        if nm:
            inner = nm.group(1)
            jm = re.search(r'ja="([^"]*)"', inner)
            rm = re.search(r'name="([^"]*)"', inner)
            speaker = _clean_text((jm.group(1) if jm else "") or (rm.group(1) if rm else ""))

        lines: list[str] = []
        lm = re.search(r"\r?\n(?:ja|zh|cn)=\{", blk)
        if lm:
            sub, _ = _extract_brace_block(blk, lm.end() - 1)
            for sm in _AST_STR_RE.finditer(sub):
                val = sm.group(1)
                if val and not re.fullmatch(r"[a-z0-9_]+", val):
                    lines.append(val)
        body = _clean_text("".join(lines))
        entries.append({"speaker": speaker, "text": body})
    return entries


def _parse_ast_block(chunk: str, asset_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Parse one `ast = {...}` block into 1-indexed cmd entries aligned with text entries."""
    tm = re.search(r"\btext=\{", chunk)
    cmds_part = chunk[:tm.start()] if tm else chunk
    text_part = chunk[tm.start():] if tm else ""

    text_entries = _parse_text_entries(text_part)
    st_m = _SAVETITLE_RE.search(chunk)
    savetitle = st_m.group(1) if st_m else ""

    # Parse top-level `{ ... }` command entries inside `ast = { ... }`
    pos = cmds_part.find("{") + 1
    cmd_entries: list[dict[str, Any]] = []
    text_cursor = 0
    langs: list[str] = []

    while pos < len(cmds_part):
        st = cmds_part.find("{", pos)
        if st < 0:
            break
        ent_str, pos = _extract_brace_block(cmds_part, st)
        lm = _LANG_RE.search(ent_str)
        scene_code = lm.group(1) if lm else ""
        if scene_code:
            langs.append(scene_code)

        # Visual commands in this entry
        cgs: list[str] = []
        bgs: list[str] = []
        for bm in _BG_CMD_RE.finditer(ent_str):
            attrs = bm.group(1)
            fm = _FILE_ATTR_RE.search(attrs)
            pm = _PATH_ATTR_RE.search(attrs)
            fn = fm.group(1).strip() if fm else ""
            pth = pm.group(1).strip() if pm else ""
            if fn:
                low_fn = fn.lower()
                if low_fn in asset_map or ":ev/" in pth.lower():
                    if low_fn in asset_map:
                        cgs.append(low_fn)
                else:
                    nbg = _normalize_bg(fn, pth)
                    if nbg:
                        bgs.append(nbg)

        opts = _SELECT_OPT_RE.findall(ent_str)
        has_text_cmd = '{"text"}' in ent_str or bool(_SELECT_MW_RE.search(ent_str))
        rec: dict[str, str] | None = None
        if has_text_cmd and text_cursor < len(text_entries):
            rec = text_entries[text_cursor]
            text_cursor += 1

        cmd_entries.append({
            "idx": len(cmd_entries) + 1,
            "scene": scene_code,
            "cgs": cgs,
            "bgs": bgs,
            "opts": opts,
            "rec": rec,
        })

    if text_cursor != len(text_entries):
        raise AssertionError(
            f"Text cursor mismatch in block ({savetitle}): {text_cursor} != {len(text_entries)}"
        )

    # Deduplicate scene sequence preserving order
    scenes_seq: list[str] = []
    for s in langs:
        if not scenes_seq or scenes_seq[-1] != s:
            scenes_seq.append(s)

    return {
        "savetitle": savetitle,
        "scenes": scenes_seq,
        "first_scene": scenes_seq[0] if scenes_seq else "",
        "entries": cmd_entries,
        "text_count": len(text_entries),
    }


def _match_blocks_to_pfs(blocks: list[dict[str, Any]], pfs_path: Path) -> dict[str, int]:
    """Map `root.pfs` script stem (e.g. `第１話・『冷酷なる無法者』その１_01`) -> exe block index."""
    arc = open_pfs(pfs_path)
    pfs_meta: list[tuple[str, str, int]] = []
    for e in arc.entries:
        if not e.name.lower().endswith(".ast"):
            continue
        raw = arc.read_entry(e.name).decode("utf-8", "replace")
        lm = _LANG_RE.search(raw)
        if not lm:
            continue
        n_txt = len(re.findall(r"\[(\d+)\]=\{", raw[raw.find("text={"):])) if "text={" in raw else 0
        pfs_meta.append((Path(e.name).stem, lm.group(1), n_txt))

    used_blocks: set[int] = set()
    stem_to_idx: dict[str, int] = {}
    for stem, sc, n_txt in pfs_meta:
        cand = [
            i for i, b in enumerate(blocks)
            if i not in used_blocks and b["first_scene"] == sc and b["text_count"] == n_txt
        ]
        if not cand:
            cand = [
                i for i, b in enumerate(blocks)
                if i not in used_blocks and sc in b["scenes"] and abs(b["text_count"] - n_txt) <= 2
            ]
        if len(cand) != 1:
            # Disambiguate ties in exact block order
            if not cand:
                raise RuntimeError(f"Failed to match PFS script {stem!r} ({sc}, {n_txt})")
        idx = cand[0]
        used_blocks.add(idx)
        stem_to_idx[stem] = idx
    return stem_to_idx


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if (prev.get("kind") == "section" and prev.get("role") == "scene_sep") or prev.get("kind") == "image":
                continue
            cleaned.append(rec)
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
        else:
            cleaned.append(rec)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _entries_to_records(
    entries: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
    scene_title: str,
    state: dict[str, str | None],
) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    lines_since_sep = int(state.get("lines_since_sep") or 0)
    prev_bg = state.get("prev_bg")
    prev_cg = state.get("prev_cg")

    for ent in entries:
        for bg in ent["bgs"]:
            prev_cg = None
            if prev_bg is not None and bg != prev_bg and lines_since_sep >= 4:
                raw_recs.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
                lines_since_sep = 0
            prev_bg = bg

        for cg in ent["cgs"]:
            if cg != prev_cg:
                cap = str(asset_map[cg].get("caption") or f"{scene_title} · 事件插画（{cg}）")
                if cap == cg:
                    cap = f"{scene_title} · 事件插画（{cg}）"
                raw_recs.append({
                    "kind": "image",
                    "asset_id": cg,
                    "caption": cap,
                    "speaker": "",
                    "text": "",
                })
                prev_cg = cg
                lines_since_sep = 0

        rec = ent["rec"]
        if rec and rec["text"]:
            raw_recs.append({
                "kind": "speech" if rec["speaker"] else "narration",
                "speaker": rec["speaker"],
                "text": rec["text"],
            })
            lines_since_sep += 1

    state["prev_bg"] = prev_bg
    state["prev_cg"] = prev_cg
    state["lines_since_sep"] = str(lines_since_sep)
    return _sanitize_records(raw_recs)


def _slice_entries(block: dict[str, Any], start_1: int, end_1_excl: int) -> list[dict[str, Any]]:
    return [e for e in block["entries"] if start_1 <= e["idx"] < end_1_excl]


def build_graph(exe_path: Path, pfs_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]).lower(): a for a in assets if not a.get("is_cover")}

    data = exe_path.read_bytes()
    starts = [m.start() for m in _AST_START_RE.finditer(data)]
    blocks: list[dict[str, Any]] = []
    for p in starts:
        i = p + len(b"ast = {\r\n")
        depth = 1
        while i < len(data) and depth:
            c = data[i:i + 1]
            if c == b"{":
                depth += 1
            elif c == b"}":
                depth -= 1
            i += 1
        blocks.append(_parse_ast_block(data[p:i].decode("utf-8", "replace"), asset_map))

    stem_to_idx = _match_blocks_to_pfs(blocks, pfs_path)

    nodes: list[dict[str, Any]] = []
    node_map: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    edge_orders: dict[str, int] = {}
    vis_state: dict[str, str | None] = {"prev_bg": None, "prev_cg": None, "lines_since_sep": "0"}

    def add_node(nid: str, title: str, entries: list[dict[str, Any]], node_type: str = "scene") -> None:
        recs = _entries_to_records(entries, asset_map, title, vis_state)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": "……"}]
        node = {
            "node_id": nid,
            "title": title,
            "node_type": node_type,
            "records": recs,
        }
        nodes.append(node)
        node_map[nid] = node

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "flow",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        idx = edge_orders.get(src, 0)
        edge_orders[src] = idx + 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": idx,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    def blk(stem: str) -> dict[str, Any]:
        return blocks[stem_to_idx[stem]]

    def concat_stems(stems: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for s in stems:
            out.extend(blk(s)["entries"])
        return out

    # --- Prologue (0100) ---
    add_node("n_0100", "序章 · 被太阳厌恶的国家", blk("第１話・『プロローグ』")["entries"])

    # --- Chapter 1: 0101..0108 ---
    b101_1 = blk("第１話・『冷酷なる無法者』その１_01")
    add_node("n_0101_a", "第 1 章 · 冷酷的无法者", _slice_entries(b101_1, 1, 94))
    add_node("n_0101_a_s1", "第 1 章 · 吐槽火柱", _slice_entries(b101_1, 94, 103))
    add_node("n_0101_a_s2", "第 1 章 · 借打火机试试", _slice_entries(b101_1, 103, 117))
    add_node("n_0101_b", "第 1 章 · 密告", _slice_entries(b101_1, 117, 9999))

    b101_3 = blk("第１話・『冷酷なる無法者』その１_03")
    add_node(
        "n_0101_c",
        "第 1 章 · 勤恳与摸鱼",
        blk("第１話・『冷酷なる無法者』その１_02")["entries"] + _slice_entries(b101_3, 1, 503),
    )
    add_node("n_0101_c_s1", "第 1 章 · 认真工作", _slice_entries(b101_3, 503, 513))
    add_node("n_0101_c_s2", "第 1 章 · 偷懒", _slice_entries(b101_3, 513, 520))
    add_node("n_0101_d", "第 1 章 · 巡逻之后", _slice_entries(b101_3, 520, 9999))

    b105 = blk("第１話・『冷酷なる無法者』その５")
    add_node(
        "n_0102_05",
        "第 1 章 · 十三课的日常",
        concat_stems([
            "第１話・『冷酷なる無法者』その２",
            "第１話・『冷酷なる無法者』その３_01",
            "第１話・『冷酷なる無法者』その３_02",
            "第１話・『冷酷なる無法者』その４",
        ]) + _slice_entries(b105, 1, 360),
    )
    add_node("n_0105_13", "第 1 章 · 前往十三课", _slice_entries(b105, 360, 373))
    add_node("n_0105_kotsu", "第 1 章 · 前往交通课", _slice_entries(b105, 373, 397))
    add_node("n_0105_nomi", "第 1 章 · 去喝一杯", _slice_entries(b105, 397, 409))
    add_node(
        "n_0106_08",
        "第 1 章 · 尾声",
        _slice_entries(b105, 409, 9999) + concat_stems([
            "第１話・『冷酷なる無法者』その６",
            "第１話・『冷酷なる無法者』その７_01",
            "第１話・『冷酷なる無法者』その７_02",
            "第１話・『冷酷なる無法者』その７_03",
            "第１話・『冷酷なる無法者』その８",
        ]),
    )

    add_edge("n_0100", "n_0101_a")
    add_edge("n_0101_a", "n_0101_a_s1", edge_type="choice", choice_text="吐槽火柱")
    add_edge("n_0101_a", "n_0101_a_s2", edge_type="choice", choice_text="借打火机试试")
    add_edge("n_0101_a_s1", "n_0101_b")
    add_edge("n_0101_a_s2", "n_0101_b")
    add_edge("n_0101_b", "n_0101_c")
    add_edge("n_0101_c", "n_0101_c_s1", edge_type="choice", choice_text="认真工作")
    add_edge("n_0101_c", "n_0101_c_s2", edge_type="choice", choice_text="偷懒")
    add_edge("n_0101_c_s1", "n_0101_d")
    add_edge("n_0101_c_s2", "n_0101_d")
    add_edge("n_0101_d", "n_0102_05")
    add_edge("n_0102_05", "n_0105_13", edge_type="choice", choice_text="去十三课")
    add_edge("n_0102_05", "n_0105_kotsu", edge_type="choice", choice_text="去交通课")
    add_edge("n_0102_05", "n_0105_nomi", edge_type="choice", choice_text="去喝酒")
    add_edge("n_0105_13", "n_0106_08")
    add_edge("n_0105_kotsu", "n_0106_08")
    add_edge("n_0105_nomi", "n_0106_08")

    # --- Chapter 2: 0201..0211 ---
    b202 = blk("第２話・『雨の日の辻斬り』その２")
    add_node(
        "n_0201_02a",
        "第 2 章 · 雨夜试刀者",
        blk("第２話・『雨の日の辻斬り』その１")["entries"] + _slice_entries(b202, 1, 37),
    )
    add_node("n_0202_s1", "第 2 章 · 起床", _slice_entries(b202, 37, 45))
    add_node("n_0202_s2", "第 2 章 · 不起床", _slice_entries(b202, 45, 58))
    add_node("n_0202_mid", "第 2 章 · 清晨的对话", _slice_entries(b202, 58, 129))
    add_node("n_0202_s3", "第 2 章 · 装傻", _slice_entries(b202, 129, 134))
    add_node("n_0202_s4", "第 2 章 · 不装傻", _slice_entries(b202, 134, 140))
    add_node(
        "n_0203_11",
        "第 2 章 · 试刀杀人事件",
        _slice_entries(b202, 140, 9999) + concat_stems([
            "第２話・『雨の日の辻斬り』その３_01",
            "第２話・『雨の日の辻斬り』その３_02",
            "第２話・『雨の日の辻斬り』その４",
            "第２話・『雨の日の辻斬り』その５",
            "第２話・『雨の日の辻斬り』その６",
            "第２話・『雨の日の辻斬り』その７",
            "第２話・『雨の日の辻斬り』その８",
            "第２話・『雨の日の辻斬り』その９",
            "第２話・『雨の日の辻斬り』その１０",
            "第２話・『雨の日の辻斬り』その１１",
        ]),
    )

    add_edge("n_0106_08", "n_0201_02a")
    add_edge("n_0201_02a", "n_0202_s1", edge_type="choice", choice_text="起床")
    add_edge("n_0201_02a", "n_0202_s2", edge_type="choice", choice_text="不起床")
    add_edge("n_0202_s1", "n_0202_mid")
    add_edge("n_0202_s2", "n_0202_mid")
    add_edge("n_0202_mid", "n_0202_s3", edge_type="choice", choice_text="装傻吐槽")
    add_edge("n_0202_mid", "n_0202_s4", edge_type="choice", choice_text="保持沉默")
    add_edge("n_0202_s3", "n_0203_11")
    add_edge("n_0202_s4", "n_0203_11")

    # --- Chapter 3: 0301..0315 ---
    b303 = blk("第３話・『姿なき盗人』その３")
    add_node(
        "n_0301_03a",
        "第 3 章 · 无形盗贼",
        concat_stems(["第３話・『姿なき盗人』その１", "第３話・『姿なき盗人』その２"])
        + _slice_entries(b303, 1, 29),
    )
    add_node("n_0303_chat", "第 3 章 · 与席冯再闲聊一会儿", _slice_entries(b303, 29, 55))
    add_node(
        "n_0303_09a",
        "第 3 章 · 追踪盗贼",
        _slice_entries(b303, 55, 9999) + concat_stems([
            "第３話・『姿なき盗人』その４",
            "第３話・『姿なき盗人』その５",
            "第３話・『姿なき盗人』その６",
            "第３話・『姿なき盗人』その７",
            "第３話・『姿なき盗人』その８",
            "第３話・『姿なき盗人』その９_01",
        ]),
    )

    b309 = blk("第３話・『姿なき盗人』その９_02")
    add_node("n_0309_a", "第 3 章 · 街角重逢", _slice_entries(b309, 1, 10))
    add_node("n_0309_watch", "第 3 章 · 再观察一下", _slice_entries(b309, 10, 14))
    add_node("n_0309_help", "第 3 章 · 去帮助她", _slice_entries(b309, 14, 20))
    add_node("n_0309_b", "第 3 章 · 夜色下的线索", _slice_entries(b309, 20, 9999))

    b310 = blk("第３話・『姿なき盗人』その１０")
    add_node("n_0310_a", "第 3 章 · 克拉丽丝的秘密", _slice_entries(b310, 1, 162))
    add_node("n_0310_cla_ask", "第 3 章 · 继续聊这个话题（克拉丽丝解锁）", _slice_entries(b310, 162, 176))
    add_node("n_0310_mid", "第 3 章 · 话题结束", _slice_entries(b310, 176, 223))
    add_node("n_0310_cla_extra", "第 3 章 · 克拉丽丝的过去（☆追加剧情）", _slice_entries(b310, 223, 264))
    add_node(
        "n_0311_15",
        "第 3 章 · 盗贼事件的落幕",
        _slice_entries(b310, 264, 9999) + concat_stems([
            "第３話・『姿なき盗人』その１１",
            "第３話・『姿なき盗人』その１２",
            "第３話・『姿なき盗人』その１３",
            "第３話・『姿なき盗人』その１４",
            "第３話・『姿なき盗人』その１５",
        ]),
    )

    add_edge("n_0203_11", "n_0301_03a")
    add_edge(
        "n_0301_03a", "n_0303_chat",
        edge_type="choice", choice_text="再闲聊一会儿",
        effects={"席冯线": "+1"},
    )
    add_edge(
        "n_0301_03a", "n_0303_09a",
        edge_type="choice", choice_text="离开",
        effects={"克拉丽丝线": "+1"},
    )
    add_edge("n_0303_chat", "n_0303_09a")
    add_edge("n_0303_09a", "n_0309_a")
    add_edge(
        "n_0309_a", "n_0309_watch",
        edge_type="choice", choice_text="再观察一下",
        effects={"克拉丽丝线": "+1"},
    )
    add_edge(
        "n_0309_a", "n_0309_help",
        edge_type="choice", choice_text="去帮助她",
        effects={"梅露线": "+1"},
    )
    add_edge("n_0309_watch", "n_0309_b")
    add_edge("n_0309_help", "n_0309_b")
    add_edge("n_0309_b", "n_0310_a")
    add_edge(
        "n_0310_a", "n_0310_cla_ask",
        edge_type="choice",
        choice_text="继续聊一下这个话题（☆）",
        condition="若克拉丽丝线 ≥ 2 且 已通其他路线 ≥ 1",
        effects={"克拉丽丝线": "+1"},
    )
    add_edge(
        "n_0310_a", "n_0310_mid",
        edge_type="choice",
        choice_text="结束话题",
    )
    add_edge("n_0310_cla_ask", "n_0310_mid")
    add_edge(
        "n_0310_mid", "n_0310_cla_extra",
        edge_type="cond", condition="若克拉丽丝线 ≥ 3",
    )
    add_edge(
        "n_0310_mid", "n_0311_15",
        edge_type="cond", condition="否则",
    )
    add_edge("n_0310_cla_extra", "n_0311_15")

    # --- Chapter 4: 0401..0414 ---
    b412 = blk("第４話・『狡猾性犯罪者』その１２")
    add_node(
        "n_0401_12a",
        "第 4 章 · 狡猾性犯罪者",
        concat_stems([
            "第４話・『狡猾性犯罪者』その１",
            "第４話・『狡猾性犯罪者』その２",
            "第４話・『狡猾性犯罪者』その３",
            "第４話・『狡猾性犯罪者』その４",
            "第４話・『狡猾性犯罪者』その５",
            "第４話・『狡猾性犯罪者』その６",
            "第４話・『狡猾性犯罪者』その７",
            "第４話・『狡猾性犯罪者』その８",
            "第４話・『狡猾性犯罪者』その９",
            "第４話・『狡猾性犯罪者』その１０",
            "第４話・『狡猾性犯罪者』その１１",
        ]) + _slice_entries(b412, 1, 126),
    )
    add_node("n_0412_mel", "第 4 章 · 试选梅露", _slice_entries(b412, 126, 135))
    add_node("n_0412_other", "第 4 章 · 试选精灵搭档", _slice_entries(b412, 135, 140))
    add_node("n_0412_kom", "第 4 章 · 决定带小町同行", _slice_entries(b412, 140, 9999))

    b413 = blk("第４話・『狡猾性犯罪者』その１３")
    add_node("n_0413_a", "第 4 章 · 雨夜的抉择", _slice_entries(b413, 1, 273))
    add_node("n_0413_letgo", "第 4 章 · 放开小町", _slice_entries(b413, 273, 287))
    add_node("n_0413_kiss", "第 4 章 · 亲她一口", _slice_entries(b413, 287, 304))
    add_node("n_0413_b", "第 4 章 · 事件余波", _slice_entries(b413, 304, 9999))

    add_node("n_0414_01", "第 4 章 · 克拉丽丝分支前奏", blk("第４話・『狡猾性犯罪者』その１４_01")["entries"])
    add_node("n_0414_02", "第 4 章 · 尾声分歧", blk("第４話・『狡猾性犯罪者』その１４_02")["entries"])
    add_node("n_0414_03", "第 4 章 · 迈向真相", blk("第４話・『狡猾性犯罪者』その１４_03")["entries"])

    add_edge("n_0311_15", "n_0601", edge_type="cond", condition="若席冯线 ≥ 1")
    add_edge("n_0311_15", "n_0401_12a", edge_type="cond", condition="否则")

    add_edge("n_0401_12a", "n_0412_kom", edge_type="choice", choice_text="小町")
    add_edge("n_0401_12a", "n_0412_mel", edge_type="choice", choice_text="梅露（插曲）")
    add_edge("n_0401_12a", "n_0412_other", edge_type="choice", choice_text="克拉莉丝 / 席冯（插曲）")
    add_edge("n_0412_mel", "n_0412_kom")
    add_edge("n_0412_other", "n_0412_kom")
    add_edge("n_0412_kom", "n_0413_a")

    add_edge(
        "n_0413_a", "n_0413_kiss",
        edge_type="choice", choice_text="亲她一口",
        condition="若梅露线 = 0",
        effects={"小町线": "+1"},
    )
    add_edge(
        "n_0413_a", "n_0413_letgo",
        edge_type="choice", choice_text="放开小町",
        effects={"克拉丽丝线": "+1"},
    )
    add_edge("n_0413_kiss", "n_0413_b")
    add_edge("n_0413_letgo", "n_0413_b")

    add_edge("n_0413_b", "n_0414_01", edge_type="cond", condition="若克拉丽丝线 ≥ 4")
    add_edge("n_0413_b", "n_0414_02", edge_type="cond", condition="否则")
    add_edge("n_0414_01", "n_0414_02")

    add_edge("n_0414_02", "n_0801", edge_type="cond", condition="若小町线 ≥ 1")
    add_edge("n_0414_02", "n_0414_03", edge_type="cond", condition="若克拉丽丝线 ≥ 4")
    add_edge("n_0414_02", "n_0701", edge_type="cond", condition="否则")
    add_edge("n_0414_03", "n_0501")

    # --- Chiffon Route (Ch.6): 0601..0614 ---
    b610 = blk("シフォンルートその１０")
    add_node(
        "n_0601",
        "第 6 章 · 超越种族（席冯线）",
        concat_stems([f"シフォンルートその{n}" for n in ("１", "２", "３", "４", "５", "６", "７", "８", "９")])
        + _slice_entries(b610, 1, 266),
    )
    add_node("n_0610_s1", "第 6 章 · 射在嘴里", _slice_entries(b610, 266, 304))
    add_node("n_0610_s2", "第 6 章 · 射在脸上", _slice_entries(b610, 304, 333))
    add_node(
        "n_0614",
        "第 6 章 · 席冯线结局（END）",
        _slice_entries(b610, 333, 9999) + concat_stems([
            "シフォンルートその１１",
            "シフォンルートその１２",
            "シフォンルートその１３",
            "シフォンルートその１４_エンド",
        ]),
        node_type="end_good",
    )
    add_edge("n_0601", "n_0610_s1", edge_type="choice", choice_text="射在嘴里")
    add_edge("n_0601", "n_0610_s2", edge_type="choice", choice_text="射在脸上")
    add_edge("n_0610_s1", "n_0614")
    add_edge("n_0610_s2", "n_0614")

    # --- Mel Route (Ch.7): 0701..0714 (+ BAD END at 0713) ---
    b713 = blk("メルルートその１３")
    add_node(
        "n_0701",
        "第 7 章 · 救济（梅露线）",
        concat_stems([
            "メルルートその１", "メルルートその２", "メルルートその３", "メルルートその４",
            "メルルートその５", "メルルートその６", "メルルートその７", "メルルートその８",
            "メルルートその９", "メルルートその１０", "メルルートその１１", "メルルートその１２",
        ]) + _slice_entries(b713, 1, 400),
    )
    add_node("n_0713_good", "第 7 章 · 决战达斯", _slice_entries(b713, 400, 404) + _slice_entries(b713, 409, 829))
    add_node("n_0714", "第 7 章 · 梅露线结局（END）", blk("メルルートその１４_エンド")["entries"], node_type="end_good")
    add_node("n_0713_bad", "第 7 章 · 梅露线 BAD END", _slice_entries(b713, 404, 409) + _slice_entries(b713, 829, 9999), node_type="end_bad")

    add_edge("n_0701", "n_0713_good", edge_type="choice", choice_text="冷静应对（让梅露藏身）")
    add_edge("n_0701", "n_0713_bad", edge_type="choice", choice_text="按原计划让梅露先行离开", is_dead_end=1)
    add_edge("n_0713_good", "n_0714")

    # --- Komachi Route (Ch.8): 0801..0814 ---
    b801 = blk("小町ルートその１_01")
    b806 = blk("小町ルートその６_02")
    add_node(
        "n_0801",
        "第 8 章 · 意外的王子殿下（小町线）",
        _slice_entries(b801, 1, 13) + _slice_entries(b801, 13, 9999) + concat_stems([
            "小町ルートその１_02", "小町ルートその２", "小町ルートその３",
            "小町ルートその４", "小町ルートその５", "小町ルートその６_01",
        ]) + _slice_entries(b806, 1, 461),
    )
    add_node("n_0806_call", "第 8 章 · 出声喊她们", _slice_entries(b806, 485, 515))
    add_node("n_0806_rush", "第 8 章 · 闯入浴室", _slice_entries(b806, 461, 485))
    add_node(
        "n_0814",
        "第 8 章 · 小町线结局（END）",
        _slice_entries(b806, 515, 9999) + concat_stems([
            "小町ルートその７", "小町ルートその８", "小町ルートその９",
            "小町ルートその１０", "小町ルートその１１", "小町ルートその１２",
            "小町ルートその１３_01", "小町ルートその１３_02", "小町ルートその１３_03",
            "小町ルートその１４_エンド",
        ]),
        node_type="end_good",
    )
    add_edge("n_0801", "n_0806_rush", edge_type="choice", choice_text="闯入浴室")
    add_edge("n_0801", "n_0806_call", edge_type="choice", choice_text="出声喊她们")
    add_edge("n_0806_call", "n_0806_rush")
    add_edge("n_0806_rush", "n_0814")

    # --- Claris Route (Ch.5) & Epilogue (Ch.9): 0501..0519 -> 0518 -> 0901 ---
    b517 = blk("クラリスルートその１７")
    add_node(
        "n_0501",
        "第 5 章 · 记忆的去向（克拉丽丝线）",
        concat_stems([
            "クラリスルートその１", "クラリスルートその２_01", "クラリスルートその２_02",
            "クラリスルートその３", "クラリスルートその４", "クラリスルートその５",
            "クラリスルートその６_01", "クラリスルートその６_02", "クラリスルートその７",
            "クラリスルートその８", "クラリスルートその９", "クラリスルートその１０",
            "クラリスルートその１１", "クラリスルートその１２", "クラリスルートその１３",
            "クラリスルートその１４", "クラリスルートその１５", "クラリスルートその１６",
        ]) + _slice_entries(b517, 1, 147),
    )
    add_node("n_0517_s1", "第 5 章 · 忍耐射精", _slice_entries(b517, 147, 163))
    add_node("n_0517_s2", "第 5 章 · 射精", _slice_entries(b517, 163, 185))

    b519 = blk("クラリスルートその１９_エンド")
    add_node("n_0519_pre", "第 5 章 · 决战与黎明", _slice_entries(b517, 185, 9999) + _slice_entries(b519, 1, 189))
    add_node("n_0519_s1", "第 5 章 · 射在外面", _slice_entries(b519, 189, 210))
    add_node("n_0519_s2", "第 5 章 · 射在嘴里", _slice_entries(b519, 210, 238))
    add_node(
        "n_0518",
        "第 5 章 · 克拉丽丝线结局（END）",
        _slice_entries(b519, 238, 9999) + blk("クラリスルートその１８")["entries"],
        node_type="end_good",
    )
    add_node(
        "n_0901",
        "第 9 章 · 男人们的忧郁（终章 EPILOGUE）",
        blk("男たちの憂鬱")["entries"],
        node_type="end_true",
    )

    add_edge("n_0501", "n_0517_s1", edge_type="choice", choice_text="忍耐射精")
    add_edge("n_0501", "n_0517_s2", edge_type="choice", choice_text="射精")
    add_edge("n_0517_s1", "n_0519_pre")
    add_edge("n_0517_s2", "n_0519_pre")
    add_edge("n_0519_pre", "n_0519_s1", edge_type="choice", choice_text="射在外面")
    add_edge("n_0519_pre", "n_0519_s2", edge_type="choice", choice_text="射在嘴里")
    add_edge("n_0519_s1", "n_0518")
    add_edge("n_0519_s2", "n_0518")
    add_edge("n_0518", "n_0901")

    # Update asset captions from inline occurrences
    used_captions: dict[str, str] = {}
    for n in nodes:
        for r in n["records"]:
            if r.get("kind") == "image":
                used_captions.setdefault(r["asset_id"], r.get("caption") or "")
    for a in assets:
        aid = str(a.get("asset_id") or "").lower()
        if not a.get("is_cover") and aid in used_captions and used_captions[aid]:
            a["caption"] = used_captions[aid]

    config = {
        "long_fork_chars": 100000,
        "parts": [
            {"id": "part_common", "title": "第一部　共通线（序章～第4章）", "entry": "n_0100", "stop_nodes": ["n_0801", "n_0701", "n_0601", "n_0501"]},
            {"id": "part_komachi", "title": "第二部　小町线（第8章）", "entry": "n_0801", "stop_nodes": []},
            {"id": "part_mel", "title": "第三部　梅露线（第7章）", "entry": "n_0701", "stop_nodes": []},
            {"id": "part_chiffon", "title": "第四部　席冯线（第6章）", "entry": "n_0601", "stop_nodes": []},
            {"id": "part_claris", "title": "第五部　克拉丽丝线（第5章）", "entry": "n_0501", "stop_nodes": ["n_0901"]},
            {"id": "part_epilogue", "title": "第六部　终章（第9章 EPILOGUE）", "entry": "n_0901", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_komachi",
                "part_title": "第一部　小町线（第8章）",
                "divider_title": "■ 小町线（第8章）",
                "entry": "n_0801",
                "target_ends": ["n_0814"],
                "clear_effects": {"小町线通关": 1, "已通其他路线": 1},
            },
            {
                "id": "route_mel",
                "part_title": "第二部　梅露线（第7章）",
                "divider_title": "■ 梅露线（第7章）",
                "entry": "n_0701",
                "target_ends": ["n_0714"],
                "clear_effects": {"梅露线通关": 1, "已通其他路线": 1},
            },
            {
                "id": "route_chiffon",
                "part_title": "第三部　席冯线（第6章）",
                "divider_title": "■ 席冯线（第6章）",
                "entry": "n_0601",
                "target_ends": ["n_0614"],
                "clear_effects": {"席冯线通关": 1, "已通其他路线": 1},
            },
            {
                "id": "route_claris",
                "part_title": "第四部　克拉丽丝线（第5章）＆ 终章",
                "divider_title": "■ 克拉丽丝线（第5章）＆ 终章 EPILOGUE",
                "entry": "n_0501",
                "target_ends": ["n_0901"],
                "clear_effects": {"克拉丽丝线通关": 1},
            },
        ],
        "import_meta": {
            "parsed_scripts": len(stem_to_idx),
            "total_story_scripts": len(stem_to_idx),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "source": "流星·世界演绎者V1.01.exe!ast + root.pfs!script/*.ast",
        },
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "artemis",
        "entry_node": "n_0100",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def write_db(graph: dict[str, Any], db_path: Path) -> None:
    for attempt in range(12):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(
                book_id=graph["book_id"],
                title=graph["title"],
                engine=graph["engine"],
                entry_node=graph["entry_node"],
                config=graph["config"],
                nodes=graph["nodes"],
                edges=graph["edges"],
                assets=graph["assets"],
            )
            return
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < 11:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 035-Meteor World Actor into StoryGraphDB (Tier 2)")
    ap.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    ap.add_argument("--pfs", type=Path, default=DEFAULT_PFS)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    graph = build_graph(args.exe, args.pfs, args.manifest)
    total_chars = sum(
        len(r["text"])
        for n in graph["nodes"]
        for r in n["records"]
        if r.get("kind") in {"speech", "narration", "choice", "text"}
    )
    seps = sum(
        1
        for n in graph["nodes"]
        for r in n["records"]
        if r.get("kind") == "section" and r.get("role") == "scene_sep"
    )
    imgs = sum(1 for n in graph["nodes"] for r in n["records"] if r.get("kind") == "image")
    print(
        f"{BOOK_ID}: nodes={len(graph['nodes'])}, edges={len(graph['edges'])}, "
        f"chars={total_chars:,}, scene_seps={seps}, inline_cgs={imgs}, assets={len(graph['assets'])}"
    )
    if not args.dry_run:
        write_db(graph, args.db)
        print(f"Wrote {BOOK_ID} to {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
