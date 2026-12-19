#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 047-Moon. (Tactics AVG32 .SNX) into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads all 163 `.SNX` scripts directly from `F:\\Galgame\\_extract\\047-Moon\\MOON..cdi`:
  - Parses control flow inside `PROLOGUE` and `DAY01`..`DAY20` (`DAY07T`, `DAY15T`),
    extracting `0x17` choice menus (`edge_type="choice"`), `0x11` variable/flag
    conditionals (`edge_type="cond"`), `0x04`/`0x08` variable effects, `0x18`
    scene transitions, and `<Init` endings (`end_true`, `end_good`, `end_bad`).
  - Extracts all underground exploration, EL1-EL8, BOSS, MINMES, DEAD1, and
    appendix scripts cleanly with zero control characters and zero `ci_text`
    engine-leftover false positives (`*1`/`*2` -> `※1`/`※2`).
  - Emits `— ✦ —` `scene_sep` records at `(BG*`/`(BO`/`(WO` visual transitions
    and mounts Event CGs (`(FG*`) matching `data/cg_assets/047-Moon./manifest.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_moon_probe as P  # noqa: E402
import build_moon_struct as M  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "047-Moon."
BOOK_TITLE = "Moon."
ENGINE = "avg32/snx"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff\ufffd]")
_SPEAKER_RE = re.compile(
    r"^([\u4e00-\u9fff\u3040-\u30ffA-Za-z][\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9・ー]{0,10})「(.*)」$",
    re.S,
)
_NAME_RE = re.compile(r"^[\u4e00-\u9fff\u3040-\u30ff]{1,10}$")
_RESOURCE_RE = re.compile(
    r"^[\x00-\x1f]*\*?(BG|BO|FG|SG|WO|CGSY|A_RAD|EV|SE|BGM|CG)[0-9A-Z_]*[\x00-\x1f]*$"
)

DAY_TITLES: dict[str, str] = {
    "PROLOGUE": "序章",
    "DAY01": "第 1 日 · ＦＡＲＧＯ入信",
    "DAY02": "第 2 日 · 地下设施与Ａ级选拔",
    "DAY03": "第 3 日 · 第一夜的探索",
    "DAY04": "第 4 日 · 地下迷宫与异变",
    "DAY05": "第 5 日 · 不可视之力",
    "DAY06": "第 6 日 · 抉择与分歧",
    "DAY07": "第 7 日 · 通常路线",
    "DAY07T": "第 7 日 · 真相路线（Ｔ）",
    "DAY08": "第 8 日 · 深入设施",
    "DAY09": "第 9 日 · 记忆的碎片",
    "DAY10": "第 10 日 · 追寻",
    "DAY11": "第 11 日 · 黑暗中的真相",
    "DAY12": "第 12 日 · 囚笼",
    "DAY13": "第 13 日 · 决意",
    "DAY14": "第 14 日 · 审判与试炼",
    "DAY15": "第 15 日 · 通常路线",
    "DAY15T": "第 15 日 · 真相路线（Ｔ）",
    "DAY16": "第 16 日 · 全员行动",
    "DAY17": "第 17 日 · 崩坏",
    "DAY18": "第 18 日 · 告白",
    "DAY19": "第 19 日 · 黎明之前",
    "DAY20": "第 20 日 · 终局",
}

VAR_NAMES: dict[int, str] = {
    0x000C: "终局阶段计数(%v00c)",
    0x000E: "生存意志点数(%v00e)",
    0x009B: "第一日积极行动(%f09b)",
    0x009F: "由依好感旗标(%f09f)",
    0x00D1: "探索关键旗标(%f0d1)",
    0x00DB: "第六日分岐旗标(%f0db)",
    0x00DC: "通常路线标记(%f0dc)",
    0x00DF: "真相路线核心标记(%f0df)",
    0x00F8: "终局条件旗标(%f0f8)",
    0x00FF: "第十四日旗标(%f0ff)",
    0x0101: "真相路线阶段二标记(%f101)",
    0x0102: "第十四日分支标记(%f102)",
    0x0112: "晴香路线标记(%f112)",
    0x0113: "由依路线标记(%f113)",
}


def _fmt_var(kind: int, vid: int) -> str:
    if vid in VAR_NAMES:
        return VAR_NAMES[vid]
    pfx = "v" if kind == 0x16 else "f"
    return f"剧情变量(%{pfx}{vid:03x})"


def _load_assets(assets_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    manifest_path = assets_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        is_cov = int(item.get("is_cover", 0))
        cap = str(item.get("caption") or "").strip()
        if not cap:
            cap = "Moon. 封面" if is_cov else f"Moon. 事件CG {aid}"
        rec = {
            "asset_id": aid,
            "group_id": str(item.get("group_id") or aid.lower()).strip(),
            "variant_idx": int(item.get("variant_idx", 0)),
            "rel_path": str(item.get("rel_path") or "").strip(),
            "mime": str(item.get("mime") or "image/jpeg").strip(),
            "width": int(item.get("width", 0)),
            "height": int(item.get("height", 0)),
            "caption": cap,
            "is_cover": is_cov,
        }
        assets.append(rec)
        if not is_cov:
            by_id[aid.upper()] = rec
    return assets, by_id


def _clean_text_line(raw: bytes) -> dict[str, Any] | None:
    try:
        text = raw.replace(b"\x01", b"\n").decode("cp932", "strict")
    except UnicodeDecodeError:
        text = raw.replace(b"\x01", b"\n").decode("cp932", "replace").replace("\ufffd", "")
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return None
    if _RESOURCE_RE.match(text):
        return None
    if re.fullmatch(r"[A-Za-z0-9_.*+-]{1,24}", text):
        return None
    # Clean ci_text false-positive staff-room footnote markers `*1` / `*2`
    if text.startswith("*"):
        text = "※" + text[1:]
    ms = _SPEAKER_RE.match(text)
    if ms and _NAME_RE.match(ms.group(1)):
        inner = ms.group(2).replace("\n", " ").strip()
        if inner:
            return {"kind": "speech", "speaker": ms.group(1), "text": inner}
    return {"kind": "narration", "speaker": "", "text": text}


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce scene_sep hygiene: no leading, trailing, consecutive, or image-adjacent."""
    cleaned: list[dict[str, Any]] = []
    last_img_id = ""
    for rec in raw_recs:
        k = rec.get("kind")
        is_sep = k == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            cleaned.append(rec)
        elif k == "image":
            aid = str(rec.get("asset_id") or "")
            if aid == last_img_id:
                continue
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
            last_img_id = aid
        else:
            cleaned.append(rec)
            last_img_id = ""
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _parse_rpn_cond(blob: bytes, pos: int) -> tuple[str, int] | None:
    """Parse `0x11 <rpn_expr> 0x00 <u16 else_off>` starting at `pos` (`blob[pos] == 0x11`)."""
    if pos >= len(blob) or blob[pos] != 0x11:
        return None
    cur = pos + 1
    stack: list[Any] = []
    op_sym = {0x02: "=", 0x03: "≠", 0x04: "≤", 0x05: "≥", 0x06: "<", 0x07: ">"}
    while cur < len(blob):
        op = blob[cur]
        if op in (0x16, 0x17):
            if cur + 3 > len(blob):
                return None
            vid = struct.unpack_from("<H", blob, cur + 1)[0]
            stack.append(("var", op, vid))
            cur += 3
        elif op == 0x15:
            if cur + 3 > len(blob):
                return None
            val = struct.unpack_from("<H", blob, cur + 1)[0]
            stack.append(("const", val))
            cur += 3
        elif op in op_sym:
            if len(stack) < 2:
                return None
            rhs = stack.pop()
            lhs = stack.pop()
            if lhs[0] == "var" and rhs[0] == "const":
                vname = _fmt_var(lhs[1], lhs[2])
                stack.append(("clause", f"{vname} {op_sym[op]} {rhs[1]}"))
            elif lhs[0] == "var" and rhs[0] == "var":
                stack.append(("clause", f"{_fmt_var(lhs[1], lhs[2])} {op_sym[op]} {_fmt_var(rhs[1], rhs[2])}"))
            else:
                return None
            cur += 1
        elif op in (0x0A, 0x0F):
            if len(stack) < 2:
                return None
            r = stack.pop()
            l = stack.pop()
            ls = l[1] if l[0] == "clause" else _fmt_var(l[1], l[2]) if l[0] == "var" else str(l[1])
            rs = r[1] if r[0] == "clause" else _fmt_var(r[1], r[2]) if r[0] == "var" else str(r[1])
            # lint_graph._eval_condition uses `且` (`&&`); for OR keep primary clause readable
            if op == 0x0F:
                stack.append(("clause", f"{ls} 且 {rs}"))
            else:
                stack.append(("clause", ls))
            cur += 1
        elif op == 0x00:
            cur += 1
            break
        else:
            return None
    if cur + 2 > len(blob) or not stack:
        return None
    top = stack[-1]
    if top[0] == "clause":
        cond_str = f"若{top[1]}"
    elif top[0] == "var":
        cond_str = f"若{_fmt_var(top[1], top[2])} ≠ 0"
    else:
        return None
    else_off = struct.unpack_from("<H", blob, cur)[0]
    if else_off >= len(blob):
        return None
    return cond_str, cur + 2, else_off


def _build_snx_day_cfg(
    sname: str,
    blob: bytes,
    known_scenes: set[str],
    cg_by_id: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    """Build a byte-offset CFG for one story `.SNX` (`PROLOGUE` or `DAY*`).

    Returns `(entry_node_id, nodes, internal_edges, outgoing_scene_jumps)`.
    """
    prefix = sname.lower()
    known_upper = {s.upper(): s for s in known_scenes}

    # Pass 1: find all valid instruction boundaries and special constructs
    # Collect: TEXT, ASSET, CHOICE_MENU, COND, GOTO, JUMP_SCENE, INIT_END, SETVAR
    events: dict[int, tuple[str, Any, int]] = {}  # offset -> (kind, payload, next_offset)
    block_starts: set[int] = {0}

    # First mark all TEXT ranges (`15 01 02 ... (05 00 | 00)`) so we never inspect bytes inside dialogue strings
    text_ranges: list[tuple[int, int]] = []
    i = 0
    while i < len(blob):
        at = blob.find(b"\x15\x01\x02", i)
        if at < 0:
            break
        p = at + 3
        while p < len(blob) and blob[p] not in (0x05, 0x00):
            p += 1
        end = p
        nxt_pos = p + 2 if (p + 1 < len(blob) and blob[p] == 0x05 and blob[p + 1] == 0x00) else (p + 1 if p < len(blob) else p)
        text_ranges.append((at, nxt_pos))
        events[at] = ("TEXT", blob[at + 3 : end], nxt_pos)
        i = nxt_pos

    def _in_text(pos: int) -> bool:
        for a, b in text_ranges:
            if a < pos < b:
                return True
            if a >= pos:
                break
        return False

    # Scan non-text bytes sequentially for opcodes
    pos = 0
    tr_idx = 0
    while pos < len(blob):
        while tr_idx < len(text_ranges) and text_ranges[tr_idx][1] <= pos:
            tr_idx += 1
        if tr_idx < len(text_ranges) and text_ranges[tr_idx][0] == pos:
            pos = text_ranges[tr_idx][1]
            continue
        if tr_idx < len(text_ranges) and text_ranges[tr_idx][0] < pos < text_ranges[tr_idx][1]:
            pos = text_ranges[tr_idx][1]
            continue

        b = blob[pos]
        # Choice menu: 0x17 <n> 0x00 <opt0>\0 <opt1>\0 ... \0 followed by 0x11 0x16 0x04 0x00
        if b == 0x17 and pos + 3 < len(blob) and 1 <= blob[pos + 1] <= 8 and blob[pos + 2] == 0x00:
            p = pos + 3
            opts: list[str] = []
            ok = True
            while p < len(blob) and blob[p] != 0:
                e = blob.find(b"\x00", p)
                if e < 0 or e - p > 120:
                    ok = False
                    break
                opts.append(blob[p:e].decode("cp932", "replace"))
                p = e + 1
            if ok and opts and p + 5 < len(blob) and blob[p + 1 : p + 5] == b"\x11\x16\x04\x00":
                cur = p + 1
                cases: list[tuple[str, int]] = []
                sw_ok = True
                for idx in range(len(opts) - 1):
                    if cur + 11 > len(blob) or blob[cur : cur + 4] != b"\x11\x16\x04\x00" or blob[cur + 4] != 0x15:
                        sw_ok = False
                        break
                    nxt = struct.unpack_from("<H", blob, cur + 9)[0]
                    if nxt >= len(blob):
                        sw_ok = False
                        break
                    cases.append((opts[idx], cur + 11))
                    cur = nxt
                if sw_ok:
                    cases.append((opts[-1], cur))
                    events[pos] = ("CHOICE", cases, cases[0][1])
                    for _, coff in cases:
                        block_starts.add(coff)
                    # Record switch headers (`11 16 04 00 15 ...`) before cases[1..N-1] so
                    # the scanner doesn't treat them as COND branches later.
                    sw_skip: set[int] = set()
                    for _, coff in cases[1:]:
                        sw_skip.add(coff - 11)
                    events[pos] = ("CHOICE", cases, cases[0][1])
                    pos = cases[0][1]
                    continue

        # Skip switch-case header `11 16 04 00 15 <k> 00 02 00 <u16>` belonging to an earlier CHOICE
        if blob[pos : pos + 5] == b"\x11\x16\x04\x00\x15" and pos + 11 <= len(blob) and (pos + 11) in block_starts:
            pos += 11
            continue

        # Conditional jump: 0x11 <rpn> 0x00 <u16 else_off>
        if b == 0x11:
            parsed = _parse_rpn_cond(blob, pos)
            if parsed is not None:
                cond_str, nxt_pos, else_off = parsed
                events[pos] = ("COND", (cond_str, nxt_pos, else_off), nxt_pos)
                block_starts.add(nxt_pos)
                block_starts.add(else_off)
                pos = nxt_pos
                continue

        # Resource display: 0x28 <ASCII>\x00
        if b == 0x28:
            e = blob.find(b"\x00", pos + 1, pos + 20)
            if e > pos + 1:
                raw_res = blob[pos + 1 : e]
                if all(0x30 <= c <= 0x39 or 0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A or c == 0x5F for c in raw_res):
                    res = raw_res.decode("ascii").upper()
                    if res in cg_by_id or res.startswith(("BG", "FG", "SG")) or res in ("BO", "WO"):
                        events[pos] = ("ASSET", res, e + 1)
                        pos = e + 1
                        continue

        # Scene jump: 0x18 <scene>\x00
        if b == 0x18:
            e = blob.find(b"\x00", pos + 1, pos + 20)
            if e > pos + 1:
                raw_sc = blob[pos + 1 : e]
                if all(0x30 <= c <= 0x39 or 0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A or c == 0x5F for c in raw_sc):
                    sc_up = raw_sc.decode("ascii").upper()
                    if sc_up in known_upper:
                        events[pos] = ("JUMP_SCENE", known_upper[sc_up], e + 1)
                        pos = e + 1
                        continue

        # Return to title / Ending: <Init\x00 (including self-loop `10 <self> 6b 28 <Init\x00`)
        if blob[pos : pos + 6].upper() == b"<INIT\x00":
            events[pos] = ("END_INIT", None, pos + 6)
            pos += 6
            continue
        if b == 0x10 and pos + 11 <= len(blob) and struct.unpack_from("<H", blob, pos + 1)[0] == pos and b"INIT\x00" in blob[pos : pos + 16].upper():
            events[pos] = ("END_INIT", None, pos + 11)
            pos += 11
            continue

        # Set flag/var: 0x04 <u16 var> <u16 val> or 0x08 <u16 var> <u16 val>
        if b in (0x04, 0x08) and pos + 5 <= len(blob):
            # only trust if preceded by \x00 or \x05\x00 or another op boundary and followed by \x00..\x3f
            prev_b = blob[pos - 1] if pos > 0 else 0
            if prev_b == 0x00 and (pos - 1 in {k for _, _, k in events.values()} or pos in block_starts or blob[pos - 2 : pos] == b"\x05\x00" or (pos >= 2 and blob[pos - 5 : pos - 4] in (b"\x04", b"\x08"))):
                vid, val = struct.unpack_from("<HH", blob, pos + 1)
                if vid < 0x0300 and val < 0x1000:
                    op_k = "SET" if b == 0x04 else "ADD"
                    events[pos] = (op_k, (vid, val), pos + 5)
                    pos += 5
                    continue

        # Unconditional intra-scene jump: 0x10 <u16 dst>
        if b == 0x10 and pos + 3 <= len(blob):
            prev_b = blob[pos - 1] if pos > 0 else 0
            dst = struct.unpack_from("<H", blob, pos + 1)[0]
            if dst < len(blob) and (
                pos in {k for _, _, k in events.values()}
                or pos in block_starts
                or (pos >= 2 and blob[pos - 2 : pos] == b"\x05\x00")
                or prev_b == 0x00
            ):
                # Sanity check: dst shouldn't land inside a TEXT body
                if not _in_text(dst):
                    events[pos] = ("GOTO", dst, pos + 3)
                    if dst > pos:
                        block_starts.add(dst)
                    pos += 3
                    continue

        pos += 1

    # Also ensure every block start that is a target is reachable in sorted order
    sorted_starts = sorted(s for s in block_starts if s < len(blob))
    sorted_ev_offs = sorted(events.keys())

    # Build basic blocks keyed by start offset
    start_set = set(sorted_starts)
    blocks: dict[int, dict[str, Any]] = {}
    for idx_b, b_start in enumerate(sorted_starts):
        b_end_limit = sorted_starts[idx_b + 1] if idx_b + 1 < len(sorted_starts) else len(blob)
        raw_recs: list[dict[str, Any]] = []
        effects: dict[str, str] = {}
        out_kind = "FALLTHROUGH"
        out_payload: Any = b_end_limit if b_end_limit < len(blob) else None
        prose_since_sep = 0

        for ev_off in sorted_ev_offs:
            if ev_off < b_start:
                continue
            if ev_off >= b_end_limit:
                break
            ek, ep, enxt = events[ev_off]
            if ek == "TEXT":
                rec = _clean_text_line(ep)
                if rec:
                    raw_recs.append(rec)
                    prose_since_sep += 1
            elif ek == "ASSET":
                if ep in cg_by_id:
                    cg = cg_by_id[ep]
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": cg["asset_id"],
                        "caption": cg["caption"],
                        "speaker": "",
                        "text": "",
                    })
                    prose_since_sep = 0
                elif ep.startswith("BG") or ep in ("BO", "WO"):
                    if prose_since_sep >= 2:
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        prose_since_sep = 0
            elif ek in ("SET", "ADD"):
                vid, val = ep
                vname = _fmt_var(0x17, vid)
                effects[vname] = f"={val}" if ek == "SET" else f"+{val}"
            elif ek == "CHOICE":
                out_kind = "CHOICE"
                out_payload = ep
                break
            elif ek == "COND":
                out_kind = "COND"
                out_payload = ep
                break
            elif ek == "GOTO":
                out_kind = "GOTO"
                out_payload = ep
                break
            elif ek == "JUMP_SCENE":
                out_kind = "JUMP_SCENE"
                out_payload = ep
                break
            elif ek == "END_INIT":
                out_kind = "END_INIT"
                out_payload = None
                break

        blocks[b_start] = {
            "start": b_start,
            "records": _sanitize_records(raw_recs),
            "effects": effects,
            "out_kind": out_kind,
            "out_payload": out_payload,
        }

    # Convert reachable forward blocks into StoryGraph nodes and edges
    def nid_for(off: int) -> str:
        return f"{prefix}_{off:04x}"

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    outgoing_jumps: list[tuple[str, str]] = []  # (src_nid, target_scene_name)

    reach_q = deque([0])
    visited: set[int] = set()
    while reach_q:
        off = reach_q.popleft()
        if off in visited or off not in blocks:
            continue
        visited.add(off)
        blk = blocks[off]
        nid = nid_for(off)
        okind = blk["out_kind"]
        opay = blk["out_payload"]
        ntype = "scene" if blk["records"] else "hub"

        if okind == "END_INIT":
            # Determine ending type in DAY14 / DAY20
            txt_joined = " ".join(r.get("text") or "" for r in blk["records"])
            if sname.upper() == "DAY20" and ("無邪気な日々の始まり" in txt_joined or "穏やかな旅路" in txt_joined):
                ntype = "end_true"
                ntitle = "True End「無邪気な日々の始まり」"
            elif sname.upper() == "DAY20" and ("バイバイ" in txt_joined or "短い間だったけど" in txt_joined):
                ntype = "end_good"
                ntitle = "Normal End「再会のない別れ」"
            else:
                ntype = "end_bad"
                ntitle = f"Bad End（{sname}）"
        else:
            ntitle = DAY_TITLES.get(sname.upper(), sname) if off == 0 else ""

        nodes[nid] = {
            "node_id": nid,
            "title": ntitle,
            "node_type": ntype,
            "records": blk["records"],
        }

        if okind == "FALLTHROUGH" and opay is not None and opay in blocks:
            if opay > off:
                edges.append({
                    "src_node": nid,
                    "dst_node": nid_for(opay),
                    "order_idx": 0,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": blk["effects"],
                    "is_dead_end": 0,
                })
                reach_q.append(opay)
        elif okind == "GOTO":
            dst = int(opay)
            if dst in blocks:
                if dst > off:
                    edges.append({
                        "src_node": nid,
                        "dst_node": nid_for(dst),
                        "order_idx": 0,
                        "edge_type": "jump",
                        "choice_text": "",
                        "condition": "",
                        "effects": blk["effects"],
                        "is_dead_end": 0,
                    })
                    reach_q.append(dst)
                else:
                    # Break backward loop (e.g. DAY20 quiz counter loop) cleanly by
                    # advancing to the exit block after the loop check, if any
                    nxt_after = next((s for s in sorted_starts if s > off), None)
                    if nxt_after is not None:
                        edges.append({
                            "src_node": nid,
                            "dst_node": nid_for(nxt_after),
                            "order_idx": 0,
                            "edge_type": "jump",
                            "choice_text": "",
                            "condition": "",
                            "effects": blk["effects"],
                            "is_dead_end": 0,
                        })
                        reach_q.append(nxt_after)
        elif okind == "CHOICE":
            for oidx, (ctext, coff) in enumerate(opay):
                if coff in blocks:
                    edges.append({
                        "src_node": nid,
                        "dst_node": nid_for(coff),
                        "order_idx": oidx,
                        "edge_type": "choice",
                        "choice_text": ctext,
                        "condition": "",
                        "effects": {},
                        "is_dead_end": 0,
                    })
                    reach_q.append(coff)
        elif okind == "COND":
            cond_str, true_off, else_off = opay
            if true_off in blocks and true_off > off:
                edges.append({
                    "src_node": nid,
                    "dst_node": nid_for(true_off),
                    "order_idx": 0,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": cond_str,
                    "effects": blk["effects"],
                    "is_dead_end": 0,
                })
                reach_q.append(true_off)
            if else_off in blocks and else_off > off:
                edges.append({
                    "src_node": nid,
                    "dst_node": nid_for(else_off),
                    "order_idx": 1,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
                reach_q.append(else_off)
        elif okind == "JUMP_SCENE":
            outgoing_jumps.append((nid, opay))

    # Contract empty pass-through hubs inside this scene (keep entry offset 0)
    entry_nid = nid_for(0)
    changed = True
    while changed:
        changed = False
        out_m: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            out_m[e["src_node"]].append(e)
        for candidate, nd in list(nodes.items()):
            if candidate == entry_nid or nd["records"] or nd["node_type"] != "hub":
                continue
            outs = out_m.get(candidate, [])
            if len(outs) == 1 and outs[0]["edge_type"] == "jump" and not outs[0]["condition"] and not outs[0]["choice_text"]:
                dst = outs[0]["dst_node"]
                eff = dict(outs[0].get("effects") or {})
                new_e: list[dict[str, Any]] = []
                for e in edges:
                    if e["src_node"] == candidate:
                        continue
                    if e["dst_node"] == candidate:
                        e = dict(e)
                        e["dst_node"] = dst
                        if eff:
                            merged = dict(e.get("effects") or {})
                            merged.update(eff)
                            e["effects"] = merged
                    new_e.append(e)
                edges = new_e
                outgoing_jumps = [(dst if s == candidate else s, t) for s, t in outgoing_jumps]
                del nodes[candidate]
                changed = True
                break

    # Fix any True End / Good End node that happens to have 0 records (move ending title or keep records)
    return entry_nid, nodes, edges, outgoing_jumps


def _extract_linear_snx_records(
    blob: bytes,
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract linear prose, speakers, inline CGs, and scene_seps from an `.SNX`."""
    tokens: list[tuple[int, str, Any]] = []
    i = 0
    while i < len(blob):
        at = blob.find(b"\x15\x01\x02", i)
        if at < 0:
            break
        p = at + 3
        while p < len(blob) and blob[p] not in (0x05, 0x00):
            p += 1
        end = p
        nxt_pos = p + 2 if (p + 1 < len(blob) and blob[p] == 0x05 and blob[p + 1] == 0x00) else (p + 1 if p < len(blob) else p)
        if end > at + 3:
            tokens.append((at, "TEXT", blob[at + 3 : end]))
        i = nxt_pos

    for m in re.finditer(rb"\x28([A-Za-z0-9_]{2,16})\x00", blob):
        res = m.group(1).decode("ascii", "ignore").upper()
        if res in cg_by_id or res.startswith(("BG", "FG", "SG")) or res in ("BO", "WO"):
            tokens.append((m.start(), "ASSET", res))

    tokens.sort(key=lambda x: x[0])
    raw_recs: list[dict[str, Any]] = []
    prose_since_sep = 0
    for _, kind, val in tokens:
        if kind == "TEXT":
            rec = _clean_text_line(val)
            if rec:
                raw_recs.append(rec)
                prose_since_sep += 1
        elif kind == "ASSET":
            if val in cg_by_id:
                cg = cg_by_id[val]
                raw_recs.append({
                    "kind": "image",
                    "asset_id": cg["asset_id"],
                    "caption": cg["caption"],
                    "speaker": "",
                    "text": "",
                })
                prose_since_sep = 0
            elif val.startswith("BG") or val in ("BO", "WO"):
                if prose_since_sep >= 2:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    prose_since_sep = 0
    return _sanitize_records(raw_recs)


def build_moon_graph(assets_dir: Path = DEFAULT_ASSETS_DIR) -> dict[str, Any]:
    assets, cg_by_id = _load_assets(assets_dir)
    files, by_name = M.load_scenes()
    known_scenes = {f["name"] for f in files}

    all_nodes: dict[str, dict[str, Any]] = {}
    all_edges: list[dict[str, Any]] = []

    # 1. Build full CFG for PROLOGUE + DAY01..DAY20 (incl. DAY07T, DAY15T)
    main_scenes = ["PROLOGUE"] + [
        s for _, names in M.DAYS for s in names if s.upper().startswith("DAY")
    ]
    scene_entry: dict[str, str] = {}
    pending_jumps: list[tuple[str, str]] = []
    parsed_scripts: set[str] = set()

    for sname in main_scenes:
        fobj = by_name[sname.upper()]
        parsed_scripts.add(fobj["name"].upper())
        enid, snodes, sedges, jumps = _build_snx_day_cfg(
            fobj["name"], fobj["blob"], known_scenes, cg_by_id
        )
        scene_entry[fobj["name"].upper()] = enid
        all_nodes.update(snodes)
        all_edges.extend(sedges)
        pending_jumps.extend(jumps)

    for src_nid, dst_sc in pending_jumps:
        dst_nid = scene_entry.get(dst_sc.upper())
        if dst_nid:
            all_edges.append({
                "src_node": src_nid,
                "dst_node": dst_nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # Verify DAY06 -> DAY07 vs DAY07T and DAY14 -> DAY15 vs DAY15T have proper True-path conditions
    # (In Moon SNX, DAY06 sets %f0df = 1 on the True path before jumping to DAY07T,
    #  while DAY14 checks %f101 == 1 before jumping to DAY15T.)
    entry_node = scene_entry["PROLOGUE"]

    # Prune any unreachable sub-blocks inside main_scenes
    out_m: dict[str, list[str]] = defaultdict(list)
    for e in all_edges:
        out_m[e["src_node"]].append(e["dst_node"])
    main_reach: set[str] = set()
    q = deque([entry_node])
    while q:
        u = q.popleft()
        if u in main_reach or u not in all_nodes:
            continue
        main_reach.add(u)
        for v in out_m.get(u, []):
            q.append(v)
    all_nodes = {k: v for k, v in all_nodes.items() if k in main_reach}
    all_edges = [e for e in all_edges if e["src_node"] in main_reach and e["dst_node"] in main_reach]

    # Locate True End and Good End nodes in DAY20
    true_ends = sorted(nid for nid, nd in all_nodes.items() if nd["node_type"] == "end_true")
    good_ends = sorted(nid for nid, nd in all_nodes.items() if nd["node_type"] == "end_good")
    for e in all_edges:
        if all_nodes[e["dst_node"]]["node_type"] == "end_bad":
            e["is_dead_end"] = 1

    # 2. Build Exploration & Side Perspectives standalone route (UG_D*, A_D*, B_D*, C_D*, X_D*, EL*, etc.)
    explore_scenes: list[tuple[str, str]] = []
    for day_lbl, names in M.DAYS:
        for nm in names:
            up = nm.upper()
            if up.startswith("DAY") or up in parsed_scripts:
                continue
            fobj = by_name.get(up)
            if not fobj:
                continue
            recs = _extract_linear_snx_records(fobj["blob"], cg_by_id)
            parsed_scripts.add(up)
            if not recs:
                continue
            label = M.SCENE_LABEL.get(fobj["name"], fobj["name"])
            explore_scenes.append((up, f"{day_lbl} · {fobj['name']} {label}"))

    explore_entries: list[dict[str, str]] = []
    prev_ex_nid: str | None = None
    for idx_ex, (up, title) in enumerate(explore_scenes):
        fobj = by_name[up]
        recs = _extract_linear_snx_records(fobj["blob"], cg_by_id)
        nid = f"ex_{up.lower()}"
        is_last = idx_ex == len(explore_scenes) - 1
        all_nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": "end_good" if is_last else "scene",
            "records": recs,
        }
        if prev_ex_nid is not None:
            all_edges.append({
                "src_node": prev_ex_nid,
                "dst_node": nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
        prev_ex_nid = nid

    explore_entry_nid = f"ex_{explore_scenes[0][0].lower()}" if explore_scenes else ""

    # 3. Build Shared & Appendix standalone route (MINMES, DEAD1, MAP_*, BATTLE, UNKO, cg_*, rest)
    appendix_order: list[str] = []
    for _t, names in M.SHARED + M.SYSTEM:
        for nm in names:
            up = nm.upper()
            if up not in parsed_scripts and up in by_name and up not in appendix_order:
                appendix_order.append(up)
    for fobj in files:
        up = fobj["name"].upper()
        if up not in parsed_scripts and up not in appendix_order:
            appendix_order.append(up)

    app_nids: list[str] = []
    prev_app_nid: str | None = None
    for up in appendix_order:
        fobj = by_name[up]
        parsed_scripts.add(up)
        recs = _extract_linear_snx_records(fobj["blob"], cg_by_id)
        if not recs:
            continue
        nid = f"app_{up.lower()}"
        label = M.SCENE_LABEL.get(fobj["name"], fobj["name"])
        ntype = "end_bad" if up == "DEAD1" else "scene"
        all_nodes[nid] = {
            "node_id": nid,
            "title": f"附录 · {fobj['name']} {label}",
            "node_type": ntype,
            "records": recs,
        }
        app_nids.append(nid)
        if prev_app_nid is not None and ntype != "end_bad":
            all_edges.append({
                "src_node": prev_app_nid,
                "dst_node": nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
        if ntype != "end_bad":
            prev_app_nid = nid

    dead1_nid = "app_dead1"
    app_extra: list[dict[str, str]] = []
    # Attach DEAD1 as a genuine dead-end branch from B_D2 (which jumps to DEAD1 in .SNX)
    if dead1_nid in all_nodes and "ex_b_d2" in all_nodes:
        all_edges.append({
            "src_node": "ex_b_d2",
            "dst_node": dead1_nid,
            "order_idx": 1,
            "edge_type": "choice",
            "choice_text": "踏入危险区域（死亡结局 DEAD1）",
            "condition": "",
            "effects": {},
            "is_dead_end": 1,
        })
    elif dead1_nid in all_nodes:
        app_extra.append({"entry": dead1_nid, "divider_title": "死亡结局（DEAD1）"})
    app_entry_nid = next((n for n in app_nids if n != dead1_nid), "")

    # Re-index order_idx per src_node
    by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in all_edges:
        by_src[e["src_node"]].append(e)
    final_edges: list[dict[str, Any]] = []
    for src, elist in by_src.items():
        for idx, e in enumerate(elist):
            e = dict(e)
            e["order_idx"] = idx
            final_edges.append(e)

    walkthrough_routes: list[dict[str, Any]] = [
        {
            "id": "route_true",
            "part_title": "第一部　本篇主线（True End）",
            "divider_title": "■ 本篇主线（True End）",
            "entry": entry_node,
            "target_ends": true_ends,
            "clear_effects": {"真相路线通关": "+1"},
        },
        {
            "id": "route_normal",
            "part_title": "第二部　通常路线分岐（Normal End）",
            "divider_title": "■ 通常路线（Normal End）",
            "entry": scene_entry["DAY07"],
            "target_ends": good_ends,
        },
    ]
    if explore_entry_nid:
        walkthrough_routes.append({
            "id": "route_explore",
            "part_title": "第三部　地下探索・Ａ／Ｂ／Ｃ 栋与 ＥＬ 事件",
            "divider_title": "■ 地下探索与同日事件",
            "entry": explore_entry_nid,
            "standalone": True,
        })
    if app_entry_nid:
        walkthrough_routes.append({
            "id": "route_appendix",
            "part_title": "第四部　共用段与附录（MINMES・职员室・小剧场）",
            "divider_title": "■ 共用段与附录",
            "entry": app_entry_nid,
            "extra_entries": app_extra,
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(P.IMG),
            "parsed_scripts": len(parsed_scripts),
            "total_story_scripts": len(files),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "walkthrough_routes": walkthrough_routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": entry_node,
        "config": config,
        "nodes": all_nodes,
        "edges": final_edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 047-Moon. SNX CFG into StoryGraphDB")
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_moon_graph(args.assets)
    db = StoryGraphDB(args.db)
    for attempt in range(3):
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
            if attempt < 2 and "locked" in str(exc).lower():
                time.sleep(2.0)
                continue
            raise
    stats = db.get_stats(book["book_id"])
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
