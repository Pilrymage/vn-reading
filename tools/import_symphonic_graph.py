#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 093-Symphonic Rain (Kogado "Hypatia" / HyPack) into StoryGraphDB.

Source: Script_Cn.pak (HyPack 3.0) -> 185 .kgo SR10 containers, plus Scene.tbl
(the archive's own play-order scene list) and EvCG.pak / EvCG_Cn.pak (the
game's graphic index).

One .kgo (little-endian u32):

    +0x00 "SR10" +0x04 total +0x08 id +0x0C checksum
    +0x10 export-name table (start, size, count)
    +0x20 code segment      (start, size, count)
    +0x30 successor table   (start, size, count)
    +0x40 display pool      (start, size, string count)

Every table is a chain of u16 record_len + payload records; names are ASCII at
the end of the record.

Code segment is a stack machine. 0x0001 carries a u32 immediate (an argument
pushed for the next opcode); every other opcode is 2 bytes with no operand.
Walking the segment with exactly that rule lands byte-exactly on its end for all
185 scripts, which is what pins the encoding down.

Opcode meanings used here (established from operand statistics, not guessed):

* 0x0040 - print the display-pool string whose 1-based index is the pushed
  immediate.  Across the build the printed indices run 1..N in order, matching
  the header's string count, so the display pool IS the reading order (also what
  extract_symphonic relies on).
* 0x0082 - show graphic #N: the pushed immediate is a 1-based index into the
  EvCG graphic table (chr001..chr151 from EvCG.pak plus the CN additions
  chr160..chr215 from EvCG_Cn.pak). 351 of 352 occurrences resolve to a chr*
  entry that exists both in the archive and in manifest.json.
* 0x0048 / 0x0045 / 0x004a / 0x0044 / 0x0049 / 0x0042 / 0x0041 / 0x0065 -
  timings, effect and wait primitives; several take a pushed value (0x0048
  values are all 1..13000, i.e. milliseconds).

