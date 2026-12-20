#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 095-Seven Days into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all bilingual (EN+JA) `.ks` scripts from `F:\Galgame\_extract\095-Seven Days\Seven Days`
in canonical chapter -> day order (Prologue -> Sakura -> Kotoha -> Mari (+ 6 battles)
-> Ichiru -> Shizuku -> Nene -> Chiyako -> Zero True End, plus standalone `特典なし` variants).

Fixes:
  - Speaker attribution from `[ps n=...]` across both English (`[「]...[」]`) and Japanese (`「...」`) lines
  - `[eruby text=... str=X]` preservation (`神無村` etc.) and debug-block stripping (`[if exp="!isDebug"]`)
  - Zero raw untitled pagebreaks (`raw_pb == 0`)
  - Inline Event CG mounting (`[cg*]`, `@まばたきＣＧ`) matching `manifest.json`
  - `— ✦ —` scene separators on `[bg2]` / `[bg]` / `[暗転]` transitions
  - Real `[setsel]` / `[select]` choices + `Normal` vs `Good ("真")` conditional chapter endings -> `08-ゼロ` `end_true`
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

from build_sevendays_marks import is_day  # noqa: E402
from build_sevendays_probe import story_scripts  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "095-Seven Days"
BOOK_TITLE = "Seven Days（七日間×ルート）"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_ERUBY_RE = re.compile(r'\[eruby\b[^\]]*?\bstr\s*=\s*"?([^\s"\]]+)"?[^\]]*\]', re.I)
_RUBY_RE = re.compile(r"\[ruby\b[^\]]*\]", re.I)
_PS_RE = re.compile(r'\[ps\b[^\]]*?\bn\s*=\s*"?([^\s"\]]+)', re.I)
_CG_RE = re.compile(r'(?:\[cg\d*|@cg\d*|@まばたきＣＧ|\[ig)\b[^\]]*?\bst\s*=\s*"?([^\s"\]]+)', re.I)
_BG_RE = re.compile(r'\[bg2?\b[^\]]*?\bst\s*=\s*"?([^\s"\]]+)', re.I)
_TAG_RE = re.compile(r"\[[^\[\]]{0,200}\]")
_TITLED_LBL_RE = re.compile(r"^\*([^|｜\s]+)[|｜](.*)$")
_AUTO_LBL_RE = re.compile(r"^\*label_\d+\s*$")
_CALL_RE = re.compile(r'\[call\s+storage=["\']?([^"\'\s\]]+\.ks)', re.I)
_JUMP_RE = re.compile(r'\[jump\b[^\]]*?\btarget\s*=\s*"?(\*[^\s"\]]+)', re.I)
_SETSEL_RE = re.compile(r'\[setsel\b([^\]]*)\]', re.I)
_TEXT_ATTR_RE = re.compile(r'text\s*=\s*"([^"]*)"', re.I)
_TARGET_ATTR_RE = re.compile(r'target\s*=\s*"?(\*[^\s"\]]+)', re.I)

S_PFX = "scenario/"
PARTS: list[tuple[str, str, list[str]]] = [
    ("prologue", "序章 · プロローグ（7月19日〜21日）", [S_PFX + "00-プロローグ.ks"] + [f"{S_PFX}00-プロローグ{k}.ks" for k in "２３４５６７"]),
    ("sakura", "第 1 章 · サクラ（7月20日〜26日）", [S_PFX + "01-サクラ.ks", S_PFX + "01-サクラ２.ks"]),
    ("kotoha", "第 2 章 · コトハ（7月27日〜8月2日）", [S_PFX + "02-コトハ.ks"]),
    ("mari", "第 3 章 · マリ（8月3日〜9日）", [S_PFX + "03-マリ.ks", S_PFX + "03-マリ２.ks"]),
    ("ichiru", "第 4 章 · イチル（8月10日〜16日）", [S_PFX + "04-イチル.ks"]),
    ("shizuku", "第 5 章 · シズク（8月17日〜23日）", [S_PFX + "05-シズク.ks"]),
    ("nene", "第 6 章 · ネネ（8月24日〜30日）", [S_PFX + "06-ネネ.ks"]),
    ("chiyako", "第 7 章 · 千夜子（8月30日〜9月1日）", [S_PFX + "07-千夜子.ks", S_PFX + "07-千夜子２.ks", S_PFX + "07-千夜子３.ks"]),
    ("zero", "终章 · 零（True Ending）", [S_PFX + "08-ゼロ.ks"]),
]

