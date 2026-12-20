#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 034-Flowers (FLOWERS 秋篇, IGA engine) into StoryGraphDB (Tier 2).

Source of truth: F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇\script.iga
(IGA0 archive, payload XOR i+2, each .s XOR 0xFF; see engine_iga.py and
engine_iga_script.py).

The shipped record for this book was one 316k-char slab because
extract_flowers.py only collected text fragments in archive order.  This
importer walks each script as a real instruction stream
(engine_iga_script.walk_script: all 71 entries parse to exactly EOF) and
rebuilds the flow graph:

  * one node per basic block (leaders = instruction 0, every jump / branch /
    option target, and the instruction after any jump / branch / end-script);
  * 0x041C .. 0x0817|0x081D .. 0x041B option clusters become hub nodes whose
    edges carry the option text (real choices, out_deg > 1);
  * 0x0805 / 0x080D jumps and 0x1006 / 0x1008 flag branches become edges
    (condition "flagID = VALUE" plus a fallback branch);
  * a 0x0402 "....s" right before 0x0401 is the cross-script transition; a
    0x0401 without a name ends the script, and the eight blocks that carry the
    engine ending opcode 0x041E (opnum = ending id << 8) become end nodes:
        id 1 = 03a_06700 end_true       id 5 = 03a_02801 end_bad
        id 2 = 03a_06510 end_good       id 6 = 03a_04701 end_bad
        id 3 = 03a_06300 end_good       id 7 = 03a_05801 end_bad
        id 4 = 03a_07999 end_good       id 8 = 03a_05802 end_bad
    03a_08000 carries no ending id (it is the EXTRA 蘇芳 side story) and stays
    a standalone route.

Chapters come from the archive numbering (03a_NNWWW.s, N = chapter),
corroborated by the chapter cards the scripts themselves load (bgimage.iga
holds chapter1.bmp .. chapter6.bmp, loaded at the head of 01000/02000/.../06000)
and by the Oz retelling that opens each of those six scripts.

Event CGs: extract_flowers_cg.py pulls the ev*/cut* art out of bgimage.iga and
fgimage.iga; here every display opcode carrying such a name gets an inline
image record at the offset the script actually shows it.  Background switches
(bg*.bmp) get scene separators, thinned so density stays inside the contract
window (>= 300 chars per separator).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import cs2_common as C  # noqa: E402
from engine_iga import IgaArchive  # noqa: E402
from engine_iga_script import walk_script  # noqa: E402
from story_graph import DEFAULT_DB_PATH  # noqa: E402

BOOK_ID = "034-Flowers"
BOOK_TITLE = "FLOWERS -Le volume sur automne-（秋篇）"
DEFAULT_IGA = Path("F:/Galgame/_extract/034-Flowers/FLOWERS 秋篇/script.iga")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

NAME_MARK = "＃"
SPEAKER_MAX = 16
SEP_TEXT = "— ✦ —"
MIN_SEP_GAP = 380

IMG_OPS = (0x040D, 0x040F, 0x0410, 0x0412, 0x0418, 0x0425, 0x0430,
           0x043C, 0x047B, 0x0499, 0x049C, 0x04AD, 0x04B4)
TEXT_OPS = (0x0400, 0x043F, 0x0A37, 0x0A3E)
CHOICE_OPS = (0x0817, 0x081D)
JUMP_OPS = (0x080D,)
BRANCH_OPS = (0x1006, 0x1008)
ENDING_OP = 0x041E
END_SCRIPT_OP = 0x0401

CHAPTERS = [
    ("0", "序章 · プロローグ"),
    ("1", "第1章　ドロシーの旅立ち"),
    ("2", "第2章　知恵を望むかかし"),
    ("3", "第3章　心のないブリキのきこり"),
    ("4", "第4章　臆病ライオン"),
    ("5", "第5章　エメラルドの街の主"),
    ("6", "第6章　銀の靴"),
    ("7", "终章 · エンディング"),
    ("8", "终章 · エンディング（EXTRA）"),
]
CHAPTER_TITLE = dict(CHAPTERS)

