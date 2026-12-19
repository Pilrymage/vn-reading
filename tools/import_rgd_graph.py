#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 051-Rose Guns Days (Season 1-4) into StoryGraphDB at Tier 2.

- Kinetic VN (`is_kinetic=True`): verified all 5 `select` statements in nscript.dat
  are engine/menu options (mini-game toggle, score carry-over, scenario jump).
- Uses the game's own `*scenario_jump_name` / `*scenario_jump_data1..4` chapter
  boundaries and Japanese chapter titles across Seasons 1-4.
- Fixes speaker attribution so narration lines after `E_N` or unquoted prose are
  not falsely tagged with the previous speaker, and strips voice-ID prefixes
  even before `〈...〉` lines.
- Strips engine/menu tail labels (`TAIL_LABELS`), `$tmp`, and UI junk.
- Mounts 25 real Event CGs inline and emits `— ✦ —` `scene_sep` markers at BG
  location transitions.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nscripter as NS  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "051-Rose Guns Days"
BOOK_TITLE = "Rose Guns Days（Season 1-4 完全版）"
ENGINE_NAME = "nscripter"
SCRIPT_PATH = Path(r"F:\Galgame\_extract\051-Rose Guns Days\Rose Guns Days\nscript.dat")
MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
LABEL_RE = re.compile(r"^\*([A-Za-z0-9_]+)")
STRALIAS_RE = re.compile(r'^stralias\s+([^,\s]+)\s*,\s*"([^"]+)"', re.I)
BG_CMD_RE = re.compile(r"^(?:bg|mbg|bg2)\s+([^,\s]+)", re.I)
LSP_CMD_RE = re.compile(r"^(?:lsp2?|lsph)\s+\d+\s*,\s*([^,\s]+)", re.I)
VOICE_ID_RE = re.compile(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(〈])")

TAIL_LABELS = {
    "eye1", "eye2", "eye11", "eye12", "r_exit3_ep5", "tutorial_sentaku_lp",
    "r_exit2_saveandload", "ld_data", "battle_game_yesNo",
    "hikitugi_yes_or_no", "hikitugi_yes_or_no_s2", "hikitugi_yes_or_no_s3",
    "scenario_jump_q", "scenario_jump_name", "scenario_jump", "introduction_flg",
    "jump_start", "sp_mode", "bgm_mode",
}

# Authoritative Season x Chapter layout from *scenario_jump_name / *scenario_jump_data1..4
SEASONS: list[dict[str, Any]] = [
    {
        "id": "season_1",
        "title": "第1部　Season 1",
        "chapters": [
            ("序章 · チュートリアル", ["tutorial"]),
            ("第 1 章 · プリマヴェーラ１９４７", ["rgd1"]),
            ("第 2 章 · ２３番市の大樹", ["rgd2"]),
            ("第 3 章 · 花火とダンスパーティー", ["rgd3"]),
            ("第 4 章 · 新しい覇者", ["rgd4"]),
            ("第 5 章 · 落日のプリマヴェーラ", ["rgd5"]),
        ],
    },
    {
        "id": "season_2",
        "title": "第2部　Season 2",
        "chapters": [
            ("第 1 章 · 薔薇は泥に塗れる", ["rgd6"]),
            ("第 2 章 · 伝説の一夜", ["rgd7"]),
            ("第 3 章 · ユートピア１９４８", ["rgds2_1"]),
            ("第 4 章 · 野犬は狼を夢見る", ["rgds2_2"]),
            ("第 5 章 · 魂の雫", ["rgds2_3"]),
        ],
    },
    {
        "id": "season_3",
        "title": "第3部　Season 3",
        "chapters": [
            ("第 1 章 · 王の一手", ["rgds2_4"]),
            ("第 2 章 · 美しき暗殺者", ["rgds2_5"]),
            ("第 3 章 · 無謀なる作戦", ["rgds2_6"]),
            ("第 4 章 · 未来への最善手", ["rgds2_7"]),
            ("第 5 章 · ふたりはスナイパー", ["rgds3_1"]),
            ("第 6 章 · 天使の降臨", ["rgds3_2", "rgds3_2_1"]),
            ("第 7 章 · 薔薇が一輪、欠ける時", ["rgds3_3"]),
        ],
    },
    {
        "id": "season_4",
        "title": "第4部　Season 4",
        "chapters": [
            ("第 1 章 · 散り果てる薔薇の日々", ["rgds3_4", "rgds3_4_2"]),
            ("第 2 章 · されど棘は抜けず", ["rgds3_5"]),
            ("第 3 章 · 帰還", ["rgds4_1", "rgds4_1_2"]),
            ("第 4 章 · バトラー救出作戦", ["rgds4_2"]),
            ("第 5 章 · 日が沈み、月が昇る", ["rgds4_3"]),
            ("第 6 章 · 薔薇と銃の日々", ["rgds4_4"]),
            ("终章 · エピローグ", ["rgds4_5"]),
        ],
    },
]