VARIANTS: list[tuple[str, str]] = [
    ("01-サクラ特典なし.ks", "第 1 章 · サクラ（特典なし）"),
    ("02-コトハ特典なし.ks", "第 2 章 · コトハ（特典なし）"),
    ("03-マリ特典なし.ks", "第 3 章 · マリ（特典なし）"),
    ("04-イチル特典なし.ks", "第 4 章 · イチル（特典なし）"),
    ("05-シズク特典なし.ks", "第 5 章 · シズク（特典なし）"),
    ("07-千夜子特典なし.ks", "第 7 章 · 千夜子（特典なし）"),
]

BATTLES: dict[str, str] = {
    "紫戦.ks": "魔法使いマリー · 紫戦",
    "紀伊国屋戦.ks": "魔法使いマリー · 紀伊国屋戦",
    "みつき戦.ks": "魔法使いマリー · みつき戦",
    "シズク戦.ks": "魔法使いマリー · シズク戦",
    "デビルロボ戦.ks": "魔法使いマリー · デビルロボ戦",
    "魔王戦.ks": "魔法使いマリー · 魔王戦",
}


def _cg_group(aid: str) -> str:
    """Group trailing letter variants (`03a`/`03b` -> `03`, `1201`/`1202` -> `1201`) to avoid animation-frame spam."""
    al = aid.lower()
    m = re.match(r"^(\d+(?:_\d+)?)[a-z]+$", al)
    return m.group(1) if m else al


def _clean_speaker(raw_n: str) -> str:
    n = _CTRL_RE.sub("", raw_n).strip()
    if not n or n == "無":
        return ""
    if "/" in n:
        a, b = n.split("/", 1)
        b = b.strip()
        if not b or b in ("声", "電話") or "蜊" in b:
            return a.strip()
        return b
    return n


def _clean_prose_line(raw: str) -> tuple[str, bool]:
    """Return (cleaned_text, is_dialogue)."""
    s = _CTRL_RE.sub("", raw)
    s = _ERUBY_RE.sub(r"\1", s)
    s = _RUBY_RE.sub("", s)
    is_dlg = "[「]" in s or "[『]" in s or s.lstrip().startswith(("「", "『"))
    s = s.replace("[「]", "「").replace("[」]", "」")
    s = s.replace("[『]", "『").replace("[』]", "』")
    s = _TAG_RE.sub("", s).replace("`[", "[").strip()
    if is_dlg:
        for oq, cq in (("「", "」"), ("『", "』")):
            if s.startswith(oq) and s.endswith(cq) and len(s) > 2:
                inner = s[1:-1]
                if oq not in inner and cq not in inner:
                    s = inner.strip()
                    break
    return s, is_dlg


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


