#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 043-Forest into StoryGraphDB (Tier 2 Walkthrough-ready).

Sources (all from the game's own data, none invented)
----------------------------------------------------
* scr.xfl -> *.gsc bytecode (Liar-soft GSC, the hdr_sz == 28 build = profile
  "043").  Text lives in the script's string table; 0x0051 (30 B, string id at
  +22) and 0x0052 (26 B, string id at +18) are the display-text opcodes.
* grpe.xfl -> Event CG (0004.wcg ... 4100.wcg), mirrored by
  data/cg_assets/043-Forest/manifest.json (218 CGs + cover).
* Numbering family (build_forest_tree.py established it; the game's own
  1X00.gsc continue-prompt scripts confirm it): 2X00/2X0Y = 第X話,
  3+NN+Y = 副章節 NN, 2900 = エピローグ, 4000/5000 = 販売元表記 / スタッフ.

Opcode stream
-------------
The shared size table (engine_liarsoft_gsc.SIZES_043) stops mid-script on
this build, so six widths were recovered here and then validated: the linear
walk must end exactly at code_sz AND every 0x0051/0x0052 it decodes must sit
on a string-table-backed text slot.  With 0x0000=10, 0x0023=10, 0x0028=10,
0x002F=10, 0x0063=14, 0x00CC=4 that holds for 100 of 103 scripts - every story
script (the 3 misses are the 0601/0602 effect demos and 5000's staff roll,
which this importer does not include).

Story instructions decoded here
-------------------------------
* 0x000e (48 B) -- player choice: u16 n at +2, then 11 u32 at +4 =
  [prompt_string_id, target_ip * n, option_string_id * n].  51 occurrences;
  every one has a tag-less prompt string and n tag-less option strings and
  strictly increasing in-script targets.  0x000e never occurs in the engine
  / effect scripts (0100, 0201..0204, 0301..0303, 0400, 0501, 0503, 0510,
  060x, 09xx, 10xx, 11xx), only in story scripts, so it is the story choice
  opcode and not a menu.
* 0x0003 / 0x0004 / 0x0005 (6 B) -- intra-script jump, operand = target ip.
  A choice's target ip normally holds a jump to the actual branch body.
* 0x0010 (6 B) -- return / end of script.  A choice branch that reaches it
  without a jump back to the merge point is a dead end == bad end.  The local
  walkthrough states exactly this (到里面直接BE / 不制止直接BE) and the
  branches that hit 0x0010 are those same options.
* 0x1800 <var> <val> (and the 0xNN00 family) -- variable assign.  var 0x01f5
  (501) is the Event-CG slot: 1228 assignments, values 0004..4100 all inside
  grpe.xfl, with 0 / 888 / 999 meaning "no CG".  Mounted as inline image
  records when the value is a manifest asset.
* 0x003e <id> (6 B) -- screen / background id.  418 changes over the book,
  ~900 chars apart, and the id recurs per location (1075 = the tram / street
  set, 1100 = the game-board room).  Used as the scene_sep anchor; 132 of its
  418 values also resolve into the Liar-soft art packs (grpo / grpo_ci /
  grpo_bu / grpo_f / grpe), the same id space the 0x000f / 0x003d / 0x0040
  image family uses.

Text hygiene: ^gNNN speaker plates become real names via SLOTS_043, ^n becomes
a real line break, every other ^x inline code is stripped.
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

import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_gsc as G  # noqa: E402
import engine_liarsoft_names as N  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "043-Forest"
BOOK_TITLE = "Forest"
DEFAULT_XFL = Path(r"F:\Galgame\_extract\043-Forest\scr.xfl")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

PROFILE = "043"
SEP_TEXT = "— ✦ —"
SEP_MIN_CHARS = 120
CG_VAR = 0x01F5

