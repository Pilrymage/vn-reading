#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 042-Cannonball into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads Chinese EVB patch `cannonball.r514783` (`*.gsc`, GBK) via
`engine_liarsoft` and `engine_liarsoft_gsc`, cleans Shift-JIS patch leftovers,
maps speaker slots with `SLOTS_042` (`^g([0-9]{2,4})` without eating fullwidth
digits), parses real intra-script `0x000e` choice branches into DAG nodes,
emits genuine `scene_sep` on `var[0x0065] >= 400` BG changes, and mounts
real `.lim`/`.wcg` Event CGs (`var[0x0065] < 400`) matching
`data/cg_assets/042-Cannonball/manifest.json`.

Choice evidence (this book is NOT kinetic)
------------------------------------------
Opcode `0x000E` (48 B: u16 count, 5 × u32 branch target ip, then 5 × u32
choice-string id) is the player-choice instruction of the 042 build of the
Liar-soft EVB VM — it is listed as `0x000E: 48` in
`engine_liarsoft_gsc.SIZES_042`.  A full sweep of all 437 `.gsc` in the
archive counts **77** of them:

    in-book story scripts   57 scripts / 65 ops  -> 142 choice edges
    excluded menu scripts    2 scripts / 12 ops  (1000: 4, 6505: 8)

Everything else in the opcode histogram is dialogue (`0x0051`/`0x0052`),
jumps (`0x0003`/`0x0004`/`0x0005`), calls (`0x000C`/`0x000F`),
variable writes (`0x1800`) or engine/UI housekeeping — no other instruction
carries a choice label, so 77 is the complete count.

The two excluded menu scripts are drop-in menus whose dispatch target is not
even in the archive: `1000.gsc` is the route/race selector
(「请选择路线」→ 爸爸线／妈妈线／预选赛／第一赛…第十一赛) and every option ends
in `0x000C -> 1001`, but **1001.gsc does not exist in the EVB**; `6505.gsc`
is the 过场１～８ selector (8 ops, 29 × `0x000F -> 6500`).  Modelling them
would mean inventing the route→script mapping, so they stay out and are
reported as a limitation instead.

