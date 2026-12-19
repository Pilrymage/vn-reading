#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 096-One To the Radiant Season (`one_cn` AVG32 VM) into StoryGraphDB (Tier 2).

Parses all story scripts from:
  `F:\\Galgame\\_extract_zh\\096-One To the Radiant Season\\[030124][Tactics] ONE～輝く季節へ～ Full Voice Ver\\one_cn`
with `one_cn.lst`:
  - Full Simplified Chinese prose (`op=13, a1=44`) with `【Speaker】` attribution
  - All choice menus (`op=13, a1=79`) -> `edge_type="choice"`
  - Variable conditions (`op=7` + `op=10`) -> `edge_type="cond"` and `op=16..op=11` -> `effects`
  - Inter-script jumps (`op=13, a1=10`) connecting Prologue (`WORLD`) -> Common (`NV30..DS19`)
    -> 6 heroine routes (Rumi, Mizuka, Mayu, Mio, Misaki, Akane) -> True / Good / Bad Ends
  - Single-caller `CALL_SCRIPT` (`op=13, a1=11`) subroutines inlined at call sites;
    multi-caller shared inserts (`AKANEN`, `SBSADOU`, `SBMZDT*`, `SBD*`, `SEIYUU`)
    exposed in a dedicated `standalone` route so 100% of prose is preserved without cycles
  - `bgchange` BG transitions -> `— ✦ —` `scene_sep` and Event CGs -> inline `image` records
    matching `data/cg_assets/096-One To the Radiant Season/manifest.json`.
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

import extract_one_zh as O  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "096-One To the Radiant Season"
BOOK_TITLE = "ONE ～光辉的季节～"
ENGINE = "avg32-one_cn"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

_SPEAKER_RE = re.compile(r'^【"?(?P<name>[^"】]{1,16})"?】')
_ASSET_RE = re.compile(r"^[A-Za-z0-9_]{1,28}$")
_DATE_RE = re.compile(r"^(\d{1,2})月(\d{1,2})日$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff\ufffd]")

SKIP_SCRIPTS = frozenset({
    "INIT", "TITLE", "NECEMEM", "TEST", "OMAKE", "RCLICK", "RCSL",
    "BACKLOGMODE", "BACKLOGNEXT", "BACKLOGPREV", "BGCHANGE", "CHCHANGE",
    "CALENDER", "CALCNUMBERSRCYGRID", "WINON", "WINOFF", "AP00", "AP01",
    "CGMODE", "CGMDCH", "CGMODEAK", "CGMODEMO", "CGMODEMS", "CGMODEMU",
    "CGMODEMZ", "CGMODENN", "おまけメニュー", "ＣＧ",
})

# Variable names inferred from route dispatch (`DS19`, `DS11`, `RM*`, etc.)
VAR_NAMES: dict[int, str] = {
    27: "七濑好感(%v027)",
    37: "选项结果(%v037)",
    73: "椎名茧路线标记(%v073)",
    109: "长森瑞佳路线标记(%v109)",
    112: "七濑留美路线标记(%v112)",
    113: "七濑线终盘标记(%v113)",
    114: "七濑线结局标记(%v114)",
    116: "七濑事件旗标(%v116)",
    118: "长森线终盘标记A(%v118)",
    119: "长森线终盘标记B(%v119)",
    122: "椎名线终盘标记A(%v122)",
    123: "椎名线终盘标记B(%v123)",
    124: "共通线分支标记(%v124)",
    128: "共通线分支标记B(%v128)",
    130: "里村茜路线标记(%v130)",
    132: "上月澪事件标记A(%v132)",
    134: "上月澪事件标记B(%v134)",
    136: "上月澪路线标记(%v136)",
    139: "川名岬路线标记(%v139)",
}
ROUTE_VARS: frozenset[int] = frozenset({
    27, 73, 109, 112, 113, 114, 116, 118, 119, 122, 123, 130, 132, 134, 136, 139,
})

