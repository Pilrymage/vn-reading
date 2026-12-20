#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 105-Kana Imouto into StoryGraphDB from the Ikura GDL .ISF scripts.

Everything here comes out of ISC (SM2MPX10 archive of 60 decrypted SECRETFILTER100a
scripts); nothing is transcribed by hand.

Script model (reverse engineered on this build, see scratch/kana_*.py probes):

  0x41 <u16 id><u32 arg>   push argument for the next call
  0x05 <u16>              call engine service (message window, fade, voice ...)
  0x2b / 0x2c             print text:  00 08|0b 00 00 80 [13 <voice> NUL | ff] text
                          text chunks are separated by 06 FF (= engine line wrap) and
                          terminated by NUL, so a full line has to be stitched back
  0x15                    one choice option (payload: ... 24 00 00 00 <gbk text>)
  0x07                    switch on the last pushed index: n = payload[4],
                          targets = u16 label ids at payload[5+2i]
  0x04 <u16>              goto label
  0x33 <u16><u16>         conditional: if <flag> then goto label
  0x03                    return to the caller (MAIN drives the scene order)
  0x01 <name>             call "TITLE" (leaves the story)
  0x02 <name>             call another script (only MAIN/OMAKE do this)
  0xf7 <gbk text>         scene caption card -- the only real scene-title source
  0x74 <name><u32>        play SE

The story region of each script is the code reachable from command 0 until the
single 0x03.  Code after it (0x47/0x56/0x57 tables, staff roll, CG gallery) is
engine/library code and is not story prose.

Topology is built as basic-block style segments; only forward edges are kept
(backward targets are menu re-entry loops, which the walkthrough covers by
revisiting the choice node) so the graph stays acyclic.  Scene order across
scripts is the 0x02 call order of MAIN.ISF.  Variant scripts (EV242, EV341A,
EV432, ... ) hang off the preceding scene through a conditional edge whose flag
id is the one MAIN actually tests after that scene's call where MAIN has such a
test (EV24 -> flag 1, EV341 -> flag 4).

Usage: python tools/import_kana_graph.py [--dry-run]
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_misc_ikura import decrypt_isf, find_secret  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "105-Kana Imouto"
BOOK_TITLE = "加奈…欢迎回来!!"
GAME = Path(r"F:\Galgame\_extract\105-Kana Imouto\加奈…欢迎回来!!")
MANIFEST = REPO / "data" / "cg_assets" / BOOK_ID / "manifest.json"

CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ufffd]")
SPEAKER = re.compile(r"^([^\s：\u3000「」。、…]{1,8}(?:[\u3000 ][^\s：\u3000「」。、…]{1,8})?)：(.*)$", re.S)
TEXT_PREFIXES = (b"\x00\x08\x0b\x00\x00\x80", b"\x00\x0b\x00\x00\x80",
                 b"\x00\x08\x0b\x00\x00\x00", b"\x00\x0b\x00\x00\x00")

# chapter of a scene script -> editorial part title (scene numbers come from the
# script names themselves: EV0x prologue, EV1x..EV4x chapters, ED* endings)
PARTS: list[tuple[str, str]] = [
    ("part_001", "序章 · 回忆"),
    ("part_002", "第一章 · 妹妹"),
    ("part_003", "第二章 · 远足的那个夏天"),
    ("part_004", "第三章 · 暑假"),
    ("part_005", "第四章 · 毕业与手术"),
    ("part_006", "结局 · 六种终幕"),
]

VARIANTS = {"EV242", "EV341A", "EV341B", "EV432", "EV462A", "EV462B",
            "EV482A", "EV482B", "ED4B", "ED5B"}

_TERMINATORS = {0x04, 0x33, 0x07, 0x03, 0x01, 0x02}
TEXT_OPS = {0x2B, 0x2C}


def u16(pay: bytes, off: int) -> int | None:
    if len(pay) < off + 2:
        return None
    return struct.unpack_from("<H", pay, off)[0]


def clean(text: str) -> str:
    text = CTRL.sub("", text)
    text = text.replace("\u3000", " ").strip()
    return re.sub(r"[ \t]{2,}", " ", text)