Branching is data-driven through the successor table: each script lists the
scenes control may transfer to.  A script whose successors span several heroine
chains is a route fork (a02 -> at01_1 / af01_1 / al01_1 / ax02_1); a script
whose successors are all one chain is followed by the earliest of them in
Scene.tbl order (the engine's own scene list), which is how the four heroine
events converge back onto a03.

Text is never invented: records are the display pool in print order, with
【名字】 blocks used as the speaker for the lines that follow.

Usage: python import_symphonic_graph.py [--dry]
"""
from __future__ import annotations

import collections
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

import extract_symphonic as X  # noqa: E402
from engine_hy_pack import HyPack  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "093-Symphonic Rain"
BOOK_TITLE = "交响乐之雨 Symphonic Rain"
CG_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MANIFEST = CG_DIR / "manifest.json"

NAME_RE = re.compile(rb"[A-Za-z_][A-Za-z0-9_]{1,23}\x00")
CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

CHAIN_LABEL = {"t": "朵鲁妲", "f": "法珞", "l": "黎瑟", "a": "雅琍", "x": "共通"}
CHAPTER_LABEL = {"a": "Ａ章", "b": "Ｂ章", "d": "Ｄ章", "t": "Ｔ章・朵鲁妲编"}
ENDING_LABEL = {
    "grandend": ("end_true", "终章 Grand End"),
    "faend": ("end_good", "法珞线 FA End"),
    "ttaend": ("end_good", "Ｔ章结局Ａ"),
    "taend": ("end_good", "Ｔ章结局Ａ"),
    "tbend": ("end_bad", "Ｔ章结局Ｂ"),
    "ttbend": ("end_bad", "Ｔ章结局Ｂ"),
    "bend": ("end_bad", "Ｂ章结局"),
    "end": ("end_good", "终章"),
    "est": ("end_good", "尾声"),
}


def _chain_records(data: bytes, start: int, size: int) -> list:
    out = []
    pos, end = start, start + size
    while pos + 2 <= end:
        n = int.from_bytes(data[pos:pos + 2], "little")
        if n < 4 or pos + n > end:
            break
        out.append(data[pos:pos + n])
        pos += n
    return out


def _names(data: bytes, start: int, size: int) -> list:
    out = []
    for rec in _chain_records(data, start, size):
        m = NAME_RE.search(rec)
        out.append(m.group()[:-1].decode("latin-1") if m else "")
    return out


def _pool(data: bytes) -> list:
    u = struct.unpack_from("<16I", data, 0)
    pos, end = u[13], u[13] + u[14]
    out = []
    while pos + 2 <= end:
        n = int.from_bytes(data[pos:pos + 2], "little")
        if n < 2 or pos + n > end:
            break
        raw = data[pos + 2:pos + n].rstrip(b"\0")
        out.append(raw.decode("utf-8", "replace"))
        pos += n
    return out


def _code(data: bytes) -> list:
    u = struct.unpack_from("<16I", data, 0)
    start, size = u[7], u[8]
    name_len = int.from_bytes(data[start + 4:start + 6], "little")
    pos = start + 10 + name_len
    end = start + size
    out = []
    pending = None
    while pos + 2 <= end:
        op = int.from_bytes(data[pos:pos + 2], "little")
        pos += 2
        if op == 1:
            pending = int.from_bytes(data[pos:pos + 4], "little")
            pos += 4
            continue
        out.append((op, pending))
        pending = None
    return out


def _clean(raw: str) -> str:
    return CTRL.sub("", raw.replace("\u3000", " ")).strip()


def _records(script, cg_names, by_asset):
    blocks = script["blocks"]
    records = []
    speaker = ""
    shown = 0
    for op, arg in script["code"]:
        if op == 0x40 and arg is not None:
            idx = arg - 1
            if not (0 <= idx < len(blocks)):
                continue
            shown += 1
            body = _clean(blocks[idx])
            if not body:
                continue
            m = X.NAME_LINE.match(body)
            if m:
                speaker = m.group(1).strip()
                continue
            if not (X.CJK.search(body) or X.LETTER.search(body)):
                continue
            if re.fullmatch("[\x00-\x1f]+", body):
                continue
            line_kind = "speech" if (speaker and body.startswith(("「", "『"))) else "narration"
            if not X.strip_quotes(body):
                continue
            sp = speaker if line_kind == "speech" else ""
            if records and records[-1].get("kind") in ("speech", "narration"):
                prev = records[-1]
                same = prev["kind"] == line_kind and prev["speaker"] == sp
                if ((same or not body.startswith(("「", "『", "“")))
                        and (prev["text"][-1] not in X.END_CHARS or X.FRAGMENT.match(body))):
                    prev["text"] += body
                    continue
            records.append({"kind": line_kind, "speaker": sp, "text": body})
        elif op == 0x82 and arg is not None:
            idx = arg - 1
            if not (0 <= idx < len(cg_names)):
                continue
            stem = cg_names[idx].split(".")[0]
            a = by_asset.get(stem.lower())
            if not a:
                continue
            if records and records[-1].get("kind") == "image" and records[-1]["asset_id"] == a["asset_id"]:
                continue
            records.append({"kind": "image", "asset_id": a["asset_id"], "speaker": "",
                            "text": "", "caption": a.get("caption") or "",
                            "src": a.get("rel_path") or ""})
    script["printed"] = shown
    out = []
    for r in records:
        if r["kind"] == "image":
            out.append(r)
            continue
        t = X.strip_quotes(_clean(r["text"]))
        if not t:
            continue
        out.append({"kind": r["kind"],
                    "speaker": _clean(r["speaker"]) if r["kind"] == "speech" else "",
                    "text": t})
    return out


def _chapter(scene: str) -> str:
    s = scene.lower()
    if s in ENDING_LABEL:
        return "end"
    s0 = scene[0].lower() if scene else ""
    s1 = scene[1].lower() if len(scene) > 1 else ""
    if s0 in "abdt" and s1 in "tflax":
        return s0
    if s0 in "abd":
        return s0
    if s0 == "t":
        return "t"
    return "?"


def _chain(scene: str) -> str:
    if scene.lower() in ENDING_LABEL:
        return "end"
    if len(scene) >= 2 and scene[0] in "abdt" and scene[1] in "tflax":
        return scene[1]
    return "x"


def _load():
    pak = HyPack(X.PAK)
    rows = []
    for e in pak.entries:
        if not e.name.lower().endswith(".kgo"):
            continue
        rows.append((int(re.sub(r"\D", "", e.name) or "0"), e.name, pak.read(e)))
    rows.sort()

    scripts = {}
    exports = {}
    for num, name, data in rows:
        u = struct.unpack_from("<16I", data, 0)
        scripts[name] = {
            "num": num,
            "exp": _names(data, u[4], u[5]),
            "suc": _names(data, u[10], u[11]),
            "blocks": _pool(data),
            "code": _code(data),
        }
        for s in scripts[name]["exp"]:
            if not s:
                continue
            rank = (0 if scripts[name]["exp"][0] == s else 1, -len(scripts[name]["blocks"]))
            prev = exports.get(s)
            if prev is None or rank < prev[0]:
                exports[s] = (rank, name)

    for nm, sc in scripts.items():
        res = []
        for s in sc["suc"]:
            tgt = exports[s][1] if s in exports else ""
            if not tgt and "::" in s:
                cand = "scr%s.kgo" % s.split("::")[0].replace("SCR", "")
                tgt = cand if cand in scripts else ""
            if tgt and tgt not in res:
                res.append(tgt)
        sc["next"] = res
        sc["order"] = (sc["num"],)
    return scripts


def _graphics():
    base = Path(X.PAK).parent
    names = []
    for arc in ("EvCG.pak", "EvCG_Cn.pak"):
        p = base / arc
        if not p.is_file():
            continue
        pak = HyPack(p)
        names.extend(e.name for e in pak.entries if e.name.lower().endswith(".png"))
    return names, json.loads(MANIFEST.read_text(encoding="utf-8"))["assets"]


def build():
    scripts = _load()
    cg_names, assets = _graphics()
    by_asset = {a["asset_id"].lower(): a for a in assets}

    with_text = [nm for nm, sc in scripts.items() if sc["blocks"]]
    with_text.sort(key=lambda nm: scripts[nm]["order"])
    for nm in with_text:
        scripts[nm]["records"] = _records(scripts[nm], cg_names, by_asset)

    def groups_of(nm):
        return [t for t in scripts[nm]["next"] if t != nm and scripts[t]["blocks"]]

    node_of = {}
    members = {}
    order_nodes = []
    cur_key = None
    cur_node = None
    for nm in with_text:
        sc = scripts[nm]
        first = sc["exp"][0] if sc["exp"] else ""
        key = (_chapter(first), _chain(first))
        if cur_node is None or key != cur_key:
            cur_node = "n_%03d" % (len(order_nodes) + 1)
            order_nodes.append(cur_node)
            members[cur_node] = []
            cur_key = key
        members[cur_node].append(nm)
        node_of[nm] = cur_node

    split_done = True
    while split_done:
        split_done = False
        for node_id in list(order_nodes):
            mem = members[node_id]
            for i, nm in enumerate(mem[:-1]):
                targets = set(node_of[t] for t in groups_of(nm))
                if targets - {node_id}:
                    tail = mem[i + 1:]
                    members[node_id] = mem[:i + 1]
                    new_id = "n_%03d" % (len(order_nodes) + 1)
                    order_nodes.insert(order_nodes.index(node_id) + 1, new_id)
                    members[new_id] = tail
                    for t in tail:
                        node_of[t] = new_id
                    split_done = True
                    break
            if split_done:
                break

    nodes = {}
    for node_id in order_nodes:
        mem = members[node_id]
        recs = []
        for i, nm in enumerate(mem):
            part = scripts[nm]["records"]
            if i and part and recs and recs[-1]["kind"] != "image":
                recs.append({"kind": "section", "role": "scene_sep",
                             "speaker": "", "text": "— ✦ —"})
            recs.extend(dict(r) for r in part)
        while recs and recs[0].get("role") == "scene_sep":
            recs.pop(0)
        while recs and recs[-1].get("role") == "scene_sep":
            recs.pop()
        cleaned = list(recs)
        changed = True
        while changed:
            changed = False
            for j, r in enumerate(cleaned):
                if r.get("role") != "scene_sep":
                    continue
                prev_img = j > 0 and cleaned[j - 1].get("kind") == "image"
                next_img = j + 1 < len(cleaned) and cleaned[j + 1].get("kind") == "image"
                if prev_img or next_img:
                    del cleaned[j]
                    changed = True
                    break
        mem_first = scripts[mem[0]]["exp"][0] if scripts[mem[0]]["exp"] else mem[0]
        last = mem[-1]
        last_scene = scripts[last]["exp"][0] if scripts[last]["exp"] else ""
        node_type = "scene"
        ending_hit = next((s for s in reversed(scripts[last]["exp"])
                           if s.lower() in ENDING_LABEL), "")
        if ending_hit:
            node_type = ENDING_LABEL[ending_hit.lower()][0]
        ch = _chapter(mem_first)
        chain = _chain(mem_first)
        if ch == "end":
            head_label = ENDING_LABEL.get(mem_first.lower(), ("", "结局"))[1]
        else:
            head_label = CHAPTER_LABEL.get(ch, "附章")
        span = mem_first if mem_first == last_scene else "%s–%s" % (mem_first, last_scene)
        sub = CHAIN_LABEL.get(chain, "")
        title = "%s %s%s" % (head_label, span, ("（%s线）" % sub) if ch != "end" else "")
        recs_out = [{"kind": "pagebreak", "chapter_title": title, "soft": False,
                     "speaker": "", "text": ""}]
        recs_out.extend(cleaned)
        nodes[node_id] = {"node_id": node_id, "title": title,
                          "node_type": node_type, "records": recs_out}

    pos_of = {nid: i for i, nid in enumerate(order_nodes)}
    edges = []
    for i, node_id in enumerate(order_nodes):
        last = members[node_id][-1]
        fwd = []
        for t in groups_of(last):
            tn = node_of.get(t)
            if tn and tn != node_id and pos_of[tn] > i and tn not in fwd:
                fwd.append(tn)
        fwd.sort(key=lambda tn: pos_of[tn])
        # spine: the container order *is* the play order (verified against
        # Scene.tbl by tools/build_symphonic.py), so every node advances to the
        # next one; that also keeps every script reachable.
        spine = order_nodes[i + 1] if i + 1 < len(order_nodes) else None
        fork = [tn for tn in fwd if tn != spine]
        if len(fork) >= 1:
            for k, tn in enumerate(fwd):
                fs = scripts[members[tn][0]]["exp"][0] if scripts[members[tn][0]]["exp"] else tn
                label = CHAIN_LABEL.get(_chain(fs), "")
                edges.append({"src_node": node_id, "dst_node": tn, "order_idx": k,
                              "edge_type": "choice",
                              "choice_text": ("%s线（%s）" % (label, fs)) if label and label != "共通"
                              else fs,
                              "condition": "", "effects": {}})
        if spine is not None:
            edges.append({"src_node": node_id, "dst_node": spine,
                          "order_idx": len(fwd), "edge_type": "next", "choice_text": "",
                          "condition": "", "effects": {}})

    entry = node_of.get(with_text[0]) or order_nodes[0]
    ends = [nid for nid, n in nodes.items() if n["node_type"].startswith("end_")]
    parts = [{"id": "part_main", "title": "正篇・交响乐之雨", "entry": entry}]
    routes = [{"id": "route_main", "part_title": parts[0]["title"],
               "divider_title": "■ 正篇", "entry": entry,
               "target_ends": sorted(ends), "clear_effects": {}}]
    config = {"long_fork_chars": 100000, "parts": parts, "walkthrough_routes": routes}

    stats = {
        "scripts": len(scripts),
        "scripts_with_text": len(with_text),
        "pool_blocks": sum(len(s["blocks"]) for s in scripts.values()),
        "nodes": len(nodes),
        "edges": len(edges),
        "chars": sum(sum(len(r.get("text", "")) for r in n["records"]) for n in nodes.values()),
        "images": sum(1 for n in nodes.values() for r in n["records"] if r["kind"] == "image"),
        "seps": sum(1 for n in nodes.values() for r in n["records"] if r.get("role") == "scene_sep"),
        "print_ops": sum(s.get("printed", 0) for s in scripts.values()),
    }
    return {"book_id": BOOK_ID, "title": BOOK_TITLE,
            "engine": "kogado-hypatia/hypack+cocotte+sr10vm",
            "entry_node": entry, "config": config,
            "nodes": nodes, "edges": edges, "assets": assets, "stats": stats}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    book = build()
    print(json.dumps(book["stats"], ensure_ascii=False, indent=1))
    deg = collections.Counter(e["src_node"] for e in book["edges"])
    print("out_deg>1:", {k: v for k, v in deg.items() if v > 1})
    print("edge types:", dict(collections.Counter(e["edge_type"] for e in book["edges"])))
    print("node types:", dict(collections.Counter(n["node_type"] for n in book["nodes"].values())))
    print("assets:", len(book["assets"]),
          "cover:", sum(1 for a in book["assets"] if a.get("is_cover")))
    for nid, n in list(book["nodes"].items())[:8]:
        print(" ", nid, n["node_type"], n["title"], "recs", len(n["records"]))
    if "--dry" in sys.argv:
        return 0
    db = StoryGraphDB(DEFAULT_DB_PATH)
    db.replace_book(book_id=book["book_id"], title=book["title"], engine=book["engine"],
                    entry_node=book["entry_node"], config=book["config"],
                    nodes=book["nodes"], edges=book["edges"], assets=book["assets"])
    print("written:", BOOK_ID)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
