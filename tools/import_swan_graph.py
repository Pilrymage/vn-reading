#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 092-Swan Song into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses Simplified Chinese `.ks` scripts from `patch3.xp3` following `scr.ks`:
  - PROLOGO -> ATTO PRIMO -> ATTO SECONDO -> Intermezzo -> ATTO TERZO -> ATTO QUARTO -> EPILOGO (Normal End: ssa108c)
  - 2nd-playthrough junction at ssa083a (if 一周目通关 = 1): ROOT2 (妙子视点, ssb001..ssb008 -> True End)
  - 11 Bad Ends (ssa021b, ssa045c, ssa048b, ssa075c, ssa088c, ssa083b, ssa094b, ssa095b, ssa103b, ssa104b, ssa105b)

Cleans all `\x7f` DEL control characters, comment leaks (`\x7f;//evsw009 晩餐`),
`[iscript]...[endscript]` blocks, raw untitled pagebreaks, and mounts inline
Event CGs (`ev_*`) + `— ✦ —` scene separators from `[bg]` / `[cutin*]` transitions.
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

import build_swan_probe as P  # noqa: E402
import build_swan_zh as S  # noqa: E402
import engine_kirikiri_ks as K  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "092-Swan Song"
BOOK_TITLE = "Swan Song"
DEFAULT_PATCH3 = S.PATCH3
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_ISCRIPT_RE = re.compile(r"\[iscript\].*?\[endscript\]", re.S | re.I)
_BG_RE = re.compile(r'\[bg\b[^\]]*file\s*=\s*"?([^\s"\]]+)', re.I)
_CUTIN_RE = re.compile(r'\[cutin(?:_hidari|_migi|_naka)?\b[^\]]*file\s*=\s*"?([^\s"\]]+)', re.I)
_LINK2_RE = re.compile(r"\[link2\b[^\]]*\](.*?)\[endlink2\]", re.I)
_SPEECH_OPEN = ("「", "『", "“")


def _clean_line_text(text: str) -> str:
    text = _CTRL_RE.sub("", text)
    text = K.TAG.sub("", text).replace("`[", "[").strip()
    return text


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