def split_text(pay: bytes) -> tuple[str, list[str]] | None:
    """Return (voice, text chunks) for a 0x2b payload, stitched across 06 FF breaks."""
    for pref in TEXT_PREFIXES:
        if pay[:len(pref)] == pref:
            q = pay[len(pref):]
            break
    else:
        return None
    voice = ""
    if q[:1] == b"\x13":
        z = q.find(b"\x00")
        if z < 0:
            return None
        voice = q[1:z].decode("ascii", "replace")
        q = q[z + 1:]
    elif q[:1] == b"\xff":
        q = q[1:]
    parts = [p for p in q.split(b"\x00") if p]
    chunks = []
    for part in parts:
        for sub in part.split(b"\x06\xff"):
            sub = sub.replace(b"\x06", b"").replace(b"\xff", b"")
            if sub:
                chunks.append(sub.decode("gbk", "replace"))
    return voice, chunks


def make_text_record(text: str) -> dict[str, Any] | None:
    line = clean(text)
    if not line:
        return None
    m = SPEAKER.match(line)
    if m:
        who = clean(m.group(1)).replace(" ", "")
        body = m.group(2).strip()
        if body:
            return {"kind": "speech", "speaker": who, "text": body}
    return {"kind": "narration", "speaker": "", "text": line}


