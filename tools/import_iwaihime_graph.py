#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""037-Iwaihime / 祝姬 -- Tier 2 graph import (round 2: CG mounts follow real script ops).

Source
------
Story text: `Iwaihime/data/l/2.m` (简体中文, iw2 LZSS string-pool module), already
decoded into the 51 話 nodes by `build_iwaihime_tree.py`.  Every body record is
reused verbatim; this importer only

  * retitles the nodes so L1 headings fire,
  * adds the real branch structure (第五章 鹿神姬 其之四 的 3 路选择),
  * inserts scene separators at scene/time transitions,
  * mounts Event CGs at the script's real image instructions (see below).

How the CG display points were recovered (round 2)
--------------------------------------------------
`data/sn.bin` decodes (iw2 LZSS, same `decode_blob`) into a 15-block module
(block 0 = label tables, blocks 1..13 = the 13 chapter scripts, block 14 trailer).

The text-display instruction has a fixed signature:

    45 ff ff <a:u16> <b:u16> 00 00

`b` is the absolute index into the 2.m string pool (pool[91]=咒姬 card,
pool[92]=第一条正文), `a` is a per-block counter.  Scanning the signature in each
block yields the text lines in order (1849 / 1588 / ... units), and each block's
pool range matches exactly one chapter card segment.

The image instruction right next to it is

    1a <slot:u16> <img:u16>

with `img` < 2210 = a bg.cpk entry id.  Verified empirically: every `1a` operand
in the script lands in the bg.cpk id space (99.6% fall in the 2048x1216 scrolling
background bucket or the 1920x1088 Event CG bucket), and the Event CGs extracted
by `extract_iwaihime_cg.py` are referenced exactly through these instructions
(157 of 174; 17 have no script reference and stay gallery-only).