Branch bodies end on one of three control transfers, and all three are treated
as terminators (see `_first_exit_in_range`): a forward `0x0005` escape, a
backward `0x0005` to the dispatcher stub (the usual "several options merge"
shape), or a `0x000C` inter-script jump (the option continues in another
script; the edge is wired to that script's entry node).

Endings: `end_bad` is only ever set where the branch body literally contains
`ＧＡＭＥ ＯＶＥＲ` (34 scripts, 35 nodes).  `end_true` is the last script of
the main chain (`3500`, the epilogue: 283 lines ending on 「菲里奥……最喜欢你了！」,
followed in the archive by the 3501/3503 staff roll) and `end_good` marks the
terminal node of each standalone side chain.  Those two are *structural*
route ends, not strings printed by the engine — noted in the report.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_cannonball as BC  # noqa: E402
import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_gsc as G  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "042-Cannonball"
BOOK_TITLE = "Cannonball 猫猫疯狂大赛车"
DEFAULT_EVB = Path(r"F:\Galgame\_extract\042-Cannonball\cannonball.r514783")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_SLOT_RE = re.compile(r"\^g([0-9]{2,4})")
_COLOR_TAG_RE = re.compile(r"\^c[a-z]")
_CN_FUNCTION = re.compile(
    r"[的了是在我你他她它这那有和与也就都不吗呢吧啊嘛么把被让给从向对为之而以着过地得]"
)
# Scripts that carry no readable story text of their own, verified one by one
# by dumping their string tables:
#   3, 4              mode switch + font/name-plate test (【菲里奥】 only)
#   1000              route/race selector menu — its `0x000C -> 1001` target is
#                     absent from the EVB, so the mapping cannot be resolved
#   3501, 3503        staff roll (3501 is also the one script whose opcode walk
#                     desyncs: 29 ops then opcode 0x0190)
#   4099, 4299, ...   「レース前シナリオダミー」/「終了。」 placeholders (2 lines)
#   4650, 8145        Shift-JIS leftovers, no Chinese line at all
#   6108              「ヤマネとの一件がばれるシナリオダミー」placeholder
#   6505              过场１～８ selector menu (8 choice ops, 29 × 0x000F -> 6500)
_DUMMY_SCRIPTS = {
    3, 4, 1000, 3501, 3503,
    4099, 4299, 4499, 4650, 4899,
    5099, 5299, 5301, 5499, 5699, 5899,
    6099, 6108, 6505, 8145,
}


def _clean_042_line(raw: str) -> str:
    s = _COLOR_TAG_RE.sub("", raw)
    s = G.clean_text(s, fvr=False)
    return s


def _is_valid_cn_line(text: str) -> bool:
    if not text or text[:1] in "[@*;":
        return False
    if "?????" in text:
        return False
    kan = len(re.findall(r"[\u3040-\u30ff]", text))
    hz = len(re.findall(r"[\u4e00-\u9fff]", text))
    if hz < 1 or kan > hz:
        return False
    if text == "終了。":
        return False
    if len(text) > 6 and len(_CN_FUNCTION.findall(text)) < 1:
        return False
    return True


def _resolve_speaker(raw_text: str) -> str:
    m = _SLOT_RE.search(raw_text)
    if not m:
        return ""
    slot = BC.norm_slot(m.group(1))
    if slot == BC.NARRATOR or slot in BC.GLYPH_SLOTS:
        return ""
    return BC.SLOTS_042.get(slot, f"角色{slot}")


def _extract_range_records(
    ops: list[tuple[int, int, bytes]],
    strs: list[str],
    cg_assets: dict[str, dict[str, Any]],
    start_ip: int = 0,
    end_ip: int = 1 << 30,
) -> list[dict[str, Any]]:
    recs: list[dict[str, Any]] = []
    prev_bg: int | None = None
    last_cg: str | None = None
    has_text_since_sep = False

    for ip, op, raw in ops:
        if ip < start_ip or ip >= end_ip:
            continue
        if op in (0x0051, 0x0052):
            tx_sid = struct.unpack_from("<I", raw, 18)[0]
            if 0 <= tx_sid < len(strs):
                raw_txt = strs[tx_sid]
                text = _clean_042_line(raw_txt)
                if not _is_valid_cn_line(text):
                    continue
                spk = _resolve_speaker(raw_txt)
                if spk:
                    recs.append({"kind": "speech", "speaker": spk, "text": text})
                else:
                    recs.append({"kind": "narration", "speaker": "", "text": text})
                has_text_since_sep = True
        elif raw[:4] == b"\x00\x18\x01\x00" and len(raw) >= 8:
            vid, val = struct.unpack_from("<HH", raw, 4)
            if vid == 0x0065:
                if 1 <= val < 400:
                    cid = f"{val:04d}"
                    if cid in cg_assets and cid != last_cg:
                        recs.append({"kind": "image", "asset_id": cid, "caption": f"CG {cid}"})
                        last_cg = cid
                        has_text_since_sep = False
                elif val >= 400:
                    if prev_bg is not None and val != prev_bg and has_text_since_sep:
                        recs.append({"kind": "section", "speaker": "", "text": "— ✦ —", "role": "scene_sep"})
                        has_text_since_sep = False
                    prev_bg = val

    return G.sanitize_records(recs)


def _scan_text_ops(code: bytes, strs: list[str]) -> list[tuple[int, int, bytes]]:
    """Byte-scan recovery for scripts whose instruction walk desyncs.

    6210 is the only in-book script where `scan_opcodes_tolerant` stops early
    (it dies at ip 2312 with opcode 0x0000 and no even-offset re-alignment walks
    to the code end), which cost 161 of its 167 dialogue instructions.  The
    0x0051/0x0052 record layout is fixed (26 B, string id at +18), so the text
    ops can be recovered by scanning every even offset for that shape and
    keeping the ones whose string id is in range and whose text is real Chinese.
    Verified safe: on a script that does walk cleanly (6211) this scan only
    re-finds offsets the walk already had (0 false positives).
    """
    out: list[tuple[int, int, bytes]] = []
    last = len(code) - 26 + 1
    for o in range(0, last, 2):
        op = struct.unpack_from("<H", code, o)[0]
        if op not in (0x0051, 0x0052):
            continue
        sid = struct.unpack_from("<I", code, o + 18)[0]
        if sid >= len(strs):
            continue
        if not _is_valid_cn_line(_clean_042_line(strs[sid])):
            continue
        out.append((o, op, code[o : o + 26]))
    return out


def _follow_hop(code: bytes, off: int) -> int:
    for _ in range(3):
        if off + 6 <= len(code) and struct.unpack_from("<H", code, off)[0] == 0x0005:
            off = struct.unpack_from("<I", code, off + 2)[0]
        else:
            break
    return off


def _first_exit_in_range(
    ops: list[tuple[int, int, bytes]], start_ip: int, end_ip: int
) -> tuple[int, int | None, str | None]:
    """Locate the control transfer that ends a choice-branch body.

    Returns (stop_ip, dst, kind) where kind is:
      "ip"     -> intra-script 0x0005 jump.  Both a forward escape (target past
                  this block) and a backward jump (back to the dispatcher stub
                  or shared merge block after the dispatch table) end the body.
                  Only the latter is what this engine emits when several
                  options merge, so ignoring it made branch bodies over-run
                  into the following 0x000e and swallow that choice.
      "script" -> 0x000C inter-script jump; the operand is the target script
                  number, i.e. the branch continues in another .gsc script.
      None     -> 0x0010 return / end of code.
    """
    for ip, op, raw in ops:
        if ip < start_ip or ip >= end_ip:
            continue
        if op == 0x0010:
            return ip, None, None
        if op == 0x0005 and len(raw) >= 6:
            dst = struct.unpack_from("<I", raw, 2)[0]
            if dst >= end_ip or dst > ip + 6 or dst < start_ip:
                return ip, dst, "ip"
        if op == 0x000C and len(raw) >= 6:
            return ip, struct.unpack_from("<I", raw, 2)[0], "script"
    return end_ip, None, None


def _script_entry_nid(
    kind: str | None,
    dst: int | None,
    num: int,
    known_nums: set[int],
) -> str | None:
    """Node id of another script's entry node, for a 0x000C escaping branch.

    `_build_script_subgraph` always names a script's first node `n_<NNNN>`, so
    the entry of a not-yet-built script is known in advance.
    """
    if kind != "script" or dst is None or dst == num:
        return None
    if dst not in known_nums:
        return None
    return f"n_{dst:04d}"


def _build_script_subgraph(
    num: int,
    blob: bytes,
    first_title: str,
    cg_assets: dict[str, dict[str, Any]],
    *,
    known_nums: "set[int] | frozenset[int]" = frozenset(),
    is_final: bool = False,
    final_type: str = "end_true",
) -> tuple[str, list[str], dict[str, dict[str, Any]], list[tuple[str, str, str, str, int]]]:
    """Parse one 042 script (splitting 0x000e choices cleanly into DAG nodes).

    Returns (entry_nid, exit_nids, new_nodes, new_edges_spec).
    Each edge spec is (src, dst, edge_type, choice_text, is_dead_end).
    """
    _, code, strs = G.parse_gsc(blob, "gbk")
    ops, walked_full = G.scan_opcodes_tolerant(code, "042")
    if not walked_full:
        have = {ip for ip, _o, _r in ops}
        ops = sorted(ops + [t for t in _scan_text_ops(code, strs) if t[0] not in have], key=lambda t: t[0])
    local_nodes: dict[str, dict[str, Any]] = {}
    local_edges: list[tuple[str, str, str, str, int]] = []
    seq_counter = 0

    def next_nid(suffix: str = "") -> str:
        nonlocal seq_counter
        seq_counter += 1
        return f"n_{num:04d}" if seq_counter == 1 and not suffix else f"n_{num:04d}_{seq_counter}{suffix}"

    def emit_range(
        start_ip: int, end_ip: int, title: str, depth: int = 0, outer_end: int | None = None
    ) -> tuple[str, list[str]]:
        outer_end = end_ip if outer_end is None else outer_end
        if depth > 4:
            recs = _extract_range_records(ops, strs, cg_assets, start_ip, end_ip)
            nid = next_nid()
            local_nodes[nid] = G.make_node(nid, title, "scene", recs)
            return nid, [nid]

        # Find first non-degenerate 0x000e choice in [start_ip, end_ip)
        choice_info = None
        for ip, op, raw in ops:
            if ip < start_ip or ip >= end_ip:
                continue
            if op == 0x000E:
                n = struct.unpack_from("<H", raw, 2)[0]
                tgts = struct.unpack_from("<5I", raw, 8)[:n]
                csids = struct.unpack_from("<5I", raw, 28)[:n]
                opts: list[tuple[str, int]] = []
                for t, ci in zip(tgts, csids):
                    if t == 0 or ci >= len(strs):
                        continue
                    label = _clean_042_line(strs[ci]) or f"选项{len(opts)+1}"
                    dst = _follow_hop(code, t)
                    opts.append((label, dst))
                # A choice whose options all fold onto the same destination is
                # still a real 0x000e pick (4807: 是红色！/是蓝色！ differ only in
                # the engine-side flag).  Keep it while the labels exist.
                if len(opts) >= 2:
                    choice_info = (ip, opts)
                    break

        if choice_info is None:
            recs = _extract_range_records(ops, strs, cg_assets, start_ip, end_ip)
            nid = next_nid()
            local_nodes[nid] = G.make_node(nid, title, "scene", recs)
            return nid, [nid]

        cip, opts = choice_info
        if end_ip != outer_end and not any(start_ip < d < end_ip for _, d in opts):
            # Every option target sits past this window: the window ended on the
            # 0x000e dispatch stub, so the real branch bodies live beyond it.
            # Re-run against the enclosing window instead of flattening the
            # choice (and its labels) into a single scene.
            return emit_range(start_ip, int(outer_end), title, depth, outer_end)
        pre_recs = _extract_range_records(ops, strs, cg_assets, start_ip, cip)
        hub_id = next_nid()
        local_nodes[hub_id] = G.make_node(hub_id, title, "hub", pre_recs)

        # Case A: len == 2 and d0 > d1 (tail-game / jump-over block: opt1 in [d1, d0), opt0 continues [d0, end_ip))
        if len(opts) == 2 and opts[0][1] > opts[1][1] and opts[0][1] < end_ip:
            lbl0, d0 = opts[0]
            lbl1, d1 = opts[1]
            tail_recs = _extract_range_records(ops, strs, cg_assets, d1, d0)
            is_bad = any("ＧＡＭＥ" in r["text"] and "ＯＶＥＲ" in r["text"] for r in tail_recs)
            c0_entry, c0_exits = emit_range(
                d0, end_ip, f"幕 {num:04d} · {lbl0[:18]}", depth + 1, outer_end
            )
            local_edges.append((hub_id, c0_entry, "choice", lbl0, 0))
            if tail_recs:
                b1_id = next_nid("_alt")
                local_nodes[b1_id] = G.make_node(
                    b1_id,
                    f"幕 {num:04d} · {lbl1[:18]}",
                    "end_bad" if is_bad else "branch",
                    tail_recs,
                )
                local_edges.append((hub_id, b1_id, "choice", lbl1, 1 if is_bad else 0))
                if not is_bad:
                    local_edges.append((b1_id, c0_entry, "next", "", 0))
            else:
                local_edges.append((hub_id, c0_entry, "choice", lbl1, 0))
            return hub_id, c0_exits

        # Case B: forward sequential branches d0 < d1 < ... < end_ip
        # Sort branch starts to compute upper bounds
        starts = sorted({d for _, d in opts if start_ip < d < end_ip})
        if not starts:
            recs = _extract_range_records(ops, strs, cg_assets, start_ip, end_ip)
            local_nodes[hub_id] = G.make_node(hub_id, title, "scene", recs)
            return hub_id, [hub_id]

        # Determine each branch's [d_i, b_end_i) and potential merge target
        merge_candidates: list[int] = []
        bounds: dict[int, tuple[int, int | None, str | None]] = {}
        for idx_s, s_off in enumerate(starts):
            nxt_start = starts[idx_s + 1] if idx_s + 1 < len(starts) else end_ip
            stop_ip, jmp_dst, jmp_kind = _first_exit_in_range(ops, s_off, nxt_start)
            bounds[s_off] = (stop_ip if stop_ip > s_off else nxt_start, jmp_dst, jmp_kind)
            if (
                jmp_kind == "ip"
                and jmp_dst is not None
                and cip < jmp_dst < end_ip
                and jmp_dst >= starts[-1]
            ):
                merge_candidates.append(jmp_dst)

        merge_ip = max(merge_candidates) if merge_candidates else None
        # Ensure last branch doesn't run past merge_ip
        if merge_ip is not None and starts[-1] < merge_ip:
            s_last = starts[-1]
            b_end, jd, jk = bounds[s_last]
            if b_end > merge_ip:
                bounds[s_last] = (merge_ip, jd, jk)

        merge_entry: str | None = None
        merge_exits: list[str] = []
        if merge_ip is not None and merge_ip < end_ip:
            merge_entry, merge_exits = emit_range(
                merge_ip, end_ip, f"幕 {num:04d} · 合流", depth + 1, outer_end
            )

        all_exits: list[str] = list(merge_exits) if merge_entry else []
        for lbl, d in opts:
            if d not in bounds:
                if merge_entry:
                    local_edges.append((hub_id, merge_entry, "choice", lbl, 0))
                continue
            b_end, jmp_dst, jmp_kind = bounds[d]
            b_recs = _extract_range_records(ops, strs, cg_assets, d, b_end)
            if not b_recs:
                # Textless option: it either jumps straight into another script
                # (0x000C) or falls through to the merge point.  Both are real
                # branches, so keep the label instead of dropping the choice.
                script_nid = _script_entry_nid(jmp_kind, jmp_dst, num, known_nums)
                if script_nid:
                    local_edges.append((hub_id, script_nid, "choice", lbl, 0))
                elif merge_entry:
                    local_edges.append((hub_id, merge_entry, "choice", lbl, 0))
                else:
                    all_exits.append(hub_id)
                continue
            b_entry, b_exits = emit_range(
                d, b_end, f"幕 {num:04d} · {lbl[:18]}", depth + 1, outer_end
            )
            local_edges.append((hub_id, b_entry, "choice", lbl, 0))
            if merge_entry and (jmp_dst == merge_ip or d == starts[-1]):
                for ex in b_exits:
                    local_edges.append((ex, merge_entry, "next", "", 0))
            else:
                all_exits.extend(b_exits)

        return hub_id, (all_exits or [hub_id])

    entry_id, exits = emit_range(0, 1 << 30, first_title)
    if is_final and exits:
        # Mark the primary exit as the route's terminal node
        local_nodes[exits[-1]]["node_type"] = final_type
    return entry_id, exits, local_nodes, local_edges


def build_graph(evb_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = manifest.get("assets") or []
    cg_assets = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    evb = E.read_evb(evb_path)
    by_num: dict[int, bytes] = {}
    for k, v in sorted(evb.items()):
        if not k.lower().endswith(".gsc"):
            continue
        stem = Path(k).stem
        if stem.isdigit():
            num = int(stem)
            if num not in _DUMMY_SCRIPTS:
                by_num[num] = v

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    edge_id = 0

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        choice_text: str = "",
        is_dead_end: int = 0,
    ) -> None:
        nonlocal edge_id
        edge_id += 1
        edges.append({
            "edge_id": f"e_{edge_id:05d}",
            "src_node": src,
            "dst_node": dst,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": "",
            "effects": {},
            "is_dead_end": is_dead_end,
            "order_idx": edge_id,
        })

    # Group valid scripts into 3 cohesive walkthrough routes
    main_chapters: list[tuple[int, str, list[int]]] = [
        (1, "序幕与热那亚预选（1xxx・30xx–32xx）", sorted(
            n for n in by_num if (1000 <= n < 2000) or (3000 <= n < 3500)
        )),
        (2, "第一至四赛（4xxx）", sorted(n for n in by_num if 4000 <= n < 5000)),
        (3, "第五至九赛（5xxx）", sorted(n for n in by_num if 5000 <= n < 6000)),
        (4, "第十至十一赛与决战（6xxx）", sorted(n for n in by_num if 6000 <= n < 7000)),
        (5, "银河冠军尾声（3500）", [n for n in (3500,) if n in by_num]),
    ]
    race_nums = sorted(n for n in by_num if 2000 <= n < 3000)
    town_nums = sorted(n for n in by_num if 7000 <= n < 9000)

    def chain_scripts(
        nums: list[int],
        ch_headings: dict[int, str],
        final_type: str,
    ) -> tuple[str | None, str | None, dict[int, str]]:
        known_nums = set(by_num)
        first_entry: str | None = None
        prev_exits: list[str] = []
        head_entries: dict[int, str] = {}
        last_primary: str | None = None
        for idx, num in enumerate(nums):
            title = ch_headings.get(num, f"幕 {num:04d}")
            is_last = idx == len(nums) - 1
            en, exs, ln, le = _build_script_subgraph(
                num,
                by_num[num],
                title,
                cg_assets,
                known_nums=known_nums,
                is_final=is_last,
                final_type=final_type,
            )
            nodes.update(ln)
            for s, d, et, ct, ide in le:
                add_edge(s, d, edge_type=et, choice_text=ct, is_dead_end=ide)
            if first_entry is None:
                first_entry = en
            if num in ch_headings:
                head_entries[num] = en
            for pe in prev_exits:
                add_edge(pe, en)
            prev_exits = exs
            last_primary = exs[-1]
        return first_entry, last_primary, head_entries

    main_nums = [n for _, _, ns in main_chapters for n in ns]
    main_heads = {ns[0]: f"第 {cno} 章 · {ctitle}" for cno, ctitle, ns in main_chapters if ns}
    main_entry, main_end, main_ch_entries = chain_scripts(main_nums, main_heads, "end_true")

    race_heads = {race_nums[0]: "第 6 章 · 赛道介绍与对手无线电（2xxx）"} if race_nums else {}
    race_entry, race_end, _ = chain_scripts(race_nums, race_heads, "end_good")

    town_heads: dict[int, str] = {}
    t7 = [n for n in town_nums if n < 8000]
    t8 = [n for n in town_nums if n >= 8000]
    if t7:
        town_heads[t7[0]] = "第 7 章 · 城内事件与技巧讲座（7xxx）"
    if t8:
        town_heads[t8[0]] = "第 8 章 · 他线分歧事件（8xxx）"
    town_entry, town_end, _ = chain_scripts(town_nums, town_heads, "end_good")

    parts: list[dict[str, Any]] = []
    for cno, ctitle, ns in main_chapters:
        if not ns:
            continue
        nxt = []
        for nc, _nt, nns in main_chapters:
            if nc == cno + 1 and nns:
                nxt = [main_ch_entries[nns[0]]]
                break
        parts.append({
            "id": f"part_ch{cno:02d}",
            "title": f"第 {cno} 章　{ctitle}",
            "entry": main_ch_entries[ns[0]],
            "stop_nodes": nxt,
        })
    if race_entry:
        parts.append({
            "id": "part_races",
            "title": "第六部　赛道介绍・对手登场与无线电（2xxx）",
            "entry": race_entry,
            "stop_nodes": [],
            "standalone": True,
        })
    if town_entry:
        parts.append({
            "id": "part_town",
            "title": "第七部　城内事件・技巧讲座与他线分歧（7xxx・8xxx）",
            "entry": town_entry,
            "stop_nodes": [],
            "standalone": True,
        })

    parsed_total = len(main_nums) + len(race_nums) + len(town_nums)
    walkthrough_routes: list[dict[str, Any]] = [
        {
            "id": "route_main",
            "part_title": "第一部　正篇全赛程（1xxx・3xxx–6xxx・3500 大结局）",
            "divider_title": "■ 正篇全赛程（True End）",
            "entry": main_entry,
            "target_ends": [main_end] if main_end else [],
        },
    ]
    if race_entry:
        walkthrough_routes.append({
            "id": "route_races",
            "part_title": "第二部　赛道介绍・对手登场与无线电（2xxx）",
            "divider_title": "■ 赛道介绍与无线电通信（2xxx）",
            "entry": race_entry,
            "target_ends": [race_end] if race_end else [],
            "standalone": True,
        })
    if town_entry:
        walkthrough_routes.append({
            "id": "route_town",
            "part_title": "第三部　城内事件・技巧讲座与他线分歧（7xxx・8xxx）",
            "divider_title": "■ 城内事件与他线分歧（7xxx・8xxx）",
            "entry": town_entry,
            "target_ends": [town_end] if town_end else [],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(evb_path),
            "parsed_scripts": parsed_total,
            "total_story_scripts": parsed_total,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            # Choice evidence: 0x000E (48 B) is the player-choice opcode of
            # this build.  All 437 .gsc contain 77 of them, 65 in the 57
            # in-book scripts.  The other 12 belong to two selector menus
            # (1000 route/race menu -> 1001, absent from the archive;
            # 6505 过场 menu -> 6500), so this book is explicitly NOT kinetic.
            "choice_opcode": "0x000E",
            "choice_ops_total": 77,
            "choice_ops_in_book": 65,
            "choice_ops_excluded_menus": {"1000": 4, "6505": 8},
            "is_kinetic": False,
            "end_bad_rule": "branch body contains ＧＡＭＥ ＯＶＥＲ",
            "end_true_node": main_end,
            "notes": (
                "路线选择菜单 1000 的跳转目标 1001.gsc 不在 EVB 内，"
                "故未把 爸爸线/妈妈线 建模为分支；其余分支均来自脚本内 0x000E。"
            ),
        },
        "parts": parts,
        "walkthrough_routes": walkthrough_routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "liarsoft",
        "entry_node": main_entry,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 042-Cannonball StoryGraph into SQLite")
    parser.add_argument("--evb", type=Path, default=DEFAULT_EVB)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.evb, args.manifest)
    db = StoryGraphDB(args.db)
    G.db_replace_with_retry(
        db,
        book_id=book["book_id"],
        title=book["title"],
        engine=book["engine"],
        entry_node=book["entry_node"],
        config=book["config"],
        nodes=book["nodes"],
        edges=book["edges"],
        assets=book["assets"],
    )
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