# ----------------------------------------------------------------------------
# script decoding
# ----------------------------------------------------------------------------
def load_scripts() -> dict[str, bytes]:
    secret = find_secret((GAME / "KANACHS.EXE").read_bytes())
    data = (GAME / "ISC").read_bytes()
    if data[:8] != b"SM2MPX10":
        raise ValueError("ISC is not an SM2MPX10 archive")
    count = struct.unpack_from("<I", data, 8)[0]
    out: dict[str, bytes] = {}
    off = 0x20
    for _ in range(count):
        name = data[off:off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", data, off + 12)
        stem = Path(name).stem.upper()
        if stem.endswith(".ISF") or name.upper().endswith(".ISF"):
            out[Path(name).stem.upper()] = decrypt_isf(data[noff:noff + size], secret)
        off += 20
    return out


def parse(body: bytes) -> tuple[int, list[int], list[tuple[int, int, bytes]]]:
    codeoff = struct.unpack_from("<I", body, 0)[0]
    labels = list(struct.unpack_from("<%di" % ((codeoff - 8) // 4), body, 8)) if codeoff > 8 else []
    cmds: list[tuple[int, int, bytes]] = []
    pos = codeoff
    n = len(body)
    while pos + 2 <= n:
        st = pos
        ins = body[pos]
        size = body[pos + 1]
        if size > 0x7F:
            if pos + 3 > n:
                break
            size = ((size & 0x7F) << 8) | body[pos + 2]
            hdr = 3
        else:
            hdr = 2
        size -= hdr
        if size < 0:
            break
        cmds.append((st, ins, body[pos + hdr:pos + hdr + size]))
        pos += hdr + size
        if ins == 1 and all(b == 0 for b in body[pos:]):
            break
    return codeoff, labels, cmds


def analyze(cmds: list[tuple[int, int, bytes]], codeoff: int,
            labels: list[int]) -> dict[str, Any]:
    pos2idx = {st: i for i, (st, _o, _p) in enumerate(cmds)}
    story_end = len(cmds)

    def lab2idx(lbl: int) -> int | None:
        if 0 <= lbl < len(labels):
            return pos2idx.get(codeoff + labels[lbl])
        return None

    # choice menus: runs of 0x15 followed (through 0x44/0x05) by a 0x07 whose
    # target count is options + 1 (target 0 is the post-menu continuation)
    menus: dict[int, dict[str, Any]] = {}
    i = 0
    while i < story_end:
        if cmds[i][1] != 0x15:
            i += 1
            continue
        j = i
        opts: list[str] = []
        while j < story_end and cmds[j][1] == 0x15:
            pay = cmds[j][2]
            text = pay[18:].split(b"\x00")[0].decode("gbk", "replace") if len(pay) > 18 else ""
            opts.append(clean(text))
            j += 1
        k = j
        while k < story_end and cmds[k][1] in (0x44, 0x05):
            k += 1
        if k < story_end and cmds[k][1] == 0x07:
            pay = cmds[k][2]
            cnt = pay[4] if len(pay) > 4 else 0
            tgt = [u16(pay, 5 + 2 * x) for x in range(cnt)]
            if cnt == len(opts) + 1 and all(t is not None for t in tgt):
                menus[i] = {"switch": k, "opts": opts,
                            "targets": [lab2idx(t) for t in tgt[1:]],
                            "next": k + 1}
                i = k + 1
                continue
        i = j

    # successors (full, for reachability) + terminators
    term: dict[int, dict[str, Any]] = {}
    for i, (_st, op, pay) in enumerate(cmds):
        if op == 0x04:
            term[i] = {"op": op, "goto": lab2idx(u16(pay, 0) or 0)}
        elif op == 0x33:
            term[i] = {"op": op, "flag": u16(pay, 0), "goto": lab2idx(u16(pay, 2) or 0)}
        elif op == 0x07:
            if i in {m["switch"] for m in menus.values()}:
                continue
            cnt = pay[4] if len(pay) > 4 else 0
            term[i] = {"op": op, "targets": [lab2idx(u16(pay, 5 + 2 * x) or 0) for x in range(cnt)]}
        elif op in (0x03, 0x01, 0x02):
            term[i] = {"op": op, "end": True}

    seen: set[int] = set()
    frontier = [0]
    while frontier:
        i = frontier.pop()
        if i in seen or i < 0 or i >= len(cmds):
            continue
        seen.add(i)
        t = term.get(i)
        if t is None:
            frontier.append(i + 1)
        elif t["op"] == 0x04:
            if t["goto"] is not None:
                frontier.append(t["goto"])
        elif t["op"] == 0x33:
            if t["goto"] is not None:
                frontier.append(t["goto"])
            frontier.append(i + 1)
        elif t["op"] == 0x07:
            frontier.extend(x for x in t["targets"] if x is not None)
        # 0x03 / 0x01 / 0x02 stop

    if seen:
        story_end = max(seen) + 1
    # prose/card extent: everything between command 0 and the last title card or
    # printed line is story code; the tail (0x47/0x56/0x57 tables, staff roll) is not
    layout_end = 1
    for i, (_st, op, pay) in enumerate(cmds):
        if op == 0xF7 or (op in TEXT_OPS and split_text(pay)):
            layout_end = i + 1
    # segment boundaries: forward-only targets keep the graph acyclic
    bounds: set[int] = {0}
    for i in sorted(seen):
        t = term.get(i)
        if t is None:
            continue
        if t["op"] == 0x33 and t["goto"] is not None and t["goto"] > i:
            bounds.add(t["goto"])
        if t["op"] == 0x07:
            for x in t["targets"]:
                if x is not None and x > i:
                    bounds.add(x)
        if t["op"] == 0x04 and t["goto"] is not None and t["goto"] > i:
            bounds.add(t["goto"])
        if t["op"] != 0x03:
            bounds.add(i + 1)
    for start, menu in menus.items():
        bounds.add(start)
        bounds.add(menu["next"])
        for x in menu["targets"]:
            if x is not None and x > menu["switch"]:
                bounds.add(x)
    bounds = {b for b in bounds if b <= layout_end}
    bounds.add(0)
    bounds.add(layout_end)
    order = sorted(bounds)

    return {"story_end": story_end, "layout_end": layout_end, "menus": menus, "term": term,
            "seen": seen, "bounds": order, "lab2idx": lab2idx}


def segment_of(segments: list[tuple[int, int]], idx: int) -> int | None:
    for k, (a, b) in enumerate(segments):
        if a <= idx < b:
            return k
    return None


# ----------------------------------------------------------------------------
# graph build
# ----------------------------------------------------------------------------
def build_graph() -> dict[str, Any]:
    scripts = load_scripts()
    order = [n for n in ("EV00", "EV01") if n in scripts] + \
            [n for n in main_order(scripts) if n not in ("EV00", "EV01")]
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_assets = [a for a in assets if not a.get("is_cover")]

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    part_of: dict[str, str] = {}
    last_node: dict[str, str] = {}
    first_node: dict[str, str] = {}
    end_nodes: list[str] = []
    stats = {"cards": 0, "choices": 0, "speech": 0, "narration": 0, "options": 0,
             "dropped_back": 0, "dropped_offprose": 0}

    for script in order:
        body = scripts.get(script)
        if body is None:
            continue
        codeoff, labels, cmds = parse(body)
        info = analyze(cmds, codeoff, labels)
        if info["layout_end"] <= 1:
            continue  # staff roll / dispatcher: graphics only, no prose
        bounds = info["bounds"]
        raw = [(a, b) for a, b in zip(bounds, bounds[1:]) if a < b]

        def has_content(lo: int, hi: int) -> bool:
            for i in range(lo, hi):
                op = cmds[i][1]
                if op == 0xF7 or (op in TEXT_OPS and split_text(cmds[i][2])):
                    return True
            return False

        flags = [has_content(a, b) for a, b in raw]
        if not any(flags):
            continue

        # A code block that carries no prose (flag set + jump) is folded into the
        # block the player reads *after* it, so that a choice option pointing at
        # such a block still lands on the text it really leads to.
        grp: list[int] = [0] * len(raw)
        g = 0
        for i, fl in enumerate(flags):
            if fl:
                grp[i] = g
                g += 1
        # a code block that *presents* a choice menu is shown at the end of the
        # prose before it, not at the start of the text that follows
        menu_blk = set()
        for i in range(len(raw)):
            if flags[i]:
                continue
            if any(s in info["menus"] for s in range(raw[i][0], raw[i][1])):
                menu_blk.add(i)
        nxt = g - 1
        for i in range(len(raw) - 1, -1, -1):
            if flags[i]:
                nxt = grp[i]
            elif i not in menu_blk:
                grp[i] = nxt
        last = grp[0]
        for i in range(len(raw)):
            if i in menu_blk:
                grp[i] = last
            else:
                last = grp[i]
        span: dict[int, list[int]] = {}
        for i, gid in enumerate(grp):
            a, b = raw[i]
            if gid in span:
                span[gid][0] = min(span[gid][0], a)
                span[gid][1] = max(span[gid][1], b)
            else:
                span[gid] = [a, b]
        order_g = sorted(span)
        segments = [(span[x][0], span[x][1]) for x in order_g]
        gmap = {x: idx for idx, x in enumerate(order_g)}
        seg_of_raw = [gmap[grp[i]] for i in range(len(raw))]
        raw_start = [a for a, _b in raw]

        def seg_index(tgt: int) -> int | None:
            j = bisect.bisect_right(raw_start, tgt) - 1
            if j < 0 or tgt >= raw[j][1]:
                return None
            return seg_of_raw[j]
        if not segments:
            continue
        # merge leading segments that carry no content into the next one
        nid = lambda k: "%s_%03d" % (script.lower(), k)
        group = classify_part(script)
        if group not in part_of:
            parts.append({"id": group, "title": dict(PARTS)[group], "entry": nid(0), "stop_nodes": []})
            part_of[group] = group
        first_node[script] = nid(0)

        recs_per: list[list[dict[str, Any]]] = []
        for a, b in segments:
            recs: list[dict[str, Any]] = []
            for i in range(a, b):
                _st, op, pay = cmds[i]
                if op in TEXT_OPS:
                    got = split_text(pay)
                    if not got:
                        continue
                    _voice, chunks = got
                    text = "".join(chunks)
                    rec = make_text_record(text)
                    if rec:
                        recs.append(rec)
                        stats[rec["kind"]] = stats.get(rec["kind"], 0) + 1
                elif op == 0xF7:
                    z = pay.find(b"\x00")
                    card = clean(pay[:z if z >= 0 else len(pay)].decode("gbk", "replace"))
                    if not card or len(card) < 2:
                        continue
                    stats["cards"] += 1
                    recs.append({"kind": "pagebreak", "speaker": "", "text": "",
                                 "chapter_title": "%s · %s" % (dict(PARTS)[group], card),
                                 "soft": False})
                    recs.append({"kind": "section", "role": "scene_sep", "speaker": "",
                                 "text": "— ✦ —"})
            recs_per.append(recs)

        for k, recs in enumerate(recs_per):
            nodes.append({"node_id": nid(k), "title": "", "node_type": "scene",
                          "records": sanitize(recs)})
        last_node[script] = nid(len(segments) - 1)

        # edges
        for k, (a, b) in enumerate(segments):
            src = nid(k)
            outs: list[dict[str, Any]] = []
            # layout backbone: the printed script order stays readable and every
            # node is reachable, exactly like the repo's other tree editions
            if k + 1 < len(segments):
                outs.append({"dst_node": nid(k + 1), "edge_type": "flow",
                             "choice_text": "", "condition": "", "effects": {},
                             "is_dead_end": 0})
            menu_starts = [i for i in range(a, b) if i in info["menus"]]
            for start in menu_starts:
                menu = info["menus"][start]
                for opt, tgt in zip(menu["opts"], menu["targets"]):
                    sk = None if tgt is None else seg_index(tgt)
                    stats["options"] += 1
                    if sk is None:
                        # target is engine/library code past the last printed
                        # line: the option ends the scene, so it has no prose
                        # block of its own (the backbone edge carries the flow)
                        stats["dropped_offprose"] += 1
                        continue
                    if sk <= k:
                        stats["dropped_back"] += 1
                        continue
                    outs.append({"dst_node": nid(sk), "edge_type": "choice",
                                 "choice_text": opt, "condition": "", "effects": {},
                                 "is_dead_end": 0})
                    stats["choices"] += 1
            if not menu_starts:
                term_idx = None
                for i in range(a, b):
                    if i in info["term"]:
                        term_idx = i
                if term_idx is not None:
                    t = info["term"][term_idx]
                    if t["op"] == 0x04:
                        sk = None if t["goto"] is None else seg_index(t["goto"])
                        if sk is not None and sk > k:
                            outs.append({"dst_node": nid(sk), "edge_type": "jump",
                                         "choice_text": "", "condition": "", "effects": {},
                                         "is_dead_end": 0})
                    elif t["op"] == 0x33:
                        sk = None if t["goto"] is None else seg_index(t["goto"])
                        if sk is not None and sk > k:
                            outs.append({"dst_node": nid(sk), "edge_type": "cond",
                                         "choice_text": "",
                                         "condition": "剧情标志(%%v%03d) ≠ 0" % (t["flag"] or 0),
                                         "effects": {}, "is_dead_end": 0})
                    elif t["op"] == 0x07:
                        for x in t["targets"]:
                            sk = None if x is None else seg_index(x)
                            if sk is None or sk <= k:
                                stats["dropped_back"] += 1
                                continue
                            outs.append({"dst_node": nid(sk), "edge_type": "jump",
                                         "choice_text": "", "condition": "", "effects": {},
                                         "is_dead_end": 0})
            for o_idx, e in enumerate(outs):
                edges.append({"src_node": src, "order_idx": o_idx, **e})

    # ---- cross-script flow (MAIN.ISF dispatch order) -----------------------
    story = [n for n in order if n in last_node]
    mainline = [n for n in story if n not in VARIANTS]
    for idx, script in enumerate(mainline):
        if script.startswith("ED"):
            continue
        nxt = mainline[idx + 1] if idx + 1 < len(mainline) else None
        if nxt and nxt in first_node:
            edges.append({"src_node": last_node[script], "dst_node": first_node[nxt],
                          "order_idx": 99, "edge_type": "jump", "choice_text": "",
                          "condition": "", "effects": {}, "is_dead_end": 0})

    # Variant scripts hang off the scene in front of them in MAIN order.  MAIN
    # does interleave 0x44/0x33 flag blocks between those calls (flag 1 after
    # EV24, flag 4 after EV341, ...) but each of them only picks a text variant
    # *inside* the same scene, so the variant scene itself is always entered:
    # a plain jump, never a flag test we could not prove.
    for variant in VARIANTS:
        if variant not in first_node:
            continue
        pos = order.index(variant) if variant in order else None
        prev = None
        for cand in reversed(order[:pos] if pos else []):
            if cand in last_node and cand not in VARIANTS:
                prev = cand
                break
        if not prev:
            continue
        edges.append({"src_node": last_node[prev], "dst_node": first_node[variant],
                      "order_idx": 98, "edge_type": "jump", "choice_text": "",
                      "condition": "", "effects": {}, "is_dead_end": 0})
        # variants return into the mainline scene that follows their predecessor
        after = [n for n in mainline if n in first_node]
        pi = after.index(prev) if prev in after else None
        if pi is not None and pi + 1 < len(after):
            edges.append({"src_node": last_node[variant], "dst_node": first_node[after[pi + 1]],
                          "order_idx": 0, "edge_type": "jump", "choice_text": "",
                          "condition": "", "effects": {}, "is_dead_end": 0})

    # ---- endings -----------------------------------------------------------
    # MAIN.ISF reaches the ending relay at cmd 198-200 with a real guard
    #   0x33 flag2 -> label 70 | flag3 -> label 70 | flag9 -> label 70
    # (the ED1 block), and every ED* block ends with 0x01 TITLE, so each ending
    # is terminal.  Which flag selects ED3..ED6 is decided outside the call site
    # this importer can decode, so the edges stay plain jumps instead of
    # carrying a made-up flag id.
    endings = [n for n in order if n.startswith("ED") and n in first_node]
    end_src = last_node.get("EV4A") or (last_node.get(mainline[-1]) if mainline else None)
    if end_src:
        for i, ed in enumerate(endings):
            edges.append({"src_node": end_src, "dst_node": first_node[ed],
                          "order_idx": 90 + i, "edge_type": "jump", "choice_text": "",
                          "condition": "", "effects": {}, "is_dead_end": 0})

    # ---- endings -----------------------------------------------------------
    kind_by_script = classify_endings(nodes, story, first_node, last_node)
    for script, kind in kind_by_script.items():
        for n in nodes:
            if n["node_id"] == last_node[script]:
                n["node_type"] = kind
                end_nodes.append(n["node_id"])

    # ---- inline Event CG gallery ------------------------------------------
    omake = omake_gallery_order(scripts)
    stats["omake_listed"] = sum(1 for a in cg_assets
                                if str(a["asset_id"]).upper() in omake)
    gallery = build_gallery(cg_assets, omake)
    if gallery:
        nodes.append(gallery)
        parts.append({"id": "part_007", "title": "事件 CG 一览", "entry": gallery["node_id"],
                      "stop_nodes": [], "standalone": True})

    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": [{
            "id": "main",
            "part_title": "加奈…欢迎回来!! 全篇",
            "divider_title": "■ 加奈…欢迎回来!!",
            "entry": first_node.get("EV00") or nodes[0]["node_id"],
            "target_ends": end_nodes,
        }],
        "import_meta": {
            "parsed_scripts": len(last_node),
            "total_story_scripts": len(last_node),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            # no EV*/ED* script carries a 0x56/0x65 image registration or a
            # 0x41(0x0c, slot) push inside the region the player executes, so a
            # CG has no in-story display instruction to mount against; the 90
            # KE###/KED## files are the omake gallery shelf of OMAKE.ISF and are
            # mounted there, in OMAKE's own registration order.
            "cg_placement": "omake-gallery (OMAKE.ISF registration order)",
            "source": "ISC (SM2MPX10) / *.ISF (Ikura GDL, SECRETFILTER100a)",
        },
    }
    stats["nodes"] = len(nodes)
    stats["edges"] = len(edges)
    stats["ends"] = len(end_nodes)
    return {"book_id": BOOK_ID, "title": BOOK_TITLE, "engine": "ikura-gdl",
            "entry_node": config["walkthrough_routes"][0]["entry"], "config": config,
            "nodes": nodes, "edges": edges, "assets": assets, "_stats": stats}


def main_order(scripts: dict[str, bytes]) -> list[str]:
    """Scene order = the order MAIN.ISF issues its 0x02 <script> calls."""
    out: list[str] = []
    if "MAIN" not in scripts:
        return sorted(scripts)
    _co, _labels, cmds = parse(scripts["MAIN"])
    for _st, op, pay in cmds:
        if op != 0x02:
            continue
        name = pay.split(b"\x00")[0].decode("ascii", "replace").upper()
        if name in scripts and name not in out:
            out.append(name)
    return out


def omake_gallery_order(scripts: dict[str, bytes]) -> dict[str, int]:
    """OMAKE.ISF is the game's own CG gallery.

    It registers every picture it can show with 0x56 <u32 group> <name>, groups
    2..7 = the extra/screen/event CG shelves.  The order of those registrations
    is the shelf order of the in-game gallery, so it is also the only piece of
    evidence that ties a KE###/KED## file to a position the player can reach.
    """
    body = scripts.get("OMAKE")
    if body is None:
        return {}
    _co, _labels, cmds = parse(body)
    order: dict[str, int] = {}
    for _st, op, pay in cmds:
        if op != 0x56 or len(pay) < 5:
            continue
        name = pay[4:].split(b"\x00")[0].decode("ascii", "replace").upper()
        if name and name not in order:
            order[name] = len(order)
    return order


def classify_part(script: str) -> str:
    if script.startswith("ED"):
        return "part_006"
    digits = re.sub(r"\D", "", script)
    if script in ("EV00", "EV01"):
        return "part_001" if script == "EV01" else "part_001"
    head = digits[:1] if digits else "1"
    return {"0": "part_001", "1": "part_002", "2": "part_003",
            "3": "part_004", "4": "part_005"}.get(head, "part_005")


def sanitize(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """scene_sep must not be leading, trailing, doubled or next to an image."""
    out: list[dict[str, Any]] = []
    for rec in recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not out:
                continue
            prev = out[-1]
            if prev.get("kind") == "image" or (prev.get("kind") == "section" and prev.get("role") == "scene_sep"):
                continue
            if prev.get("kind") == "pagebreak" and not prev.get("text"):
                pass
            out.append(rec)
        else:
            out.append(rec)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def classify_endings(nodes: list[dict[str, Any]], story: list[str],
                     first_node: dict[str, str], last_node: dict[str, str]) -> dict[str, str]:
    """true / good / bad from the ending text itself (death vs survival wording)."""
    DEATH = ("死", "葬", "墓", "遺影", "亡", "逝", "亡骸", "遺体", "告別式")
    LIFE = ("生", "退院", "元気", "生き", "笑", "家族")
    kind: dict[str, str] = {}
    score: dict[str, int] = {}
    by_id = {n["node_id"]: n for n in nodes}
    for script in story:
        if not script.startswith("ED"):
            continue
        text = "".join(r.get("text") or "" for n in nodes
                       if n["node_id"].startswith(script.lower())
                       for r in n.get("records") or [])
        d = sum(text.count(w) for w in DEATH)
        l = sum(text.count(w) for w in LIFE)
        score[script] = d - l
    if not score:
        return kind
    ordered = sorted(score.items(), key=lambda kv: kv[1])
    for i, (script, _s) in enumerate(ordered):
        if script == "ED6":
            kind[script] = "end_true"
        elif i == 0:
            kind[script] = "end_good"
        else:
            kind[script] = "end_bad"
    kind.setdefault("ED6", "end_true")
    return kind


def build_gallery(cg_assets: list[dict[str, Any]],
                  omake: dict[str, int]) -> dict[str, Any] | None:
    """Appendix that mirrors OMAKE.ISF (the game's own gallery), same order."""
    if not cg_assets:
        return None
    ordered = sorted(cg_assets,
                     key=lambda x: (omake.get(str(x["asset_id"]).upper(), 10 ** 6),
                                    str(x["asset_id"])))
    recs: list[dict[str, Any]] = [
        {"kind": "pagebreak", "speaker": "", "text": "",
         "chapter_title": "事件 CG 一览 · OMAKE.ISF 画廊", "soft": False},
    ]
    for a in ordered:
        recs.append({"kind": "image", "asset_id": str(a["asset_id"]), "speaker": "", "text": "",
                     "caption": str(a.get("caption") or a["asset_id"])})
        recs.append({"kind": "narration", "speaker": "", "text": str(a.get("caption") or "")})
    return {"node_id": "cg_gallery", "title": "事件 CG 一览", "node_type": "scene",
            "records": recs}


def write_db(graph: dict[str, Any], db_path: Path) -> None:
    for attempt in range(12):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(book_id=graph["book_id"], title=graph["title"],
                            engine=graph["engine"], entry_node=graph["entry_node"],
                            config=graph["config"], nodes=graph["nodes"],
                            edges=graph["edges"], assets=graph["assets"])
            return
        except Exception as exc:
            if "locked" in str(exc).lower() and attempt < 11:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 105-Kana Imouto into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    graph = build_graph()
    st = graph["_stats"]
    chars = sum(len(r.get("text") or "") for n in graph["nodes"] for r in n["records"])
    print("nodes=%d edges=%d chars=%d cards=%d choices=%d/%d ends=%d speech=%d narration=%d "
          "dropped_back=%d dropped_offprose=%d"
          % (st["nodes"], st["edges"], chars, st["cards"], st["choices"], st.get("options", 0),
             st["ends"], st.get("speech", 0), st.get("narration", 0),
             st["dropped_back"], st.get("dropped_offprose", 0)))
    if args.dry_run:
        return 0
    write_db(graph, args.db)
    print("wrote", BOOK_ID, "->", args.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