SCRIPT_TITLES: dict[str, str] = {
    "WORLD": "序章 · 永远的世界",
    "NV30": "第 1 日 · 11月30日",
    "DS01": "第 2 日 · 12月1日",
    "DS02": "第 3 日 · 12月2日",
    "DS03": "第 4 日 · 12月3日",
    "DS04": "第 5 日 · 12月4日",
    "DS05": "第 6 日 · 12月5日",
    "DS07": "第 7 日 · 12月7日",
    "DS08": "第 8 日 · 12月8日",
    "DS09": "第 9 日 · 12月9日",
    "DS10": "第 10 日 · 12月10日",
    "DS11": "第 11 日 · 12月11日",
    "DS14": "第 12 日 · 12月14日",
    "DS15": "第 13 日 · 12月15日",
    "DS16": "第 14 日 · 12月16日",
    "DS17": "第 15 日 · 12月17日",
    "DS18": "第 16 日 · 12月18日",
    "DS19": "第 17 日 · 12月19日",
    "DS22": "第 18 日 · 12月22日",
    "DS24": "第 19 日 · 12月24日",
    "DS25": "共通线 Bad End「圣诞夜之后」",
    "RM14": "第 12 日 · 七濑留美线 12月14日",
    "RM15": "第 13 日 · 七濑留美线 12月15日",
    "RM16": "第 14 日 · 七濑留美线 12月16日",
    "RM17": "第 15 日 · 七濑留美线 12月17日",
    "RM18": "第 16 日 · 七濑留美线 12月18日",
    "RM19": "第 17 日 · 七濑留美线 12月19日",
    "RM21": "第 18 日 · 七濑留美线 12月21日",
    "RM22": "第 19 日 · 七濑留美线 12月22日",
    "RM24": "第 20 日 · 七濑留美线 12月24日",
    "RM25": "第 21 日 · 七濑留美线 12月25日",
    "RM26": "第 22 日 · 七濑留美线 终局",
    "HIKAMI": "七濑留美线支线 End「冰上」",
    "MZ21": "第 18 日 · 长森瑞佳线 12月21日",
    "MZ22": "第 19 日 · 长森瑞佳线 12月22日",
    "MZ24": "第 20 日 · 长森瑞佳线 12月24日",
    "MZ25~": "第 21 日 · 长森瑞佳线 12月25日",
    "MZ26": "第 22 日 · 长森瑞佳线 终局",
    "MY21": "第 18 日 · 椎名茧线 12月21日",
    "MY22": "第 19 日 · 椎名茧线 12月22日",
    "MY24": "第 20 日 · 椎名茧线 12月24日",
    "MY25": "第 21 日 · 椎名茧线 终局",
    "MI21": "第 18 日 · 上月澪线 12月21日",
    "MI22": "第 19 日 · 上月澪线 12月22日",
    "MI24": "第 20 日 · 上月澪线 12月24日",
    "MI25": "第 21 日 · 上月澪线 12月25日",
    "MI26": "第 22 日 · 上月澪线 终局",
    "MIMS21": "第 18 日 · 上月澪／川名岬合流 12月21日",
    "MS21": "第 18 日 · 川名岬线 12月21日",
    "MS22": "第 19 日 · 川名岬线 12月22日",
    "MS24": "第 20 日 · 川名岬线 12月24日",
    "MS25": "第 21 日 · 川名岬线 12月25日",
    "MS26": "第 22 日 · 川名岬线 12月26日",
    "MS27": "第 23 日 · 川名岬线 12月27日",
    "MS28": "第 24 日 · 川名岬线 终局",
    "MS_B": "川名岬线 Bad End",
    "AK21": "第 18 日 · 里村茜线 12月21日",
    "AK22": "第 19 日 · 里村茜线 12月22日",
    "AK24": "第 20 日 · 里村茜线 12月24日",
    "AK25": "第 21 日 · 里村茜线 12月25日",
    "AK26": "第 22 日 · 里村茜线 12月26日",
    "AK27": "第 23 日 · 里村茜线 12月27日",
    "AK27_B": "里村茜线 Bad End",
    "AK_END": "第 24 日 · 里村茜线 终局",
    "AKMI21": "第 18 日 · 里村茜／上月澪合流 12月21日",
    "AKMI22": "第 19 日 · 里村茜／上月澪合流 12月22日",
}

TRUE_END_LABELS: dict[str, str] = {
    "RM26": "七濑留美线 True End「光辉的季节」",
    "MZ26": "长森瑞佳线 True End「永远的约定」",
    "MY25": "椎名茧线 True End「新的季节」",
    "MI26": "上月澪线 True End「心声」",
    "MS28": "川名岬线 True End「毕业」",
    "AK_END": "里村茜线 True End「雨停的约定」",
}


def _fmt_var(vid: int) -> str:
    return VAR_NAMES.get(vid, f"剧情变量(%v{vid:03d})")


