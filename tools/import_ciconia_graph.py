#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 033-Ciconia (Phase 1, Chinese patch) into StoryGraphDB at Tier 2.

- Kinetic VN (`is_kinetic=True`): 0 interactive story choices (verified in pscript.dat).
- Fixes the leading-space bug in `extract_ciconia.py` so narration starting with
  `\\u3000` is never misattributed to the previous speaker.
- Strips engine/UI menu residue (`menu` unit).
- Mounts 77 real Event CGs from `data/cg_assets/033-Ciconia/manifest.json` inline
  at the exact `bg` commands displaying them.
- Emits `— ✦ —` `scene_sep` markers at genuine background location transitions.
"""
from __future__ import annotations

import json
import re
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "033-Ciconia"
BOOK_TITLE = "Ciconia When They Cry Phase 1（分幕本）"
ENGINE_NAME = "PONScripter (07th Expansion)"
SRC_PATH = Path(r"F:\Galgame\_extract\033-Ciconia\Ciconia When They Cry Phase 1\pscript.dat")
MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
XOR = 0x84
LANG_ZH = "langjp"
LANG_EN = "langen"

SPEAKER_RE = re.compile(r"^【([^】]{1,20})】\s*$")
CTRL_TAG_RE = re.compile(r"！[a-z]\d*|！w\d+|\^")
COLOUR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
LABEL_RE = re.compile(r"^\*([A-Za-z0-9_]+)")
STRALIAS_RE = re.compile(r'^stralias\s+([^,\s]+)\s*,\s*"([^"]+)"', re.I)
BG_CMD_RE = re.compile(r"^(?:bg|mbg|bg2)\s+([^,\s]+)", re.I)
LSP_CMD_RE = re.compile(r"^(?:lsp2?|lsph)\s+\d+\s*,\s*([^,\s]+)", re.I)

SYS_LINE = {"！sd"}
QUOTES_OPEN = "\u300c\uff62"
QUOTES_CLOSE = "\u300d\uff63"

ACT_TITLES = [
    "國際平和軍旗祭", "代表選手入場", "辛苦了大浴場", "平行處理者", "菲亞・德拉希",
    "人格混和的人権侵犯", "三位國王", "第三項資質", "Monster Party", "世界同時多處紛爭",
    "平和守護者", "禮物", "身為程式的證據", "和平的價值與相應的重量", "騎士團結成",
    "辛苦了大情慾？", "不能死，不能殺。", "神的劇本", "世界同時停戰與恐怖份子",
    "災害烏托邦", "回歸塵土的尊嚴", "第２次世界同時停戰", "預言之刻※",
    "天災是兒童套餐", "預言之刻",
]

UNIT_ORDER = (
    ["prologue"]
    + [f"act{i}" for i in range(1, 26)]
    + ["act25b", "fragment", "tips"]
)


def _norm_img_path(raw: str) -> str:
    s = raw.strip().strip('"')
    if ";" in s:
        s = s.split(";", 1)[1]
    return s.replace("/", "\\").lstrip("\\").lower()


def _clean_prose(body: str) -> str:
    body = CTRL_TAG_RE.sub("", body)
    body = COLOUR_RE.sub("", body)
    body = CTRL_CHAR_RE.sub("", body)
    body = body.replace("\\", "").replace("@", "").replace("＠", "")
    body = re.sub(r"/+$", "", body.rstrip())
    body = body.replace("\u3000", " ")
    body = re.sub(r"[ \t]{2,}", " ", body)
    return body.strip()


def _tidy_quotes(text: str) -> str:
    text = text.strip()
    for _ in range(4):
        before = text
        text = text.strip()
        if text[:1] in tuple(QUOTES_OPEN):
            text = text[1:]
        if text[-1:] in tuple(QUOTES_CLOSE):
            text = text[:-1]
        text = text.strip()
        if text == before:
            break
    return text


def _unit_of(label: str) -> str:
    if label.startswith("movie_prologue") or label == "prologue":
        return "prologue"
    m = re.match(r"movie_act(\d+)", label)
    if m:
        return f"act{int(m.group(1))}"
    m = re.match(r"(act\d+)(b?)$", label)
    if m:
        return m.group(1) + m.group(2)
    if label.startswith("phase1"):
        return "act1"
    if label.startswith(("movie_f01", "flagment", "fragment")):
        return "fragment"
    if label.startswith("tips"):
        return "tips"
    return "menu"


def _head_of(unit: str) -> str:
    if unit == "prologue":
        return "序章 · 空降机兵"
    if unit == "act25b":
        return "终章 · 第25幕之后"
    if unit == "fragment":
        return "断章 · Fragment 01"
    if unit == "tips":
        return "附录 · TIPS（用语集）"
    n = int(unit[3:])
    return f"第 {n} 幕 · {ACT_TITLES[n - 1]}"


def _sanitize_node_records(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce zero raw pagebreaks and valid scene_sep placement."""
    cleaned: list[dict[str, Any]] = []
    for r in recs:
        if r.get("kind") == "pagebreak" and not r.get("soft") and not str(r.get("chapter_title") or "").strip():
            continue
        cleaned.append(r)

    def is_sep(rec: dict[str, Any]) -> bool:
        return rec.get("kind") == "section" and rec.get("role") == "scene_sep"

    changed = True
    while changed:
        changed = False
        out: list[dict[str, Any]] = []
        for idx, r in enumerate(cleaned):
            if is_sep(r):
                if out and (is_sep(out[-1]) or out[-1].get("kind") == "image"):
                    changed = True
                    continue
                if idx + 1 < len(cleaned) and cleaned[idx + 1].get("kind") == "image":
                    changed = True
                    continue
            out.append(r)
        while out and is_sep(out[0]):
            out.pop(0)
            changed = True
        while out and is_sep(out[-1]):
            out.pop()
            changed = True
        cleaned = out
    return cleaned


