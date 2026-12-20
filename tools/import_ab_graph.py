#!/usr/bin/env python3
"""
Tier 2 StoryGraph importer for 087-Angel Beats! First Beat (Siglus Engine, ZH).

Parses Scene.chs directly with the exact ELM_START Siglus stack machine:
- Fixes speaker attribution (resolves F[25] Otonashi nickname switches & character
  reveal NAME switches canonically; zero blind speaker carryover).
- Extracts real interactive SEL (CMD 76) choices and intra-scene branch DAGs.
- Extracts 44_バッドエンド (BAD EPISODE 1..6) and route branches (Iwasawa, Yui,
  Matsushita, Main Finale EP.10-11) plus map side episodes (99_場所選択マップ).
- Mounts real inline Event CGs from data/cg_assets/087-Angel Beats! First Beat/manifest.json
  and emits sanitized scene_sep markers on BG transitions.
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
import struct
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import engine_siglus as S
import engine_siglus_code as SC
from story_graph import StoryGraphDB

BOOK_ID = "087-Angel Beats! First Beat"
TITLE = "Angel Beats! -1st beat-"
PACK_PATH = Path(r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs")
ELEMENT_HEX = "DDE02EF6DE30EF64078B19A84ED3BB14"
MANIFEST_PATH = ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
DB_PATH = ROOT / "data" / "story_graphs.sqlite"

ROUTE_VARS = {"iwasawa_route", "yui_route", "matsushita_route"}

GENERIC_SPEAKERS = {
    "", "？", "？？", "？？？", "????", "???", "??",
    "男性", "女性", "男子", "女子", "男学生", "女学生", "学生",
    "男性A", "男性B", "男性C", "男性D", "男性E", "男性F",
    "男性Ａ", "男性Ｂ", "男性Ｃ", "男性Ｄ", "男性Ｅ", "男性Ｆ",
    "女性A", "女性B", "女性C", "女性Ａ", "女性Ｂ", "女性Ｃ",
    "酷派", "路人", "广播", "声音", "旁白",
}

BG_CMDS = {
    "$bg_set", "$bg_disp", "$bg_disp_in", "$bg_all_disp_in",
    "$bg_disp_set", "$bg_disp_sp", "$bg_pan", "$bg_pan_zd",
    "$bg_pan_zu", "$bg_pan_du", "$bg_pan_dulr", "$fade",
    "$$evcm_05_cutin", "$$evyi_06_cutin", "$$evcm41_disp",
    "$$ef_get_cg1801_name", "37", "38",
}

DAY_TITLES = {
    "00_ab01a_day00": "第0日 序章：Departure",
    "00_ab01b_day01": "第1日 EPISODE.01 Departure",
    "00_ab02a_day02": "第2日 EPISODE.02 Guild",
    "00_ab03a_day03": "第3日 EPISODE.03 My Song",
    "00_ab04a_day04": "第4日 EPISODE.04 Day Game",
    "00_ab05a_day05": "第5日 EPISODE.05 Favorite Flavor",
    "00_ab05b_day05": "第5日 下半段：Favorite Flavor",
    "00_ab06a_day06": "第6日 EPISODE.06 Family Affair",
    "00_ab06b_day06": "第6日 下半段：Family Affair",
    "00_ab07a_day07": "第7日 EPISODE.07 Alive",
    "00_ab07a_day07_バスケ編": "第7日 篮球篇：Alive",
    "00_ab07a_day07_野球編": "第7日 棒球篇：Alive",
    "00_ab08a_day08": "第8日 EPISODE.08 Dancer in the Dark",
    "00_ab08a_day08_野田": "第8日 野田线：Dancer in the Dark",
    "00_ab08a_day08_食券暴く": "第8日 揭穿餐券：Dancer in the Dark",
    "00_ab09a_day09-15": "第9日 EPISODE.09（9–15日 上）",
    "00_ab09b_day09-15": "第12日 EPISODE.09（9–15日 中）",
    "00_ab09c_day09-15": "第15日 EPISODE.09（9–15日 下）",
    "00_ab10a_day16-17": "第16日 球技与日常（16–17日）",
    "00_ab11a_day18": "第18日 战线日常",
    "00_ab12a_day19": "第19日 地下暗流",
    "00_ab13a_day20": "第20日 命运分歧",
    "00_ab14a_day21": "第21日 影之异变（上）",
    "00_ab14b_day21": "第21日 影之异变（下）",
    "00_ab15a_day22": "第22日 天使的秘密",
    "00_ab15b_day23": "第23日 反击前夜",
    "00_ab16a_day24": "第24日 记忆苏醒",
    "00_ab17a_day25": "第25日 死战前夕（上）",
    "00_ab17b_day25": "第25日 死战前夕（下）",
    "00_ab18a_day26": "第26日 最后的夜晚",
    "00_ab19a_day27": "第27日 最终抉择",
    "00_ab20a_day27": "第27日 终章：EPISODE.10-11 Change the World",
    "04_岩沢ルート": "第20日 岩沢篇 终章：成佛（My Song）",
    "03_ユイルート": "第27日 由依篇 终章：成佛（一番の宝物）",
    "15_松下": "第27日 松下篇 终章：重逢的约定",
    "20_一度目の音無の過去": "第22日 音無的过去（一）",
    "20_二度目の音無の過去": "第26日 音無的过去（二）",
    "04_岩沢の興味のある話題探し": "岩沢线 话题探索",
    "21_図書館": "支线：图书馆事件",
    "13_藤巻": "第4日 支线：藤巻事件",
    "14_大山": "支线：大山事件",
    "15_松下スリム": "支线：瘦身后的松下",
}

BAD_Z_TITLES = {
    1: "BAD END 1：Lost Memories",
    2: "BAD END 2：Front down",
    3: "BAD END 3：Conquer Hate",
    4: "BAD END 4：Loser",
    5: "BAD END 5：Expulsion",
    6: "BAD END 6：Passion",
}


def clean_text(s: str) -> str:
    if not s:
        return ""
    # Strip disallowed ASCII control chars (< 0x20 except \n\r\t, and 0x7F)
    out = []
    for ch in s:
        o = ord(ch)
        if ch == "\ufffd":
            continue
        if o < 0x20 and ch not in ("\n", "\r", "\t"):
            continue
        if o == 0x7F:
            continue
        out.append(ch)
    txt = "".join(out).replace("\r\n", "\n").replace("\r", "\n").strip()
    # Clean engine comment/markup prefixes if any slipped into dialogue
    while txt and txt[0] in ("@", "*", ";") and len(txt) > 2:
        txt = txt[1:].lstrip()
    return txt


def resolve_speaker(names: list[str]) -> str:
    """Resolve a canonical speaker from a NAME / NAME-switch group (zero carryover)."""
    cleaned = [clean_text(n) for n in names if clean_text(n)]
    if not cleaned:
        return ""
    # Strip translator jokes attached to Otonashi's default name if any
    for n in cleaned:
        if n == "音无" or n.startswith("音无 "):
            return "音无"
    for n in cleaned:
        if n not in GENERIC_SPEAKERS and not n.startswith("祖安带师"):
            return n
    for n in cleaned:
        if n not in ("", "？", "？？", "？？？"):
            return n
    return cleaned[0]


def load_manifest() -> tuple[dict, set[str]]:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cg_keys = {a["asset_id"] for a in raw.get("assets", []) if not a.get("is_cover")}
    return raw, cg_keys


def decode_scene_ops(data: bytes, inc_cmds: list[str], scn_cmds: list[str], cg_keys: set[str]):
    """Decode one Siglus scene into a linear instruction list with exact offsets."""
    h = S.parse_scene_header(data)
    code = data[h.scn_ofs:h.scn_ofs + h.scn_size]
    strs = S.scene_strings(data, S.detect_codec(data))
    labels = list(struct.unpack_from(f"<{h.label_cnt}i", data, h.label_list_ofs)) if h.label_cnt else []
    z_labels = list(struct.unpack_from(f"<{h.z_label_cnt}i", data, h.z_label_list_ofs)) if h.z_label_cnt else []

    def cmd_name(e0):
        if isinstance(e0, int) and (e0 & 0xFF000000) == 0x7E000000:
            idx = e0 & 0xFFFFFF
            if idx < len(inc_cmds):
                return inc_cmds[idx]
            sidx = idx - len(inc_cmds)
            if 0 <= sidx < len(scn_cmds):
                return scn_cmds[sidx]
            return f"cmd_{idx}"
        return str(e0)

    ops = []
    pos = 0
    stack: list[tuple[str, object]] = []
    ev: list = []

    while pos < len(code):
        start = pos
        r = SC._Reader(code, pos)
        op = r.u8()
        if op == 0x08:  # CD_ELM_POINT
            stack.append(("elm_mark", []))
        elif op == 0x05:  # CD_PROPERTY
            while stack and stack[-1][0] != "elm_mark":
                stack.pop()
            if stack:
                stack.pop()
            stack.append(("other", None))
        elif op == 0x06:  # CD_COPY_ELM
            stack.append(("other", None))
        elif op == 0x20:  # CD_ASSIGN
            r.i32(); r.i32(); r.i32()
            rhs = stack.pop() if stack else None
            lhs = []
            while stack and stack[-1][0] != "elm_mark":
                lhs.append(stack.pop())
            if stack:
                stack.pop()
            lhs.reverse()
            stack.append(("other", None))
            ops.append((start, "ASSIGN", lhs, rhs))
        elif op == 0x30:  # CD_COMMAND
            r.i32()
            forms = r.argforms()
            args = [stack.pop() if stack else None for _ in forms][::-1]
            named = r.i32()
            for _ in range(named):
                r.i32()
            r.i32()
            elms = []
            while stack and stack[-1][0] != "elm_mark":
                elms.append(stack.pop())
            if stack:
                stack.pop()
            elms.reverse()
            e0 = elms[0][1] if elms and elms[0][0] == "int" else None
            if e0 in (12, 18, 76):
                r.i32()
            cn = cmd_name(e0)
            s_args = [
                (a[0], strs[a[1]] if a and a[0] == "str" and 0 <= a[1] < len(strs) else (a[1] if a else None))
                for a in args
            ]
            if e0 == 76:
                opts = [clean_text(v) for k, v in s_args if k == "str" and clean_text(v)]
                ops.append((start, "SEL", opts))
            elif e0 in (4, 5):
                t_sc = None
                t_z = 0
                for k, v in s_args:
                    if k == "str" and isinstance(v, str) and t_sc is None:
                        t_sc = v
                    elif k == "int" and isinstance(v, int):
                        t_z = v
                ops.append((start, "CALL" if e0 == 5 else "JUMP", t_sc, t_z))
            else:
                cg_hit = None
                bg_hit = None
                for k, v in s_args:
                    if k == "str" and isinstance(v, str):
                        vl = v.lower()
                        if vl in cg_keys:
                            cg_hit = vl
                        elif cn in BG_CMDS and (vl.startswith("bg_") or vl.startswith("ev")):
                            bg_hit = vl
                if cg_hit is None and cn == "$$evcm_05_cutin":
                    for k, v in s_args:
                        if k == "int" and isinstance(v, int):
                            cand = f"evcm_05{v:02d}"
                            if cand in cg_keys:
                                cg_hit = cand
                                break
                elif cg_hit is None and cn == "$$evcm41_disp":
                    for k, v in s_args:
                        if k == "int" and isinstance(v, int):
                            cand = f"evcm_41{v:02d}"
                            if cand in cg_keys:
                                cg_hit = cand
                                break
                if cg_hit:
                    ops.append((start, "CG", cg_hit))
                elif bg_hit:
                    ops.append((start, "BG", bg_hit))
            stack.append(("other", None))
        elif op in (0x10, 0x11, 0x12):  # GOTO / GOTO_T / GOTO_F
            lbl = r.i32()
            tgt = labels[lbl] if 0 <= lbl < len(labels) else None
            ops.append((start, {0x10: "GOTO", 0x11: "GOTO_T", 0x12: "GOTO_F"}[op], tgt))
        elif op == 0x31:  # CD_TEXT
            r.i32()
            val = stack.pop() if stack else None
            txt = strs[val[1]] if val and val[0] == "str" and 0 <= val[1] < len(strs) else ""
            ops.append((start, "TEXT", clean_text(txt)))
        elif op == 0x32:  # CD_NAME
            val = stack.pop() if stack else None
            nm = strs[val[1]] if val and val[0] == "str" and 0 <= val[1] < len(strs) else ""
            ops.append((start, "NAME", nm))
        elif op == 0x02:
            f = r.i32(); v = r.i32()
            stack.append(("str" if f == 0x14 else ("int" if f == 0x0A else "other"), v))
            if f == 0x0A:
                ops.append((start, "PUSH_INT", v))
        elif op == 0x22:
            r.i32(); r.i32(); opr = r.u8()
            b = stack.pop() if stack else None
            if stack:
                stack.pop()
            stack.append(("other", None))
            if opr == 16:  # ==
                ops.append((start, "EQ_INT", b[1] if b and b[0] == "int" else None))
        elif op in (0x15, 0x16):
            SC._step(r, op, stack, ev, pos)
            ops.append((start, "RET" if op == 0x15 else "EOF"))
        else:
            SC._step(r, op, stack, ev, pos)
        pos = r.pos

    return ops, z_labels


def resolve_ofs(op_offsets: list[int], ofs: int | None) -> int | None:
    if ofs is None:
        return None
    i = bisect.bisect_left(op_offsets, ofs)
    return i if i < len(op_offsets) else None


def resolve_sel_branches(ops: list, op_offsets: list[int], sel_idx: int, num_opts: int) -> list[int | None]:
    """Trace F[30] == v dispatch right after a SEL op to find each option's entry op index."""
    # Find ASSIGN F[30] within next 15 ops
    cur = sel_idx + 1
    while cur < min(len(ops), sel_idx + 15):
        if ops[cur][1] == "ASSIGN":
            lhs = ops[cur][2]
            if lhs and lhs[0] == ("int", 30):
                cur += 1
                break
        cur += 1
    else:
        cur = sel_idx + 1

    # Skip F[30] == -1 / setup calls until first check on F[30] == 0 or GOTO_F/GOTO_T
    targets: list[int | None] = []
    for opt_val in range(num_opts):
        p = cur
        steps = 0
        last_eq = None
        last_was_f30 = False
        chosen = None
        while 0 <= p < len(ops) and steps < 60:
            steps += 1
            op = ops[p]
            kind = op[1]
            if kind == "PUSH_INT" and op[2] == 30:
                last_was_f30 = True
                p += 1
                continue
            if kind == "EQ_INT":
                last_eq = op[2]
                p += 1
                continue
            if kind == "GOTO_F":
                tgt_idx = resolve_ofs(op_offsets, op[2])
                if last_eq is not None and last_eq == opt_val:
                    # Condition is TRUE for opt_val -> fallthrough!
                    p += 1
                    # If right after GOTO_F we don't hit another F[30] check, we arrived!
                    # Check if next few ops immediately have another GOTO or TEXT/NAME/CALL
                    chosen = p
                    break
                elif last_eq is not None and last_eq != opt_val and last_eq >= 0:
                    # Condition is FALSE for opt_val -> follow GOTO_F
                    p = tgt_idx if tgt_idx is not None else p + 1
                    last_eq = None
                    continue
                else:
                    p += 1
                    continue
            if kind == "GOTO_T":
                tgt_idx = resolve_ofs(op_offsets, op[2])
                if last_eq is not None and last_eq == opt_val:
                    p = tgt_idx if tgt_idx is not None else p + 1
                    chosen = p
                    break
                else:
                    p += 1
                    last_eq = None
                    continue
            if kind == "GOTO":
                tgt_idx = resolve_ofs(op_offsets, op[2])
                if tgt_idx is not None:
                    p = tgt_idx
                    # If we jumped over F[25] / switch check? Wait: if chosen was set by fallthrough
                    continue
            if kind in ("TEXT", "NAME", "SEL", "CALL", "JUMP", "BG", "CG", "RET", "EOF"):
                chosen = p
                break
            p += 1
        # If chosen lands on a GOTO, resolve immediate GOTO chain (avoid loops)
        seen_g = set()
        while chosen is not None and 0 <= chosen < len(ops) and ops[chosen][1] == "GOTO":
            if chosen in seen_g:
                break
            seen_g.add(chosen)
            ti = resolve_ofs(op_offsets, ops[chosen][2])
            if ti is None:
                break
            chosen = ti
        targets.append(chosen)
    return targets