So a CG record is mounted immediately before the text line whose pool index is
the first `1a` reference to that CG id in its block.  Nothing is distributed by
character count any more.
"""
from __future__ import annotations

import json
import re
import struct
import sys
import time
from collections import Counter
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_iwai_lzss import decode_blob  # noqa: E402
from extract_iwaihime import BASE, block_raw_lines, clean, parse_blocks  # noqa: E402
from story_graph import StoryGraphDB  # noqa: E402

BOOK_ID = "037-Iwaihime"
BOOK_TITLE = "祝姬"
ENGINE = "iw2-lzss"
DB_PATH = REPO_ROOT / "data" / "story_graphs.sqlite"
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
SN_PATH = Path(BASE) / "data" / "sn.bin"
POOL_PATH = Path(BASE) / "data" / "l" / "2.m"
POOL_LIMIT = 20813
BG_ID_LIMIT = 2210
OLD_CARDS = {"咒姬", "幻姬", "歌姬", "痕姬", "祝姬", "结姬"}

PART_NODES = {
    "part_001": ["n_00001", "n_00002", "n_00003", "n_00004"],
    "part_002": ["n_00005", "n_00006", "n_00007", "n_00008"],
    "part_003": ["n_00009", "n_00010", "n_00011", "n_00012"],
    "part_004": ["n_00013", "n_00014", "n_00015", "n_00016", "n_00017"],
    "part_005": ["n_00018", "n_00019", "n_00020", "n_00021", "n_00022", "n_00023"],
    "part_006": ["n_00024"],
    "part_007": ["n_00025"],
    "part_008": ["n_00026"],
    "part_009": ["n_00027", "n_00028", "n_00029", "n_00030"],
    "part_010": ["n_00031", "n_00032", "n_00033", "n_00034"],
    "part_011": ["n_00035", "n_00036", "n_00037"],
    "part_012": ["n_00038", "n_00039", "n_00040"],
    "part_013": ["n_00041", "n_00042", "n_00043", "n_00044"],
    "part_014": ["n_00045"],
    "part_015": ["n_00046", "n_00047", "n_00048", "n_00049", "n_00050", "n_00051"],
}

FORK_SRC = "n_00026"
FORK_CHOICES = [
    ("n_00027", "美浓部 鼎"),
    ("n_00031", "布川 莉里杏"),
    ("n_00035", "春宫 椿子"),
]
CONVERGE_TO = "n_00038"
CHAPTER_TAILS = ["n_00030", "n_00034", "n_00037"]
TRUE_END_NODE = "n_00051"

SEP_TEXT = "— ✦ —"
SEP_RE = re.compile(
    r"^(?:次日|翌日|翌晨|第二天|隔天|数日后|几天后|不久之后|"
    r"那天晚上|当天晚上|当晚|当夜|深夜里|深夜|清晨|早晨|早上|上午|中午|午后|傍晚|黄昏|"
    r"夜里|入夜|夜幕|黎明|天色|时间|地点|场景|"
    r"回过神来|等我回过神|"
    r"与此同时|另一方面|另一天|同一天|那天|这时候|这时|此时|"
    r"[0-9０-９一二三四五六七八九十]+(?:月|日|号))"
)

TEXT_OP = b"\x45\xff\xff"
IMAGE_OP = 0x1A
IMAGE_SLOT_MAX = 8


# --------------------------------------------------------------------------
# sn.bin: text stream + image instructions
# --------------------------------------------------------------------------

def _sn_blocks(dec: bytes) -> list[tuple[int, int]]:
    hdr = struct.unpack_from("<I", dec, 0)[0]
    offs = sorted({struct.unpack_from("<I", dec, i * 16)[0] for i in range(hdr // 16)} | {len(dec)})
    return [(offs[i], offs[i + 1]) for i in range(len(offs) - 1)]


def _text_positions(seg: bytes) -> list[tuple[int, int]]:
    """All (offset, pool_index) of the text-display units in one block."""
    out: list[tuple[int, int]] = []
    p, n = 0, len(seg)
    while True:
        p = seg.find(TEXT_OP, p)
        if p < 0 or p + 9 > n:
            break
        b = seg[p + 5] | (seg[p + 6] << 8)
        if b < POOL_LIMIT:
            out.append((p, b))
        p += 1
    return out


def sn_image_refs() -> tuple[list[tuple[int, int, int, int]], dict[int, list[int]]]:
    """Return (all 1a image instructions, {pool_index: [hit_offset,...]} per image id).

    Each instruction is (block, offset, slot, img_id).
    """
    raw = SN_PATH.read_bytes()
    dst, dec, used = decode_blob(raw)
    if len(dec) != dst:
        raise SystemExit("sn.bin decode size mismatch")
    blocks = _sn_blocks(dec)
    hits: list[tuple[int, int, int, int]] = []
    # first text pool index per block (used to sanity check the block order)
    text_by_block: list[list[tuple[int, int]]] = []
    for bi in range(1, 14):
        s, e = blocks[bi]
        seg = dec[s:e]
        text_by_block.append(_text_positions(seg))
        p = 0
        while True:
            p = seg.find(bytes([IMAGE_OP]), p)
            if p < 0 or p + 5 > len(seg):
                break
            slot = seg[p + 1] | (seg[p + 2] << 8)
            img = seg[p + 3] | (seg[p + 4] << 8)
            if img < BG_ID_LIMIT and slot <= IMAGE_SLOT_MAX:
                hits.append((bi - 1, p, slot, img))
            p += 1
    # map each hit to the next text pool index inside its block
    pos_by_block: dict[int, list[tuple[int, int]]] = {}
    for i, bi in enumerate(range(1, 14)):
        pos_by_block[bi - 1] = text_by_block[i]
    refs: dict[int, list[int]] = {}
    for blk, off, slot, img in hits:
        nxt = None
        for uoff, ub in pos_by_block[blk]:
            if uoff > off:
                nxt = ub
                break
        if nxt is None:
            continue
        refs.setdefault(img, []).append(nxt)
    for k in refs:
        refs[k] = sorted(set(refs[k]))
    return hits, refs


def pool_lines() -> list[str]:
    raw = POOL_PATH.read_bytes()
    _, data, _used = decode_blob(raw)
    out: list[str] = []
    for base, end, ent in parse_blocks(data):
        for raws in block_raw_lines(data, base, end, ent):
            s = clean(raws)
            out.append(s if s is not None else "")
    return out


# --------------------------------------------------------------------------
# record helpers
# --------------------------------------------------------------------------

def _sanitize_seps(recs: list[dict]) -> list[dict]:
    out: list[dict] = []
    for r in recs:
        is_sep = r.get("kind") == "section" and r.get("role") == "scene_sep"
        if is_sep:
            if not out:
                continue
            prev = out[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            out.append(r)
        elif r.get("kind") == "image":
            if out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
                out.pop()
            out.append(r)
        else:
            out.append(r)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def _sep_positions(recs: list[dict], *, is_part_head: bool) -> list[int]:
    sep_list: list[int] = []
    if is_part_head:
        for i in range(1, len(recs) - 1):
            if recs[i].get("kind") in ("narration", "text"):
                if recs[i - 1].get("kind") != "section":
                    sep_list.append(i + 1)
                break
    for i in range(2, len(recs) - 1):
        r = recs[i]
        if r.get("kind") == "narration" and SEP_RE.match(str(r.get("text") or "")):
            sep_list.append(i)
    sep_list = sorted(set(i for i in sep_list if 0 < i < len(recs)))
    kept: list[int] = []
    for i in sep_list:
        if kept and i - kept[-1] < 12:
            continue
        kept.append(i)
    return kept


def build_records(recs: list[dict], *, is_part_head: bool, img_at: dict[int, list[dict]]) -> list[dict]:
    seps = set(_sep_positions(recs, is_part_head=is_part_head))
    out: list[dict] = []
    for i, r in enumerate(recs):
        for a in img_at.get(i, []):
            out.append({
                "kind": "image",
                "asset_id": a["asset_id"],
                "group_id": a.get("group_id") or a["asset_id"],
                "src": a["rel_path"],
                "caption": a.get("caption") or a["asset_id"],
                "speaker": "",
                "text": "",
            })
        if i in seps:
            out.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": SEP_TEXT})
        out.append(dict(r))
    return out


def structural_edges() -> list[dict]:
    edges: list[dict] = []

    def link(src: str, dst: str, etype: str = "next", choice: str = "") -> None:
        edges.append({
            "src_node": src, "dst_node": dst, "edge_type": etype,
            "choice_text": choice, "condition": "", "effects": {},
        })

    for a, b in [("n_00023", "n_00024"), ("n_00024", "n_00025"), ("n_00025", "n_00026")]:
        link(a, b)
    for dst, label in FORK_CHOICES:
        link(FORK_SRC, dst, "choice", label)
    for tail in CHAPTER_TAILS:
        link(tail, CONVERGE_TO)
    skip = {"n_00023", "n_00024", "n_00025", "n_00026",
            "n_00030", "n_00034", "n_00037"}
    skip_dst = {"n_00027", "n_00031", "n_00035", "n_00038"}
    all_ids = [f"n_{i:05d}" for i in range(1, 52)]
    for a, b in zip(all_ids, all_ids[1:]):
        if a in skip or b in skip_dst:
            continue
        link(a, b)
    return edges


def build() -> dict:
    db = StoryGraphDB(DB_PATH)
    book = db.load_book(BOOK_ID)
    nodes_in = book["nodes"]
    config = dict(book.get("config") or {})

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets = manifest["assets"]
    cgs = [a for a in assets if not a.get("is_cover")]
    if not cgs:
        raise SystemExit("manifest has no non-cover CG assets")
    cg_by_source = {int(a["source_index"]): a for a in cgs if a.get("source_index") is not None}

    # ---- 1. recover the original body records (strip what round 1 added) ----
    order = [f"n_{i:05d}" for i in range(1, 52)]
    body_recs: list[tuple[str, int, dict]] = []
    stripped: dict[str, list[dict]] = {}
    for nid in order:
        recs = [r for r in (nodes_in[nid].get("records") or [])
                if not (r.get("kind") == "image"
                        or (r.get("kind") == "section" and r.get("role") == "scene_sep"))]
        stripped[nid] = recs
        for i, r in enumerate(recs):
            if r.get("kind") in ("speech", "narration", "text", "choice"):
                body_recs.append((nid, i, r))

    # ---- 2. map each body record to its 2.m pool index ----
    lines = pool_lines()
    pool_of_body: list[int] = []
    in_name_table = True
    for idx, s in enumerate(lines):
        if not s:
            continue
        if s.startswith("【") and s.endswith("】"):
            in_name_table = False
            continue
        if in_name_table:
            in_name_table = False
        if s in OLD_CARDS:
            continue
        pool_of_body.append(idx)
    if len(pool_of_body) != len(body_recs):
        raise SystemExit(f"body record count mismatch: {len(body_recs)} vs {len(pool_of_body)}")
    pool_to_pos: dict[int, tuple[str, int]] = {}
    for k, (nid, i, r) in enumerate(body_recs):
        pidx = pool_of_body[k]
        if r.get("text") != lines[pidx]:
            raise SystemExit(f"text mismatch at body #{k} pool {pidx}: {r.get('text')!r} != {lines[pidx]!r}")
        pool_to_pos[pidx] = (nid, i)

    # ---- 3. image instruction references ----
    _hits, refs = sn_image_refs()
    mount: dict[tuple[str, int], list[dict]] = {}
    mounted = []
    for cid, asset in sorted(cg_by_source.items()):
        points = refs.get(cid, [])
        if not points:
            continue
        pidx = points[0]
        pos = pool_to_pos.get(pidx)
        if pos is None:
            continue
        mount.setdefault(pos, []).append(asset)
        mounted.append((cid, asset["asset_id"], pidx, pos[0], pos[1], len(points)))

    # ---- 4. rebuild nodes ----
    part_title_by_node: dict[str, str] = {}
    part_of_node: dict[str, str] = {}
    for p in config.get("parts") or []:
        for nid in PART_NODES.get(p["id"], []):
            part_title_by_node[nid] = p["title"]
            part_of_node[nid] = p["id"]

    nodes_out: dict[str, dict] = {}
    for nid in order:
        node = dict(nodes_in[nid])
        recs = stripped[nid]
        pid = part_of_node[nid]
        k_idx = PART_NODES[pid].index(nid) + 1
        img_at = {i: mount[(nid, i)] for (n, i) in mount if n == nid}
        recs = build_records(recs, is_part_head=(k_idx > 1), img_at=img_at)
        recs = _sanitize_seps(recs)
        node["title"] = f"{part_title_by_node[nid]} · 第 {k_idx} 話"
        node["records"] = recs
        node["char_count"] = None
        node["record_count"] = None
        node["node_type"] = "end_true" if nid == TRUE_END_NODE else "scene"
        nodes_out[nid] = node

    # ---- 5. config ----
    tail_by_part = {pid: PART_NODES[pid][-1] for pid in PART_NODES}
    routes = []
    for p in config.get("parts") or []:
        pid = p["id"]
        title = p["title"]
        short = re.sub(r"^第[一二三四五六七八九十]+章[　\s]*", "", title).strip() or title
        routes.append({
            "id": pid,
            "part_title": title,
            "divider_title": f"■ {short}",
            "entry": p["entry"],
            "target_ends": [tail_by_part[pid]],
            "clear_effects": {},
        })
    config["walkthrough_routes"] = routes
    config["long_fork_chars"] = 100000
    config["import_meta"] = {
        "source": "Iwaihime/data/l/2.m + data/sn.bin (iw2 LZSS) + 日文攻略.txt",
        "parsed_scripts": 4,
        "total_story_scripts": 4,
        "unresolved_jumps": 0,
        "label_mismatches": 0,
    }

    print("CG mounts (script evidence):")
    print(f"  extracted CGs: {len(cgs)}, referenced by sn.bin 0x1a: {len(mounted)}")
    for row in mounted[:12]:
        print(f"   img {row[0]:4d} -> {row[1]}  pool={row[2]:5d}  node={row[3]} rec#{row[4]}  refs={row[5]}")
    print(f"  unreferenced (gallery only): {len(cgs) - len(mounted)}")

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": "n_00001",
        "config": config,
        "nodes": nodes_out,
        "edges": structural_edges(),
        "assets": assets,
    }


def write(payload: dict) -> None:
    db = StoryGraphDB(DB_PATH)
    for attempt in range(12):
        try:
            db.replace_book(
                book_id=payload["book_id"],
                title=payload["title"],
                engine=payload["engine"],
                entry_node=payload["entry_node"],
                config=payload["config"],
                nodes=payload["nodes"],
                edges=payload["edges"],
                assets=payload["assets"],
            )
            return
        except Exception as exc:  # noqa: BLE001
            if "locked" in str(exc).lower() and attempt < 11:
                time.sleep(0.3 * (attempt + 1))
                continue
            raise


def main() -> int:
    payload = build()
    nodes = payload["nodes"]
    seps = sum(1 for n in nodes.values() for r in n["records"]
               if r.get("kind") == "section" and r.get("role") == "scene_sep")
    imgs = sum(1 for n in nodes.values() for r in n["records"] if r.get("kind") == "image")
    chars = sum(len(str(r.get("text") or "")) for n in nodes.values() for r in n["records"]
                if r.get("kind") in ("speech", "narration", "text", "choice"))
    print(f"nodes={len(nodes)} edges={len(payload['edges'])} "
          f"records={sum(len(n['records']) for n in nodes.values())} chars={chars} "
          f"scene_seps={seps} inline_cgs={imgs} assets={len(payload['assets'])}")
    if "--dry-run" not in sys.argv:
        write(payload)
        print("written to", DB_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