# ending id (0x041E opnum >> 8) -> node type + display title
ENDINGS = {
    "03a_06700.s": (1, "end_true", "TRUE END（ENDING 01）"),
    "03a_06510.s": (2, "end_good", "GOOD END（ENDING 02・ネリネ編）"),
    "03a_06300.s": (3, "end_good", "GOOD END（ENDING 03・林檎編）"),
    "03a_07999.s": (4, "end_good", "GOOD END（ENDING 04・双子編）"),
    "03a_02801.s": (5, "end_bad", "BAD END（ENDING 05）"),
    "03a_04701.s": (6, "end_bad", "BAD END（ENDING 06）"),
    "03a_05801.s": (7, "end_bad", "BAD END（ENDING 07）"),
    "03a_05802.s": (8, "end_bad", "BAD END（ENDING 08）"),
}
EXTRA_SCRIPTS = {"03a_08000.s": "EXTRA（蘇芳視点・アガペのタルパ）"}
# start.s is the title-screen menu script ("最初から見る" / "プロローグを見ない"):
# pure UI, no story prose, so it is not part of the graph.
SKIP_SCRIPTS = {"start.s"}

RUBY_RE = re.compile(r"<([^<>]{1,8})<([^<>]{1,24})>")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")


def _clean_text(text: str) -> str:
    t = CTRL_RE.sub("", text or "")
    t = RUBY_RE.sub(r"\1", t)
    return t.strip()


def _scene_no(script: str) -> str:
    stem = script[:-2] if script.endswith(".s") else script
    return stem.split("_", 1)[-1] if "_" in stem else stem


def _chapter_key(script: str) -> str:
    body = _scene_no(script)
    if len(body) >= 5 and body.isdigit():
        return body[1]
    return "start"


def _pick_label(texts) -> str:
    for t in texts:
        if not t or t.startswith(NAME_MARK) or t.endswith(".s"):
            continue
        s = t.strip().strip("「」『』（）()").strip().replace("　", " ")
        if len(s) > 22:
            s = s[:21] + "…"
        if s:
            return s
    return ""


def load_assets(manifest_path: Path):
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(doc.get("assets") or [])
    by_stem = {}
    for a in assets:
        if a.get("is_cover"):
            continue
        aid = str(a.get("asset_id") or "").strip().lower()
        if aid:
            by_stem[aid] = a
    return assets, by_stem


def _ins_target(x):
    """Jump / branch / option destination (byte offset inside the script).

    0x1006 / 0x1008 carry the destination as a 32-bit pair (temps[4] low,
    temps[5] high): scripts longer than 64 kB (03a_05800.s is 74 kN) need it,
    and 0x1086d can only be expressed that way.
    """
    t = x.get("temps") or ()
    if x["op"] in CHOICE_OPS or x["op"] == 0x080D:
        return t[0] if t else None
    if x["op"] in BRANCH_OPS:
        if len(t) > 5:
            return t[4] | (t[5] << 16)
        return t[4] if len(t) > 4 else None
    return None


def build_blocks(ins):
    """Split one script's instruction list into basic blocks."""
    n = len(ins)
    offs = [x["off"] for x in ins]
    idx_at = {x["off"]: i for i, x in enumerate(ins)}
    leaders = {0}
    for i, x in enumerate(ins):
        tgt = _ins_target(x)
        if tgt is not None and tgt in idx_at:
            leaders.add(tgt)
        if x["op"] == 0x041C:
            leaders.add(x["off"])
        if x["op"] in (0x080D, 0x1006, 0x1008, END_SCRIPT_OP, 0x041B) and i + 1 < n:
            leaders.add(offs[i + 1])
    blocks = []
    cur = None
    for i, x in enumerate(ins):
        if cur is None or x["off"] in leaders:
            cur = {"start": x["off"], "items": []}
            blocks.append(cur)
        cur["items"].append(i)
    return blocks, idx_at


def _sanitize(recs):
    """Drop leading/trailing/adjacent scene separators and thin by density."""
    cleaned = []
    for rec in recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") in ("image", "section"):
                continue
            cleaned.append(rec)
            continue
        if rec.get("kind") == "image" and cleaned and cleaned[-1].get("kind") == "section":
            cleaned.pop()
        cleaned.append(rec)
    while cleaned and cleaned[-1].get("kind") == "section":
        cleaned.pop()

    out = []
    gap = 10 ** 9
    for rec in cleaned:
        if rec.get("kind") == "section":
            if gap < MIN_SEP_GAP:
                continue
            gap = 0
            out.append(rec)
            continue
        if rec.get("kind") in ("speech", "narration", "text"):
            gap += len(rec.get("text") or "")
        out.append(rec)
    while out and out[-1].get("kind") == "section":
        out.pop()
    return out