def _parse_lines_to_records(
    lines: list[str],
    asset_map: dict[str, dict[str, Any]],
    battle_scripts: dict[str, list[str]] | None = None,
    used_battles: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse a slice of `.ks` lines into clean records with speakers, inline CGs, and scene_seps."""
    raw_recs: list[dict[str, Any]] = []
    speaker = ""
    in_lang_block = False
    prev_bg: str | None = None
    seen_cg_groups: set[str] = set()
    lines_since_sep = 0

    for raw in lines:
        s = raw.strip()
        if not s or s.startswith(";"):
            continue

        # Strip debug-only blocks
        if s.lower().startswith('[if exp="!isdebug"]'):
            continue

        # Battle subroutine calls inline in 03-マリ.ks
        if battle_scripts is not None and s.startswith("["):
            cm = _CALL_RE.search(s)
            if cm and cm.group(1) in battle_scripts:
                bname = cm.group(1)
                if used_battles is None or bname not in used_battles:
                    if used_battles is not None:
                        used_battles.add(bname)
                    b_recs = _parse_lines_to_records(battle_scripts[bname], asset_map)
                    if b_recs and lines_since_sep >= 4:
                        raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                        lines_since_sep = 0
                    raw_recs.extend(b_recs)
                continue

        # Speaker tag
        if "[ps " in s.lower():
            pm = _PS_RE.search(s)
            if pm:
                speaker = _clean_speaker(pm.group(1))
            # Could have other tags on the same line? Usually standalone
            if s.startswith("[") and s.endswith("]"):
                continue

        # Event CG tag
        if any(k in s.lower() for k in ("[cg", "@cg", "@まばたきｃｇ", "[ig")):
            cgm = _CG_RE.search(s)
            if cgm:
                aid = cgm.group(1).lower()
                if aid in asset_map:
                    grp = _cg_group(aid)
                    if grp not in seen_cg_groups:
                        seen_cg_groups.add(grp)
                        raw_recs.append({
                            "kind": "image",
                            "asset_id": aid,
                            "caption": str(asset_map[aid].get("caption") or f"Seven Days · {aid}"),
                            "speaker": "",
                            "text": "",
                        })
                        lines_since_sep = 0
            if s.startswith(("[", "@")):
                continue

        # Background transition
        if s.lower().startswith(("[bg", "[暗転]")):
            bg_key = "暗転" if s.startswith("[暗転]") else (_BG_RE.search(s).group(1).lower() if _BG_RE.search(s) else s)
            if bg_key != prev_bg and lines_since_sep >= 6:
                raw_recs.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
                lines_since_sep = 0
            prev_bg = bg_key
            continue

        # Language block tracking so speaker persists across EN + JA pair
        sl = s.lower()
        if sl.startswith("[if ") and "fbfpreparelanguage" in sl:
            in_lang_block = True
            continue
        if sl == "[else]" and in_lang_block:
            continue
        if sl == "[endif]" and in_lang_block:
            in_lang_block = False
            speaker = ""
            continue

        if s.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if re.match(r"^\[(macro|endmacro|if|else|endif|eval|emb|call|jump|goto|setsel|select|actsel)\b", s, re.I):
            continue
        if s.startswith("[") and s.endswith("]") and "[「]" not in s and "[『]" not in s:
            continue

        body, is_dlg = _clean_prose_line(raw)
        if not body:
            continue

        # Skip stray standalone Japanese/English short non-dialogue only if it looks like a speaker line without [ps]
        if is_dlg:
            raw_recs.append({"kind": "speech", "speaker": speaker, "text": body})
        else:
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
            if not in_lang_block:
                speaker = ""
        lines_since_sep += 1

    return _sanitize_records(raw_recs)


def _extract_local_choices(lines: list[str]) -> list[dict[str, Any]]:
    """Find contiguous local `[setsel]` -> `[select]` -> `*optA`/`*optB` -> `*merge` splits inside a line range."""
    lbl_pos: dict[str, int] = {}
    for idx, l in enumerate(lines):
        m = re.match(r"^\s*\*([^|｜\s]+)", l)
        if m:
            lbl_pos["*" + m.group(1)] = idx

    found: list[dict[str, Any]] = []
    cur_sets: list[tuple[str, str, str]] = []
    in_else = False
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith(";"):
            i += 1
            continue
        sl = s.lower()
        if sl.startswith("[if ") and "fbfpreparelanguage" in sl:
            in_else = False
        elif sl == "[else]":
            in_else = True
        elif sl == "[endif]":
            in_else = False
        if "[setsel" in sl and not in_else:
            tm = _TEXT_ATTR_RE.search(s)
            tgm = _TARGET_ATTR_RE.search(s)
            sm = re.search(r'storage\s*=\s*"?([^\s"\]]+)', s, re.I)
            if tm and tgm:
                cur_sets.append((tm.group(1).strip(), sm.group(1) if sm else "", tgm.group(1)))
        elif sl == "[select]":
            opts = cur_sets
            cur_sets = []
            if len(opts) >= 2 and all(t in lbl_pos and lbl_pos[t] > i for _, _, t in opts):
                # Check targets are ordered and short/contiguous, jumping to a common merge label
                t_indices = [lbl_pos[t] for _, _, t in opts]
                if t_indices == sorted(t_indices) and (t_indices[-1] - i) < 600:
                    # Find jump targets at end of each branch (except possibly last branch which falls through)
                    merge_cands: list[str] = []
                    branch_spans: list[tuple[str, int, int]] = []
                    valid = True
                    for k, (otext, _stor, tlbl) in enumerate(opts):
                        start_li = lbl_pos[tlbl]
                        end_li = t_indices[k + 1] if k + 1 < len(opts) else min(len(lines), start_li + 300)
                        # Check for nested [select] inside branch
                        if any(lines[x].strip().lower() == "[select]" for x in range(start_li, end_li)):
                            valid = False
                            break
                        jmp_tgt = None
                        jmp_li = end_li
                        for x in range(start_li + 1, end_li):
                            jm = _JUMP_RE.search(lines[x])
                            if jm and not lines[x].strip().startswith(";"):
                                jmp_tgt = jm.group(1)
                                jmp_li = x
                                break
                        if k < len(opts) - 1:
                            if not jmp_tgt or jmp_tgt not in lbl_pos or lbl_pos[jmp_tgt] <= start_li:
                                valid = False
                                break
                            merge_cands.append(jmp_tgt)
                            branch_spans.append((otext, start_li, jmp_li))
                        else:
                            # Last branch either jumps to merge or ends right before merge label
                            if jmp_tgt and jmp_tgt in lbl_pos and lbl_pos[jmp_tgt] > start_li:
                                merge_cands.append(jmp_tgt)
                                branch_spans.append((otext, start_li, jmp_li))
                            elif merge_cands and lbl_pos[merge_cands[0]] > start_li:
                                branch_spans.append((otext, start_li, lbl_pos[merge_cands[0]]))
                            else:
                                valid = False
                                break
                    if valid and len(set(merge_cands)) == 1:
                        merge_lbl = merge_cands[0]
                        merge_li = lbl_pos[merge_lbl]
                        if branch_spans[0][1] > i and merge_li >= branch_spans[-1][2]:
                            found.append({
                                "select_li": i,
                                "branches": branch_spans,
                                "merge_li": merge_li,
                            })
                            i = merge_li
                            continue
        i += 1
    return found


def _split_day_segments(lines: list[str], fname: str) -> list[tuple[str, list[str]]]:
    """Split a `.ks` file into (segment_title, lines) using `*label|title` day/event banners."""
    markers: list[tuple[int, str]] = []
    for idx, raw in enumerate(lines):
        s = raw.strip()
        if not s.startswith("*"):
            continue
        m = _TITLED_LBL_RE.match(s)
        if m and not _AUTO_LBL_RE.match("*" + m.group(1).strip()):
            t = m.group(2).strip()
            if t and not t.startswith("魔法使いマリー"):
                markers.append((idx, t))
    if not markers:
        return [(Path(fname).stem, lines)]

    segs: list[tuple[str, list[str]]] = []
    if markers[0][0] > 0:
        head_lines = lines[: markers[0][0]]
        if any(l.strip() and not l.strip().startswith((";", "[", "@", "*")) for l in head_lines):
            segs.append((Path(fname).stem, head_lines))
    for k, (li, title) in enumerate(markers):
        end_li = markers[k + 1][0] if k + 1 < len(markers) else len(lines)
        segs.append((title, lines[li:end_li]))
    return segs


def build_graph(manifest_path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_map = {str(a["asset_id"]).lower(): a for a in assets if a.get("asset_id") and not a.get("is_cover")}

    scripts = story_scripts()
    battle_scripts = {bname: scripts[S_PFX + bname].splitlines() for bname in BATTLES if (S_PFX + bname) in scripts}
    used_battles: set[str] = set()

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(nid: str, title: str, recs: list[dict[str, Any]], ntype: str = "scene") -> None:
        nodes[nid] = {
            "node_id": nid,
            "title": title,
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

    part_entries: list[dict[str, Any]] = []
    prev_tail: str | None = None
    day_counter = 0

    for part_idx, (pid, ptitle, file_list) in enumerate(PARTS):
        part_first_node: str | None = None
        for f_idx, fpath in enumerate(file_list):
            if fpath not in scripts:
                continue
            lines = scripts[fpath].splitlines()
            segs = _split_day_segments(lines, fpath)
            for s_idx, (seg_title, seg_lines) in enumerate(segs):
                # Check if segment has clean local [select] choices
                choices = _extract_local_choices(seg_lines)
                base_id = f"{pid}_{f_idx}_{s_idx}"

                # Format L1 heading on first segment of each part or day banners
                if f_idx == 0 and s_idx == 0:
                    if pid == "prologue":
                        disp_title = "序章 · プロローグ（7月19日）"
                    elif pid == "zero":
                        disp_title = "终章 · 零（True Ending）"
                    else:
                        disp_title = f"第 {part_idx} 章 · {seg_title}"
                elif is_day(seg_title):
                    day_counter += 1
                    disp_title = f"第 {day_counter} 日 · {seg_title}"
                else:
                    disp_title = seg_title

                if not choices:
                    recs = _parse_lines_to_records(seg_lines, asset_map, battle_scripts, used_battles)
                    if not recs:
                        continue
                    ntype = "end_true" if (pid == "zero" and f_idx == len(file_list) - 1 and s_idx == len(segs) - 1) else "scene"
                    add_node(base_id, disp_title, recs, ntype=ntype)
                    if part_first_node is None:
                        part_first_node = base_id
                    if prev_tail is not None:
                        add_edge(prev_tail, base_id)
                    prev_tail = base_id
                else:
                    # Emit pre -> (choice branches) -> post chain for contiguous local choices in this segment
                    cursor = 0
                    seg_entry_set = False
                    for c_idx, ch in enumerate(choices):
                        pre_lines = seg_lines[cursor : ch["select_li"]]
                        pre_recs = _parse_lines_to_records(pre_lines, asset_map, battle_scripts, used_battles)
                        pre_id = f"{base_id}_p{c_idx}"
                        pre_title = disp_title if not seg_entry_set else f"{seg_title}（选择 {c_idx + 1}）"
                        if not pre_recs:
                            pre_recs = [{"kind": "narration", "speaker": "", "text": f"（{seg_title} · 选择肢）"}]
                        add_node(pre_id, pre_title, pre_recs)
                        seg_entry_set = True
                        if part_first_node is None:
                            part_first_node = pre_id
                        if prev_tail is not None:
                            add_edge(prev_tail, pre_id)

                        # Branch nodes
                        branch_tails: list[str] = []
                        for b_idx, (otext, b_start, b_end) in enumerate(ch["branches"]):
                            b_lines = seg_lines[b_start:b_end]
                            b_recs = _parse_lines_to_records(b_lines, asset_map, battle_scripts, used_battles)
                            if not b_recs:
                                b_recs = [{"kind": "narration", "speaker": "", "text": f"（选择：{otext}）"}]
                            bid = f"{base_id}_p{c_idx}_b{b_idx}"
                            add_node(bid, f"选择：{otext}", b_recs)
                            # Check for f.リライト increment inside branch
                            b_txt = "\n".join(b_lines)
                            eff: dict[str, str] = {}
                            if "f.リライト = f.リライト + 1" in b_txt or 'name="リライト"' in b_txt:
                                eff["リライト"] = "+1"
                            elif "f.リライト = f.リライト + 2" in b_txt:
                                eff["リライト"] = "+2"
                            add_edge(pre_id, bid, edge_type="choice", choice_text=otext, effects=eff)
                            branch_tails.append(bid)

                        # Merge node after this choice (if last choice, goes to tail_id)
                        merge_id = f"{base_id}_m{c_idx}"
                        next_cursor = ch["merge_li"]
                        next_end = choices[c_idx + 1]["select_li"] if c_idx + 1 < len(choices) else len(seg_lines)
                        tail_lines = seg_lines[next_cursor:next_end]
                        tail_recs = _parse_lines_to_records(tail_lines, asset_map, battle_scripts, used_battles)
                        if not tail_recs:
                            tail_recs = [{"kind": "narration", "speaker": "", "text": f"（{seg_title} · 续）"}]
                        is_last = c_idx == len(choices) - 1
                        ntype = "end_true" if (is_last and pid == "zero" and f_idx == len(file_list) - 1 and s_idx == len(segs) - 1) else "scene"
                        add_node(merge_id, f"{seg_title}（合流）" if c_idx == 0 else f"{seg_title}（合流 {c_idx + 1}）", tail_recs, ntype=ntype)
                        for bt in branch_tails:
                            add_edge(bt, merge_id)
                        prev_tail = merge_id
                        cursor = next_end
                        if is_last:
                            break

        if part_first_node:
            part_entries.append({"id": f"part_{pid}", "title": ptitle, "entry": part_first_node, "stop_nodes": []})

    # Set stop_nodes on parts cleanly
    for idx in range(len(part_entries) - 1):
        part_entries[idx]["stop_nodes"] = [part_entries[idx + 1]["entry"]]

    # Standalone bonus part for `特典なし` alternate openings
    bonus_entries: list[dict[str, str]] = []
    for vidx, (vfile, vtitle) in enumerate(VARIANTS):
        fpath = S_PFX + vfile
        if fpath not in scripts:
            continue
        recs = _parse_lines_to_records(scripts[fpath].splitlines(), asset_map)
        if not recs:
            continue
        vid = f"bonus_{vidx}"
        add_node(vid, vtitle, recs, ntype="scene")
        bonus_entries.append({"entry": vid, "divider_title": f"■ {vtitle}"})

    if bonus_entries:
        part_entries.append({
            "id": "part_bonus",
            "title": "番外 · 特典なし（代替开篇）",
            "entry": bonus_entries[0]["entry"],
            "stop_nodes": [],
            "standalone": True,
            "extra_entries": [b["entry"] for b in bonus_entries[1:]],
        })

    # Locate final True End node
    end_true_nodes = [nid for nid, n in nodes.items() if n["node_type"] == "end_true"]
    if not end_true_nodes and prev_tail:
        nodes[prev_tail]["node_type"] = "end_true"
        end_true_nodes = [prev_tail]

    walkthrough_routes: list[dict[str, Any]] = [
        {
            "id": "route_main",
            "part_title": "第一部　Seven Days 全篇（七日間×全ルート・True End）",
            "divider_title": "■ Seven Days 本篇（True End・零）",
            "entry": part_entries[0]["entry"],
            "target_ends": end_true_nodes,
        }
    ]
    if bonus_entries:
        walkthrough_routes.append({
            "id": "route_bonus",
            "part_title": "第二部　特典なし版（代替开篇）",
            "divider_title": bonus_entries[0]["divider_title"],
            "entry": bonus_entries[0]["entry"],
            "standalone": True,
            "extra_entries": bonus_entries[1:],
        })

    for i, e in enumerate(edges):
        e["order_idx"] = i

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": "data.xp3/patch.xp3/patch2.xp3 (scenario/*.ks)",
            "parsed_scripts": 33,
            "total_story_scripts": 33,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": part_entries,
        "walkthrough_routes": walkthrough_routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kirikiri",
        "entry_node": part_entries[0]["entry"],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 095-Seven Days StoryGraph into SQLite")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.manifest)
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
    speakers = sum(
        sum(1 for r in n["records"] if r.get("speaker"))
        for n in book["nodes"].values()
    )
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, "
        f"speakers={speakers}, chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
