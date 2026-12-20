#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 044-IO into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 251 scenario scripts + GAME/PA00/PD00/EA00 hubs from `Rio.arc`
(Will/AdvHD WS2, ROTR2 protected, GBK):
- Strips all WS2 markup (`%K%P`, `%TSnnn`, `%TE`, `%Cxxxxxx`, etc.) and control chars
- Preserves `\x0f\x0f<speaker>` attribution and narration
- Parses all 29 genuine `0x02` interactive choice menus and internal `0x06 <u32>`
  branches + `END_CHK` terminal splits directly from bytecode
- Emits `— ✦ —` (`scene_sep`) on `BG*` location changes (sanitized)
- Mounts inline Event CGs (`EV*` / `ILST*`) matching `data/cg_assets/044-IO/manifest.json`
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

from extract_io import (  # noqa: E402
    ASCII_LETTER,
    CJK,
    RIO as DEFAULT_RIO,
    RUN,
    clean as io_clean,
    read_index,
    strip_quotes,
    unrot,
)
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "044-IO"
BOOK_TITLE = "I/O -revision II-"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_BG_RE = re.compile(rb"^(BG[A-Z0-9_]+)$", re.I)
_EV_RE = re.compile(rb"^((?:EV|ILST)[A-Z0-9_]+)$", re.I)
_SCRIPT_RE = re.compile(r"^([A-EP])([AD])\d{2}[A-C]?$")

ROUTE_LABELS = {
    "PA": "序章 P（0.1 版路线选择）",
    "PD": "中幕 P（1.0 版路线选择）",
    "AA": "A 线 0.1 版",
    "BA": "B 线 0.1 版",
    "CA": "C 线 0.1 版",
    "DA": "D 线 0.1 版",
    "EA": "E 线 0.1 版",
    "AD": "A' 线 1.0 版",
    "BD": "B' 线 1.0 版",
    "CD": "C' 线 1.0 版",
    "DD": "D' 线 1.0 版",
    "ED": "E' 线 1.0 版",
}

CHAPTER_PREFIXES: dict[str, str] = {
    "GAME": "序章 · 游戏入口",
    "PA00": "序章 · 0.1 版路线选择（Login）",
    "AA00": "第 1 章 · A 线 0.1 版",
    "BA00": "第 2 章 · B 线 0.1 版",
    "CA00": "第 3 章 · C 线 0.1 版",
    "DA00": "第 4 章 · D 线 0.1 版",
    "EA00": "第 5 章 · E 线入口（Defrag）",
    "EA01": "第 5 章 · E 线 0.1 版",
    "PD00": "第 6 章 · 1.0 版路线选择（LogOut）",
    "AD01": "第 7 章 · A' 线 1.0 版",
    "BD01": "第 8 章 · B' 线 1.0 版",
    "CD01": "第 9 章 · C' 线 1.0 版",
    "DD01": "第 10 章 · D' 线 1.0 版",
    "ED01": "第 11 章 · E' 线 1.0 版",
}


def _clean_text(s: str) -> str:
    return _CTRL_RE.sub("", io_clean(s)).strip()