def _norm_img_path(raw: str) -> str:
    s = raw.strip().strip('"')
    if ";" in s:
        s = s.split(";", 1)[1]
    return s.replace("/", "\\").lstrip("\\").lower()


def _sanitize_node_records(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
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


def parse_rgd(
    script_path: Path = SCRIPT_PATH,
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, list[dict[str, Any]]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cg_by_src: dict[str, dict[str, Any]] = {}
    for a in manifest.get("assets") or []:
        if not a.get("is_cover") and a.get("source_path"):
            cg_by_src[a["source_path"].lower()] = a

    full_text = NS.decode_nsc(script_path.read_bytes())
    aliases: dict[str, str] = {}
    for raw in full_text.splitlines():
        m = STRALIAS_RE.match(raw.strip())
        if m:
            aliases[m.group(1).lower()] = _norm_img_path(m.group(2))

    story_text = NS.trim_leading_system(full_text)

    # Map each chapter id (e.g. 'rgd1') to records
    by_unit: dict[str, list[dict[str, Any]]] = {}
    cur_unit = ""
    cur_label = ""
    in_define = False
    in_tail = False
    pending_name = ""
    speaker = ""
    pending_select: list[str] = []
    pending_cg: dict[str, Any] | None = None
    pending_sep = False
    last_bg = ""
    lines_since_sep = 0
    recent_cgs: list[str] = []

    def target_list() -> list[dict[str, Any]] | None:
        if not cur_unit or in_tail or in_define:
            return None
        return by_unit.setdefault(cur_unit, [])

    def emit_cg_if_ready(tlist: list[dict[str, Any]]) -> None:
        nonlocal pending_cg, pending_sep, lines_since_sep
        if pending_cg is not None:
            aid = pending_cg["asset_id"]
            if aid not in recent_cgs[-3:]:
                tlist.append({
                    "kind": "image",
                    "asset_id": aid,
                    "caption": pending_cg.get("caption") or "",
                })
                recent_cgs.append(aid)
                pending_sep = False
                lines_since_sep = 0
            pending_cg = None

    def emit_sep_if_ready(tlist: list[dict[str, Any]]) -> None:
        nonlocal pending_sep, lines_since_sep
        if pending_sep and tlist and lines_since_sep >= 10:
            if tlist[-1].get("kind") != "image":
                tlist.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
            lines_since_sep = 0
        pending_sep = False

    for raw in story_text.splitlines():
        s = raw.rstrip("\r").strip()
        if "\ufffd" in s:
            continue

        if pending_select:
            pending_select.append(s)
            if not s.endswith(","):
                pending_select = []
            continue

        if s.startswith(";"):
            mc = NS.COMMENT_SPEAKER.match(s)
            if mc:
                pending_name = CTRL_CHAR_RE.sub("", mc.group(1)).strip()
            continue

        if not s or s.startswith("//") or s.startswith(";"):
            continue

        if s.startswith("*"):
            ml = LABEL_RE.match(s)
            if ml:
                cur_label = ml.group(1)
                in_define = cur_label.lower() in ("define", "config", "header")
                if cur_label in TAIL_LABELS:
                    in_tail = True
                    continue
                if cur_label == "tutorial":
                    in_tail = False
                    cur_unit = "tutorial"
                    pending_name = ""
                    speaker = ""
                    last_bg = ""
                    pending_sep = False
                    pending_cg = None
                    lines_since_sep = 0
                elif cur_label.endswith("_opning"):
                    in_tail = False
                    cur_unit = cur_label[: -len("_opning")]
                    pending_name = ""
                    speaker = ""
                    last_bg = ""
                    pending_sep = False
                    pending_cg = None
                    lines_since_sep = 0
            continue

        if in_define or in_tail or not cur_unit:
            continue

        if s == "\\":
            continue

        if s in ("E_N", "textoff"):
            pending_name = ""
            speaker = ""
            continue

        # Image / BG commands
        m_bg = BG_CMD_RE.match(s)
        if m_bg:
            arg = m_bg.group(1).strip('"').lower()
            img_path = aliases.get(arg, _norm_img_path(arg))
            if img_path in cg_by_src:
                pending_cg = cg_by_src[img_path]
                last_bg = img_path
            elif img_path and img_path not in ("black", "white", "red") and not img_path.startswith("#"):
                if "\\etc\\" not in img_path or not any(k in img_path for k in ("chap", "_end", "keikoku", "yokoku", "staff_roll")):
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
            continue

        m_spk = NS.SPEAKER.match(s)
        if m_spk:
            speaker = CTRL_CHAR_RE.sub("", m_spk.group(1)).strip()
            rest = CTRL_CHAR_RE.sub("", NS.strip_inline(m_spk.group(2).strip().strip('"')))
            if rest:
                tlist = target_list()
                if tlist is not None:
                    emit_cg_if_ready(tlist)
                    emit_sep_if_ready(tlist)
                    tlist.append({"kind": "speech", "speaker": speaker, "text": rest})
                    lines_since_sep += 1
            continue

        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if s.endswith(","):
                    pending_select = [s]
            continue

        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body = CTRL_CHAR_RE.sub("", NS.strip_inline(s))
        if (
            not body
            or body in NS.UI_LINES
            or NS.UI_PAT.match(body)
            or NS.UI_SKIP_PAT.match(body)
            or NS.JUNK_PAT.match(body)
            or body.startswith(("$tmp", "j+", ":\t", "~\t"))
        ):
            continue

        body = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body).strip().strip('"').strip()
        if not body:
            continue

        tlist = target_list()
        if tlist is None:
            continue

        m_id = VOICE_ID_RE.match(body)
        if m_id and pending_name:
            body = body[m_id.end():].lstrip()
            if not body:
                continue
            emit_cg_if_ready(tlist)
            emit_sep_if_ready(tlist)
            tlist.append({"kind": "speech", "speaker": pending_name, "text": body})
            lines_since_sep += 1
            continue

        if body.startswith(("「", "『", "（", "(", "〈")):
            emit_cg_if_ready(tlist)
            emit_sep_if_ready(tlist)
            spk = pending_name or speaker
            tlist.append({
                "kind": "speech" if spk else "narration",
                "speaker": spk,
                "text": body,
            })
            lines_since_sep += 1
        else:
            # Narration resets pending_name
            pending_name = ""
            speaker = ""
            emit_cg_if_ready(tlist)
            emit_sep_if_ready(tlist)
            tlist.append({"kind": "narration", "speaker": "", "text": body})
            lines_since_sep += 1

    return by_unit


def import_book(db_path: Path = DEFAULT_DB_PATH) -> None:
    by_unit = parse_rgd()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    walkthrough_routes: list[dict[str, Any]] = []

    node_idx = 0
    first_node = ""
    for season in SEASONS:
        season_nids: list[str] = []
        for ch_title, unit_ids in season["chapters"]:
            recs: list[dict[str, Any]] = []
            for uid in unit_ids:
                recs.extend(by_unit.get(uid) or [])
            recs = _sanitize_node_records(recs)
            if not recs:
                raise RuntimeError(f"Empty records for {season['id']} {ch_title} ({unit_ids})")
            node_idx += 1
            nid = f"n_{node_idx:05d}"
            if not first_node:
                first_node = nid
            is_final = season["id"] == "season_4" and ch_title.startswith("终章")
            nodes.append({
                "node_id": nid,
                "title": ch_title,
                "node_type": "end_true" if is_final else "scene",
                "records": recs,
            })
            season_nids.append(nid)

        for a, b in zip(season_nids, season_nids[1:]):
            edges.append({
                "src_node": a,
                "dst_node": b,
                "order_idx": 0,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": False,
            })

        is_first_season = season["id"] == "season_1"
        parts.append({
            "id": season["id"],
            "title": season["title"],
            "entry": season_nids[0],
            "stop_nodes": [],
            **({} if is_first_season else {"standalone": True}),
        })
        walkthrough_routes.append({
            "id": season["id"],
            "part_title": season["title"],
            "divider_title": f"■ {season['title']}",
            "entry": season_nids[0],
            "standalone": True,
        })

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
        entry_node=first_node,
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