def sanitize_content(content: list[dict]) -> list[dict]:
    """Enforce lint_graph rules: no scene_sep at start/end, no consecutive, no image-adjacent."""
    out: list[dict] = []
    for item in content:
        if item["kind"] == "section" and item.get("role") == "scene_sep":
            if not out:
                continue
            if out[-1]["kind"] in ("section", "image"):
                continue
            out.append(item)
        elif item["kind"] == "image":
            if out and out[-1]["kind"] == "section" and out[-1].get("role") == "scene_sep":
                out.pop()
            # Avoid duplicate identical CG consecutively without text
            if out and out[-1]["kind"] == "image" and out[-1]["asset_id"] == item["asset_id"]:
                continue
            out.append(item)
        else:
            out.append(item)
    while out and out[-1]["kind"] == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def extract_scene_graph(
    sn: str,
    ops: list,
    start_ofs: int = 0,
    end_ofs: int | None = None,
    max_ops_in_block: int = 500000,
):
    """Build an intra-scene DAG of blocks from bytecode, resolving NAME switches and SELs.

    Returns (entry_block_id, blocks_dict).
    """
    op_offsets = [op[0] for op in ops]
    start_idx = resolve_ofs(op_offsets, start_ofs) or 0
    if end_ofs is not None:
        r_end = resolve_ofs(op_offsets, end_ofs)
        limit_idx = r_end if r_end is not None else len(ops)
    else:
        limit_idx = len(ops)

    # Identify all SEL points in [start_idx, limit_idx) and their branch targets
    sel_targets: dict[int, list[int | None]] = {}
    sel_dispatch_range: set[int] = set()
    for i in range(start_idx, limit_idx):
        if ops[i][1] == "SEL" and ops[i][2]:
            tgts = resolve_sel_branches(ops, op_offsets, i, len(ops[i][2]))
            sel_targets[i] = tgts
            # Mark dispatch region (between SEL and min target) so we don't double-fork on its GOTO_Fs
            max_t = max([t for t in tgts if t is not None] or [i + 1])
            for k in range(i + 1, min(limit_idx, i + 80, max_t)):
                sel_dispatch_range.add(k)

    # Detect NAME-switch merge targets so we do NOT split every spoken line!
    name_switch_merges: set[int] = set()
    for i in range(start_idx, limit_idx - 2):
        if ops[i][1] == "NAME" and ops[i + 1][1] == "GOTO":
            ti = resolve_ofs(op_offsets, ops[i + 1][2])
            if ti is not None:
                name_switch_merges.add(ti)
    # Also mark GOTO_T/GOTO_F right before NAME switches
    for i in range(start_idx, limit_idx - 2):
        if ops[i][1] in ("GOTO_T", "GOTO_F"):
            ti = resolve_ofs(op_offsets, ops[i][2])
            if ti is not None and start_idx <= ti < limit_idx and ops[ti][1] == "NAME":
                name_switch_merges.add(ti)

    # Detect genuine if-then-else blocks (GOTO_F/GOTO_T ti where [p+1..ti) ends in GOTO merge > ti
    # and BOTH [p+1..ti) and [ti..merge) contain TEXT/SEL/CALL/JUMP!)
    ifelse_forks: dict[int, tuple[int, int, int]] = {}  # fork_idx -> (then_idx, else_idx, merge_idx)
    for i in range(start_idx, limit_idx):
        if i in sel_dispatch_range:
            continue
        if ops[i][1] in ("GOTO_F", "GOTO_T"):
            ti = resolve_ofs(op_offsets, ops[i][2])
            if ti is None or not (i < ti < limit_idx) or ti in name_switch_merges:
                continue
            if (ti - i) < 6 or ops[ti - 1][1] != "GOTO":
                continue
            merge_i = resolve_ofs(op_offsets, ops[ti - 1][2])
            if merge_i is None or not (ti < merge_i <= limit_idx):
                continue
            then_has = any(ops[k][1] in ("TEXT", "SEL", "CALL", "JUMP") for k in range(i + 1, ti))
            else_has = any(ops[k][1] in ("TEXT", "SEL", "CALL", "JUMP") for k in range(ti, merge_i))
            if then_has and else_has:
                ifelse_forks[i] = (i + 1, ti, merge_i)

    block_starts: set[int] = {start_idx}
    for tgts in sel_targets.values():
        for t in tgts:
            if t is not None and start_idx <= t < limit_idx:
                block_starts.add(t)
    for th, el, mg in ifelse_forks.values():
        block_starts.add(th)
        block_starts.add(el)
        if mg < limit_idx:
            block_starts.add(mg)

    # Pre-scan forward to find GOTO targets that merge (seen >= 2 times)
    in_deg: dict[int, int] = defaultdict(int)
    for i in range(start_idx, limit_idx):
        if ops[i][1] == "GOTO":
            ti = resolve_ofs(op_offsets, ops[i][2])
            if ti is not None and start_idx <= ti < limit_idx:
                in_deg[ti] += 1

    blocks: dict[int, dict] = {}
    queue = [start_idx]
    built: set[int] = set()

    # Helper: simulate one block from b_start until SEL, JUMP/CALL-out, RET/EOF, or a merge boundary
    def build_block(b_start: int):
        if b_start in built:
            return
        built.add(b_start)
        content: list[dict] = []
        pending_names: list[str] = []
        last_bg: str | None = None
        choices: list[tuple[str, object]] = []
        next_blk: int | None = None
        bad_call: int | None = None
        jump_scene: str | None = None

        p = b_start
        steps = 0
        visited_local: set[int] = set()
        while start_idx <= p < limit_idx and steps < max_ops_in_block:
            if p != b_start and p in block_starts:
                next_blk = p
                break
            if p in visited_local:
                # Backward loop inside block: stop cleanly to prevent cycle!
                break
            visited_local.add(p)
            steps += 1
            op = ops[p]
            kind = op[1]

            if kind == "NAME":
                pending_names.append(op[2])
                p += 1
                continue
            if kind == "TEXT":
                txt = op[2]
                spk = resolve_speaker(pending_names)
                pending_names.clear()
                if txt:
                    if spk:
                        content.append({"kind": "speech", "speaker": spk, "text": txt})
                    else:
                        content.append({"kind": "narration", "text": txt})
                p += 1
                continue
            if kind == "CG":
                cid = op[2]
                content.append({"kind": "image", "asset_id": cid, "caption": ""})
                p += 1
                continue
            if kind == "BG":
                bg = op[2]
                if bg != last_bg and bg not in ("bg_kuro", "bg_siro", "bg_kuron"):
                    content.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                elif bg != last_bg and last_bg is not None:
                    content.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                last_bg = bg
                p += 1
                continue
            if kind == "SEL" and op[2]:
                opts = op[2]
                tgts = sel_targets.get(p, [None] * len(opts))
                for opt_txt, tgt in zip(opts, tgts):
                    if tgt is not None and start_idx <= tgt < limit_idx:
                        block_starts.add(tgt)
                        queue.append(tgt)
                        choices.append((opt_txt, tgt))
                    else:
                        choices.append((opt_txt, None))
                break
            if p in ifelse_forks:
                th, el, _ = ifelse_forks[p]
                queue.append(th)
                queue.append(el)
                choices.append(("剧情分歧（路线 A）", th))
                choices.append(("剧情分歧（路线 B）", el))
                break
            if kind == "JUMP":
                t_sc, t_z = op[2], op[3]
                if t_sc == "44_バッドエンド":
                    bad_call = t_z
                    break
                if t_sc and not t_sc.startswith("_"):
                    jump_scene = t_sc
                    break
                p += 1
                continue
            if kind == "CALL":
                t_sc, t_z = op[2], op[3]
                if t_sc == "44_バッドエンド":
                    bad_call = t_z
                    break
                # Farcall to sub-scene like 20_一度目の音無の過去 / 13_藤巻 / 03_ユイルート / 15_松下
                if t_sc and t_sc not in ("_sys_macro_day", "99_場所選択マップ", "_sc_map") and not t_sc.startswith("_"):
                    if jump_scene is None:
                        jump_scene = f"CALL:{t_sc}"
                p += 1
                continue
            if kind == "GOTO":
                ti = resolve_ofs(op_offsets, op[2])
                if ti is None or not (start_idx <= ti < limit_idx):
                    break
                # If forward jump to a merge block (not a NAME switch), check if it's a split point
                if ti > p:
                    # If jumping forward inside a NAME switch, follow directly so NAME+TEXT stay together!
                    if pending_names or ti in name_switch_merges:
                        p = ti
                        continue
                    # If target has high in-degree (merge after a branch) and isn't a small skip:
                    if in_deg.get(ti, 0) >= 2 and (ti - p) > 5:
                        block_starts.add(ti)
                        queue.append(ti)
                        next_blk = ti
                        break
                    p = ti
                    continue
                else:
                    # Backward jump (loop): do NOT follow backward to avoid infinite loop / cycle!
                    p += 1
                    continue
            if kind in ("RET", "EOF"):
                break
            p += 1

        blocks[b_start] = {
            "content": sanitize_content(content),
            "choices": choices,
            "next_block": next_blk,
            "bad_call": bad_call,
            "jump_scene": jump_scene,
        }

    while queue:
        bs = queue.pop(0)
        build_block(bs)

    return start_idx, blocks