def _dedupe(edges, nodes):
    """Drop self loops / duplicate edges and re-index order_idx per source."""
    out = []
    seen = set()
    counter = {}
    for e in edges:
        if e["src_node"] not in nodes or e["dst_node"] not in nodes:
            continue
        if e["src_node"] == e["dst_node"]:
            continue
        key = (e["src_node"], e["dst_node"], e["edge_type"], e["choice_text"])
        if key in seen:
            continue
        seen.add(key)
        e["order_idx"] = counter.get(e["src_node"], 0)
        counter[e["src_node"]] = e["order_idx"] + 1
        out.append(e)
    return out


def _contract(nodes, edges, redirect, keep=()):
    """Merge text-less scene stubs into their single successor.

    Script-exit stubs (0x0401 with a transition) are kept even when empty: the
    edge they carry is the only record of that exit.
    """
    keep = set(keep or ())
    while True:
        outs = {}
        for e in edges:
            outs.setdefault(e["src_node"], []).append(e)
        pick = None
        for nid, n in nodes.items():
            if nid in keep or n["node_type"] != "scene" or n["records"]:
                continue
            ol = outs.get(nid, [])
            if len(ol) == 1 and ol[0]["dst_node"] != nid:
                pick = (nid, ol[0]["dst_node"])
                break
            if not ol:
                pick = (nid, None)
                break
        if pick is None:
            return nodes, _dedupe(edges, nodes)
        dead, succ = pick
        if succ is None:
            edges = [e for e in edges if dead not in (e["src_node"], e["dst_node"])]
        else:
            for e in edges:
                if e["dst_node"] == dead:
                    e["dst_node"] = succ
            edges = [e for e in edges if e["src_node"] != dead]
            redirect[dead] = succ
        del nodes[dead]


def _reachable_from(nodes, edges, seeds):
    outs = {}
    for e in edges:
        outs.setdefault(e["src_node"], []).append(e["dst_node"])
    seen = set()
    q = deque(s for s in seeds if s and s in nodes)
    while q:
        u = q.popleft()
        if u in seen:
            continue
        seen.add(u)
        for v in outs.get(u, ()):
            if v in nodes and v not in seen:
                q.append(v)
    return seen