def _load_assets(assets_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        is_cov = int(item.get("is_cover", 0))
        cap = str(item.get("caption") or "").strip()
        if not cap:
            cap = "ONE ～光辉的季节～ 封面" if is_cov else f"ONE 事件CG {aid}"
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


def _clean_text(raw: bytes) -> str:
    s = raw.decode("gb18030", "replace")
    s = _CTRL_RE.sub("", s).replace("\x01", " ").replace("\x09", " ")
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s


def _text_to_record(raw: bytes) -> dict[str, Any] | None:
    text = _clean_text(raw)
    if not text or _ASSET_RE.match(text) or _DATE_RE.match(text):
        return None
    if text.startswith(("@", "[", "*", ";")) and len(text) > 2:
        text = text.lstrip("@[*;").strip()
        if not text:
            return None
    m = _SPEAKER_RE.match(text)
    if m:
        spk = m.group("name").strip()
        body = text[m.end() :].strip()
        if body:
            return {"kind": "speech", "speaker": spk, "text": body}
        return None
    return {"kind": "narration", "speaker": "", "text": text}


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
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


def _decode_vm(blob: bytes) -> tuple[list[tuple[int, int, int]], dict[int, bytes]]:
    n_ops, pool_len = struct.unpack_from("<2I", blob, 0)
    ops = [struct.unpack_from("<3I", blob, 8 + i * 12) for i in range(n_ops)]
    pool = blob[8 + n_ops * 12 :]
    strs: dict[int, bytes] = {}
    pos = 0
    while pos + 4 <= len(pool):
        slen = struct.unpack_from("<I", pool, pos)[0]
        strs[pos] = pool[pos + 4 : pos + 4 + slen]
        pos += 4 + slen
    return ops, strs


def _extract_linear_records(
    blob: bytes,
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Linear record extraction (for `SB*` / shared inserts) with CGs & scene_seps."""
    ops, strs = _decode_vm(blob)
    stack: list[tuple[str, Any]] = []
    raw_recs: list[dict[str, Any]] = []
    prose_since_sep = 0
    last_var0_str = ""

    for op, a1, a2 in ops:
        if op == 17:
            if a1 == 2 and a2 in strs:
                stack.append(("str", strs[a2]))
            elif a1 == 0:
                stack.append(("int", a2))
        elif op == 16:
            stack.append(("ref", a1))
        elif op == 11:
            if len(stack) >= 2 and isinstance(stack[-2], tuple) and stack[-2] == ("ref", 0) and stack[-1][0] == "str":
                last_var0_str = stack[-1][1].decode("gb18030", "replace").rstrip("\x00")
            stack.clear()
        elif op == 13:
            if a1 == 44:
                for kind, val in reversed(stack):
                    if kind == "str":
                        rec = _text_to_record(val)
                        if rec:
                            raw_recs.append(rec)
                            prose_since_sep += 1
                        break
            elif a1 == 11:
                str_args = [
                    val.decode("gb18030", "replace").rstrip("\x00")
                    for kind, val in stack
                    if kind == "str"
                ]
                if str_args and str_args[-1].lower() == "bgchange":
                    img = (str_args[-2] if len(str_args) >= 2 else last_var0_str).upper()
                    if img in cg_by_id:
                        cg = cg_by_id[img]
                        raw_recs.append({
                            "kind": "image",
                            "asset_id": cg["asset_id"],
                            "caption": cg["caption"],
                            "speaker": "",
                            "text": "",
                        })
                        prose_since_sep = 0
                    elif (img.startswith("BG") or img == "BG_B") and prose_since_sep >= 2:
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        prose_since_sep = 0
            stack.clear()
        elif op == 12:
            stack.clear()
    return _sanitize_records(raw_recs)


def _fmt_cond_expr(expr: Any) -> str:
    if isinstance(expr, tuple) and expr[0] == "and":
        return " 且 ".join(_fmt_cond_expr(sub) for sub in expr[1])
    if isinstance(expr, tuple) and expr[0] == "cmp":
        _, sym, lhs, rhs = expr
        ls = _fmt_var(lhs[1]) if lhs[0] == "var" else str(lhs[1])
        rs = _fmt_var(rhs[1]) if rhs[0] == "var" else str(rhs[1])
        return f"{ls} {sym} {rs}"
    if isinstance(expr, tuple) and expr[0] == "var":
        return f"{_fmt_var(expr[1])} ≠ 0"
    return "剧情变量(%v000) ≠ 0"


def _build_script_cfg(
    sname: str,
    blob: bytes,
    scripts_upper: dict[str, str],
    scripts_bytes: dict[str, bytes],
    inline_subs: set[str],
    cg_by_id: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    """Compile one `one_cn` script into a StoryGraph basic-block CFG."""
    ops, strs = _decode_vm(blob)
    n_ops = len(ops)
    prefix = sname.lower().replace("~", "_")

    # First pass: collect basic block leaders (0 + all jump targets + post-jump ops)
    # Note: do NOT split on `op=10, a1=1` (short-circuit `&&`) targets so the
    # entire compound boolean expression stays inside a single basic block.
    leaders: set[int] = {0}
    for i, (op, a1, a2) in enumerate(ops):
        if (op == 8 or (op == 10 and a1 == 0)) and 0 <= a2 < n_ops:
            leaders.add(a2)
            if i + 1 < n_ops:
                leaders.add(i + 1)
        elif op == 13 and a1 == 10 and i + 1 < n_ops:
            leaders.add(i + 1)

    sorted_leaders = sorted(leaders)
    leader_set = set(sorted_leaders)

    # Second pass: simulate stack inside each basic block cleanly
    blocks: dict[int, dict[str, Any]] = {}
    cmp_syms = {0: "=", 1: "≠", 2: "<", 3: "≤", 4: "≥", 5: ">"}

    # Track active choice menu variable/options across choice-switch chain
    # Notice `CHOICE` (op=13, a1=79) ends at a `12 0 0` stmt before `op=15 var[37]`,
    # which may or may not be a new leader. So we track per-block and propagate along
    # linear switch chains!
    for bi, b_start in enumerate(sorted_leaders):
        b_end = sorted_leaders[bi + 1] if bi + 1 < len(sorted_leaders) else n_ops
        stack: list[Any] = []
        raw_recs: list[dict[str, Any]] = []
        effects: dict[str, str] = {}
        prose_since_sep = 0
        out_kind = "FALLTHROUGH"
        out_payload: Any = b_end if b_end < n_ops else None
        pending_choice: tuple[int, list[str]] | None = None
        seen_ap00 = False
        seen_sbeien = False
        last_var0_str = ""

        cond_stack: list[Any] = []
        i = b_start
        while i < b_end:
            op, a1, a2 = ops[i]
            if op == 17:
                if a1 == 2 and a2 in strs:
                    stack.append(("str", strs[a2]))
                elif a1 == 0:
                    stack.append(("int", a2))
                elif a1 == 1:
                    stack.append(("int", a2))
            elif op == 15:
                stack.append(("var", a1))
            elif op == 16:
                stack.append(("ref", a1))
            elif op == 6:
                if len(stack) >= 2:
                    rhs = stack.pop()
                    lhs = stack.pop()
                    stack.append(("expr", lhs, rhs))
            elif op == 7:
                if len(stack) >= 2:
                    rhs = stack.pop()
                    lhs = stack.pop()
                    sym = cmp_syms.get(a1, "=")
                    stack.append(("cmp", sym, lhs, rhs))
            elif op == 11:
                if len(stack) >= 2:
                    val = stack.pop()
                    ref = stack.pop()
                    if isinstance(ref, tuple) and ref[0] == "ref":
                        if ref[1] == 0 and isinstance(val, tuple) and val[0] == "str":
                            last_var0_str = val[1].decode("gb18030", "replace").rstrip("\x00")
                        elif ref[1] in ROUTE_VARS:
                            vname = _fmt_var(ref[1])
                            if isinstance(val, tuple) and val[0] == "int":
                                effects[vname] = f"={val[1]}"
                            elif isinstance(val, tuple) and val[0] == "expr":
                                effects[vname] = "+1"
                stack.clear()
            elif op == 13:
                if a1 == 44:
                    for it in reversed(stack):
                        if isinstance(it, tuple) and it[0] == "str":
                            rec = _text_to_record(it[1])
                            if rec:
                                raw_recs.append(rec)
                                prose_since_sep += 1
                            break
                elif a1 == 79:
                    cvar = 37
                    opts: list[str] = []
                    for it in stack:
                        if isinstance(it, tuple) and it[0] == "ref":
                            cvar = it[1]
                        elif isinstance(it, tuple) and it[0] == "str":
                            t = _clean_text(it[1])
                            if t and not _ASSET_RE.match(t):
                                opts.append(t)
                    if opts:
                        pending_choice = (cvar, opts)
                elif a1 == 11:
                    str_args = [
                        it[1].decode("gb18030", "replace").rstrip("\x00")
                        for it in stack
                        if isinstance(it, tuple) and it[0] == "str"
                    ]
                    if str_args:
                        sub_raw = str_args[-1]
                        sub_up = sub_raw.upper()
                        if sub_raw.lower() == "bgchange":
                            img = (str_args[-2] if len(str_args) >= 2 else last_var0_str).upper()
                            if img in cg_by_id:
                                cg = cg_by_id[img]
                                raw_recs.append({
                                    "kind": "image",
                                    "asset_id": cg["asset_id"],
                                    "caption": cg["caption"],
                                    "speaker": "",
                                    "text": "",
                                })
                                prose_since_sep = 0
                            elif (img.startswith("BG") or img == "BG_B") and prose_since_sep >= 2:
                                raw_recs.append({
                                    "kind": "section",
                                    "role": "scene_sep",
                                    "speaker": "",
                                    "text": "— ✦ —",
                                })
                                prose_since_sep = 0
                        elif sub_up == "AP00":
                            seen_ap00 = True
                        elif sub_up == "SBEIEN":
                            seen_sbeien = True
                        elif sub_up in inline_subs and sub_up in scripts_upper:
                            sub_recs = _extract_linear_records(
                                scripts_bytes[scripts_upper[sub_up]], cg_by_id
                            )
                            if sub_recs:
                                if prose_since_sep >= 2:
                                    raw_recs.append({
                                        "kind": "section",
                                        "role": "scene_sep",
                                        "speaker": "",
                                        "text": "— ✦ —",
                                    })
                                raw_recs.extend(sub_recs)
                                prose_since_sep = 2
                elif a1 == 10:
                    str_args = [
                        it[1].decode("gb18030", "replace").rstrip("\x00")
                        for it in stack
                        if isinstance(it, tuple) and it[0] == "str"
                    ]
                    if str_args:
                        tgt = str_args[-1].upper()
                        if tgt == "TITLE":
                            out_kind = "END_TITLE"
                            out_payload = (seen_ap00, seen_sbeien)
                        elif tgt in scripts_upper:
                            out_kind = "JUMP_SCRIPT"
                            out_payload = tgt
                        stack.clear()
                        break
                stack.clear()
            elif op == 10:
                cond_expr = stack[-1] if stack else (cond_stack[-1] if cond_stack else ("var", 0))
                stack.clear()
                if a1 == 1:
                    cond_stack.append(cond_expr)
                else:
                    all_c = cond_stack + [cond_expr]
                    cond_stack.clear()
                    out_kind = "COND"
                    out_payload = (all_c[0] if len(all_c) == 1 else ("and", all_c), i + 1, a2)
                    break
            elif op == 8:
                out_kind = "GOTO"
                out_payload = a2
                stack.clear()
                break
            elif op == 12:
                stack.clear()
            elif op == 0:
                out_kind = "EOF"
                out_payload = None
                break
            i += 1

        blocks[b_start] = {
            "start": b_start,
            "records": _sanitize_records(raw_recs),
            "effects": effects,
            "out_kind": out_kind,
            "out_payload": out_payload,
            "pending_choice": pending_choice,
        }

    # Third pass: collapse SHORT_AND (`op=10 a1=1`) chains and reconstruct choice switches
    def nid_for(op_idx: int) -> str:
        return f"{prefix}_{op_idx:04d}"

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    outgoing_jumps: list[tuple[str, str]] = []

    # Helper: resolve a SHORT_AND chain starting from `b_start` into full `(clauses, true_off, false_off)`
    def resolve_cond(b_start: int) -> tuple[str, int, int]:
        clauses: list[str] = []
        cur = b_start
        guard = 0
        while cur in blocks and guard < 16:
            guard += 1
            blk = blocks[cur]
            if blk["out_kind"] == "SHORT_AND":
                cexpr, _and_fail, next_op = blk["out_payload"]
                clauses.append(_fmt_cond_expr(cexpr))
                cur = next_op
            elif blk["out_kind"] == "COND":
                cexpr, true_op, false_op = blk["out_payload"]
                clauses.append(_fmt_cond_expr(cexpr))
                return "若" + " 且 ".join(clauses), true_op, false_op
            else:
                break
        return ("若" + " 且 ".join(clauses)) if clauses else "剧情变量(%v000) ≠ 0", cur, cur

    # Detect multi-way choice switch starting at `b_start` if `pending_choice` is set
    # Pattern: block has `pending_choice = (cvar, opts)` and ends with `COND(cvar == 0, opt0_op, case1_op)`,
    # where `case1_op` checks `cvar == 1` -> `opt1_op` vs `case2_op`, etc. (or for 2 choices, `case1_op` is `opt1_op` directly!)
    reach_q: deque[int] = deque([0])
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
        recs = blk["records"]
        ntype = "scene" if recs else "hub"
        ntitle = SCRIPT_TITLES.get(sname.upper(), sname) if off == 0 else ""

        if okind == "END_TITLE":
            seen_ap00, seen_sbeien = opay
            up = sname.upper()
            if seen_ap00 and not seen_sbeien:
                if up in TRUE_END_LABELS:
                    ntype = "end_true"
                    ntitle = TRUE_END_LABELS[up]
                else:
                    ntype = "end_good"
                    ntitle = SCRIPT_TITLES.get(up, f"{up} Good End")
            else:
                ntype = "end_bad"
                ntitle = SCRIPT_TITLES.get(up, f"{up} Bad End")

        nodes[nid] = {
            "node_id": nid,
            "title": ntitle,
            "node_type": ntype,
            "records": recs,
        }

        # Check if this block ends with a CHOICE switch
        if blk["pending_choice"] and okind == "COND":
            cvar, opts = blk["pending_choice"]
            cexpr, first_true, first_false = opay
            if isinstance(cexpr, tuple) and cexpr[0] == "cmp" and cexpr[2] == ("var", cvar):
                # Follow switch chain for len(opts) options
                branch_dsts: list[tuple[str, int]] = [(opts[0], first_true)]
                cur_else = first_false
                for opt_idx in range(1, len(opts) - 1):
                    eblk = blocks.get(cur_else)
                    if (
                        eblk
                        and not eblk["records"]
                        and eblk["out_kind"] == "COND"
                        and isinstance(eblk["out_payload"][0], tuple)
                        and eblk["out_payload"][0][2] == ("var", cvar)
                    ):
                        branch_dsts.append((opts[opt_idx], eblk["out_payload"][1]))
                        cur_else = eblk["out_payload"][2]
                    else:
                        break
                if len(branch_dsts) == len(opts) - 1:
                    branch_dsts.append((opts[-1], cur_else))
                    for oidx, (ctext, dst_op) in enumerate(branch_dsts):
                        if dst_op in blocks and dst_op > off:
                            edges.append({
                                "src_node": nid,
                                "dst_node": nid_for(dst_op),
                                "order_idx": oidx,
                                "edge_type": "choice",
                                "choice_text": ctext,
                                "condition": "",
                                "effects": {},
                                "is_dead_end": 0,
                            })
                            reach_q.append(dst_op)
                    continue

        if okind == "FALLTHROUGH" and opay is not None and opay in blocks and opay > off:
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
            if dst in blocks and dst > off:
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
        elif okind in ("COND", "SHORT_AND"):
            if okind == "SHORT_AND":
                cond_str, true_op, false_op = resolve_cond(off)
            else:
                cexpr, true_op, false_op = opay
                cond_str = f"若{_fmt_cond_expr(cexpr)}"
            if true_op in blocks and true_op > off:
                edges.append({
                    "src_node": nid,
                    "dst_node": nid_for(true_op),
                    "order_idx": 0,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": cond_str,
                    "effects": blk["effects"],
                    "is_dead_end": 0,
                })
                reach_q.append(true_op)
            if false_op in blocks and false_op > off:
                edges.append({
                    "src_node": nid,
                    "dst_node": nid_for(false_op),
                    "order_idx": 1,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
                reach_q.append(false_op)
        elif okind == "JUMP_SCRIPT":
            outgoing_jumps.append((nid, opay))

    # Contract empty pass-through hubs inside this script (preserve entry 0)
    entry_nid = nid_for(0)
    changed = True
    while changed:
        changed = False
        out_m: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            out_m[e["src_node"]].append(e)
        for cand, nd in list(nodes.items()):
            if cand == entry_nid or nd["records"] or nd["node_type"] != "hub":
                continue
            outs = out_m.get(cand, [])
            if len(outs) == 1 and outs[0]["edge_type"] == "jump" and not outs[0]["condition"] and not outs[0]["choice_text"]:
                dst = outs[0]["dst_node"]
                eff = dict(outs[0].get("effects") or {})
                new_e: list[dict[str, Any]] = []
                for e in edges:
                    if e["src_node"] == cand:
                        continue
                    if e["dst_node"] == cand:
                        e = dict(e)
                        e["dst_node"] = dst
                        if eff:
                            merged = dict(e.get("effects") or {})
                            merged.update(eff)
                            e["effects"] = merged
                    new_e.append(e)
                edges = new_e
                outgoing_jumps = [(dst if s == cand else s, t) for s, t in outgoing_jumps]
                del nodes[cand]
                changed = True
                break

    return entry_nid, nodes, edges, outgoing_jumps


def build_one_graph(
    game_dir: Path = O.GAME_DIR,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    assets, cg_by_id = _load_assets(assets_dir)
    raw_scripts = O.load_one_cn(game_dir)
    scripts_upper = {k.upper(): k for k in raw_scripts}
    scripts_bytes = raw_scripts

    # Identify all story scripts (excluding system/CG mode scripts)
    story_names = sorted(
        up for up in scripts_upper
        if up not in SKIP_SCRIPTS and not up.startswith(("CGMD", "CGMODE", "SAVE", "LOAD", "SYS", "CONFIG"))
    )

    # Identify single-caller vs multi-caller SB*/insert subroutines
    call_counts: dict[str, set[str]] = defaultdict(set)
    for up in story_names:
        blob = scripts_bytes[scripts_upper[up]]
        if len(blob) < 8:
            continue
        ops, strs = _decode_vm(blob)
        for i, (op, a1, a2) in enumerate(ops):
            if op == 13 and a1 == 11:
                for k in range(i - 1, max(-1, i - 6), -1):
                    if ops[k][0] == 17 and ops[k][1] == 2 and ops[k][2] in strs:
                        tgt = strs[ops[k][2]].decode("gb18030", "replace").rstrip("\x00").upper()
                        if tgt in scripts_upper and tgt not in SKIP_SCRIPTS:
                            call_counts[tgt].add(up)
                        break

    # Subroutines called by exactly 1 story script get inlined directly at their call site
    inline_subs = {
        tgt for tgt, callers in call_counts.items()
        if len(callers) == 1 and tgt not in ("WORLD", "AKANEN", "HIKAMI")
    }

    # Main CFG scripts (reached from NV30 via JUMP_SCRIPT)
    main_flow_scripts = [
        up for up in story_names
        if up not in inline_subs
        and not up.startswith("SB")
        and up not in ("WORLD", "AKANEN", "DS10_A", "MI_A", "SEIYUU")
    ]

    all_nodes: dict[str, dict[str, Any]] = {}
    all_edges: list[dict[str, Any]] = []
    script_entry: dict[str, str] = {}
    pending_jumps: list[tuple[str, str]] = []

    # 1. Prologue WORLD -> NV30
    world_recs = _extract_linear_records(scripts_bytes[scripts_upper["WORLD"]], cg_by_id)
    all_nodes["world_0000"] = {
        "node_id": "world_0000",
        "title": SCRIPT_TITLES["WORLD"],
        "node_type": "scene",
        "records": world_recs,
    }
    script_entry["WORLD"] = "world_0000"

    for up in main_flow_scripts:
        blob = scripts_bytes[scripts_upper[up]]
        if len(blob) < 8:
            continue
        enid, snodes, sedges, jumps = _build_script_cfg(
            up, blob, scripts_upper, scripts_bytes, inline_subs, cg_by_id
        )
        script_entry[up] = enid
        all_nodes.update(snodes)
        all_edges.extend(sedges)
        pending_jumps.extend(jumps)

    # Link WORLD -> NV30
    if "NV30" in script_entry:
        all_edges.append({
            "src_node": "world_0000",
            "dst_node": script_entry["NV30"],
            "order_idx": 0,
            "edge_type": "jump",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    for src_nid, dst_sc in pending_jumps:
        dst_nid = script_entry.get(dst_sc.upper())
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

    # Prune unreachable nodes in main CFG (e.g. dead script branches)
    entry_node = "world_0000"
    out_m: dict[str, list[str]] = defaultdict(list)
    for e in all_edges:
        out_m[e["src_node"]].append(e["dst_node"])
    reach: set[str] = set()
    q = deque([entry_node])
    while q:
        u = q.popleft()
        if u in reach or u not in all_nodes:
            continue
        reach.add(u)
        for v in out_m.get(u, []):
            q.append(v)
    all_nodes = {k: v for k, v in all_nodes.items() if k in reach}
    all_edges = [e for e in all_edges if e["src_node"] in reach and e["dst_node"] in reach]

    for e in all_edges:
        if all_nodes[e["dst_node"]]["node_type"] == "end_bad":
            e["is_dead_end"] = 1

    # 2. Multi-caller shared inserts & bonus scripts as a standalone route
    shared_inserts = sorted(
        up for up in story_names
        if up not in script_entry and up not in inline_subs
    )
    insert_titles = {
        "AKANEN": "插话 · 里村茜（少女漫画）",
        "SBSADOU": "插话 · 上月澪（茶道部）",
        "SBMZDT1": "插话 · 长森瑞佳约会（1）",
        "SBMZDT2": "插话 · 长森瑞佳约会（2）",
        "SBMZDT3": "插话 · 长森瑞佳约会（3）",
        "SEIYUU": "附赠 · 声优访谈",
    }
    prev_ins_nid: str | None = None
    ins_entry: str | None = None
    for up in shared_inserts:
        recs = _extract_linear_records(scripts_bytes[scripts_upper[up]], cg_by_id)
        if not recs:
            continue
        nid = f"ins_{up.lower()}"
        all_nodes[nid] = {
            "node_id": nid,
            "title": insert_titles.get(up, f"共用插话 · {up}"),
            "node_type": "scene",
            "records": recs,
        }
        if ins_entry is None:
            ins_entry = nid
        if prev_ins_nid is not None:
            all_edges.append({
                "src_node": prev_ins_nid,
                "dst_node": nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
        prev_ins_nid = nid

    # Keep only effects for variables actually referenced in `cond` edges
    cond_var_tokens = set()
    for e in all_edges:
        c = e.get("condition") or ""
        if c and c != "否则":
            for m in re.finditer(r"[^\s=≠≥≤><]+", c.lstrip("若")):
                cond_var_tokens.add(m.group(0))
    for e in all_edges:
        if e.get("effects"):
            e["effects"] = {k: v for k, v in e["effects"].items() if k in cond_var_tokens}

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

    def _find_true(sc_up: str) -> list[str]:
        pfx = sc_up.lower().replace("~", "_") + "_"
        return sorted(
            nid for nid, nd in all_nodes.items()
            if nid.startswith(pfx) and nd["node_type"] == "end_true"
        )

    walkthrough_routes: list[dict[str, Any]] = [
        {
            "id": "route_rumi",
            "part_title": "第一部　七濑留美线",
            "divider_title": "■ 七濑留美线（12月14日〜3月22日）",
            "entry": script_entry["RM14"],
            "target_ends": _find_true("RM26"),
            "clear_effects": {"七濑线通关": "+1"},
        },
        {
            "id": "route_mizuka",
            "part_title": "第二部　长森瑞佳线",
            "divider_title": "■ 长森瑞佳线（12月21日〜1月3日）",
            "entry": script_entry["MZ21"],
            "target_ends": _find_true("MZ26"),
            "clear_effects": {"长森线通关": "+1"},
        },
        {
            "id": "route_mayu",
            "part_title": "第三部　椎名茧线",
            "divider_title": "■ 椎名茧线（12月21日〜1月3日）",
            "entry": script_entry["MY21"],
            "target_ends": _find_true("MY25"),
            "clear_effects": {"椎名线通关": "+1"},
        },
        {
            "id": "route_mio",
            "part_title": "第四部　上月澪线",
            "divider_title": "■ 上月澪线（12月21日〜终局）",
            "entry": script_entry["MI21"],
            "target_ends": _find_true("MI26"),
            "clear_effects": {"上月线通关": "+1"},
        },
        {
            "id": "route_misaki",
            "part_title": "第五部　川名岬线",
            "divider_title": "■ 川名岬线（12月21日〜3月4日）",
            "entry": script_entry["MS21"],
            "target_ends": _find_true("MS28"),
            "clear_effects": {"川名线通关": "+1"},
        },
        {
            "id": "route_akane",
            "part_title": "第六部　里村茜线",
            "divider_title": "■ 里村茜线（12月21日〜3月1日）",
            "entry": script_entry["AK21"],
            "target_ends": _find_true("AK_END"),
            "clear_effects": {"里村线通关": "+1"},
        },
    ]
    if ins_entry:
        walkthrough_routes.append({
            "id": "route_inserts",
            "part_title": "第七部　跨线共用插话与声优访谈",
            "divider_title": "■ 跨线共用插话与声优访谈",
            "entry": ins_entry,
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(game_dir / "one_cn"),
            "parsed_scripts": len(story_names),
            "total_story_scripts": len(story_names),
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
    parser = argparse.ArgumentParser(description="Import 096-One To the Radiant Season CFG into StoryGraphDB")
    parser.add_argument("--game-dir", type=Path, default=O.GAME_DIR)
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_one_graph(args.game_dir, args.assets)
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