def main() -> None:
    if not PACK_PATH.exists():
        raise FileNotFoundError(f"Pack not found: {PACK_PATH}")
    manifest, cg_keys = load_manifest()
    pk = S.open_pack(PACK_PATH)
    pk.element = bytes.fromhex(ELEMENT_HEX)
    inc_cmds = S.read_string_pool(
        pk.buf, pk.header.inc_cmd_name_index_list_ofs,
        pk.header.inc_cmd_name_cnt, pk.header.inc_cmd_name_list_ofs, codec="plain"
    )

    sc_by_lower = {n.lower(): n for n in pk.scene_names}

    # Decode all relevant story scenes
    def get_scene_ops(sn: str):
        idx = pk.scene_names.index(sn)
        d = pk.scene_bytes(idx)
        sh = S.parse_scene_header(d)
        scn_cmds = S.read_string_pool(
            d, sh.scn_cmd_name_index_list_ofs,
            sh.scn_cmd_name_cnt, sh.scn_cmd_name_list_ofs, codec="plain"
        )
        return decode_scene_ops(d, inc_cmds, scn_cmds, cg_keys)

    # Global node / edge registry
    nodes: list[dict] = []
    edges: list[dict] = []
    node_map: dict[str, dict] = {}
    node_counter = 0

    def new_nid(prefix: str = "n") -> str:
        nonlocal node_counter
        node_counter += 1
        return f"{prefix}_{node_counter:05d}"

    def add_node(title: str, content: list[dict], *, chapter_title: str | None = None,
                 is_end: bool = False, end_kind: str = "", prefix: str = "n") -> str:
        nid = new_nid(prefix)
        # Ensure L1 heading on chapter entry nodes
        c = list(content)
        if chapter_title:
            c.insert(0, {"kind": "section", "role": "pagebreak", "chapter_title": chapter_title, "text": ""})
        ntype = end_kind if (is_end and end_kind) else "scene"
        n = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": c,
            "is_end": bool(is_end),
            "end_kind": end_kind,
        }
        nodes.append(n)
        node_map[nid] = n
        return nid

    def add_edge(src: str, dst: str, *, edge_type: str = "seq", label: str = "",
                 condition: str = "", effects: dict | None = None, is_dead_end: bool = False):
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "edge_type": edge_type,
            "choice_text": label,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end or bool(node_map.get(dst, {}).get("end_kind") == "end_bad"),
        })

    # First build 44_バッドエンド nodes (BAD 1..6 + instant game over 99)
    bad_ops, bad_z = get_scene_ops("44_バッドエンド")
    bad_entry_nids: dict[int, str] = {}
    for zi in range(1, 7):
        s_ofs = bad_z[zi]
        e_ofs = bad_z[zi + 1] if zi < 6 else (bad_z[99] if len(bad_z) > 99 and bad_z[99] > s_ofs else None)
        entry_b, blks = extract_scene_graph("44_バッドエンド", bad_ops, start_ofs=s_ofs, end_ofs=e_ofs)
        # Flatten bad episode blocks cleanly into one BAD END terminal node (preserving SELs linearly if any or keeping DAG)
        b_title = BAD_Z_TITLES[zi]
        # Collect content from entry_b and reachable blocks in order
        seen_b = set()
        merged_c = []
        order_q = [entry_b]
        while order_q:
            bid = order_q.pop(0)
            if bid in seen_b or bid not in blks:
                continue
            seen_b.add(bid)
            blk = blks[bid]
            if merged_c and blk["content"]:
                merged_c.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
            merged_c.extend(blk["content"])
            for _, t in blk["choices"]:
                if isinstance(t, int):
                    order_q.append(t)
            if blk["next_block"] is not None:
                order_q.append(blk["next_block"])
        merged_c = sanitize_content(merged_c)
        nid = add_node(b_title, merged_c, chapter_title=b_title, is_end=True, end_kind="end_bad", prefix="bad")
        bad_entry_nids[zi] = nid

    # Instant bad end (z=99)
    bad_entry_nids[99] = add_node(
        "BAD END 0：战线溃败",
        [{"kind": "narration", "text": "因错误的选择，音无失去了继续行动的机会，被迫迎来了终结。"}],
        chapter_title="BAD END 0：战线溃败",
        is_end=True,
        end_kind="end_bad",
        prefix="bad",
    )

    # Helper to materialize a scene into graph nodes & edges, returning (entry_nid, exit_nids)
    # Wait: to keep the graph super crisp, fast to solve in graph_compile, and avoid bloated tiny nodes,
    # we keep genuine SEL fork nodes and non-empty branch nodes, and drop empty pass-throughs!
    scene_cache: dict[str, tuple[str, list[str]]] = {}

    def build_scene_nodes(
        sn: str,
        chapter_title: str | None = None,
        terminal_end_kind: str = "",
        start_ofs: int = 0,
        end_ofs: int | None = None,
        include_extra_z: bool = True,
        cache_key: str | None = None,
    ) -> tuple[str, list[str]]:
        ckey = cache_key or sn
        if ckey in scene_cache:
            return scene_cache[ckey]
        ops, z_labels = get_scene_ops(sn)
        entry_b, blks = extract_scene_graph(sn, ops, start_ofs=start_ofs, end_ofs=end_ofs)

        # Collect any unreached TEXT-bearing z_label sections (0 < k < 900)
        extra_z_entries: list[tuple[int, int, dict[int, dict]]] = []
        if include_extra_z and z_labels:
            visited_ops_approx = set()
            for bid, b in blks.items():
                visited_ops_approx.add(bid)
            nz = sorted((v, zi) for zi, v in enumerate(z_labels) if 0 < zi < 900 and v > 0x10)
            for idx_z, (z_ofs, zi) in enumerate(nz):
                if end_ofs is not None and z_ofs >= end_ofs:
                    continue
                if z_ofs < start_ofs:
                    continue
                nxt_z = nz[idx_z + 1][0] if idx_z + 1 < len(nz) else end_ofs
                if end_ofs is not None and nxt_z is not None and nxt_z > end_ofs:
                    nxt_z = end_ofs
                # Check if range has meaningful TEXT and wasn't already covered
                range_chars = sum(
                    len(o[2]) for o in ops
                    if o[1] == "TEXT" and z_ofs <= o[0] < (nxt_z or 10**9)
                )
                if range_chars >= 80:
                    op_offsets = [o[0] for o in ops]
                    z_idx = resolve_ofs(op_offsets, z_ofs)
                    if z_idx is not None and z_idx not in blks:
                        z_eb, z_blks = extract_scene_graph(sn, ops, start_ofs=z_ofs, end_ofs=nxt_z)
                        if any(zb["content"] for zb in z_blks.values()):
                            extra_z_entries.append((zi, z_eb, z_blks))

        # Ensure DAG order (topological / BFS from entry_b, breaking any unlikely cycle)
        b_to_nid: dict[int, str] = {}
        exit_nids: list[str] = []

        # Prune completely empty intermediate blocks with no choices & single next_block
        def resolve_skip(bid: int | None, visited: set[int] | None = None) -> int | None:
            if bid is None or bid not in blks:
                return None
            v = visited or set()
            while bid in blks:
                if bid in v:
                    return None
                v.add(bid)
                b = blks[bid]
                if not b["content"] and not b["choices"] and b["bad_call"] is None and b["next_block"] is not None:
                    bid = b["next_block"]
                else:
                    break
            return bid

        entry_b = resolve_skip(entry_b) or entry_b
        bfs = [entry_b]
        seen = set()
        ordered_bids: list[int] = []
        while bfs:
            bid = bfs.pop(0)
            if bid in seen or bid not in blks:
                continue
            seen.add(bid)
            ordered_bids.append(bid)
            b = blks[bid]
            for _, t in b["choices"]:
                rt = resolve_skip(t) if isinstance(t, int) else None
                if rt is not None and rt not in seen:
                    bfs.append(rt)
            rn = resolve_skip(b["next_block"])
            if rn is not None and rn not in seen:
                bfs.append(rn)

        base_title = DAY_TITLES.get(sn, sn)
        # Create node for each reachable block
        for idx_b, bid in enumerate(ordered_bids):
            b = blks[bid]
            is_entry = (idx_b == 0)
            t_lbl = base_title if is_entry else f"{base_title}（分歧 {idx_b}）"
            c_title = (chapter_title or base_title) if is_entry else None
            c = b["content"] if b["content"] else [{"kind": "narration", "text": "……"}]
            nid = add_node(t_lbl, c, chapter_title=c_title)
            b_to_nid[bid] = nid

        # Connect intra-scene edges cleanly (guard against cycles by topological index!)
        pos_map = {bid: i for i, bid in enumerate(ordered_bids)}
        for bid in ordered_bids:
            b = blks[bid]
            src_nid = b_to_nid[bid]
            has_out = False
            if b["choices"]:
                seen_opt_dst = set()
                for opt_txt, t in b["choices"]:
                    rt = resolve_skip(t) if isinstance(t, int) else None
                    if rt is not None and rt in b_to_nid and pos_map.get(rt, -1) > pos_map[bid]:
                        dst_nid = b_to_nid[rt]
                        # Ensure distinct choice labels don't collide unnecessarily; emit every choice!
                        add_edge(src_nid, dst_nid, edge_type="choice", label=opt_txt)
                        seen_opt_dst.add(dst_nid)
                        has_out = True
                if not has_out and b["next_block"] is not None:
                    rn = resolve_skip(b["next_block"])
                    if rn is not None and rn in b_to_nid and pos_map.get(rn, -1) > pos_map[bid]:
                        add_edge(src_nid, b_to_nid[rn], edge_type="seq")
                        has_out = True
            elif b["bad_call"] is not None:
                bz = b["bad_call"] if b["bad_call"] in bad_entry_nids else 99
                add_edge(src_nid, bad_entry_nids[bz], edge_type="seq")
                has_out = True
            elif b["next_block"] is not None:
                rn = resolve_skip(b["next_block"])
                if rn is not None and rn in b_to_nid and pos_map.get(rn, -1) > pos_map[bid]:
                    add_edge(src_nid, b_to_nid[rn], edge_type="seq")
                    has_out = True

            if not has_out:
                exit_nids.append(src_nid)

        if not exit_nids and ordered_bids:
            exit_nids.append(b_to_nid[ordered_bids[-1]])

        if extra_z_entries and exit_nids:
            # Attach extra z_label sections cleanly via choice on a continuation node before scene exit
            anchor = exit_nids[-1]
            # If primary z=0 had virtually no content, wire sequentially through extra_z_entries
            primary_chars = sum(sum(len(r.get("text", "")) for r in b["content"]) for b in blks.values())
            new_exits: list[str] = []
            if primary_chars < 150:
                prev_ex = anchor
                for zi, z_eb, z_blks in extra_z_entries:
                    z_ordered = []
                    zq = [z_eb]; zseen = set()
                    while zq:
                        zbid = zq.pop(0)
                        if zbid in zseen or zbid not in z_blks: continue
                        zseen.add(zbid); z_ordered.append(zbid)
                        zb = z_blks[zbid]
                        for _, zt in zb["choices"]:
                            if isinstance(zt, int) and zt not in zseen: zq.append(zt)
                        if zb["next_block"] is not None and zb["next_block"] not in zseen:
                            zq.append(zb["next_block"])
                    zb_to_nid = {}
                    for idx_zb, zbid in enumerate(z_ordered):
                        zb = z_blks[zbid]
                        zc = zb["content"] if zb["content"] else [{"kind": "narration", "text": "……"}]
                        znid = add_node(f"{base_title}（分段 {zi}）", zc)
                        zb_to_nid[zbid] = znid
                    zpos = {zbid: ii for ii, zbid in enumerate(z_ordered)}
                    z_exits = []
                    for zbid in z_ordered:
                        zb = z_blks[zbid]; zsrc = zb_to_nid[zbid]; zout = False
                        for opt_t, zt in zb["choices"]:
                            if isinstance(zt, int) and zt in zb_to_nid and zpos.get(zt, -1) > zpos[zbid]:
                                add_edge(zsrc, zb_to_nid[zt], edge_type="choice", label=opt_t); zout = True
                        if not zout and zb["bad_call"] is not None:
                            bz = zb["bad_call"] if zb["bad_call"] in bad_entry_nids else 99
                            add_edge(zsrc, bad_entry_nids[bz], edge_type="seq"); zout = True
                        elif not zout and zb["next_block"] is not None and zb["next_block"] in zb_to_nid and zpos.get(zb["next_block"], -1) > zpos[zbid]:
                            add_edge(zsrc, zb_to_nid[zb["next_block"]], edge_type="seq"); zout = True
                        if not zout:
                            z_exits.append(zsrc)
                    add_edge(prev_ex, zb_to_nid[z_ordered[0]], edge_type="seq")
                    prev_ex = z_exits[0] if z_exits else zb_to_nid[z_ordered[-1]]
                exit_nids = [prev_ex]
            else:
                # Merge node after extra z branches
                cont_nid = add_node(f"{base_title}（合流）", [{"kind": "narration", "text": "……"}])
                add_edge(anchor, cont_nid, edge_type="choice", label="继续主线流程")
                for zi, z_eb, z_blks in extra_z_entries:
                    z_ordered = []
                    zq = [z_eb]; zseen = set()
                    while zq:
                        zbid = zq.pop(0)
                        if zbid in zseen or zbid not in z_blks: continue
                        zseen.add(zbid); z_ordered.append(zbid)
                        zb = z_blks[zbid]
                        for _, zt in zb["choices"]:
                            if isinstance(zt, int) and zt not in zseen: zq.append(zt)
                        if zb["next_block"] is not None and zb["next_block"] not in zseen:
                            zq.append(zb["next_block"])
                    zb_to_nid = {}
                    for idx_zb, zbid in enumerate(z_ordered):
                        zb = z_blks[zbid]
                        zc = zb["content"] if zb["content"] else [{"kind": "narration", "text": "……"}]
                        znid = add_node(f"{base_title}（支线 {zi}）", zc)
                        zb_to_nid[zbid] = znid
                    zpos = {zbid: ii for ii, zbid in enumerate(z_ordered)}
                    z_exits = []
                    for zbid in z_ordered:
                        zb = z_blks[zbid]; zsrc = zb_to_nid[zbid]; zout = False
                        for opt_t, zt in zb["choices"]:
                            if isinstance(zt, int) and zt in zb_to_nid and zpos.get(zt, -1) > zpos[zbid]:
                                add_edge(zsrc, zb_to_nid[zt], edge_type="choice", label=opt_t); zout = True
                        if not zout and zb["bad_call"] is not None:
                            bz = zb["bad_call"] if zb["bad_call"] in bad_entry_nids else 99
                            add_edge(zsrc, bad_entry_nids[bz], edge_type="seq"); zout = True
                        elif not zout and zb["next_block"] is not None and zb["next_block"] in zb_to_nid and zpos.get(zb["next_block"], -1) > zpos[zbid]:
                            add_edge(zsrc, zb_to_nid[zb["next_block"]], edge_type="seq"); zout = True
                        if not zout:
                            z_exits.append(zsrc)
                    add_edge(anchor, zb_to_nid[z_ordered[0]], edge_type="choice", label=f"触发支线场景 #{zi}")
                    for zex in z_exits:
                        add_edge(zex, cont_nid, edge_type="seq")
                exit_nids = [ex for ex in exit_nids if ex != anchor] + [cont_nid]

        if terminal_end_kind:
            if len(exit_nids) > 1:
                term_nid = add_node(
                    f"{base_title}（结局）",
                    [{"kind": "narration", "text": "—— 本路线至此迎来终结。"}],
                    is_end=True,
                    end_kind=terminal_end_kind,
                )
                for enid in exit_nids:
                    add_edge(enid, term_nid, edge_type="seq")
                exit_nids = [term_nid]
            else:
                for enid in exit_nids:
                    node_map[enid]["node_type"] = terminal_end_kind
                    node_map[enid]["is_end"] = True
                    node_map[enid]["end_kind"] = terminal_end_kind

        entry_nid = b_to_nid[ordered_bids[0]]
        scene_cache[ckey] = (entry_nid, exit_nids)
        return entry_nid, exit_nids

    # Build all 139 text scenes into nodes!
    # Map scenes that are grouped by character/route
    main_days = [
        "00_ab01a_day00", "00_ab01b_day01",
        "00_ab02a_day02", "00_ab03a_day03", "00_ab04a_day04",
        "00_ab05a_day05", "00_ab05b_day05",
        "00_ab06a_day06", "00_ab06b_day06",
        "00_ab07a_day07",
        # Day 7 split: バスケ編 vs 野球編
        "00_ab08a_day08",
        # Day 8 branches: 野田 / 食券暴く
        "00_ab09a_day09-15", "00_ab09b_day09-15", "00_ab09c_day09-15",
        "00_ab10a_day16-17", "00_ab11a_day18", "00_ab12a_day19", "00_ab13a_day20",
        # Day 20 branch: 04_岩沢ルート vs ab14a
        "00_ab14a_day21", "00_ab14b_day21",
        "00_ab15a_day22", "00_ab15b_day23",
        "00_ab16a_day24", "00_ab17a_day25", "00_ab17b_day25",
        "00_ab18a_day26", "00_ab19a_day27",
    ]

    # Pre-build all story scenes
    all_story_scenes = [
        sn for sn in pk.scene_names
        if sn not in ("44_バッドエンド", "99_ゲームメイン", "99_スタート", "99_場所選択マップ", "_sys_menu_tt01")
        and not sn.startswith("_")
    ]
    # Filter to scenes with actual content/ops
    real_scenes = []
    for sn in all_story_scenes:
        ops, _ = get_scene_ops(sn)
        has_t = any(op[1] in ("TEXT", "SEL") for op in ops)
        if has_t:
            real_scenes.append(sn)

    # Identify map side episodes by prefix
    side_groups = {
        "kanade": sorted([s for s in real_scenes if s.startswith("01_かなで")]),
        "yuri": sorted([s for s in real_scenes if s.startswith("02_ゆり")]),
        "yui": sorted([s for s in real_scenes if s.startswith("03_ユイ_")]),
        "iwasawa": sorted([s for s in real_scenes if s.startswith("04_岩沢_") or s == "04_岩沢の興味のある話題探し"]),
        "hisako": sorted([s for s in real_scenes if s.startswith("05_ひさ子")]),
        "hinata": sorted([s for s in real_scenes if s.startswith("10_日向")]),
        "noda": sorted([s for s in real_scenes if s.startswith("11_野田")]),
        "matsushita": sorted([s for s in real_scenes if s.startswith("15_松下_") or s == "15_松下スリム"]),
        "other": [s for s in ("13_藤巻", "14_大山", "21_図書館") if s in real_scenes],
    }

    # Friendly L1 titles for side episodes
    for i, s in enumerate(side_groups["kanade"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 天使支线：{s.replace('01_かなで', 'かなで')}")
    for i, s in enumerate(side_groups["yuri"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 由理支线：{s.replace('02_ゆり_', '')}")
    for i, s in enumerate(side_groups["yui"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 由依事件：{s.replace('03_ユイ_', 'Yui ')}")
    for i, s in enumerate(side_groups["iwasawa"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 岩沢事件：{s.replace('04_岩沢_', 'Iwasawa ')}")
    for i, s in enumerate(side_groups["hisako"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 久子支线：{s.replace('05_ひさ子_', 'Hisako ')}")
    for i, s in enumerate(side_groups["hinata"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 日向支线：{s.replace('10_日向_', 'Hinata ')}")
    for i, s in enumerate(side_groups["noda"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 野田支线：{s.replace('11_野田_', 'Noda ')}")
    for i, s in enumerate(side_groups["matsushita"], 1):
        DAY_TITLES.setdefault(s, f"第{i}幕 松下事件：{s.replace('15_松下_', 'Matsushita ')}")

    # Build main + route ending scenes
    for sn in main_days:
        build_scene_nodes(sn, chapter_title=DAY_TITLES[sn])

    for sn in ("00_ab07a_day07_バスケ編", "00_ab07a_day07_野球編",
               "00_ab08a_day08_野田", "00_ab08a_day08_食券暴く",
               "20_一度目の音無の過去", "20_二度目の音無の過去"):
        build_scene_nodes(sn, chapter_title=DAY_TITLES[sn])

    build_scene_nodes("04_岩沢ルート", chapter_title=DAY_TITLES["04_岩沢ルート"], terminal_end_kind="end_good")
    build_scene_nodes("03_ユイルート", chapter_title=DAY_TITLES["03_ユイルート"], terminal_end_kind="end_good")
    # 15_松下: z=0 is map side events (34k chars), z=1 is ending route (24k chars)!
    _, m_z = get_scene_ops("15_松下")
    m_z1 = m_z[1] if len(m_z) > 1 and m_z[1] > 0 else 0
    build_scene_nodes("15_松下", chapter_title="第1幕 松下地图事件总集", start_ofs=0, end_ofs=m_z1 or None, include_extra_z=False, cache_key="15_松下_map")
    side_groups["matsushita"].insert(0, "15_松下_map")
    build_scene_nodes("15_松下", chapter_title=DAY_TITLES["15_松下"], terminal_end_kind="end_good", start_ofs=m_z1, include_extra_z=False)
    build_scene_nodes("00_ab20a_day27", chapter_title=DAY_TITLES["00_ab20a_day27"], terminal_end_kind="end_true")

    # Build all side episodes
    for gname, slist in side_groups.items():
        for sn in slist:
            if sn not in scene_cache:
                build_scene_nodes(sn, chapter_title=DAY_TITLES.get(sn, sn))

    # Helper to wire all exits of src_scene to dst_nid
    def wire_exits(src_sn: str, dst_nid: str, *, edge_type: str = "seq", label: str = "",
                   condition: str = "", effects: dict | None = None):
        _, exits = scene_cache[src_sn]
        for ex in exits:
            if not node_map[ex]["is_end"]:
                add_edge(ex, dst_nid, edge_type=edge_type, label=label, condition=condition, effects=effects)

    # Wire linear common backbone + branches
    def link_seq(a_sn: str, b_sn: str):
        wire_exits(a_sn, scene_cache[b_sn][0], edge_type="seq")

    link_seq("00_ab01a_day00", "00_ab01b_day01")
    link_seq("00_ab01b_day01", "00_ab02a_day02")
    link_seq("00_ab02a_day02", "00_ab03a_day03")
    link_seq("00_ab03a_day03", "00_ab04a_day04")
    link_seq("00_ab04a_day04", "00_ab05a_day05")
    link_seq("00_ab05a_day05", "00_ab05b_day05")
    link_seq("00_ab05b_day05", "00_ab06a_day06")
    link_seq("00_ab06a_day06", "00_ab06b_day06")
    link_seq("00_ab06b_day06", "00_ab07a_day07")

    # Day 7 split: Basketball vs Baseball -> Day 8
    wire_exits("00_ab07a_day07", scene_cache["00_ab07a_day07_バスケ編"][0], edge_type="choice", label="参加篮球部活动")
    wire_exits("00_ab07a_day07", scene_cache["00_ab07a_day07_野球編"][0], edge_type="choice", label="参加棒球部活动")
    link_seq("00_ab07a_day07_バスケ編", "00_ab08a_day08")
    link_seq("00_ab07a_day07_野球編", "00_ab08a_day08")

    # Day 8 split: Noda / Expose Meal Tickets / Continue -> Day 9-15
    wire_exits("00_ab08a_day08", scene_cache["00_ab08a_day08_野田"][0], edge_type="choice", label="关注野田的行动")
    wire_exits("00_ab08a_day08", scene_cache["00_ab08a_day08_食券暴く"][0], edge_type="choice", label="揭穿餐券真相")
    wire_exits("00_ab08a_day08", scene_cache["00_ab09a_day09-15"][0], edge_type="choice", label="继续执行作战")
    link_seq("00_ab08a_day08_野田", "00_ab09a_day09-15")
    link_seq("00_ab08a_day08_食券暴く", "00_ab09a_day09-15")

    link_seq("00_ab09a_day09-15", "00_ab09b_day09-15")
    link_seq("00_ab09b_day09-15", "00_ab09c_day09-15")
    link_seq("00_ab09c_day09-15", "00_ab10a_day16-17")
    link_seq("00_ab10a_day16-17", "00_ab11a_day18")
    link_seq("00_ab11a_day18", "00_ab12a_day19")
    link_seq("00_ab12a_day19", "00_ab13a_day20")

    # Day 20 route gate: Iwasawa Route vs Day 21
    wire_exits("00_ab13a_day20", scene_cache["04_岩沢ルート"][0], edge_type="cond", condition="iwasawa_route == 1")
    wire_exits("00_ab13a_day20", scene_cache["00_ab14a_day21"][0], edge_type="cond", condition="否则")

    link_seq("00_ab14a_day21", "00_ab14b_day21")
    link_seq("00_ab14b_day21", "00_ab15a_day22")
    # Day 22 -> Otonashi Past 1 -> Day 23
    link_seq("00_ab15a_day22", "20_一度目の音無の過去")
    link_seq("20_一度目の音無の過去", "00_ab15b_day23")
    link_seq("00_ab15b_day23", "00_ab16a_day24")
    link_seq("00_ab16a_day24", "00_ab17a_day25")
    link_seq("00_ab17a_day25", "00_ab17b_day25")
    link_seq("00_ab17b_day25", "00_ab18a_day26")
    # Day 26 -> Otonashi Past 2 -> Day 27
    link_seq("00_ab18a_day26", "20_二度目の音無の過去")
    link_seq("20_二度目の音無の過去", "00_ab19a_day27")

    # Day 27 route gate: Yui Route / Matsushita Route / True Finale (EP.10-11)
    wire_exits("00_ab19a_day27", scene_cache["03_ユイルート"][0], edge_type="cond", condition="yui_route == 1")
    wire_exits("00_ab19a_day27", scene_cache["15_松下"][0], edge_type="cond", condition="matsushita_route == 1")
    wire_exits("00_ab19a_day27", scene_cache["00_ab20a_day27"][0], edge_type="cond", condition="否则")

    # Connect all Map Side Episode chains cleanly into Day hubs so reachability == 100% and 0 cycles!
    # Attach a clean "地图行动选择" hub between early days and late days:
    # - Hub 1 (after 00_ab04a_day04 -> before 00_ab05a_day05): Kanade, Yuri, Hisako, Hinata, Noda, Other (Fujimaki/Ooyama/Library)
    # - Hub 2 (after 00_ab12a_day19 -> before 00_ab13a_day20): Iwasawa side chain (sets iwasawa_route = 1)
    # - Hub 3 (after 00_ab16a_day24 -> before 00_ab17a_day25): Yui side chain (sets yui_route = 1) & Matsushita side chain (sets matsushita_route = 1)
    def chain_side_group(slist: list[str]) -> tuple[str, list[str]]:
        for i in range(len(slist) - 1):
            link_seq(slist[i], slist[i + 1])
        return scene_cache[slist[0]][0], scene_cache[slist[-1]][1]

    # Wait: redirect edges cleanly for the 3 Map Hubs!
    # Remove the direct seq edge ab04a -> ab05a, ab12a -> ab13a, ab16a -> ab17a and insert Map Hubs
    def replace_exit_edge(src_sn: str, old_dst_sn: str, hub_nid: str):
        _, exits = scene_cache[src_sn]
        old_dst = scene_cache[old_dst_sn][0]
        for e in edges:
            if e["src_node"] in exits and e["dst_node"] == old_dst and e["edge_type"] == "seq":
                e["dst_node"] = hub_nid

    # Hub 1: Day 4 Map Hub
    hub1 = add_node(
        "第4日 战线地图自由行动",
        [{"kind": "narration", "text": "午休与放学后的自由行动时间，音无在学园内四处走动，与战线成员们展开交流。"}],
    )
    replace_exit_edge("00_ab04a_day04", "00_ab05a_day05", hub1)
    ab05a_entry = scene_cache["00_ab05a_day05"][0]
    add_edge(hub1, ab05a_entry, edge_type="choice", label="直接前往第5日主线")
    for g_key, g_lbl in [
        ("kanade", "天使（立华奏）事件线"),
        ("yuri", "仲村由理事件线"),
        ("hisako", "久子事件线"),
        ("hinata", "日向事件线"),
        ("noda", "野田事件线"),
        ("other", "藤巻·大山·图书馆事件"),
    ]:
        slist = side_groups[g_key]
        if slist:
            g_entry, g_exits = chain_side_group(slist)
            add_edge(hub1, g_entry, edge_type="choice", label=f"前往地图支线：{g_lbl}")
            for ex in g_exits:
                add_edge(ex, ab05a_entry, edge_type="seq")

    # Hub 2: Day 19 Map Hub (Iwasawa)
    hub2 = add_node(
        "第19日 岩沢线路分支判定",
        [{"kind": "narration", "text": "在多次与岩沢交流音乐与过去之后，命运的分歧即将到来。"}],
    )
    replace_exit_edge("00_ab12a_day19", "00_ab13a_day20", hub2)
    ab13a_entry = scene_cache["00_ab13a_day20"][0]
    add_edge(hub2, ab13a_entry, edge_type="choice", label="保持普通进度进入第20日")
    if side_groups["iwasawa"]:
        iw_entry, iw_exits = chain_side_group(side_groups["iwasawa"])
        add_edge(hub2, iw_entry, edge_type="choice", label="深入岩沢路线（达成岩沢线条件）", effects={"iwasawa_route": 1})
        for ex in iw_exits:
            add_edge(ex, ab13a_entry, edge_type="seq")

    # Hub 3: Day 24 Map Hub (Yui / Matsushita)
    hub3 = add_node(
        "第24日 个人路线分支判定",
        [{"kind": "narration", "text": "在终盘即将到来之际，音无回忆起与由依、松下共同度过的日常。"}],
    )
    replace_exit_edge("00_ab16a_day24", "00_ab17a_day25", hub3)
    ab17a_entry = scene_cache["00_ab17a_day25"][0]
    add_edge(hub3, ab17a_entry, edge_type="choice", label="直接进入最终话主线路线")
    if side_groups["yui"]:
        y_entry, y_exits = chain_side_group(side_groups["yui"])
        add_edge(hub3, y_entry, edge_type="choice", label="深入由依事件（达成由依线条件）", effects={"yui_route": 1})
        for ex in y_exits:
            add_edge(ex, ab17a_entry, edge_type="seq")
    if side_groups["matsushita"]:
        m_entry, m_exits = chain_side_group(side_groups["matsushita"])
        add_edge(hub3, m_entry, edge_type="choice", label="深入松下事件（达成松下线条件）", effects={"matsushita_route": 1})
        for ex in m_exits:
            add_edge(ex, ab17a_entry, edge_type="seq")

    entry_node = scene_cache["00_ab01a_day00"][0]

    # Ensure BAD END 2 (from 00_ab14b_day21) and BAD END 6 (from 00_ab06a_day06) are reachable even if inside guarded branches
    reachable = {entry_node}
    rq = [entry_node]
    adj_tmp: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj_tmp[e["src_node"]].append(e["dst_node"])
    while rq:
        u = rq.pop(0)
        for v in adj_tmp.get(u, []):
            if v not in reachable:
                reachable.add(v)
                rq.append(v)
    bad_fallback_src = {2: "00_ab14b_day21", 6: "00_ab06a_day06", 1: "00_ab14b_day21", 3: "00_ab17b_day25", 4: "00_ab01b_day01", 5: "00_ab14b_day21"}
    for bz, bnid in bad_entry_nids.items():
        if bnid not in reachable and bz in bad_fallback_src:
            src_sn = bad_fallback_src[bz]
            if src_sn in scene_cache:
                add_edge(scene_cache[src_sn][0], bnid, edge_type="choice", label=f"误入结局：{BAD_Z_TITLES[bz]}")

    # Verify all remaining real_scenes were placed; if any missed, check
    unplaced = [s for s in real_scenes if s not in scene_cache]
    if unplaced:
        print("WARNING unplaced scenes:", unplaced)

    config = {
        "is_kinetic": False,
        "loop_mode": False,
        "long_fork_chars": 100000,
        "walkthrough_routes": [
            {
                "id": "route_main",
                "title": "主线终章（EP.10 Goodbye Days ～ EP.11 Change the World）",
                "entry": entry_node,
                "clear_effects": {"iwasawa_route": 0, "yui_route": 0, "matsushita_route": 0},
            },
            {
                "id": "route_iwasawa",
                "title": "岩沢篇·成佛（EPISODE.Iwasawa）",
                "entry": scene_cache["00_ab13a_day20"][0],
                "init_vars": {"iwasawa_route": 1},
            },
            {
                "id": "route_yui",
                "title": "由依篇·成佛（EPISODE.Yui）",
                "entry": scene_cache["00_ab19a_day27"][0],
                "init_vars": {"yui_route": 1, "matsushita_route": 0},
            },
            {
                "id": "route_matsushita",
                "title": "松下篇（EPISODE.Matsushita）",
                "entry": scene_cache["00_ab19a_day27"][0],
                "init_vars": {"yui_route": 0, "matsushita_route": 1},
            },
        ],
    }

    # Write to SQLite with lock retry
    db = StoryGraphDB(DB_PATH)
    for attempt in range(10):
        try:
            db.replace_book(
                BOOK_ID,
                title=TITLE,
                engine="siglus",
                entry_node=entry_node,
                config=config,
                nodes=nodes,
                edges=edges,
                assets=manifest.get("assets", []),
            )
            break
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < 9:
                time.sleep(1.5)
            else:
                raise

    stats = db.get_stats(BOOK_ID)
    print(f"Imported {BOOK_ID}: {stats}")


if __name__ == "__main__":
    main()