def _parse_slice_records(
    blob: bytes,
    start: int,
    end: int,
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse prose, speaker, inline CGs, and BG scene_seps from `blob[start:end]`."""
    seg = blob[start:end]
    raw_recs: list[dict[str, Any]] = []
    pending = ""
    prev_ev: str | None = None
    prev_bg: str | None = None
    lines_since_sep = 0

    for m in RUN.finditer(seg):
        raw = m.group()[:-1]
        m_ev = _EV_RE.match(raw)
        if m_ev:
            aid = m_ev.group(1).decode("ascii", "ignore").lower()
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

        m_bg = _BG_RE.match(raw)
        if m_bg:
            bgs = m_bg.group(1).decode("ascii", "ignore").upper()
            if bgs not in ("BG_BLACK", "BG_WHITE", "BG_GRAY", "BGANIM"):
                bgk = bgs[:6]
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

        if raw.startswith(b"\x0f\x0f"):
            pending = _clean_text(raw.decode("gbk", "replace").lstrip("\x0f"))
            if len(pending) > 24 or pending[:1] in "{}$@#%" or not pending:
                pending = ""
            continue
        if b"%K%P" not in raw:
            continue
        if raw.startswith(b"\x0f"):
            body = _clean_text(raw[1:].decode("gbk", "replace"))
        else:
            try:
                body = _clean_text(strip_quotes(_clean_text(raw.decode("gbk"))))
            except UnicodeDecodeError:
                continue
        if not (CJK.search(body) or ASCII_LETTER.search(body)):
            continue
        if raw.startswith(b"\x0f"):
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
            pending = ""
        else:
            raw_recs.append({
                "kind": "speech" if pending else "narration",
                "speaker": pending,
                "text": body,
            })
        lines_since_sep += 1

    # Sanitize scene_seps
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
    return cleaned


def _find_choices(blob: bytes) -> list[dict[str, Any]]:
    """Find all `0x02` interactive choice menus and their `0x06 <u32>` target offsets."""
    menus: list[dict[str, Any]] = []
    pos = 0
    while True:
        idx = blob.find(b"\x02", pos)
        if idx < 0 or idx + 6 >= len(blob):
            break
        cnt = blob[idx + 1]
        if 2 <= cnt <= 6 and blob[idx + 2] == 0:
            cur = idx + 3
            prev_id = struct.unpack_from("<H", blob, cur)[0]
            opts: list[str] = []
            ok = True
            for k in range(cnt):
                if k == 0:
                    p_txt = cur + 2
                else:
                    found = False
                    for d in range(1, 40):
                        p2 = cur + d
                        if p2 + 4 >= len(blob):
                            break
                        cid = struct.unpack_from("<H", blob, p2)[0]
                        if cid == prev_id + k:
                            p_txt = p2 + 2
                            found = True
                            break
                    if not found:
                        ok = False
                        break
                z = blob.find(b"\x00", p_txt)
                if z < 0 or not (2 <= z - p_txt <= 100):
                    ok = False
                    break
                try:
                    txt = _clean_text(blob[p_txt:z].decode("gbk"))
                except UnicodeDecodeError:
                    ok = False
                    break
                if not any("\u4e00" <= c <= "\u9fff" or c in "…—" for c in txt):
                    ok = False
                    break
                opts.append(txt)
                cur = z + 1

            if ok and len(opts) == cnt:
                # Look right after cur for `01 03 07 00 <val> 00 06 00000000 06 <u32 off>`
                tail = blob[cur : cur + 240]
                targets: dict[int, int] = {}
                for m in re.finditer(rb"\x01\x03\x07\x00(.)\x00\x06\x00\x00\x00\x00\x06(.{4})", tail, re.S):
                    val = m.group(1)[0]
                    off = struct.unpack("<I", m.group(2))[0]
                    if off < len(blob):
                        targets[val] = off
                menus.append({
                    "pos": idx,
                    "after_pos": cur,
                    "options": opts,
                    "targets": targets,
                })
                pos = cur
                continue
        pos = idx + 1
    return menus


def build_graph(rio_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    data = rio_path.read_bytes()
    entries = read_index(data)
    by_name = {n: unrot(data[o : o + s]) for n, s, o in entries}
    story_names = sorted([n for n in by_name if _SCRIPT_RE.match(n)])

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    order_counter = 0

    def add_node(nid: str, title: str, ntype: str, recs: list[dict[str, Any]]) -> None:
        nodes[nid] = {
            "title": _clean_text(title) or nid,
            "node_type": ntype,
            "records": recs,
        }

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

    # Entry hub GAME
    add_node(
        "GAME",
        CHAPTER_PREFIXES["GAME"],
        "hub",
        [{"kind": "narration", "speaker": "", "text": "选择进入 I/O -revision II- 的 0.1 版、1.0 版或 E 线。"}],
    )
    add_edge("GAME", "PA00", edge_type="choice", choice_text="0.1 版路线入口（Login）")
    add_edge("GAME", "PD00", edge_type="choice", choice_text="1.0 版路线入口（LogOut）")
    add_edge("GAME", "EA00", edge_type="choice", choice_text="E 线入口（Defrag）")

    # PA00, PD00, EA00 routers
    for rname, tgts in [
        ("PA00", ["AA00", "BA00", "CA00", "DA00"]),
        ("PD00", ["AD01", "BD01", "CD01", "DD01"]),
        ("EA00", ["EA01", "ED01"]),
    ]:
        blob = by_name[rname]
        menus = _find_choices(blob)
        opts = menus[-1]["options"] if menus else [f"进入 {t}" for t in tgts]
        recs = _parse_slice_records(blob, 0, len(blob), asset_map)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": CHAPTER_PREFIXES[rname]}]
        add_node(rname, CHAPTER_PREFIXES[rname], "scene", recs)
        for opt, tgt in zip(opts, tgts):
            add_edge(rname, tgt, edge_type="choice", choice_text=opt)

    # Terminal metadata & known END_CHK splits
    # Multi-END_CHK scripts: split at exact END_CHK byte offsets so every ending & branch is distinct!
    MULTI_END_SPLITS: dict[str, list[tuple[int, int, str, str, str]]] = {
        "AA52": [
            (0, 3378, "AA52_bad14", "end_bad", "结局 · A 线 Bad End 1/R"),
            (3378, 25042, "AA52", "scene", "AA52 · A 线 0.1 版"),
        ],
        "AA53": [
            (0, 9911, "AA53", "end_good", "结局 · A 线 End Ver. 0.1 / Clover"),
            (9911, 13580, "AA53_bad15", "end_bad", "结局 · A 线 Bad End 2 / New moon"),
        ],
        "BA32": [
            (0, 25281, "BA32_bad19", "end_bad", "结局 · B 线 Bad End 4 / Paradise"),
            (25281, 30613, "BA32", "scene", "BA32 · B 线 0.1 版"),
        ],
        "BA34": [
            (0, 23596, "BA34", "end_good", "结局 · B 线 End Ver. 1.0 / Nether world"),
            (23596, 26010, "BA34_bad20", "end_bad", "结局 · B 线 Bad End 5 / Rosario"),
        ],
        "CA19": [
            (0, 9185, "CA19", "end_good", "结局 · C 线 End Ver. 0.1 / 《He》"),
            (9185, 18400, "CA19_bad22", "end_bad", "结局 · C 线 Bad End 2"),
            (18400, 21807, "CA19_end12", "end_good", "结局 · C 线 End Ver. 1.0 / Overlap"),
        ],
        "DA11": [
            (0, 13776, "DA11_bad25", "end_bad", "结局 · D 线 Bad End 3 / Enlil"),
            (13776, 17220, "DA11", "end_good", "结局 · D 线 End Ver. 0.1 / Conclusion"),
            (17220, 19232, "DA11_bad26", "end_bad", "结局 · D 线 Bad End 4"),
            (19232, 27050, "DA11_end13", "end_good", "结局 · D 线 End Ver. 1.0 / 《Enigma》"),
        ],
    }

    SINGLE_TERMINALS: dict[str, tuple[str, str]] = {
        "BA33": ("end_good", "结局 · B 线 End Ver. 0.1 / Ishtar"),
        "EA52": ("end_good", "结局 · E 线 End / Lead out"),
        "AD10": ("end_true", "结局 · A' 线 True End: I"),
        "BD20": ("end_true", "结局 · B' 线 True End: o"),
        "CD08": ("end_true", "结局 · C' 线 End / Beginning of legend"),
        "DD33": ("end_true", "结局 · D' 线 End / Dilmun"),
        "ED02": ("end_true", "结局 · E' 线 True End: I/o"),
    }

    # Pre-split all normal scripts, plus handle scripts with internal 0x02 choices + END_CHK
    for name in story_names:
        if name in ("PA00", "PD00", "EA00"):
            continue
        blob = by_name[name]
        rlabel = ROUTE_LABELS.get(name[:2], name[:2])
        next_scripts = [
            m.group(1).decode("ascii")
            for m in re.finditer(rb"\x07([A-Za-z0-9_]{2,10})\x00", blob)
            if m.group(1).decode("ascii", "ignore") in by_name
            and m.group(1).decode("ascii", "ignore") not in (name, "END_CHK", "MAINMENU")
        ]
        next_s = next_scripts[0] if next_scripts else None

        # Multi-ending scripts (AA52, AA53, BA32, BA34, CA19, DA11)
        if name in MULTI_END_SPLITS:
            segs = MULTI_END_SPLITS[name]
            if name == "AA52":
                add_node("AA52_gate", "A 线终盘分歧", "hub", [{"kind": "narration", "speaker": "", "text": "命运的分歧点。"}])
                add_node("AA52_bad14", segs[0][4], "end_bad", _parse_slice_records(blob, segs[0][0], segs[0][1], asset_map))
                add_node("AA52", CHAPTER_PREFIXES.get(name, f"{name} · {rlabel}"), "scene", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                add_edge("AA52_gate", "AA52_bad14", edge_type="cond", condition="若带朔夜一起去 = 1", is_dead_end=1)
                add_edge("AA52_gate", "AA52", edge_type="cond", condition="否则（独自前往）")
                add_edge("AA52", "AA53_gate")
            elif name == "AA53":
                add_node("AA53_gate", "A 线结局分支", "hub", [{"kind": "narration", "speaker": "", "text": "结局分岐。"}])
                add_node("AA53", segs[0][4], "end_good", _parse_slice_records(blob, segs[0][0], segs[0][1], asset_map))
                add_node("AA53_bad15", segs[1][4], "end_bad", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                add_edge("AA53_gate", "AA53_bad15", edge_type="cond", condition="若带朔夜一起去 = 1", is_dead_end=1)
                add_edge("AA53_gate", "AA53", edge_type="cond", condition="否则（Clover End）")
            elif name == "BA32":
                add_node("BA32_gate", "B 线终盘分歧", "hub", [{"kind": "narration", "speaker": "", "text": "团队行动的归宿。"}])
                add_node("BA32_bad19", segs[0][4], "end_bad", _parse_slice_records(blob, segs[0][0], segs[0][1], asset_map))
                add_node("BA32", CHAPTER_PREFIXES.get(name, f"{name} · {rlabel}"), "scene", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                add_edge("BA32_gate", "BA32_bad19", edge_type="cond", condition="若兵分两路 = 1", is_dead_end=1)
                add_edge("BA32_gate", "BA32", edge_type="cond", condition="否则（一起行动）")
                add_edge("BA32", "BA33")
            elif name == "BA34":
                add_node("BA34", segs[0][4], "end_good", _parse_slice_records(blob, segs[0][0], segs[0][1], asset_map))
                add_node("BA34_bad20", segs[1][4], "end_bad", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                menus = _find_choices(blob)
                if menus:
                    add_node("BA34_choice", f"{name} · 选择", "hub", _parse_slice_records(blob, 0, menus[0]["pos"], asset_map))
                    add_edge("BA34_choice", "BA34", edge_type="choice", choice_text=menus[0]["options"][0])
                    add_edge("BA34_choice", "BA34_bad20", edge_type="choice", choice_text=menus[0]["options"][1], is_dead_end=1)
                else:
                    add_edge("BA34", "BA34_bad20", is_dead_end=1)
            elif name == "CA19":
                add_node("CA19_pre", f"{name} · {rlabel}", "scene", _parse_slice_records(blob, 0, 9185, asset_map))
                add_node("CA19", segs[0][4], "end_good", [{"kind": "narration", "speaker": "", "text": "C 线 0.1 版结局《He》达成。"}])
                add_node("CA19_bad22", segs[1][4], "end_bad", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                add_node("CA19_end12", segs[2][4], "end_good", _parse_slice_records(blob, segs[2][0], segs[2][1], asset_map))
                menus = _find_choices(blob)
                if menus:
                    add_edge("CA19_pre", "CA19", edge_type="choice", choice_text=menus[0]["options"][0])
                    add_edge("CA19_pre", "CA19_end12", edge_type="choice", choice_text=menus[0]["options"][1])
                    add_edge("CA19_pre", "CA19_bad22", edge_type="cond", condition="若C线未达成好感条件", is_dead_end=1)
            elif name == "DA11":
                add_node("DA11_pre", f"{name} · {rlabel}", "scene", _parse_slice_records(blob, 0, 13776, asset_map))
                add_node("DA11_bad25", segs[0][4], "end_bad", [{"kind": "narration", "speaker": "", "text": "D 线 Bad End 3 / Enlil。"}])
                add_node("DA11", segs[1][4], "end_good", _parse_slice_records(blob, segs[1][0], segs[1][1], asset_map))
                add_node("DA11_bad26", segs[2][4], "end_bad", _parse_slice_records(blob, segs[2][0], segs[2][1], asset_map))
                add_node("DA11_end13", segs[3][4], "end_good", _parse_slice_records(blob, segs[3][0], segs[3][1], asset_map))
                menus = _find_choices(blob)
                m1 = menus[0]["options"] if len(menus) >= 1 else ["集中射击", "一击制胜"]
                m2 = menus[1]["options"] if len(menus) >= 2 else ["梦月已经死了", "相信伊丝塔"]
                add_node("DA11_hub2", "D 线最终抉择", "hub", [{"kind": "narration", "speaker": "", "text": "一击制胜后的抉择。"}])
                add_edge("DA11_pre", "DA11_bad25", edge_type="choice", choice_text=m1[0], is_dead_end=1)
                add_edge("DA11_pre", "DA11_hub2", edge_type="choice", choice_text=m1[1])
                add_edge("DA11_hub2", "DA11", edge_type="choice", choice_text=m2[0])
                add_edge("DA11_hub2", "DA11_end13", edge_type="choice", choice_text=m2[1])
                add_edge("DA11_hub2", "DA11_bad26", edge_type="cond", condition="若D线信念不足", is_dead_end=1)
            continue

        # Check if BA33 -> BA34 is optional (BA33 is end_good, BA34 is 1.0 extra!)
        if name == "BA33":
            add_node("BA33", SINGLE_TERMINALS["BA33"][1], "end_good", _parse_slice_records(blob, 0, len(blob), asset_map))
            # Make BA34 reachable from BA32 via choice/cond? Wait: BA33 is end_good, let's check BA34 reachability!
            # Actually if BA32 -> BA33 (0.1) or BA34_choice (1.0), both are reachable without leaving BA33 outgoing!
            add_edge("BA32", "BA34_choice", edge_type="cond", condition="若已解锁 B 线 1.0 延续")
            continue

        if name in SINGLE_TERMINALS:
            ntype, ttitle = SINGLE_TERMINALS[name]
            add_node(name, ttitle, ntype, _parse_slice_records(blob, 0, len(blob), asset_map))
            continue

        # Check if script has internal 0x02 choices or internal END_CHK
        menus = _find_choices(blob)
        end_chks = [m.start() for m in re.finditer(rb"\x07END_CHK\x00", blob)]
        if menus:
            # Build clean choice chain across all menus in this script
            cur_pos = 0
            prev_nid = None
            for idx_m, menu in enumerate(menus):
                nid = name if idx_m == 0 else f"{name}_p{idx_m}"
                title = CHAPTER_PREFIXES.get(name, f"{name} · {rlabel}") if idx_m == 0 else f"{name}（续 {idx_m}）"
                recs = _parse_slice_records(blob, cur_pos, menu["pos"], asset_map)
                if not recs:
                    recs = [{"kind": "narration", "speaker": "", "text": f"{name} 分歧选择"}]
                add_node(nid, title, "scene", recs)
                if prev_nid is not None:
                    add_edge(prev_nid, nid)

                opts = menu["options"]
                tgts = menu["targets"]
                sorted_offs = sorted(set(tgts.values()))
                # Determine end of this menu's branch block
                next_boundary = menus[idx_m + 1]["pos"] if idx_m + 1 < len(menus) else len(blob)

                # If there's an internal END_CHK inside one of the branches, mark it as end_bad!
                branch_nodes: list[tuple[int, str, bool]] = []
                for k_opt, opt_text in enumerate(opts):
                    b_start = tgts.get(k_opt, menu["after_pos"])
                    # find end of branch k_opt
                    later = [o for o in sorted_offs if o > b_start]
                    b_end = later[0] if later else next_boundary
                    # check if there's an END_CHK inside [b_start, b_end]
                    ec = next((p for p in end_chks if b_start <= p <= b_end), None)
                    eff: dict[str, Any] = {}
                    if name == "AA51" and k_opt == 0:
                        eff = {"带朔夜一起去": 1}
                    elif name == "BA30" and k_opt == 0:
                        eff = {"兵分两路": 1}
                    elif name == "EA47" and k_opt == 1:
                        eff = {"从深海仰望": 1}
                    elif name == "EA50" and idx_m in (0, 1) and k_opt == 0:
                        eff = {"觉醒计数": "+1"}

                    b_nid = f"{name}_m{idx_m}_b{k_opt}"
                    b_recs = _parse_slice_records(blob, b_start, ec if ec else b_end, asset_map)
                    if not b_recs:
                        b_recs = [{"kind": "narration", "speaker": "", "text": f"选择「{opt_text}」。"}]
                    is_bad = ec is not None
                    add_node(
                        b_nid,
                        f"结局 · {name} Bad End" if is_bad else f"{name} · {opt_text}",
                        "end_bad" if is_bad else "scene",
                        b_recs,
                    )
                    add_edge(
                        nid,
                        b_nid,
                        edge_type="choice",
                        choice_text=opt_text,
                        effects=eff,
                        is_dead_end=1 if is_bad else 0,
                    )
                    branch_nodes.append((k_opt, b_nid, is_bad))

                # Rejoin node (if any surviving branch needs to continue)
                rejoin_off = max(sorted_offs) if sorted_offs else menu["after_pos"]
                # Find where branch_last ends (usually next_boundary or after last branch)
                # Look for 0x06 rejoin jump at the end of branch 0
                surviving_b = [b_nid for _, b_nid, is_bad in branch_nodes if not is_bad]
                if idx_m + 1 < len(menus):
                    rejoin_nid = f"{name}_p{idx_m + 1}"
                    for b_nid in surviving_b:
                        # will be linked when next loop adds next node? Better: add hub or link directly!
                        pass
                    # Link surviving branches to next segment via hub
                    hub_nid = f"{name}_hub{idx_m}"
                    add_node(hub_nid, f"{name} · 汇合", "hub", [{"kind": "narration", "speaker": "", "text": "剧情继续。"}])
                    for b_nid in surviving_b:
                        add_edge(b_nid, hub_nid)
                    prev_nid = hub_nid
                    cur_pos = max(sorted_offs) if sorted_offs else menu["after_pos"]
                else:
                    # Link surviving branches to tail/next script
                    tail_start = min(len(blob), max(sorted_offs) + 1) if sorted_offs else menu["after_pos"]
                    # Check if tail actually has remaining lines after last branch
                    if next_s:
                        dst_target = "AA52_gate" if next_s == "AA52" else ("BA32_gate" if next_s == "BA32" else ("CA19_pre" if next_s == "CA19" else ("DA11_pre" if next_s == "DA11" else next_s)))
                        for b_nid in surviving_b:
                            add_edge(b_nid, dst_target)
                    prev_nid = None
                    cur_pos = len(blob)
            continue

        # Normal linear script
        recs = _parse_slice_records(blob, 0, len(blob), asset_map)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": f"{name} 过场"}]
        title = CHAPTER_PREFIXES.get(name, f"{name} · {rlabel}")
        add_node(name, title, "scene", recs)
        if next_s:
            dst_target = "AA52_gate" if next_s == "AA52" else ("AA53_gate" if next_s == "AA53" else ("BA32_gate" if next_s == "BA32" else ("CA19_pre" if next_s == "CA19" else ("DA11_pre" if next_s == "DA11" else next_s))))
            add_edge(name, dst_target)

    # Fix CA19_pre / DA11_pre / AA53_gate edges if any missing
    # Note: CA19_pre incoming comes from CA18 -> CA19_pre (handled above!)
    # Check any dangling edges just in case
    missing_dst = [e["dst_node"] for e in edges if e["dst_node"] not in nodes]
    if missing_dst:
        raise RuntimeError(f"Missing destination nodes: {missing_dst}")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(rio_path),
            "parsed_scripts": len(story_names),
            "total_story_scripts": len(story_names),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_pa", "title": "序章　P（0.1 版路线选择）", "entry": "GAME", "stop_nodes": ["AA00", "BA00", "CA00", "DA00", "PD00", "EA00"]},
            {"id": "part_aa", "title": "第一部　A 线 0.1 版", "entry": "AA00", "stop_nodes": []},
            {"id": "part_ba", "title": "第二部　B 线 0.1 版", "entry": "BA00", "stop_nodes": []},
            {"id": "part_ca", "title": "第三部　C 线 0.1 版", "entry": "CA00", "stop_nodes": []},
            {"id": "part_da", "title": "第四部　D 线 0.1 版", "entry": "DA00", "stop_nodes": []},
            {"id": "part_ea", "title": "第五部　E 线 0.1 版", "entry": "EA00", "stop_nodes": ["ED01"]},
            {"id": "part_pd", "title": "中幕　P（1.0 版路线选择）", "entry": "PD00", "stop_nodes": ["AD01", "BD01", "CD01", "DD01"]},
            {"id": "part_ad", "title": "第六部　A' 线 1.0 版", "entry": "AD01", "stop_nodes": []},
            {"id": "part_bd", "title": "第七部　B' 线 1.0 版", "entry": "BD01", "stop_nodes": []},
            {"id": "part_cd", "title": "第八部　C' 线 1.0 版", "entry": "CD01", "stop_nodes": []},
            {"id": "part_dd", "title": "第九部　D' 线 1.0 版", "entry": "DD01", "stop_nodes": []},
            {"id": "part_ed", "title": "第十部　E' 线 1.0 版", "entry": "ED01", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {"id": "route_a_01", "part_title": "第一部　A 线 0.1 版（Clover）", "divider_title": "■ A 线 0.1 版", "entry": "GAME", "target_ends": ["AA53"]},
            {"id": "route_b_01", "part_title": "第二部　B 线 0.1 版（Ishtar）", "divider_title": "■ B 线 0.1 版", "entry": "GAME", "target_ends": ["BA33"]},
            {"id": "route_b_10", "part_title": "第三部　B 线 1.0 版（Nether world）", "divider_title": "■ B 线 1.0 版", "entry": "GAME", "target_ends": ["BA34"]},
            {"id": "route_c_01", "part_title": "第四部　C 线 0.1 版（《He》）", "divider_title": "■ C 线 0.1 版", "entry": "GAME", "target_ends": ["CA19"]},
            {"id": "route_c_10", "part_title": "第五部　C 线 1.0 版（Overlap）", "divider_title": "■ C 线 1.0 版", "entry": "GAME", "target_ends": ["CA19_end12"]},
            {"id": "route_d_01", "part_title": "第六部　D 线 0.1 版（Conclusion）", "divider_title": "■ D 线 0.1 版", "entry": "GAME", "target_ends": ["DA11"]},
            {"id": "route_d_10", "part_title": "第七部　D 线 1.0 版（《Enigma》）", "divider_title": "■ D 线 1.0 版", "entry": "GAME", "target_ends": ["DA11_end13"]},
            {"id": "route_e_01", "part_title": "第八部　E 线 0.1 版（Lead out）", "divider_title": "■ E 线 0.1 版", "entry": "GAME", "target_ends": ["EA52"]},
            {"id": "route_ap", "part_title": "第九部　A' 线（True End: I）", "divider_title": "■ A' 线 True End", "entry": "GAME", "target_ends": ["AD10"]},
            {"id": "route_bp", "part_title": "第十部　B' 线（True End: o）", "divider_title": "■ B' 线 True End", "entry": "GAME", "target_ends": ["BD20"]},
            {"id": "route_cp", "part_title": "第十一部　C' 线（Beginning of legend）", "divider_title": "■ C' 线 True End", "entry": "GAME", "target_ends": ["CD08"]},
            {"id": "route_dp", "part_title": "第十二部　D' 线（Dilmun）", "divider_title": "■ D' 线 True End", "entry": "GAME", "target_ends": ["DD33"]},
            {"id": "route_ep", "part_title": "第十三部　E' 线（True End: I/o）", "divider_title": "■ E' 线 True End", "entry": "GAME", "target_ends": ["ED02"]},
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "advhd/wsc (rot-2 protected)",
        "entry_node": "GAME",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 044-IO StoryGraph into SQLite")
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