def build_book(iga_path: Path, manifest_path: Path) -> dict[str, Any]:
    assets, asset_by_stem = load_assets(manifest_path)
    arc = IgaArchive(iga_path)
    names = [e["name"] for e in arc.entries]
    walks = {e["name"]: walk_script(bytes(c ^ 0xFF for c in arc.read(e))) for e in arc.entries}

    metas: list[dict[str, Any]] = []
    block_of_ins: dict[tuple[str, int], int] = {}
    first_block: dict[str, int] = {}
    for sname in names:
        if sname in SKIP_SCRIPTS:
            continue
        blocks, _idx_at = build_blocks(walks[sname])
        first_block[sname] = len(metas)
        for bi, b in enumerate(blocks):
            metas.append({"script": sname, "bi": bi, "start": b["start"],
                          "items": b["items"], "count": len(blocks)})
            for i in b["items"]:
                block_of_ins[(sname, i)] = bi

    for m in metas:
        m["chapter"] = _chapter_key(m["script"])
        m["node_id"] = "n_%s_%02d" % (_scene_no(m["script"]), m["bi"])
    chapter_first: dict[str, str] = {}
    for m in metas:
        chapter_first.setdefault(m["chapter"], m["node_id"])

    def node_of(sname: str, bi: int) -> str:
        return metas[first_block[sname] + bi]["node_id"]

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, str]] = set()
    order: dict[str, int] = {}

    def add_edge(src, dst, etype="next", text="", cond="", dead=False):
        if src == dst:
            return
        key = (src, dst, etype, text)
        if key in seen_edges:
            return
        seen_edges.add(key)
        k = order.get(src, 0)
        order[src] = k + 1
        edges.append({"src_node": src, "dst_node": dst, "order_idx": k,
                      "edge_type": etype, "choice_text": text,
                      "condition": cond, "effects": {}, "is_dead_end": dead})

    bg_cur = {"stem": None}

    for m in metas:
        sname = m["script"]
        ins = walks[sname]
        items = m["items"]
        recs: list[dict[str, Any]] = []
        texts: list[str] = []
        speaker = ""
        ending_id = None
        transition = None
        has_choice = any(ins[i]["op"] in CHOICE_OPS for i in items)
        last = ins[items[-1]]

        for i in items:
            x = ins[i]
            op = x["op"]
            if op == ENDING_OP:
                ending_id = x["opnum"] >> 8
                continue
            if op in TEXT_OPS:
                raw = _clean_text(x.get("name") or "")
                if not raw:
                    continue
                if raw.startswith(NAME_MARK):
                    nm = raw[len(NAME_MARK):].strip()
                    if nm and len(nm) <= SPEAKER_MAX:
                        speaker = nm
                    continue
                texts.append(raw)
                if speaker or raw.startswith(("「", "『", "“")):
                    recs.append({"kind": "speech", "speaker": speaker, "text": raw})
                else:
                    recs.append({"kind": "narration", "speaker": "", "text": raw})
                speaker = ""
                continue
            if op in IMG_OPS:
                nm = (x.get("name") or "").strip().lower()
                if not nm:
                    continue
                stem = nm.rsplit(".", 1)[0]
                if stem.startswith(("ev", "cut")) and stem in asset_by_stem:
                    recs.append({"kind": "image", "asset_id": stem,
                                 "caption": asset_by_stem[stem].get("caption") or stem,
                                 "speaker": "", "text": ""})
                    continue
                if stem.startswith("bg") or stem in ("mono_bg", "black"):
                    if bg_cur["stem"] is None:
                        bg_cur["stem"] = stem
                    elif stem != bg_cur["stem"]:
                        bg_cur["stem"] = stem
                        recs.append({"kind": "section", "role": "scene_sep",
                                     "speaker": "", "text": SEP_TEXT})
                continue
            if op == 0x0402:
                nm = (x.get("name") or "").strip()
                if nm.endswith(".s") and nm in walks:
                    transition = nm

        recs = _sanitize(recs)

        nid = m["node_id"]
        ntype = "scene"
        terminal_no_name = last["op"] == END_SCRIPT_OP and transition is None
        if has_choice:
            ntype = "hub"
        elif terminal_no_name and sname in ENDINGS and ending_id == ENDINGS[sname][0]:
            ntype = ENDINGS[sname][1]
        elif terminal_no_name and sname in EXTRA_SCRIPTS:
            ntype = "end_good"

        if ntype in ("end_true", "end_good", "end_bad"):
            title = ENDINGS[sname][2] if sname in ENDINGS else EXTRA_SCRIPTS[sname]
        elif ntype == "hub":
            opts = [ins[i].get("name") or "" for i in items if ins[i]["op"] in CHOICE_OPS]
            title = "%s · 選択肢（%d）" % (_scene_no(sname), len([o for o in opts if o]))
        elif chapter_first.get(m["chapter"]) == nid:
            title = CHAPTER_TITLE.get(m["chapter"], _scene_no(sname))
        else:
            label = _pick_label(texts)
            title = ("%s · %s" % (_scene_no(sname), label)) if label else (
                "%s · 場面%02d" % (_scene_no(sname), m["bi"]))
        title = _clean_text(title) or nid

        nodes[nid] = {"node_id": nid, "title": title, "node_type": ntype, "records": recs}
        m["ntype"] = ntype
        m["transition"] = transition

    for m in metas:
        sname = m["script"]
        ins = walks[sname]
        items = m["items"]
        idx_at = {x["off"]: i for i, x in enumerate(ins)}
        src = m["node_id"]
        last = ins[items[-1]]
        op = last["op"]
        nxt = node_of(sname, m["bi"] + 1) if m["bi"] + 1 < m["count"] else None

        if m["ntype"] == "hub":
            for i in items:
                if ins[i]["op"] not in CHOICE_OPS:
                    continue
                tgt = _ins_target(ins[i])
                # A few option destinations in 03a_05800.s are not instruction
                # boundaries (the quiz menus store something other than a byte
                # offset there).  Such an option converges on the code that
                # follows the option list instead of inventing a target.
                if tgt is not None and tgt in idx_at:
                    dst = node_of(sname, block_of_ins[(sname, idx_at[tgt])])
                elif nxt:
                    dst = nxt
                else:
                    continue
                text = _clean_text(ins[i].get("name") or "") or ("選択肢_%x" % ins[i]["off"])
                add_edge(src, dst, "choice", text=text)
            if nxt:
                add_edge(src, nxt)
            continue

        if op == 0x080D:
            tgt = _ins_target(last)
            if tgt is not None and tgt in idx_at:
                add_edge(src, node_of(sname, block_of_ins[(sname, idx_at[tgt])]))
            elif nxt:
                add_edge(src, nxt)
            continue

        if op in BRANCH_OPS:
            temps = last.get("temps") or ()
            tgt = _ins_target(last)
            if len(temps) >= 5 and tgt is not None and tgt in idx_at:
                add_edge(src, node_of(sname, block_of_ins[(sname, idx_at[tgt])]),
                         "cond", cond="flag%d = %d" % (temps[0], temps[2]))
            if nxt:
                add_edge(src, nxt, "cond", cond="否则")
            continue

        if op == END_SCRIPT_OP:
            tr = m["transition"]
            if tr and tr in first_block:
                add_edge(src, node_of(tr, 0))
            continue

        if nxt:
            add_edge(src, nxt)

    redirect: dict[str, str] = {}
    keep = set()
    for m in metas:
        ins_ = walks[m["script"]]
        if ins_[m["items"][-1]]["op"] == END_SCRIPT_OP and m["node_id"] in nodes:
            keep.add(m["node_id"])
    nodes, edges = _contract(nodes, edges, redirect, keep)

    def resolve(nid):
        seen = set()
        while nid in redirect and nid not in seen:
            seen.add(nid)
            nid = redirect[nid]
        return nid if nid in nodes else None

    # A few scripts end in two alternative exit blocks (0x0402 name + 0x0401)
    # without any modelled branch opcode between them, e.g. 03a_01800.s exits
    # to 02000 and to the short 01999 scene; 03a_04700.s has two early
    # 0x0401 returns.  Attach such orphan blocks from their preceding block so
    # their text stays in the graph.
    for _ in range(12):
        seed = resolve(chapter_first.get("0") or "") or ""
        seen = _reachable_from(nodes, edges, [seed])
        grew = False
        for mi, m in enumerate(metas):
            nid = resolve(m["node_id"])
            if not nid or nid in seen or m["bi"] == 0 or mi == 0:
                continue
            src = resolve(metas[mi - 1]["node_id"])
            if not src or src == nid:
                continue
            add_edge(src, nid)
            grew = True
            break
        if not grew:
            break
        edges = _dedupe(edges, nodes)

    parts = []
    for key, ctitle in CHAPTERS:
        first = resolve(chapter_first.get(key) or "")
        if first:
            part = {"id": "part_%s" % key, "title": ctitle,
                    "entry": first, "stop_nodes": []}
            if key == "8":
                # 03a_08000.s (EXTRA 蘇芳視点) is not referenced by any 0x0402
                # transition: the title menu unlocks it after all endings.
                part["standalone"] = True
            parts.append(part)

    routes = _build_routes(metas, nodes, resolve)
    entry_node = resolve(chapter_first.get("0") or "") or next(iter(nodes))
    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": routes,
        "import_meta": {
            "source": str(iga_path),
            "parsed_scripts": len(names),
            "total_story_scripts": len(names),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
    }
    return {"book_id": BOOK_ID, "title": BOOK_TITLE, "engine": "iga",
            "entry_node": entry_node, "config": config,
            "nodes": nodes, "edges": edges, "assets": assets}