def parse_ciconia(script_path: Path = SRC_PATH, manifest_path: Path = MANIFEST_PATH) -> dict[str, list[dict[str, Any]]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cg_by_src: dict[str, dict[str, Any]] = {}
    for a in manifest.get("assets") or []:
        if not a.get("is_cover") and a.get("source_path"):
            cg_by_src[a["source_path"].lower()] = a

    raw_text = bytes(b ^ XOR for b in script_path.read_bytes()).decode("utf-8", "replace")
    lines = raw_text.splitlines()

    aliases: dict[str, str] = {}
    for raw in lines:
        m = STRALIAS_RE.match(raw.strip())
        if m:
            aliases[m.group(1).lower()] = _norm_img_path(m.group(2))

    units: dict[str, list[dict[str, Any]]] = OrderedDict((u, []) for u in UNIT_ORDER)
    cur_label = ""
    cur_unit = "menu"
    speaker = ""
    pending: list[str] = []
    page_speaker = ""
    pending_cg: dict[str, Any] | None = None
    pending_sep = False
    last_bg = ""
    lines_since_sep = 0
    recent_cgs: list[str] = []

    def emit_cg_if_ready(target_list: list[dict[str, Any]]) -> None:
        nonlocal pending_cg, pending_sep, lines_since_sep
        if pending_cg is not None:
            aid = pending_cg["asset_id"]
            if aid not in recent_cgs[-3:]:
                target_list.append({
                    "kind": "image",
                    "asset_id": aid,
                    "caption": pending_cg.get("caption") or "",
                })
                recent_cgs.append(aid)
                pending_sep = False
                lines_since_sep = 0
            pending_cg = None

    def emit_sep_if_ready(target_list: list[dict[str, Any]]) -> None:
        nonlocal pending_sep, lines_since_sep
        if pending_sep and target_list and lines_since_sep >= 8:
            if target_list[-1].get("kind") != "image":
                target_list.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
            lines_since_sep = 0
        pending_sep = False

    def open_page(raw_body: str) -> None:
        """Check leading character BEFORE stripping whitespace so \\u3000 marks narration."""
        nonlocal page_speaker
        stripped_lead = raw_body.lstrip("\r\n")
        lead = stripped_lead[:1]
        if lead == "「":
            page_speaker = speaker
        elif lead in ("\u3000", " ", "\t"):
            page_speaker = ""
        else:
            page_speaker = speaker

    def flush() -> None:
        nonlocal pending, page_speaker, lines_since_sep
        if not pending:
            return
        body = _tidy_quotes(_clean_prose("".join(pending)))
        whose = page_speaker
        pending = []
        page_speaker = ""
        if not body or cur_unit not in units:
            return
        m = SPEAKER_RE.match(body)
        if m:
            whose = m.group(1).strip() or whose
            body = _tidy_quotes(body[m.end():])
            if not body:
                return
        target = units[cur_unit]
        emit_cg_if_ready(target)
        emit_sep_if_ready(target)
        target.append({
            "kind": "speech" if whose else "narration",
            "speaker": whose,
            "text": body,
        })
        lines_since_sep += 1

    for raw in lines:
        s = raw.strip()
        mlab = LABEL_RE.match(s)
        if mlab:
            flush()
            new_label = mlab.group(1)
            new_unit = _unit_of(new_label)
            if new_unit != cur_unit:
                speaker = ""
                pending_sep = False
                pending_cg = None
                last_bg = ""
                lines_since_sep = 0
            elif cur_unit == "tips" and new_label != cur_label and units["tips"]:
                pending_sep = True
                lines_since_sep = max(lines_since_sep, 10)
            cur_label = new_label
            cur_unit = new_unit
            continue

        if not s:
            if pending and not pending[0].lstrip().startswith("「"):
                flush()
            continue

        if s.startswith(LANG_EN):
            continue

        if s.startswith(LANG_ZH):
            raw_body = s[len(LANG_ZH):]
            m_spk = SPEAKER_RE.match(raw_body.strip())
            if m_spk:
                flush()
                speaker = CTRL_CHAR_RE.sub("", m_spk.group(1)).strip()
                continue
            body_stripped = raw_body.strip()
            if not body_stripped or body_stripped in SYS_LINE:
                continue
            if not pending:
                open_page(raw_body)
            pending.append(body_stripped)
            if body_stripped.rstrip("\\").rstrip().endswith("」"):
                flush()
            continue

        flush()

        # Check BG / LSP image commands in story units
        if cur_unit not in units or s.startswith(";"):
            continue
        m_bg = BG_CMD_RE.match(s)
        if m_bg:
            arg = m_bg.group(1).strip('"').lower()
            img_path = aliases.get(arg, _norm_img_path(arg))
            if img_path in cg_by_src:
                pending_cg = cg_by_src[img_path]
                last_bg = img_path
            elif img_path and img_path not in ("black", "white", "black2", "w", "b") and not img_path.startswith("#"):
                if "bmp\\background\\text\\" not in img_path and "kero_keikoku" not in img_path and "warning" not in img_path:
                    if last_bg and img_path != last_bg:
                        pending_sep = True
                    last_bg = img_path
            continue

        m_lsp = LSP_CMD_RE.match(s)
        if m_lsp:
            arg = m_lsp.group(1).strip('"').lower()
            img_path = aliases.get(arg, _norm_img_path(arg))
            if img_path in cg_by_src:
                pending_cg = cg_by_src[img_path]

    flush()
    return {u: _sanitize_node_records(recs) for u, recs in units.items() if recs}


def import_book(db_path: Path = DEFAULT_DB_PATH) -> None:
    unit_recs = parse_ciconia()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    unit_to_nid: dict[str, str] = {}

    for idx, u in enumerate(UNIT_ORDER, 1):
        if u not in unit_recs:
            continue
        nid = f"n_{idx:05d}"
        unit_to_nid[u] = nid
        if u == "act25b":
            ntype = "end_true"
        elif u == "fragment":
            ntype = "end_good"
        else:
            ntype = "scene"
        nodes.append({
            "node_id": nid,
            "title": _head_of(u),
            "node_type": ntype,
            "records": unit_recs[u],
        })

    main_units = [u for u in (["prologue"] + [f"act{i}" for i in range(1, 26)] + ["act25b"]) if u in unit_to_nid]
    for a, b in zip(main_units, main_units[1:]):
        edges.append({
            "src_node": unit_to_nid[a],
            "dst_node": unit_to_nid[b],
            "order_idx": 0,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": False,
        })

    parts = [
        {"id": "main", "title": "第一部　本篇（序章～第25幕・终章）", "entry": unit_to_nid[main_units[0]], "stop_nodes": []},
    ]
    walkthrough_routes = [
        {"id": "main", "part_title": "第一部　本篇（序章～第25幕・终章）", "divider_title": "■ 本篇", "entry": unit_to_nid[main_units[0]], "standalone": True},
    ]
    if "fragment" in unit_to_nid:
        parts.append({"id": "fragment", "title": "第二部　断章（Fragment 01）", "entry": unit_to_nid["fragment"], "standalone": True, "stop_nodes": []})
        walkthrough_routes.append({"id": "fragment", "part_title": "第二部　断章（Fragment 01）", "divider_title": "■ 断章 Fragment 01", "entry": unit_to_nid["fragment"], "standalone": True})
    if "tips" in unit_to_nid:
        parts.append({"id": "tips", "title": "附录　TIPS（用语集）", "entry": unit_to_nid["tips"], "standalone": True, "stop_nodes": []})
        walkthrough_routes.append({"id": "tips", "part_title": "附录　TIPS（用语集）", "divider_title": "■ 附录 TIPS（用语集）", "entry": unit_to_nid["tips"], "standalone": True})

    config = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": walkthrough_routes,
    }

    db_assets = [
        {
            "asset_id": a["asset_id"],
            "group_id": a["group_id"],
            "variant_idx": int(a.get("variant_idx") or 0),
            "rel_path": a["rel_path"],
            "mime": a.get("mime") or "image/jpeg",
            "width": int(a.get("width") or 0),
            "height": int(a.get("height") or 0),
            "caption": a.get("caption") or "",
            "is_cover": bool(a.get("is_cover")),
        }
        for a in (manifest.get("assets") or [])
    ]

    db = StoryGraphDB(db_path)
    db.replace_book(
        book_id=BOOK_ID,
        title=BOOK_TITLE,
        engine=ENGINE_NAME,
        entry_node=unit_to_nid[main_units[0]],
        config=config,
        nodes=nodes,
        edges=edges,
        assets=db_assets,
    )
    in_cgs = sum(1 for n in nodes for r in n["records"] if r.get("kind") == "image")
    seps = sum(1 for n in nodes for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    chars = sum(len(r["text"]) for n in nodes for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
    print(f"Imported {BOOK_ID}: {len(nodes)} nodes, {len(edges)} edges, {chars:,} chars, {in_cgs} inline CGs, {seps} scene_seps, {len(db_assets)} assets")


if __name__ == "__main__":
    import_book()