def _parse_ks_records(
    ks_text: str,
    asset_map: dict[str, dict[str, Any]],
    *,
    extra_tail_evs: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse one `.ks` script into clean records with inline CGs, scene_seps, and choices."""
    text = _CTRL_RE.sub("", ks_text)
    text = _ISCRIPT_RE.sub("", text)

    raw_recs: list[dict[str, Any]] = []
    choices: list[str] = []
    speaker = ""
    pending = ""
    prev_bg: str | None = None
    seen_cg_groups: set[str] = set()
    lines_since_sep = 0

    for line in text.splitlines():
        raw = line.rstrip("\r")
        stripped = raw.strip()
        if not stripped:
            continue

        m_annot = P.ANNOT.match(stripped)
        if m_annot:
            pending = _CTRL_RE.sub("", (m_annot.group(1) or m_annot.group(2) or "")).strip()
            continue

        m_link = _LINK2_RE.search(stripped)
        if m_link:
            choice_txt = _clean_line_text(m_link.group(1)).lstrip("・").strip()
            if choice_txt:
                choices.append(choice_txt)
            pending = ""
            speaker = ""
            continue

        m_bg = _BG_RE.search(stripped)
        if m_bg:
            bg_file = m_bg.group(1).lower()
            if bg_file.startswith("ev_") and bg_file in asset_map:
                gid = str(asset_map[bg_file].get("group_id") or bg_file)
                if gid not in seen_cg_groups:
                    seen_cg_groups.add(gid)
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": bg_file,
                        "caption": str(asset_map[bg_file].get("caption") or f"事件插画 {bg_file}"),
                        "speaker": "",
                        "text": "",
                    })
                    lines_since_sep = 0
                prev_bg = bg_file
            else:
                if bg_file != prev_bg and lines_since_sep >= 4:
                    raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                    lines_since_sep = 0
                prev_bg = bg_file
            continue

        m_cutin = _CUTIN_RE.search(stripped)
        if m_cutin:
            ci_file = m_cutin.group(1).lower()
            if ci_file != prev_bg and lines_since_sep >= 6:
                raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                lines_since_sep = 0
            prev_bg = ci_file
            continue

        if K.COMMENT.match(raw) or K.LABEL.match(raw) or K.MACRO.match(raw):
            continue
        if stripped.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            continue

        body = _clean_line_text(raw)
        if not body:
            continue

        is_name = (
            len(body) <= 12
            and not re.search(r"[。、！？…．，,.“”「」『』]", body)
            and not body.startswith(("「", "『", "（", "(", "“"))
            and "　" not in body
        )
        if is_name and not speaker:
            speaker = body
            continue

        if body.startswith(_SPEECH_OPEN):
            spk = pending or speaker
            # Strip outer quotes on speech when speaker is present or keep clean dialogue
            clean_body = body
            for oq, cq in (("「", "」"), ("『", "』"), ("“", "”")):
                if clean_body.startswith(oq) and clean_body.endswith(cq) and len(clean_body) > 2:
                    inner = clean_body[1:-1]
                    if oq not in inner and cq not in inner:
                        clean_body = inner.strip()
                        break
            raw_recs.append({
                "kind": "speech",
                "speaker": spk,
                "text": clean_body,
            })
        else:
            raw_recs.append({
                "kind": "narration",
                "speaker": "",
                "text": body,
            })
        lines_since_sep += 1
        speaker = ""
        pending = ""

    for ev in extra_tail_evs or []:
        evl = ev.lower()
        if evl in asset_map:
            gid = str(asset_map[evl].get("group_id") or evl)
            if gid not in seen_cg_groups:
                seen_cg_groups.add(gid)
                raw_recs.append({
                    "kind": "image",
                    "asset_id": evl,
                    "caption": str(asset_map[evl].get("caption") or f"事件插画 {evl}"),
                    "speaker": "",
                    "text": "",
                })

    return _sanitize_records(raw_recs), choices


def build_graph(
    patch3_path: Path = DEFAULT_PATCH3,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    if not patch3_path.is_file():
        raise FileNotFoundError(f"patch3.xp3 not found: {patch3_path}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]): a for a in assets if a.get("asset_id") and not a.get("is_cover")}

    ks_map = S.read_xp3_ks(patch3_path)

    # Identify all scripts called by scr.ks
    called_files: list[str] = []
    seen_called: set[str] = set()
    for line in ks_map["scr.ks"].splitlines():
        if line.strip().startswith(";"):
            continue
        m = re.search(r'\[call\s+storage\s*=\s*"([^"]+)"', line, re.I)
        if m:
            fn = m.group(1)
            if fn.lower() in ("mode_scenario.ks", "endinga.ks", "endingb.ks"):
                continue
            if fn not in seen_called and fn in ks_map:
                seen_called.add(fn)
                called_files.append(fn)

    # Map chapter banners for first file of each Act / Section
    act_first_titles: dict[str, str] = {
        "ssa001.ks": "序章 · PROLOGO（序曲）",
        "ssa005.ks": "第 1 幕 · ATTO PRIMO（第一幕）",
        "ssa020.ks": "第 2 幕 · ATTO SECONDO（第二幕）",
        "ssa049.ks": "第 3 幕 · Intermezzo（间奏曲）",
        "ssa052.ks": "第 4 幕 · ATTO TERZO（第三幕）",
        "ssa082.ks": "第 5 幕 · ATTO QUARTO（第四幕）",
        "ssa108.ks": "第 6 幕 · EPILOGO（终曲）",
        "ssa108c.ks": "结局一 · Normal Ending",
        "ssb001.ks": "第 7 幕 · 第二之道（ROOT2・妙子视点）",
        "ssb008.ks": "终章 · True Ending（第二之道）",
    }

    bad_end_files = {
        "ssa021b.ks", "ssa045c.ks", "ssa048b.ks", "ssa075c.ks", "ssa088c.ks",
        "ssa083b.ks", "ssa094b.ks", "ssa095b.ks", "ssa103b.ks", "ssa104b.ks", "ssa105b.ks",
    }
    bad_end_titles = {
        "ssa075c.ks": "结局 · TAEKO END",
        "ssa088c.ks": "结局 · KUWAGATA END",
    }

    nodes: dict[str, dict[str, Any]] = {}
    parsed_choices: dict[str, list[str]] = {}

    for fn in called_files:
        nid = fn[:-3]  # strip .ks
        lab = P.scene_label(ks_map[fn])
        title = act_first_titles.get(fn) or bad_end_titles.get(fn) or (lab if lab else nid)
        ntype = "scene"
        if fn == "ssa108c.ks":
            ntype = "end_good"
        elif fn == "ssb008.ks":
            ntype = "end_true"
        elif fn in bad_end_files:
            ntype = "end_bad"

        extra_evs: list[str] | None = None
        if fn == "ssa108c.ks":
            extra_evs = ["ev_064a", "ev_070b"]
        elif fn == "ssb008.ks":
            extra_evs = ["ev_061", "ev_083", "ev_070a"]

        recs, ch = _parse_ks_records(ks_map[fn], asset_map, extra_tail_evs=extra_evs)
        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }
        if ch:
            parsed_choices[nid] = ch

    # Choice junction node for 2nd playthrough (scr.ks lines 394..436)
    nodes["ssa083a_junction"] = {
        "node_id": "ssa083a_junction",
        "title": "分歧选择（二周目）：司 / 田能村",
        "node_type": "scene",
        "records": [
            {
                "kind": "narration",
                "speaker": "",
                "text": "（二周目分歧：在主界面人物选择中可选择继续跟随司，或切换至田能村视角进入「第二之道」。）",
            }
        ],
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

    # Helper for linear chains
    def chain(*nids: str) -> None:
        for a, b in zip(nids, nids[1:]):
            add_edge(a, b)

    # PROLOGO -> ATTO PRIMO SCENA 3
    chain("ssa001", "ssa002", "ssa003", "ssa004", "ssa005", "ssa006", "ssa007", "ssa008", "ssa009", "ssa010", "ssa011")
    # Choice 1: ssa011
    add_edge("ssa011", "ssa012a", edge_type="choice", choice_text=parsed_choices["ssa011"][0])
    add_edge("ssa011", "ssa012b", edge_type="choice", choice_text=parsed_choices["ssa011"][1])
    add_edge("ssa012a", "ssa013")
    add_edge("ssa012b", "ssa013")

    chain("ssa013", "ssa014", "ssa015", "ssa016", "ssa017")
    # Choice 2: ssa017 (sets weapon flag)
    add_edge("ssa017", "ssa018a", edge_type="choice", choice_text=parsed_choices["ssa017"][0], effects={"携带武器": "=1"})
    add_edge("ssa017", "ssa018b", edge_type="choice", choice_text=parsed_choices["ssa017"][1], effects={"携带武器": "=0"})
    add_edge("ssa018a", "ssa019")
    add_edge("ssa018b", "ssa019")
    add_edge("ssa019", "ssa020")

    # Delayed check of weapon flag after ssa020
    add_edge("ssa020", "ssa021a", edge_type="cond", condition="若携带武器 = 1")
    add_edge("ssa020", "ssa021b", edge_type="cond", condition="否则（携带武器 = 0）", is_dead_end=1)

    # 2nd playthrough check at ssa021a
    add_edge("ssa021a", "ssa021c", edge_type="cond", condition="若一周目通关 = 1")
    add_edge("ssa021a", "ssa024", edge_type="cond", condition="否则")

    # Choice 3 (2nd playthrough): ssa021c
    add_edge("ssa021c", "ssa022a", edge_type="choice", choice_text=parsed_choices["ssa021c"][0], effects={"握住柚香手": "=1"})
    add_edge("ssa021c", "ssa022b", edge_type="choice", choice_text=parsed_choices["ssa021c"][1], effects={"握住拓马手": "=1"})
    add_edge("ssa022a", "ssa023")
    add_edge("ssa023", "ssa024")
    add_edge("ssa022b", "ssa024")

    chain("ssa024", "ssa025", "ssa026")
    add_edge("ssa026", "ssa027a", edge_type="cond", condition="若握住柚香手 = 1")
    add_edge("ssa026", "ssa027b", edge_type="cond", condition="若握住拓马手 = 1")
    add_edge("ssa026", "ssa028", edge_type="cond", condition="否则")
    add_edge("ssa027a", "ssa028")
    add_edge("ssa027b", "ssa028")

    chain(
        "ssa028", "ssa029", "ssa030", "ssa031", "ssa032", "ssa033", "ssa034", "ssa035",
        "ssa036", "ssa037", "ssa038", "ssa039", "ssa040",
    )
    # Choice 4: ssa040 (4-way)
    add_edge("ssa040", "ssa041a", edge_type="choice", choice_text=parsed_choices["ssa040"][0])
    add_edge("ssa040", "ssa041b", edge_type="choice", choice_text=parsed_choices["ssa040"][1])
    add_edge("ssa040", "ssa041c", edge_type="choice", choice_text=parsed_choices["ssa040"][2])
    add_edge("ssa040", "ssa041d", edge_type="choice", choice_text=parsed_choices["ssa040"][3])
    for x in ("ssa041a", "ssa041b", "ssa041c", "ssa041d"):
        add_edge(x, "ssa042")

    chain("ssa042", "ssa043", "ssa044", "ssa045")
    # Choice 5: ssa045
    add_edge("ssa045", "ssa045b", edge_type="choice", choice_text=parsed_choices["ssa045"][0])
    add_edge("ssa045", "ssa045a", edge_type="choice", choice_text=parsed_choices["ssa045"][1])
    # Choice 6: ssa045b
    add_edge("ssa045b", "ssa045a", edge_type="choice", choice_text=parsed_choices["ssa045b"][0])
    add_edge("ssa045b", "ssa045c", edge_type="choice", choice_text=parsed_choices["ssa045b"][1], is_dead_end=1)

    chain("ssa045a", "ssa046", "ssa047")
    # Choice 7: ssa047
    add_edge("ssa047", "ssa048b", edge_type="choice", choice_text=parsed_choices["ssa047"][0], is_dead_end=1)
    add_edge("ssa047", "ssa048a", edge_type="choice", choice_text=parsed_choices["ssa047"][1])

    add_edge("ssa048a", "ssa049")
    # Choice 8: ssa049 (Intermezzo)
    add_edge("ssa049", "ssa050a", edge_type="choice", choice_text=parsed_choices["ssa049"][0])
    add_edge("ssa049", "ssa051", edge_type="choice", choice_text=parsed_choices["ssa049"][1])
    add_edge("ssa050a", "ssa051")

    chain(
        "ssa051", "ssa052", "ssa053", "ssa054", "ssa055", "ssa056", "ssa057", "ssa058",
        "ssa059", "ssa060", "ssa061", "ssa062", "ssa063", "ssa064", "ssa065", "ssa066",
        "ssa067", "ssa068", "ssa069", "ssa070", "ssa071", "ssa072", "ssa073", "ssa074",
    )
    # Choice 9: ssa074 (Taeko End vs continue)
    add_edge("ssa074", "ssa075b", edge_type="choice", choice_text=parsed_choices["ssa074"][0], is_dead_end=1)
    add_edge("ssa075b", "ssa075c", is_dead_end=1)
    add_edge("ssa074", "ssa075a", edge_type="choice", choice_text=parsed_choices["ssa074"][1])

    chain("ssa075a", "ssa076", "ssa077")
    # Choice 10: ssa077 (Kuwagata impression)
    add_edge("ssa077", "ssa078b", edge_type="choice", choice_text=parsed_choices["ssa077"][0], effects={"川濑印象": "=0"})
    add_edge("ssa077", "ssa078a", edge_type="choice", choice_text=parsed_choices["ssa077"][1], effects={"川濑印象": "=1"})
    add_edge("ssa078b", "ssa079")
    add_edge("ssa078a", "ssa079")
    chain("ssa079", "ssa079a", "ssa079b", "ssa080")

    add_edge("ssa080", "ssa088b", edge_type="cond", condition="若川濑印象 = 0", is_dead_end=1)
    add_edge("ssa088b", "ssa088c", is_dead_end=1)
    add_edge("ssa080", "ssa081a", edge_type="cond", condition="否则（川濑印象 = 1）")

    add_edge("ssa081a", "ssa082")
    # Choice 11: ssa082
    add_edge("ssa082", "ssa083b", edge_type="choice", choice_text=parsed_choices["ssa082"][0], is_dead_end=1)
    add_edge("ssa082", "ssa083a", edge_type="choice", choice_text=parsed_choices["ssa082"][1])

    # Junction at ssa083a (2nd playthrough -> ROOT2 vs ROOT1)
    add_edge("ssa083a", "ssa083a_junction", edge_type="cond", condition="若一周目通关 = 1")
    add_edge("ssa083a", "ssa084", edge_type="cond", condition="否则")
    add_edge("ssa083a_junction", "ssb001", edge_type="choice", choice_text="选择田能村（进入第二之道・True End 路线）", effects={"第二之道": "=1"})
    add_edge("ssa083a_junction", "ssa084", edge_type="choice", choice_text="选择司（继续主线・Normal End 路线）", effects={"第二之道": "=0"})

    # ROOT1 spine
    chain("ssa084", "ssa085", "ssa086", "ssa087", "ssa088", "ssa089", "ssa090", "ssa090a", "ssa091a", "ssa092", "ssa093")
    # Choice 12: ssa093
    add_edge("ssa093", "ssa094b", edge_type="choice", choice_text=parsed_choices["ssa093"][0], is_dead_end=1)
    add_edge("ssa093", "ssa094a", edge_type="choice", choice_text=parsed_choices["ssa093"][1])
    # Choice 13: ssa094a
    add_edge("ssa094a", "ssa095a", edge_type="choice", choice_text=parsed_choices["ssa094a"][0])
    add_edge("ssa094a", "ssa095b", edge_type="choice", choice_text=parsed_choices["ssa094a"][1], is_dead_end=1)

    chain("ssa095a", "ssa096", "ssa097", "ssa098", "ssa099", "ssa100", "ssa101", "ssa102")
    # Choice 14, 15, 16: ssa102, ssa103a, ssa104a
    add_edge("ssa102", "ssa103a", edge_type="choice", choice_text=parsed_choices["ssa102"][0])
    add_edge("ssa102", "ssa103b", edge_type="choice", choice_text=parsed_choices["ssa102"][1], is_dead_end=1)
    add_edge("ssa103a", "ssa104a", edge_type="choice", choice_text=parsed_choices["ssa103a"][0])
    add_edge("ssa103a", "ssa104b", edge_type="choice", choice_text=parsed_choices["ssa103a"][1], is_dead_end=1)
    add_edge("ssa104a", "ssa105a", edge_type="choice", choice_text=parsed_choices["ssa104a"][0])
    add_edge("ssa104a", "ssa105b", edge_type="choice", choice_text=parsed_choices["ssa104a"][1], is_dead_end=1)

    chain("ssa105a", "ssa106", "ssa107", "ssa108", "ssa108a", "ssa108b", "ssa108c")

    # ROOT2 spine (shares ssa090 -> ssa090a via 第二之道 flag)
    add_edge("ssb001", "ssb002", edge_type="choice", choice_text=parsed_choices["ssb001"][0])
    add_edge("ssb001", "ssa087", edge_type="choice", choice_text=parsed_choices["ssb001"][1], effects={"第二之道": "=0"})
    chain("ssb002", "ssb003", "ssb004", "ssa090")
    add_edge("ssa090a", "ssb005", edge_type="cond", condition="若第二之道 = 1")
    # Remove duplicate unconditional ssa090a -> ssa091a edge and replace with cond fallback
    edges[:] = [e for e in edges if not (e["src_node"] == "ssa090a" and e["dst_node"] == "ssa091a")]
    add_edge("ssa090a", "ssa091a", edge_type="cond", condition="否则")
    chain("ssb005", "ssb006", "ssb007", "ssb008")

    # Re-index order_idx cleanly
    for i, e in enumerate(edges):
        e["order_idx"] = i

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(patch3_path),
            "parsed_scripts": len(called_files),
            "total_story_scripts": len(called_files),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_prologo", "title": "序曲　PROLOGO", "entry": "ssa001", "stop_nodes": ["ssa005"]},
            {"id": "part_primo", "title": "第一幕　ATTO PRIMO", "entry": "ssa005", "stop_nodes": ["ssa020"]},
            {"id": "part_secondo", "title": "第二幕　ATTO SECONDO", "entry": "ssa020", "stop_nodes": ["ssa049"]},
            {"id": "part_intermezzo", "title": "间奏曲　Intermezzo", "entry": "ssa049", "stop_nodes": ["ssa052"]},
            {"id": "part_terzo", "title": "第三幕　ATTO TERZO", "entry": "ssa052", "stop_nodes": ["ssa082"]},
            {"id": "part_quarto", "title": "第四幕　ATTO QUARTO", "entry": "ssa082", "stop_nodes": ["ssa108", "ssb001"]},
            {"id": "part_epilogo", "title": "终曲　EPILOGO（Normal End）", "entry": "ssa108", "stop_nodes": []},
            {"id": "part_root2", "title": "第二之道　ROOT2（妙子视点・True End）", "entry": "ssb001", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_normal",
                "part_title": "第一部　司线（Normal End）",
                "divider_title": "■ 司线（Normal End）",
                "entry": "ssa001",
                "target_ends": ["ssa108c"],
            },
            {
                "id": "route_true",
                "part_title": "第二部　第二之道・妙子线（True End）",
                "divider_title": "■ 第二之道・妙子线（True End）",
                "entry": "ssa001",
                "target_ends": ["ssb008"],
                "clear_effects": {"一周目通关": "=1"},
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kirikiri",
        "entry_node": "ssa001",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 092-Swan Song StoryGraph into SQLite")
    parser.add_argument("--patch3", type=Path, default=DEFAULT_PATCH3)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.patch3, args.manifest)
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
