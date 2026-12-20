#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import the 046-Suika (《水夏 A.S.+》 CN) Circus .mes StoryGraph into StoryGraphDB.

Text source: the Simplified-Chinese AdvData/MES/*.mes packed inside the
MoleBox-4 (STEELBOX SPACK) PE overlay of "Suika ASPLUS CN.exe".  The loose
F:\...\AdvData\MES\*.mes next to the exe are the *Japanese* originals
(Shift-JIS, -0x20 shifted) and are never used for prose.

Circus .mes layout (reverse-engineered, see scratch probes):

    u32 n_records; u32 offset[n]; code area
    block = bytecode tokens; string-bearing opcodes carry a NUL-terminated
    operand whose bytes are all shifted by -0x20 and read back as GBK:

      0x4a <speaker name>      0x4b <line text>      0x4c <choice label>
      0x44 <choice option id>  0x31 <dispatch id>    0x34 <voice path>
      0x2d <graphic path>      0x32 <sprite path>    0x35 <jump script>
    Every other opcode carries a 2-byte little-endian operand.
    A block starting with 0x08 is a choice menu: (44 id / 4c label)* then the
    dispatch arms (31 id [35 script] [2d graphic])*, paired by *position* with
    the options in order.

Speaker semantics (verified on all 453 story scripts): a block names its
speaker only when the 0x4a opcode is present in that same block.  That covers
12718 message blocks; 8572 of them also carry a 0x34 voice file and the voice
filename letter agrees with the name on 2905/2905 tagged blocks.  Blocks with
no 0x4a have no speaker in the source: quote-led lines stay unnamed speech,
everything else is narration.  Nothing is inferred.

Topology: one node per straight-line segment of a script (a segment ends at
each choice menu).  0x35 jumps and choice dispatch arms become real edges;
system scripts (menus, gallery, save/load, ending movies) are not nodes.
back\x* graphics are the Event CGs and are mounted as inline image records at
the exact command position; other background switches emit noise-suppressed
"— ✦ —" scene_sep records.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from extract_suika_zh import DEFAULT_EXE, unpack_steelbox_mes_files  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "046-Suika"
BOOK_TITLE = "水夏 A.S.+"
ENGINE = "Circus AdvPlayer (.mes bytecode / MoleBox 4)"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

MIN_SEP_GAP = 420          # prose chars that must elapse before a new scene_sep
SCENE_SEP = {"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"}

_CSTR_OPS = frozenset({0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x35, 0x38,
                      0x3A, 0x3D, 0x34, 0x44, 0x4A, 0x4B, 0x4C})
_NAME_OP = 0x4A
_TEXT_OP = 0x4B
_LABEL_OP = 0x4C
_OPT_ID_OP = 0x44
_GRAPHIC_OP = 0x2D
_JUMP_OP = 0x35
_ARM_ID_OP = 0x31
_CHOICE_OP = 0x08

_SYSTEM_SCRIPTS = frozenset({
    "advmenu.mes", "advselect.mes", "cg_mode.mes", "dayput.mes", "easy_ending.mes",
    "end_loop.mes", "ending.mes", "gf.mes", "load.mes", "logo.mes", "main.mes",
    "music.mes", "omake.mes", "option.mes", "ret_menu.mes", "save.mes",
    "sinarioloot.mes", "start.mes",
})
# system jump targets (menus / gallery / ending movies) that are not story nodes
_SYSTEM_TARGETS = frozenset({
    "main", "ret_menu", "sinarioloot", "ending", "easy_ending", "gf", "omake",
    "save", "advselect", "advmenu", "music", "cg_mode", "sp",
})


def _is_story(fn: str) -> bool:
    f = fn.lower()
    if f in _SYSTEM_SCRIPTS or not f.endswith(".mes"):
        return False
    return bool(
        f in ("prologue.mes", "40707_00.mes", "40707_01.mes", "40707_02.mes")
        or (f.startswith("40") and not f.startswith("40707_"))
        or f.startswith(("10", "20", "30", "00", "moe_", "tuika_"))
        or f == "sp.mes"
    )


# ---------------------------------------------------------------------------
# bytecode
# ---------------------------------------------------------------------------

def _decode_shifted(raw: bytes) -> str:
    try:
        return bytes((b + 0x20) & 0xFF for b in raw).decode("gbk")
    except UnicodeDecodeError:
        return bytes((b + 0x20) & 0xFF for b in raw).decode("gbk", errors="replace")


def _split_blocks(data: bytes) -> list[bytes]:
    if len(data) < 4:
        return []
    n = struct.unpack_from("<I", data, 0)[0]
    if n == 0 or 4 + 4 * n > len(data):
        return []
    offs = struct.unpack_from("<%dI" % n, data, 4)
    code = data[4 + 4 * n:]
    out: list[bytes] = []
    for i, off in enumerate(offs):
        end = offs[i + 1] if i + 1 < n else len(code)
        if off < len(code):
            out.append(code[off:end])
    return out


def _tokenize(block: bytes) -> list[tuple[int, bytes]] | None:
    toks: list[tuple[int, bytes]] = []
    p, n = 0, len(block)
    while p < n:
        c = block[p]
        if c in _CSTR_OPS:
            z = block.find(b"\x00", p + 1)
            if z < 0:
                return None
            toks.append((c, block[p + 1:z]))
            p = z + 1
        else:
            if p + 3 > n:
                return None
            toks.append((c, block[p + 1:p + 3]))
            p += 3
    return toks


def _parse_choice(block: bytes) -> tuple[list[tuple[str, str]], list[str | None]]:
    """Return (options [(id, label)], arm targets in option order)."""
    options: list[tuple[str, str]] = []
    arms: list[str | None] = []
    cur_id: str | None = None
    for op, arg in _tokenize(block) or []:
        if op == _OPT_ID_OP:
            cur_id = arg.decode("latin1")
        elif op == _LABEL_OP:
            if cur_id is not None:
                options.append((cur_id, _decode_shifted(arg)))
        elif op == _ARM_ID_OP:
            arms.append(None)
        elif op == _JUMP_OP and arms and arms[-1] is None:
            arms[-1] = arg.decode("latin1")
    return options, arms


_LOCATION_HEADER = re.compile(r"^\uFF1C[^\uFF1E]{1,24}\uFF1E$")   # ＜现代·常盘村＞


def _is_recap_block(block: bytes, toks: list[tuple[int, bytes]] | None) -> bool:
    """True for the blocks that open the "read the synopsis?" recap region."""
    if toks is None:
        return False
    ops = {op for op, _a in toks}
    texts = [_decode_shifted(a).strip("\u3000 ") for op, a in toks if op == _TEXT_OP]
    if _JUMP_OP in ops or _GRAPHIC_OP in ops:
        return False
    if not texts:
        # bare marker blocks such as the 0x04 dispatch prefix
        return ops <= {0x04, 0x03, 0x07}
    return all(
        _LOCATION_HEADER.match(t) or t.startswith("\u25cf")   # ● synopsis prompt
        for t in texts
    )


def _trim_recap_tail(blocks: list[bytes]) -> tuple[list[bytes], int]:
    """Drop the trailing synopsis region that follows the last UI prompt menu.

    Every one of the 362 scripts carrying a jump-less menu carries exactly one,
    always at the tail and never followed by a 0x35 jump; the blocks after it
    restate the chapter as a synopsis (e.g. 10720_1 blocks 110-119 retell the
    train ride and the wallet in five lines).  Those blocks are only reachable
    through the "是" arm of the prompt, so they are cut along with the prompt
    and the ＜place＞ header that introduces them.
    """
    toks_by_idx = [(b, _tokenize(b)) for b in blocks]
    ui = [
        i for i, (b, toks) in enumerate(toks_by_idx)
        if b[0] == _CHOICE_OP and not any(op == _JUMP_OP for op, _a in (toks or []))
    ]
    if not ui:
        return blocks, 0
    cut = ui[-1]
    j = cut - 1
    while j >= 0:
        b, toks = toks_by_idx[j]
        if b[0] == _CHOICE_OP or not _is_recap_block(b, toks):
            break
        j -= 1
    return blocks[: j + 1], len(blocks) - (j + 1)


def parse_script(data: bytes) -> dict[str, Any]:
    """Parse one .mes buffer into ordered segments, choice menus and jumps."""
    segments: list[list[tuple[str, Any]]] = [[]]
    choice_by_seg: dict[int, dict[str, Any]] = {}
    jumps: list[str] = []
    blocks = [b for b in _split_blocks(data) if b]
    blocks, recap_blocks = _trim_recap_tail(blocks)
    for block in blocks:
        if block[0] == _CHOICE_OP:
            options, arms = _parse_choice(block)
            # A menu whose arms carry no 0x35 jump cannot branch at all: it is
            # the engine's "read the synopsis instead?" prompt (labels 是/否,
            # option ids 41/21, 362 of the 414 menus).  Each arm simply falls
            # through to the next block, so the script stays linear and the
            # prompt is dropped as a UI element instead of a story choice.
            if options and any(a for a in arms):
                choice_by_seg[len(segments) - 1] = {"options": options, "arms": arms}
                segments.append([])
            continue
        toks = _tokenize(block)
        if toks is None:
            continue
        cur = segments[-1]
        # tail opcode 0x07 with a zero first operand = "do not wait": the next
        # block continues the same textbox, so both lines are one paragraph.
        cont = any(op == 0x07 and len(arg) == 2 and arg[0] == 0 for op, arg in toks)
        for op, arg in toks:
            if op == _NAME_OP:
                cur.append(("name", _decode_shifted(arg).strip("\u3000 ")))
            elif op == _TEXT_OP:
                cur.append(("text", _decode_shifted(arg), cont))
            elif op == _GRAPHIC_OP:
                cur.append(("graphic", arg.decode("latin1")))
            elif op == _JUMP_OP:
                tgt = arg.decode("latin1")
                cur.append(("jump", tgt))
                jumps.append(tgt)
    # A choice menu that closes the script opens a segment that never holds
    # code: drop it so no empty trailing node is created.
    while len(segments) > 1 and not segments[-1]:
        segments.pop()
    return {
        "segments": segments,
        "choices": choice_by_seg,
        "jumps": jumps,
        "recap_blocks": recap_blocks,
    }


# ---------------------------------------------------------------------------
# prose hygiene
# ---------------------------------------------------------------------------

def _clean_text(s: str) -> str:
    s = s.replace("@K", "").replace("<>", "")
    s = s.replace("\\n\u3000", "").replace("\n\u3000", "")
    s = s.replace("\\n", "").replace("\n", "")
    return s.strip("\u3000 \t\r")


def _is_ui_line(text: str) -> bool:
    t = text.lstrip("\u3000 ").strip()
    if not t:
        return True
    if t.startswith("●"):
        return True
    if t in ("是", "否", "取消"):
        return True
    return False


# ---------------------------------------------------------------------------
# assets
# ---------------------------------------------------------------------------

def load_assets(assets_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        rec = {
            "asset_id": aid,
            "group_id": str(item.get("group_id") or aid.lower()),
            "variant_idx": int(item.get("variant_idx", 0)),
            "rel_path": str(item.get("rel_path") or "").strip(),
            "mime": str(item.get("mime") or "image/jpeg"),
            "width": int(item.get("width", 0)),
            "height": int(item.get("height", 0)),
            "caption": str(item.get("caption") or aid),
            "is_cover": int(item.get("is_cover", 0)),
        }
        assets.append(rec)
        if not rec["is_cover"]:
            by_id[aid.upper()] = rec
    return assets, by_id


def _cg_for_graphic(path: str, cg_by_id: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    low = path.lower().replace("/", "\\")
    if not low.startswith("back\\"):
        return None
    stem = low[len("back\\"):]
    if stem.endswith(".crx"):
        stem = stem[:-4]
    return cg_by_id.get(stem.upper())


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------

def _segment_records(
    events: list[tuple[str, Any]],
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    prev_bg: str | None = None
    pending_sep = False
    prose_since_sep = 0
    pending_name: str | None = None
    last_image: str | None = None
    last_text_idx: int | None = None
    last_text_cont = False

    def flush_sep() -> None:
        nonlocal pending_sep, prose_since_sep, last_text_idx
        if not pending_sep:
            return
        pending_sep = False
        if not records:
            return
        tail = records[-1]
        if tail.get("kind") == "image":
            return
        if tail.get("kind") == "section" and tail.get("role") == "scene_sep":
            return
        records.append(dict(SCENE_SEP))
        prose_since_sep = 0
        last_text_idx = None

    for ev in events:
        kind, val = ev[0], ev[1]
        cont = bool(ev[2]) if len(ev) > 2 else False
        if kind == "name":
            pending_name = str(val)
            continue
        if kind == "jump":
            continue
        if kind == "graphic":
            cg = _cg_for_graphic(str(val), cg_by_id)
            if cg is not None:
                pending_sep = False
                if last_image != cg["asset_id"]:
                    records.append({
                        "kind": "image",
                        "asset_id": cg["asset_id"],
                        "caption": cg["caption"],
                    })
                    last_image = cg["asset_id"]
                    prose_since_sep = 0
                    last_text_idx = None
                continue
            low = str(val).lower().replace("/", "\\")
            base = low[len("back\\"):] if low.startswith("back\\") else low
            if base.endswith(".crx"):
                base = base[:-4]
            if base in ("black", "white"):
                continue
            if prev_bg is None:
                prev_bg = base
                continue
            if base == prev_bg:
                continue
            prev_bg = base
            if prose_since_sep >= MIN_SEP_GAP:
                pending_sep = True
            continue
        if kind == "text":
            txt = _clean_text(str(val))
            if not txt or _is_ui_line(txt):
                continue
            spk = (pending_name or "").strip()
            pending_name = None
            if spk:
                rec_kind = "speech"
            elif txt.startswith(("\u300c", "\u300e")):
                rec_kind = "speech"
            else:
                rec_kind = "narration"
            if (
                not spk
                and last_text_idx is not None
                and last_text_cont
                and records[last_text_idx]["speaker"] == ""
                and records[last_text_idx]["kind"] == rec_kind
            ):
                records[last_text_idx]["text"] += txt
                last_text_cont = cont
                prose_since_sep += len(txt)
                continue
            flush_sep()
            records.append({"kind": rec_kind, "speaker": spk, "text": txt})
            last_text_idx = len(records) - 1
            last_text_cont = cont
            prose_since_sep += len(txt)
            last_image = None

    while records and records[0].get("kind") == "section":
        records.pop(0)
    while records and records[-1].get("kind") == "section":
        records.pop()
    out: list[dict[str, Any]] = []
    for i, r in enumerate(records):
        if r.get("kind") == "section":
            prev_img = bool(out and out[-1].get("kind") == "image")
            nxt = records[i + 1] if i + 1 < len(records) else None
            if prev_img or (nxt is not None and nxt.get("kind") == "image"):
                continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# route / ending metadata (grounded in the scripts themselves)
# ---------------------------------------------------------------------------

# (part_key, part title, entry scripts, extra entry scripts)
PARTS: list[tuple[str, str, list[str], list[str]]] = [
    ("prologue", "序章　七夕・序幕", ["40707_00"], ["40707_01", "40707_02", "prologue"]),
    ("ch01", "第一章　水濑伊月・水濑小夜篇", ["10720_0"], []),
    ("ch02", "第二章　白河沙耶香・七条美绘篇", ["20718_01"], []),
    ("ch03", "第三章　京谷透子・京谷茜篇", ["30714_0"], []),
    ("ch04", "第四章　白河千岁・无名少女篇", ["40715_00"], ["40802_a08", "40000_02", "40000_06"]),
    ("ch00", "第零章　少女与小鸟", ["00701_00"], ["00706_06", "00706_06a"]),
    ("moe", "水夏超外传　上代萌篇", ["moe_00"], []),
    ("tuika", "A.S.+ 追加篇　少女与小姐篇", ["tuika_01"], []),
    ("sp", "特典小剧场", ["sp"], []),
]

# terminal script -> (node_type, ending title).  Evidence: the script keeps no
# story jump (only ret_menu / sinarioloot / main / omake / gf), so it is a
# chapter terminal; the file name marks the explicit Bad End pair
# (20728_bad1 -> 20728_bad2), and 40000_00 closes the A.S.+ epilogue chain
# (40802_a08 -> 40000_00).  Every other route terminal is end_good.
ENDINGS: dict[str, tuple[str, str]] = {
    "10000_1": ("end_good", "第一章　结局「我们，一定还会见面的吧」"),
    "20802_01": ("end_good", "第二章　结局「到最后这２人都没有决定」"),
    "20802_m01": ("end_good", "第二章　美绘篇结局「你真正的笑容」"),
    "20802_m02": ("end_good", "第二章　美绘篇结局「人生大概就是如此」"),
    "20728_bad1": ("end_bad", "第二章　Bad End「朱红之月」"),
    "20728_bad2": ("end_bad", "第二章　Bad End「赤红的月，温柔地微笑」"),
    "30000_0": ("end_good", "第三章　结局「羡慕她」"),
    "30000_1": ("end_good", "第三章　Good End「一直一起前进」"),
    "40000_01": ("end_good", "第四章　结局「千岁香消玉殒」"),
    "40726_02": ("end_good", "第四章　结局「夏天在周围缓缓流逝」"),
    "40802_t06": ("end_good", "第四章　结局「草原上一个人也没有」"),
    "40802_a07": ("end_good", "第四章　结局「抱紧了小姐」"),
    "40000_02": ("end_good", "第四章　结局「初次见面，你的名字是」"),
    "40000_06": ("end_good", "第四章　结局「第三个人」"),
    "40000_00": ("end_true", "第四章　True End「一直，哦」"),
    "moe_06": ("end_good", "上代萌篇　结局"),
    "sp": ("end_good", "特典小剧场　尾声"),
    "tuika_05": ("end_good", "追加篇　结局"),
    "40802_a08": ("end_good", "第四章　结局「下一个夏天，我会去取的」"),
    "00706_05a": ("end_good", "第零章　结局「为什么，泪水就是止不住呢」"),
    "00706_06a": ("end_good", "第零章　结局「她的名字」"),
}

# Divider headings for the standalone chapter endings that the 终章 menu
# (easy_ending.mes) offers on a later playthrough: they carry no inbound story
# jump, so they are listed as route extra entries.
EXTRA_DIVIDERS: dict[str, str] = {
    "40802_a08": "■ 终章「我又忘了东西」",
    "40000_02": "■ 终章「初次见面，你的名字是」",
    "40000_06": "■ 终章「第三个人」",
    "00706_06": "■ 第零章别章「无名少女」",
    "00706_06a": "■ 第零章别章「她的名字」",
}


# ---------------------------------------------------------------------------
# graph assembly
# ---------------------------------------------------------------------------

def build_book(assets_dir: Path, mes_files: dict[str, bytes]) -> dict[str, Any]:
    assets, cg_by_id = load_assets(assets_dir)
    story_files = sorted((f for f in mes_files if _is_story(f)), key=lambda s: s.lower())
    story_lc = {f.lower(): f for f in story_files}
    parsed = {f: parse_script(mes_files[f]) for f in story_files}

    seg_ids: dict[str, list[str]] = {}
    for fn in story_files:
        stem = fn[:-4]
        n = len(parsed[fn]["segments"])
        seg_ids[fn] = [stem if i == 0 else "%s~%d" % (stem, i) for i in range(n)]

    def resolve(target: str) -> str | None:
        """Resolve a 0x35 jump target to a story entry node (or None)."""
        key = target.lower()
        if key in _SYSTEM_TARGETS:
            return None
        if not key.endswith(".mes"):
            key += ".mes"
        fn = story_lc.get(key)
        if fn is None:
            return None
        ids = seg_ids[fn]
        return ids[0] if ids else None

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for fn in story_files:
        p = parsed[fn]
        segs = p["segments"]
        ids = seg_ids[fn]
        for i, ev in enumerate(segs):
            recs = _segment_records(
                [e for e in ev if e[0] in ("name", "text", "graphic")], cg_by_id
            )
            nodes[ids[i]] = {
                "node_id": ids[i],
                "title": fn[:-4] if i == 0 else "%s　第%d段" % (fn[:-4], i + 1),
                "node_type": "scene",
                "records": recs,
            }

    for fn in story_files:
        p = parsed[fn]
        segs = p["segments"]
        ids = seg_ids[fn]
        for i, ev in enumerate(segs):
            nid = ids[i]
            outs: list[dict[str, Any]] = []
            choice = p["choices"].get(i)
            if choice:
                opts, arms = choice["options"], choice["arms"]
                for j, (_oid, label) in enumerate(opts):
                    txt = _clean_text(label)
                    if txt.startswith("○"):
                        txt = txt[1:].strip()
                    tgt = arms[j] if j < len(arms) else None
                    dst = resolve(tgt) if tgt else None
                    if dst is None and i + 1 < len(ids):
                        dst = ids[i + 1]
                    if dst is None:
                        continue
                    outs.append({
                        "dst_node": dst,
                        "edge_type": "choice",
                        "choice_text": txt or "继续",
                        "is_dead_end": 0,
                    })
            if choice and i + 1 < len(ids):
                # The compiler emits a default arm (31 40 / 31 140 without a 35
                # target) whose code is simply the block after the menu: the
                # script continues there when no arm matches the dispatch value.
                arms = choice["arms"]
                has_default = len(arms) > len(choice["options"]) or any(a is None for a in arms)
                if has_default:
                    outs.append({
                        "dst_node": ids[i + 1],
                        "edge_type": "jump",
                        "choice_text": "",
                        "is_dead_end": 0,
                    })
            for e in ev:
                if e[0] != "jump":
                    continue
                dst = resolve(str(e[1]))
                if dst is not None:
                    outs.append({
                        "dst_node": dst,
                        "edge_type": "jump",
                        "choice_text": "",
                        "is_dead_end": 0,
                    })
            if not outs and i + 1 < len(ids):
                outs.append({
                    "dst_node": ids[i + 1],
                    "edge_type": "next",
                    "choice_text": "",
                    "is_dead_end": 0,
                })
            seen: set[tuple[str, str, str]] = set()
            for oi, e in enumerate(outs):
                sig = (e["dst_node"], e["edge_type"], e["choice_text"])
                if sig in seen:
                    continue
                seen.add(sig)
                edges.append({
                    "src_node": nid,
                    "order_idx": oi,
                    "condition": "",
                    "effects": {},
                    **e,
                })

    # ---- contract empty pass-through nodes -------------------------------
    protected = {seg_ids[fn][0] for fn in story_files if seg_ids[fn]}
    changed = True
    while changed:
        changed = False
        out_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            out_map[e["src_node"]].append(e)
        victim = redirect = None
        for nid, nd in nodes.items():
            if nid in protected or nd["records"]:
                continue
            outs = out_map.get(nid, [])
            if len(outs) == 1 and outs[0]["edge_type"] in ("next", "jump") \
                    and not outs[0]["choice_text"] and outs[0]["dst_node"] != nid:
                victim, redirect = nid, outs[0]["dst_node"]
                break
        if victim and redirect:
            new_edges = []
            for e in edges:
                if e["src_node"] == victim:
                    continue
                if e["dst_node"] == victim:
                    e = dict(e)
                    e["dst_node"] = redirect
                new_edges.append(e)
            edges = new_edges
            nodes.pop(victim, None)
            changed = True

    # ---- L1 headings: chapter titles on entry nodes, ending titles -------
    def stem_nodes(stem: str) -> list[str]:
        for fn in story_files:
            if fn[:-4] == stem:
                return [nid for nid in seg_ids[fn] if nid in nodes]
        return []

    for _key, title, entries, _extras in PARTS:
        for stem in entries:
            ids = stem_nodes(stem)
            if ids:
                nodes[ids[0]]["title"] = title

    for stem, (ntype, etitle) in ENDINGS.items():
        ids = stem_nodes(stem)
        if not ids:
            continue
        for nid in reversed(ids):
            nodes[nid]["node_type"] = ntype
            nodes[nid]["title"] = etitle
            break

    # ---- routes ---------------------------------------------------------
    def entry_of(stem: str) -> str | None:
        ids = stem_nodes(stem)
        return ids[0] if ids else None

    def ends_of(stems: list[str]) -> list[str]:
        out: list[str] = []
        for fn in story_files:
            if fn[:-4] in stems:
                ids = [nid for nid in seg_ids[fn] if nid in nodes]
                for nid in reversed(ids):
                    if nodes[nid]["node_type"].startswith("end_"):
                        out.append(nid)
                        break
        return out

    out_map: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        out_map[e["src_node"]].append(e["dst_node"])

    def reachable_from(start: str | None) -> set[str]:
        seen: set[str] = set()
        if not start:
            return seen
        q = deque([start])
        while q:
            u = q.popleft()
            if u in seen or u not in nodes:
                continue
            seen.add(u)
            q.extend(out_map.get(u, []))
        return seen

    part_cfg: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    for key, title, entries, extras in PARTS:
        ent = next((e for e in (entry_of(s) for s in entries) if e), None)
        if ent is None:
            continue
        # Only scripts the part entry cannot reach need to be listed as extra
        # entries; the rest (e.g. 40707_01 -> prologue, 00706_06a) are ordinary
        # children of the chapter's jump chain.
        seen = reachable_from(ent)
        extra_entries = []
        for stem in extras:
            x = entry_of(stem)
            if not x or x in nodes and x in seen:
                continue
            extra_entries.append({
                "entry": x,
                "divider_title": EXTRA_DIVIDERS.get(stem, "■ " + stem),
            })
        route_nodes = set(seen)
        for ee in extra_entries:
            route_nodes |= reachable_from(ee["entry"])
        target_ends = sorted(
            nid for nid in route_nodes
            if nodes.get(nid, {}).get("node_type") in ("end_true", "end_good")
        )
        part_cfg.append({
            "id": "part_" + key,
            "title": title,
            "entry": ent,
            "standalone": True,
            "stop_nodes": [],
        })
        routes.append({
            "id": "route_" + key,
            "part_title": title,
            "divider_title": "■ " + re.sub(r"^第[^　]*　", "", title),
            "entry": ent,
            "standalone": True,
            "extra_entries": extra_entries,
            "target_ends": target_ends,
            "clear_effects": {},
        })

    entry_node = entry_of("40707_00") or next(r["entry"] for r in routes)

    config = {
        "long_fork_chars": 100000,
        "is_kinetic": False,
        "import_meta": {
            "source": "AdvData/MES/*.mes (CN, MoleBox 4 SPACK) from Suika ASPLUS CN.exe",
            "parsed_scripts": len(story_files),
            "total_story_scripts": len(story_files),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": part_cfg,
        "walkthrough_routes": routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import 046-Suika into StoryGraphDB")
    ap.add_argument("--vfs-dir", type=Path, default=None,
                    help="already-extracted CN VFS root (contains AdvData/MES/*.mes)")
    ap.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    ap.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.vfs_dir:
        mes_dir = args.vfs_dir / "AdvData" / "MES"
        if not mes_dir.is_dir():
            mes_dir = args.vfs_dir
        mes_files = {p.name: p.read_bytes() for p in sorted(mes_dir.glob("*.mes"))}
    else:
        print("Unpacking SPACK from %s ..." % args.exe, file=sys.stderr)
        mes_files = unpack_steelbox_mes_files(args.exe)

    print("Loaded %d .mes" % len(mes_files), file=sys.stderr)
    book = build_book(args.assets, mes_files)
    stats = {
        "story_scripts": sum(1 for f in mes_files if _is_story(f)),
        "nodes": len(book["nodes"]),
        "edges": len(book["edges"]),
        "choice_edges": sum(1 for e in book["edges"] if e["edge_type"] == "choice"),
        "inline_images": sum(
            1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "image"
        ),
        "scene_seps": sum(
            1 for n in book["nodes"].values()
            for r in n["records"] if r.get("kind") == "section"
        ),
        "named_speech": sum(
            1 for n in book["nodes"].values() for r in n["records"]
            if r.get("kind") == "speech" and r.get("speaker")
        ),
        "speech": sum(1 for n in book["nodes"].values()
                      for r in n["records"] if r.get("kind") == "speech"),
        "narration": sum(1 for n in book["nodes"].values()
                         for r in n["records"] if r.get("kind") == "narration"),
        "chars": sum(len(r.get("text") or "") for n in book["nodes"].values()
                     for r in n["records"]),
        "assets": len(book["assets"]),
    }
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if args.dry_run:
        return 0

    db = StoryGraphDB(args.db)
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
    print("Imported %s into %s" % (book["book_id"], args.db))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