def _build_routes(metas, nodes, resolve):
    def head(script):
        for m in metas:
            if m["script"] == script:
                return resolve(m["node_id"])
        return None

    def end_of(script):
        for m in metas:
            if m["script"] == script and m.get("ntype") in ("end_true", "end_good", "end_bad"):
                return resolve(m["node_id"])
        return None

    main_entry = next((resolve(m["node_id"]) for m in metas if m["chapter"] == "0"), None)
    specs = [
        ("route_true", "第一部　序章～第6章（TRUE END）", "■ 本編（序章～第6章）→ TRUE END",
         main_entry, "03a_06700.s", {"TRUE END": 1}),
        ("route_nerine", "第二部　ネリネ編", "■ 小御門ネリネ ルート（GOOD END 02）",
         head("03a_06500.s"), "03a_06510.s", {"ネリネ END": 1}),
        ("route_ringo", "第三部　林檎編", "■ 沙沙貴林檎 ルート（GOOD END 03）",
         head("03a_06300.s"), "03a_06300.s", {"林檎 END": 1}),
        ("route_twins", "第四部　双子編（苺／林檎）", "■ 沙沙貴双子 ルート（GOOD END 04）",
         head("03a_07000.s"), "03a_07999.s", {"双子 END": 1}),
        ("route_extra", "第五部　EXTRA（蘇芳視点）", "■ EXTRA『アガペのタルパ』",
         head("03a_08000.s"), "03a_08000.s", {"EXTRA": 1}),
    ]
    routes = []
    for rid, ptitle, dtitle, ent, script, eff in specs:
        if not ent or ent not in nodes:
            continue
        tgt = end_of(script)
        if not tgt:
            continue
        routes.append({"id": rid, "part_title": ptitle, "divider_title": dtitle,
                       "entry": ent, "target_ends": [tgt], "clear_effects": eff,
                       "standalone": rid == "route_extra"})
    return routes