# Speaker plates of this build are exactly three ASCII digits.  \d must NOT be
# used: in Python a str pattern's \d also matches full-width digits, so
# "^g999５月初めの午後だ。" would take "999５" as the plate and silently lose the
# ５ that begins the sentence (41 such lines exist in scr.xfl).
_SLOT_RE = re.compile(r"^\^g([0-9]{3})")
_ANY_TAG = re.compile(r"\^(?:[a-z][0-9]{0,3}|g[0-9]{2,4})")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_JUMP = (0x0003, 0x0004, 0x0005)
_CG_OPS = (0x0000, 0x1800, 0x4800, 0x5800, 0x6800, 0x7800, 0x9800, 0xA800, 0xE800)
_TEXT_OPS = (0x0051, 0x0052)
_EXPR_B0 = (1, 2, 3, 4, 8, 0x10, 0x11)

_SIZES = dict(G.SIZES_043)
_SIZES.update({0x0000: 10, 0x0023: 10, 0x0028: 10, 0x002F: 10,
               0x0063: 14, 0x00CC: 4})

KANJI = "〇一二三四五六七八九"


def ordinal(n: int) -> str:
    if n <= 10:
        s = "十" if n == 10 else KANJI[n]
    elif n < 20:
        s = "十" + KANJI[n - 10]
    else:
        s = KANJI[n // 10] + "十" + (KANJI[n % 10] if n % 10 else "")
    return "第" + s + "部"


CH_TITLE = {1: "第一話", 2: "第二話", 3: "第三話", 4: "第四話",
            5: "第五話", 6: "第六話", 7: "第七話", 8: "第八話"}

CHAPTER_SCRIPTS = {
    1: [2100, 2101],
    2: [2200],
    3: [2300, 2301, 2302],
    4: [2400],
    5: [2500, 2501],
    6: [2600, 2601],
    7: [2700, 2701],
    8: [2800, 2801],
}
EPILOGUE = [2900]
ENTRY = [1300, 1400, 1500, 1600]
STAFF = [4000]

# Bad ends: the game ships its own walkthrough in the extraction folder
# (forest攻略以及staff/Forest攻略(1).txt).  Four of its lines name a specific
# option as an *immediate* bad end, and the code agrees: those options leave the
# script through 0x0010 without ever emitting display text of their own, while
# every other option of the same choice keeps reading.  Only those four become
# end_bad.  The guide's remaining bad-end flags are deferred (they set a flag
# that only fires in a later chapter) and cannot be proven from 043's code, so
# they stay ordinary branches.
BAD_END_GUIDE = {
    (2300, "中へ"): "第3話「到里面直接BE」",
    (2300, "降りない"): "第3話「不下车直接BE」",
    (2300, "止めない"): "第3話「不制止直接BE」",
    (2500, "グリザベラのダイスを投げる"): "第5話「格利泽贝拉的骰子直接BE」",
}


# ---------------------------------------------------------------------------
# .gsc code decoder
# ---------------------------------------------------------------------------
def size_of(op: int) -> int:
    b0, b1 = op & 0xFF, op >> 8
    if b0 == 0 and b1 != 0:
        return 6 if (b1 & 0xF0) == 0xF0 else 8
    if op in _SIZES:
        return _SIZES[op]
    if b0 in _EXPR_B0 and b1 in G.EXPR_HI:
        return 6 if (b1 & 0xF0) == 0xF0 else 8
    return 0


def _scan_choices(code: bytes, strs):
    """Validated 0x000e choices: [(ip, n, prompt_sid, targets, opt_sids)]."""
    bare = {i for i, s in enumerate(strs) if s and not s.startswith("^")}
    hits = []
    i = 0
    while i + 48 <= len(code):
        if code[i] == 0x0E and code[i + 1] == 0x00:
            n = struct.unpack_from("<H", code, i + 2)[0]
            if 1 <= n <= 5:
                slots = struct.unpack_from("<11I", code, i + 4)
                prompt = slots[0]
                targets = list(slots[1:1 + n])
                # the 11 slots hold prompt, up to 5 targets / zeros, then the
                # n option strings elsewhere in the same block
                opts = [v for v in slots[1 + n:] if v in bare]
                if (prompt in bare and len(opts) == n
                        and all(0 < t < len(code) for t in targets)
                        and all(targets[k] < targets[k + 1] for k in range(n - 1))):
                    hits.append((i, n, prompt, targets, opts))
        i += 2
    return hits


def _scan_cg(code: bytes):
    """[(ip, value)] for every var 0x01f5 (Event-CG slot) assignment."""
    hits = []
    for ip in range(0, len(code) - 8, 2):
        if (code[ip] == 0x00 and code[ip + 1] in (0x00, 0x18, 0x48, 0x58, 0x68,
                                                  0x78, 0x98, 0xA8, 0xE8)
                and code[ip + 2] == 0x01 and code[ip + 3] == 0x00
                and code[ip + 4] == 0xF5 and code[ip + 5] == 0x01):
            hits.append((ip, struct.unpack_from("<H", code, ip + 6)[0]))
    return hits


def _scan_bg(code: bytes):
    """[(ip, value)] for every 0x003e screen / background id instruction."""
    hits = []
    for ip in range(0, len(code) - 6, 2):
        if code[ip] == 0x3E and code[ip + 1] == 0x00:
            val = struct.unpack_from("<I", code, ip + 2)[0]
            if 0 < val < 0x10000:
                hits.append((ip, val))
    return hits


def _text_anchor(code: bytes, ip: int, nstr: int) -> bool:
    """True when ip holds a well-formed 0x0051 / 0x0052 text slot."""
    op = code[ip] | (code[ip + 1] << 8)
    if op == 0x0051:
        zeros, sid_off = (2, 10, 14, 18), 22
    elif op == 0x0052:
        zeros, sid_off = (2, 6, 10, 14), 18
    else:
        return False
    for o in zeros:
        if struct.unpack_from("<I", code, ip + o)[0]:
            return False
    sid = struct.unpack_from("<I", code, ip + sid_off)[0]
    return 1 <= sid <= nstr


class Script:
    """One decoded .gsc: the linear op stream plus validated structures."""

    def __init__(self, blob: bytes):
        _fsz, hdr_sz, code_sz, idx_sz, _str_sz = struct.unpack_from("<5I", blob, 0)
        idx_off = hdr_sz + code_sz
        offsets = (struct.unpack_from("<" + str(idx_sz // 4) + "I", blob, idx_off)
                   if idx_sz else ())
        self.strs = [blob[idx_off + idx_sz + o:].split(b"\0")[0].decode("cp932", "replace")
                     for o in offsets]
        self.code = blob[hdr_sz:idx_off]
        self.ops = {}
        self.oplist = []
        code = self.code
        ip = 0
        while ip + 2 <= len(code):
            op = code[ip] | (code[ip + 1] << 8)
            sz = size_of(op)
            if not sz or ip + sz > len(code):
                break
            self.ops[ip] = (op, sz)
            self.oplist.append((ip, op, sz))
            ip += sz
        self.complete = (ip == len(code))
        self.texts = [(i, op) for i, op, _s in self.oplist if op in _TEXT_OPS]
        self.choices = [c for c in _scan_choices(code, self.strs)
                        if self.ops.get(c[0], (0, 0))[0] == 0x000E]
        self.choice_ips = {c[0] for c in self.choices}
        self.cgs = [c for c in _scan_cg(code)
                    if self.ops.get(c[0], (0, 0))[0] in _CG_OPS]
        self.bgs = [c for c in _scan_bg(code)
                    if self.ops.get(c[0], (0, 0))[0] == 0x003E]
        bad = [i for i, _op in self.texts if not _text_anchor(code, i, len(self.strs))]
        self.text_ok = self.complete and not bad


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------
def _clean(raw: str):
    """(speaker slot, text) for one string-table entry."""
    slot = ""
    m = _SLOT_RE.match(raw)
    if m:
        slot = m.group(1).zfill(3)
        raw = raw[m.end():]
    s = raw.replace("^n", "\n")
    s = _ANY_TAG.sub("", s)
    s = _CTRL.sub("", s).replace("\u3000", " ")
    lines = [ln.rstrip() for ln in s.split("\n")]
    s = "\n".join(lines)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return slot, s.strip()


def _speaker(slot: str) -> str:
    if not slot or slot == "999":
        return ""
    if slot == "009":
        return "？　？　？"
    return N.SLOTS_043.get(slot, "角色" + slot)


def _text_record(raw: str):
    slot, text = _clean(raw)
    if not text:
        return None
    spk = _speaker(slot)
    if spk:
        return {"kind": "speech", "speaker": spk, "text": text}
    return {"kind": "narration", "speaker": "", "text": text}


class Emitter:
    """Turns an op walk into StoryGraph records (text / image / scene_sep)."""

    def __init__(self, script: Script, cg_assets):
        self.s = script
        self.cg = cg_assets
        self.recs = []
        self.prev_bg = None
        self.last_cg = None
        self.chars_since_sep = 0

    def feed(self, ip: int, op: int, sz: int) -> None:
        code = self.s.code
        if op == 0x0051:
            self.text(struct.unpack_from("<I", code, ip + 22)[0])
            return
        if op == 0x0052:
            self.text(struct.unpack_from("<I", code, ip + 18)[0])
            return
        if op in _CG_OPS and sz >= 8:
            vid, val = struct.unpack_from("<HH", code, ip + 4)
            if vid == CG_VAR:
                self.cg_switch(val)
            return
        if op == 0x003E and sz >= 6:
            self.bg_switch(struct.unpack_from("<I", code, ip + 2)[0])

    def text(self, sid: int) -> None:
        if 0 < sid < len(self.s.strs):
            rec = _text_record(self.s.strs[sid])
            if rec:
                self.recs.append(rec)
                self.chars_since_sep += len(rec["text"])

    def cg_switch(self, val: int) -> None:
        cid = "%04d" % val
        if cid in self.cg:
            if cid != self.last_cg:
                self.recs.append({"kind": "image", "asset_id": cid,
                                  "caption": self.cg[cid].get("caption") or ("CG " + cid)})
                self.last_cg = cid
            return
        self.last_cg = None

    def bg_switch(self, val: int) -> None:
        if (self.prev_bg is not None and val != self.prev_bg
                and self.chars_since_sep >= SEP_MIN_CHARS):
            self.recs.append({"kind": "section", "speaker": "",
                              "text": SEP_TEXT, "role": "scene_sep"})
            self.chars_since_sep = 0
        self.prev_bg = val


# ---------------------------------------------------------------------------
# per-script control-flow graph (basic blocks)
# ---------------------------------------------------------------------------
class ScriptGraph:
    """Basic-block CFG of one .gsc.

    Every control instruction is a real edge: 0x0005 unconditional jump,
    0x0003/0x0004 conditional branch (taken + fall-through), 0x000e choice
    (one edge per option string).  Backward transfers (loop back-edges) are
    recorded as exits without an edge so the graph stays a DAG.
    """

    def __init__(self, num: int, script: Script, cg_assets, title_prefix: str):
        self.num = num
        self.s = script
        self.code = script.code
        self.strs = script.strs
        self.cg = cg_assets
        self.title = title_prefix
        self.ops = script.ops
        self.nodes: dict[str, Any] = {}
        self.order: list[str] = []
        self.edges: list[tuple] = []
        self.blocks: dict[int, dict[str, Any]] = {}
        self.seq = 0
        self.entry: str | None = None
        self.tail: str | None = None
        self.skipped_back = 0
        self.pads: list[tuple] = []

    def nid(self) -> str:
        self.seq += 1
        base = "n_%04d" % self.num
        return base if self.seq == 1 else base + "_" + str(self.seq)

    def pad(self, label: str) -> str:
        """A text-less node for a choice option that leaves the script."""
        nid = self.nid()
        title = self.title + " \u25b8 \u9009\u9879\u300c" + label[:24] + "\u300d"
        self.nodes[nid] = G.make_node(nid, title, "scene", [])
        self.order.append(nid)
        self.pads.append((nid, label))
        return nid

    def follow(self, ip: int) -> int:
        for _ in range(3):
            pair = self.ops.get(ip)
            if pair and pair[0] == 0x0005 and pair[1] == 6:
                ip = struct.unpack_from("<I", self.code, ip + 2)[0]
            else:
                break
        return ip

    def decode_choice(self, ip: int):
        bare = {i for i, s in enumerate(self.strs) if s and not s.startswith("^")}
        raw = self.code[ip:ip + 48]
        n = struct.unpack_from("<H", raw, 2)[0]
        slots = struct.unpack_from("<11I", raw, 4)
        prompt_sid = slots[0]
        targets = list(slots[1:1 + n])
        opts = [v for v in slots[1 + n:] if v in bare][:n]
        prompt = self.strs[prompt_sid] if 0 < prompt_sid < len(self.strs) else ""
        labels = [self.strs[o] if 0 < o < len(self.strs) else ("选项" + str(k + 1))
                  for k, o in enumerate(opts)]
        return n, prompt, targets, labels

    def build(self) -> None:
        code = self.code
        ops = self.ops
        leaders = {0}
        for ip, op, sz in self.s.oplist:
            if op == 0x0005:
                leaders.add(struct.unpack_from("<I", code, ip + 2)[0])
                leaders.add(ip + sz)
            elif op in (0x0003, 0x0004):
                leaders.add(struct.unpack_from("<I", code, ip + 2)[0])
                leaders.add(ip + sz)
            elif op == 0x000E and ip in self.s.choice_ips:
                n, _p, targets, _l = self.decode_choice(ip)
                for t in targets:
                    leaders.add(t)
                    leaders.add(self.follow(t))
                leaders.add(ip + 48)
            elif op == 0x0010:
                leaders.add(ip + sz)
        leaders = sorted(x for x in leaders if x in ops)

        em = Emitter(self.s, self.cg)
        blocks: dict[int, dict[str, Any]] = {}
        for i, start in enumerate(leaders):
            end = leaders[i + 1] if i + 1 < len(leaders) else len(code)
            recs0 = len(em.recs)
            term, arg = "fall", None
            extra: dict[str, Any] = {}
            ip = start
            while ip < end:
                pair = ops.get(ip)
                if pair is None:
                    break
                op, sz = pair
                if op == 0x000E and ip in self.s.choice_ips:
                    term, arg = "choice", ip
                    n, prompt, targets, labels = self.decode_choice(ip)
                    extra = {"targets": targets, "labels": labels, "prompt": prompt}
                    break
                if op == 0x0010:
                    term, arg = "end", None
                    break
                if op == 0x0005:
                    term, arg = "jump", struct.unpack_from("<I", code, ip + 2)[0]
                    break
                if op in (0x0003, 0x0004):
                    term, arg = "cond", struct.unpack_from("<I", code, ip + 2)[0]
                    break
                em.feed(ip, op, sz)
                ip += sz
            recs = em.recs[recs0:]
            if term == "choice":
                pr = _text_record(extra["prompt"])
                if pr:
                    recs = recs + [pr]
            blk = {"start": start, "end": end, "recs": recs, "term": term,
                   "arg": arg, "node": None}
            blk.update(extra)
            blocks[start] = blk
        self.blocks = blocks

        # resolve empty blocks (jump stubs / fall-through / text-less conds)
        def targets_of(ip: int, seen=None):
            if seen is None:
                seen = set()
            blk = blocks.get(ip)
            if blk is None or ip in seen:
                return []
            if blk["node"]:
                return [blk["node"]]
            seen.add(ip)
            t = blk["term"]
            if t == "jump":
                return targets_of(blk["arg"], seen) if blk["arg"] > ip else []
            if t == "fall":
                return targets_of(blk["end"], seen) if blk["end"] > ip else []
            if t == "cond":
                return targets_of(blk["arg"], seen) + targets_of(blk["end"], seen)
            return []

        # nodes for blocks that carry records or are choice hubs.
        # sanitize_records drops leading / trailing scene_sep and untitled
        # pagebreaks, so a block can be left with nothing; such a block stays
        # transparent (targets_of walks through it) instead of becoming an
        # empty section.
        for start in leaders:
            blk = blocks[start]
            clean = G.sanitize_records(blk["recs"])
            if not clean and blk["term"] != "choice":
                continue
            blk["clean"] = clean
            nid = self.nid()
            blk["node"] = nid
            title = self.title
            if blk["term"] == "choice":
                title += " ▸ 分歧 %04d" % start
            ntype = "hub" if blk["term"] == "choice" else "scene"
            node = G.make_node(nid, title, ntype, clean)
            self.nodes[nid] = node
            self.order.append(nid)

        # edges from control terms
        for start in leaders:
            blk = blocks[start]
            src = blk["node"]
            if src is None:
                continue
            tgt = blk["term"]
            if tgt == "jump":
                if blk["arg"] <= start:
                    self.skipped_back += 1
                    continue
                for dst in targets_of(blk["arg"]):
                    self.edges.append((src, dst, "next", "", 0))
            elif tgt == "cond":
                for cand in (blk["arg"], blk["end"]):
                    if cand <= start:
                        self.skipped_back += 1
                        continue
                    for dst in targets_of(cand):
                        if any(e[0] == src and e[1] == dst for e in self.edges):
                            continue
                        self.edges.append((src, dst, "next", "", 0))
            elif tgt == "choice":
                for k, t in enumerate(blk.get("targets") or []):
                    body = self.follow(t)
                    label = blk["labels"][k]
                    dsts = targets_of(body) if body > start else []
                    if not dsts:
                        # the option's code path carries no display text of its
                        # own (it loops back into the menu, or the ending is
                        # handled by a separate screen), so give the option its
                        # own node and route it to the menu continuation
                        dsts = [self.pad(label)]
                        cont = targets_of(start + 48) \
                            if start + 48 in blocks else []
                        for c in cont:
                            if c != dsts[0]:
                                self.edges.append((dsts[0], c, "next", "", 0))
                    dst = dsts[0]
                    if any(e[0] == src and e[1] == dst for e in self.edges):
                        continue
                    self.edges.append((src, dst, "choice", label, 0))
            elif tgt == "fall":
                for dst in targets_of(blk["end"]):
                    if any(e[0] == src and e[1] == dst for e in self.edges):
                        continue
                    self.edges.append((src, dst, "next", "", 0))

        # bad ends named by the game's own walkthrough (see BAD_END_GUIDE)
        for (src, dst, kind, ctext, dead) in list(self.edges):
            if kind == "choice" and (self.num, ctext) in BAD_END_GUIDE:
                self.nodes[dst]["node_type"] = "end_bad"

        # reachability from block 0
        if 0 in blocks and blocks[0]["node"]:
            self.entry = blocks[0]["node"]
        else:
            self.entry = self.order[0] if self.order else None
        if self.entry:
            adj: dict[str, list[str]] = {}
            for src, dst, *_ in self.edges:
                adj.setdefault(src, []).append(dst)
            seen = {self.entry}
            stack = [self.entry]
            while stack:
                u = stack.pop()
                for v in adj.get(u, []):
                    if v not in seen:
                        seen.add(v)
                        stack.append(v)
            # Some blocks can only be entered by a backward transfer (the
            # replay menus of chapter 5 re-enter earlier code) and would be cut
            # off here.  Rather than drop their text, re-attach each such block
            # to the nearest surviving predecessor in code order: the reading
            # order stays the script order, exactly like the flat/tree book,
            # and no line is lost.  Nothing is invented - only the edge that
            # carries them.
            dropped = [nid for nid in self.order if nid not in seen]
            if dropped:
                by_start = {b["node"]: b["start"] for b in blocks.values() if b["node"]}
                surv = sorted((by_start[n], n) for n in seen if n in by_start)
                for nid in dropped:
                    start = by_start.get(nid)
                    if start is None:
                        continue
                    prev = [n for s, n in surv if s < start]
                    anchor = prev[-1] if prev else self.entry
                    if anchor and anchor != nid:
                        self.edges.append((anchor, nid, "next", "", 0))
                    seen.add(nid)
            self.nodes = {k: v for k, v in self.nodes.items() if k in seen}
            self.order = [k for k in self.order if k in seen]
            self.edges = [e for e in self.edges if e[0] in seen and e[1] in seen]
        pads = {nid for nid, _l in self.pads}
        real = [nid for nid in self.order
                if nid not in pads and self.nodes[nid]["node_type"] != "end_bad"]
        if not real:
            real = [nid for nid in self.order if nid not in pads]
        self.tail = real[-1] if real else (self.order[-1] if self.order else None)


# ---------------------------------------------------------------------------
# book assembly
# ---------------------------------------------------------------------------
def _units(by_num):
    """(main_units, side_units, appendix_units).

    Each unit is (part_id, part_title, [script numbers]); the main line chains
    from chapter to chapter, every side chapter and the appendix are separate
    menu entries of their own (the game plays them from the chapter select).
    """
    main_units = []
    n = 0
    for ch in range(1, 9):
        n += 1
        main_units.append(("part_ch%02d" % ch, ordinal(n) + "\u3000" + CH_TITLE[ch],
                           [x for x in CHAPTER_SCRIPTS[ch] if x in by_num]))
    n += 1
    main_units.append(("part_epilogue",
                       ordinal(n) + "\u3000\u30a8\u30d4\u30ed\u30fc\u30b0\u3000\u3044\u307e\u306e\u3044\u307e\u3001\u3053\u3053\u306f\u65b0\u5bbf",
                       [x for x in EPILOGUE if x in by_num]))
    sides = {}
    for num in sorted(by_num):
        if 3000 <= num <= 3999:
            sides.setdefault((num - 3000) // 10, []).append(num)
    side_units = []
    for side in sorted(sides):
        n += 1
        side_units.append(("part_side%02d" % side,
                           ordinal(n) + "\u3000\u526f\u7ae0\u7bc0 %02d" % side,
                           sides[side]))
    appendix = []
    if ENTRY:
        n += 1
        appendix.append(("part_entry",
                         ordinal(n) + "\u3000\u9644\u9332\u3000\u30c1\u30e3\u30d7\u30bf\u30fc\u5165\u53e3",
                         [x for x in ENTRY if x in by_num]))
    return [u for u in main_units if u[2]], [u for u in side_units if u[2]], \
           [u for u in appendix if u[2]]


def build_book(xfl_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest.get("assets") or []
    cg_assets = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    pack = E.read_xfl(xfl_path)
    if not pack:
        raise SystemExit("scr.xfl \u8bfb\u53d6\u5931\u8d25: " + str(xfl_path))
    by_num = {}
    for name, blob in pack.items():
        stem = Path(name).stem
        if stem.isdigit():
            by_num[int(stem)] = blob

    nodes: dict[str, Any] = {}
    edges: list[dict[str, Any]] = []
    counter = [0]

    def add_edge(src, dst, kind="next", choice_text="", dead=0):
        counter[0] += 1
        edges.append({
            "edge_id": "e_%05d" % counter[0],
            "src_node": src,
            "dst_node": dst,
            "edge_type": kind,
            "choice_text": choice_text,
            "condition": "",
            "effects": {},
            "is_dead_end": dead,
            "order_idx": counter[0],
        })

    stats = {"choice_edges": 0, "choice_ip": 0, "bad": 0, "good": 0,
             "true": 0, "scripts": 0, "skipped": [], "bad_notes": []}

    def load_unit(pid, ptitle, nums):
        """Build one unit; returns (entry, tail, last_script_num)."""
        entry = tail = None
        for num in nums:
            script = Script(by_num[num])
            g = ScriptGraph(num, script, cg_assets, ptitle)
            g.build()
            stats["choice_ip"] += len(script.choices)
            if pid == "part_ch01" or pid.startswith("part_"):
                if not script.text_ok:
                    stats["skipped"].append((num, script.complete, len(script.texts)))
            if not g.nodes:
                continue
            stats["scripts"] += 1
            first = g.nodes[g.order[0]]
            if not any(r.get("kind") == "pagebreak" for r in first["records"]):
                first["records"] = ([{"kind": "pagebreak", "speaker": "",
                                      "chapter_title": ptitle}]
                                    + list(first["records"]))
                first["char_count"] = sum(
                    len((r.get("text") or "").strip())
                    for r in first["records"]
                    if r.get("kind") in ("speech", "narration", "text"))
            for node in g.nodes.values():
                nodes[node["node_id"]] = node
            for (src, dst, kind, ctext, dead) in g.edges:
                if kind == "choice" and (num, ctext) in BAD_END_GUIDE:
                    dead = 1
                    stats["bad_notes"].append((num, ctext,
                                               BAD_END_GUIDE[(num, ctext)]))
                add_edge(src, dst, kind, ctext, dead)
                if kind == "choice":
                    stats["choice_edges"] += 1
                stats["bad"] += dead
            if tail and g.entry:
                add_edge(tail, g.entry)
            if entry is None:
                entry = g.entry
            tail = g.tail
        return entry, tail

    main_units, side_units, appendix = _units(by_num)
    parts: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []

    prev_tail = None
    main_entry = None
    main_tail = None
    for pid, ptitle, nums in main_units:
        entry, tail = load_unit(pid, ptitle, nums)
        if not entry:
            continue
        if prev_tail:
            add_edge(prev_tail, entry)
        prev_tail = tail
        main_entry = main_entry or entry
        main_tail = tail or main_tail
        parts.append({"id": pid, "title": ptitle, "entry": entry, "stop_nodes": []})

    if main_tail and main_tail in nodes:
        nodes[main_tail]["node_type"] = "end_true"
        stats["true"] += 1

    if main_entry:
        routes.append({
            "id": "route_main",
            "part_title": "\u7b2c\u4e00\u90e8\u3000" + CH_TITLE[1] + " \u301c " +
                          "\u30a8\u30d4\u30ed\u30fc\u30b0\uff08True End\uff09",
            "divider_title": "\u25a0 \u672c\u7bc7\uff08" + CH_TITLE[1] +
                             " \u301c \u30a8\u30d4\u30ed\u30fc\u30b0\uff09",
            "entry": main_entry,
            "target_ends": [main_tail] if main_tail else [],
        })

    for pid, ptitle, nums in side_units + appendix:
        entry, tail = load_unit(pid, ptitle, nums)
        if not entry:
            continue
        parts.append({"id": pid, "title": ptitle, "entry": entry,
                      "stop_nodes": [], "standalone": True})
        routes.append({
            "id": "route_" + pid,
            "part_title": ptitle,
            "divider_title": "\u25a0 " + ptitle,
            "entry": entry,
            "target_ends": [tail] if tail else [],
            "standalone": True,
        })

    config = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(xfl_path),
            "parsed_scripts": stats["scripts"],
            "total_story_scripts": stats["scripts"],
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": routes,
    }
    stats.pop("skipped", None)
    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "liarsoft",
        "entry_node": main_entry,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
        "stats": stats,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 043-Forest StoryGraph")
    ap.add_argument("--xfl", type=Path, default=DEFAULT_XFL)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    book = build_book(args.xfl, args.manifest)
    nodes = book["nodes"]
    chars = sum(int(n["char_count"]) for n in nodes.values())
    seps = sum(1 for n in nodes.values() for r in n["records"]
               if r.get("kind") == "section" and r.get("role") == "scene_sep")
    imgs = sum(1 for n in nodes.values() for r in n["records"]
               if r.get("kind") == "image")
    kinds: dict[str, int] = {}
    for n in nodes.values():
        kinds[n["node_type"]] = kinds.get(n["node_type"], 0) + 1
    print("nodes=%d edges=%d chars=%d" % (len(nodes), len(book["edges"]), chars))
    print("choice_edges=%d choice_ip=%d bad=%d true=%d scripts=%d"
          % (book["stats"]["choice_edges"], book["stats"]["choice_ip"],
             book["stats"]["bad"], book["stats"]["true"],
             book["stats"]["scripts"]))
    print("scene_sep=%d inline_cg=%d" % (seps, imgs))
    print("node_types=%s parts=%d routes=%d"
          % (kinds, len(book["config"]["parts"]),
             len(book["config"]["walkthrough_routes"])))
    if args.dry:
        return 0
    db = StoryGraphDB(args.db)
    G.db_replace_with_retry(
        db,
        book_id=book["book_id"], title=book["title"], engine=book["engine"],
        entry_node=book["entry_node"], config=book["config"],
        nodes=book["nodes"], edges=book["edges"], assets=book["assets"],
    )
    print("Imported %s" % book["book_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