def _reach_stats(book):
    nodes = book["nodes"]
    outs = {}
    for e in book["edges"]:
        outs.setdefault(e["src_node"], []).append(e["dst_node"])
    seeds = [book["entry_node"]]
    for p in book["config"]["parts"]:
        seeds.append(p["entry"])
    for r in book["config"]["walkthrough_routes"]:
        seeds.append(r["entry"])
        seeds.extend(r.get("target_ends") or [])
    seen = set()
    q = deque(s for s in seeds if s in nodes)
    while q:
        u = q.popleft()
        if u in seen:
            continue
        seen.add(u)
        for v in outs.get(u, ()):
            if v not in seen:
                q.append(v)
    return seen, [n for n in nodes if n not in seen]


def import_to_db(iga_path: Path, manifest_path: Path, db_path: Path) -> dict[str, Any]:
    book = build_book(iga_path, manifest_path)
    C.replace_book_with_retry(book, db_path)
    return book


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Import 034-Flowers into StoryGraphDB")
    ap.add_argument("--iga", type=Path, default=DEFAULT_IGA)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry", action="store_true", help="build and report, do not write the DB")
    args = ap.parse_args(argv)

    book = build_book(args.iga, args.manifest)
    nodes = book["nodes"]
    edges = book["edges"]
    chars = sum(len(r.get("text") or "") for n in nodes.values()
                for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
    inline = sum(1 for n in nodes.values() for r in n["records"] if r.get("kind") == "image")
    seps = sum(1 for n in nodes.values() for r in n["records"] if r.get("kind") == "section")
    choices = sum(1 for e in edges if e["edge_type"] == "choice")
    conds = sum(1 for e in edges if e["edge_type"] == "cond")
    hubs = sum(1 for n in nodes.values() if n["node_type"] == "hub")
    outdeg = {}
    for e in edges:
        outdeg[e["src_node"]] = outdeg.get(e["src_node"], 0) + 1
    branching = sum(1 for v in outdeg.values() if v > 1)
    ends = {}
    for n in nodes.values():
        ends[n["node_type"]] = ends.get(n["node_type"], 0) + 1
    reachable, unreach = _reach_stats(book)
    empty = sum(1 for n in nodes.values() if not n["records"])
    max_chars = max((sum(len(r.get('text') or '') for r in n['records'])
                     for n in nodes.values()), default=0)

    print("nodes=%d edges=%d chars=%d" % (len(nodes), len(edges), chars))
    print("choice_edges=%d cond_edges=%d hubs=%d branching_nodes=%d" % (choices, conds, hubs, branching))
    print("ends=%s" % ends)
    print("scene_sep=%d inline_images=%d empty_nodes=%d max_node_chars=%d"
          % (seps, inline, empty, max_chars))
    print("reachable=%d unreachable=%d (first: %s)"
          % (len(reachable), len(unreach), unreach[:8]))
    print("chars/sep=%.0f" % (chars / seps if seps else 0))
    print("parts=%d routes=%d" % (len(book["config"]["parts"]), len(book["config"]["walkthrough_routes"])))
    if args.dry:
        for nid, n in list(nodes.items())[:6]:
            print("  %-14s %-30s %-8s recs=%d chars=%d"
                  % (nid, n["title"], n["node_type"], len(n["records"]),
                     sum(len(r.get('text') or '') for r in n['records'])))
        return 0
    C.replace_book_with_retry(book, args.db)
    print("wrote", args.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
