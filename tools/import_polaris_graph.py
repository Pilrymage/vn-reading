#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 097-Winter Polaris into StoryGraphDB (Tier 2, kinetic).

Verified from the Majiro bytecode of every story script (a01..a10, b01..b08,
epilogue): no jump / switch opcodes exist, so the game is strictly kinetic.
Event CGs (`ev*` / `img*`) are mounted inline at the bg-load syscall
(hash 2766872140) that displays them; other bg loads emit `— ✦ —` scene seps.
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import engine_misc_majiro as mj  # noqa: E402
import extract_polaris as XP  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "097-Winter Polaris"
BOOK_TITLE = "Winter Polaris"
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
BG_HASH = 2766872140
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

MAIN = [(f"a{i:02d}", f"第{i}幕　椿篇") for i in range(1, 10)] + \
       [(f"b{i:02d}", f"第{i}幕　玛丽篇") for i in range(1, 9)] + \
       [("a10", "第10幕　终幕"), ("epilogue", "终章　冬季北极星")]
STAFF = [(s, t) for s, t in XP.PARTS[3][1]]


def parse_script(mjo: bytes, charmap, cg_by_id) -> list[dict[str, Any]]:
    sc = mj.Mjo(mjo); sc.decrypt()
    insns = mj.disassemble(sc.bytecode())
    events: list[tuple] = []
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        if len(buf) >= 2 and XP._is_speaker_line(buf[0], buf[1]):
            sp = buf[0].replace("\u200b", "").strip()
            body = "".join(XP._clean_chunk(x) for x in buf[1:]).strip()
            if body:
                events.append(("text", sp, body))
        else:
            body = "".join(XP._clean_chunk(x) for x in buf).strip()
            if body:
                events.append(("text", "", body))
        buf = []

    for k, ins in enumerate(insns):
        if ins.op == 0x840 and ins.raw:
            buf.append(XP.decode_polaris(ins.raw, charmap))
        elif ins.op == 0x842 and ins.raw in (b"p", b"w"):
            flush()
        elif ins.op == 0x801 and ins.string and k + 1 < len(insns) \
                and insns[k + 1].op == 0x810 and insns[k + 1].hash_ == BG_HASH:
            flush()
            stem = ins.string.strip().lower()
            events.append(("cg" if stem in cg_by_id else "bg", stem))
    flush()

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    pending_sep = False
    since = 0
    for ev in events:
        if ev[0] == "bg":
            if since >= 14 and ev[1] not in ("b","w"):
                pending_sep = True
        elif ev[0] == "cg":
            a = cg_by_id[ev[1]]
            if ev[1] in seen:
                continue
            seen.add(ev[1])
            pending_sep = False
            since = 0
            out.append({"kind": "image", "asset_id": a["asset_id"], "group_id": a["group_id"],
                        "src": a["rel_path"], "caption": ""})
        else:
            _, sp, body = ev
            body = CTRL.sub("", body)
            if pending_sep and out and out[-1].get("kind") != "image" and out[-1].get("role") != "scene_sep":
                out.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
            pending_sep = False
            q = body.startswith(("「", "『")) and body.endswith(("」", "』"))
            out.append({"kind": "speech" if (sp or q) else "narration", "speaker": sp, "text": body})
            since += 1
    while out and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def build() -> dict[str, Any]:
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets = doc["assets"]
    cg_by_id = {a["asset_id"].lower(): a for a in assets if not a.get("is_cover")}
    charmap = XP.extract_charmap_from_dll(XP.GAME_DIR / "Majiro.dll")
    blob = (XP.GAME_DIR / "scenario.arc").read_bytes()
    by_name = {e.name: e for e in mj.read_arc(blob)}
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def group(items, last_type):
        ids = []
        for idx, (stem, title) in enumerate(items):
            e = by_name[f"{stem}.mjo"]
            recs = parse_script(blob[e.offset:e.offset + e.size], charmap, cg_by_id)
            nodes[stem] = {"node_id": stem, "title": title,
                           "node_type": last_type if idx == len(items) - 1 else "scene",
                           "records": recs}
            ids.append(stem)
        for a, b in zip(ids, ids[1:]):
            edges.append({"src_node": a, "dst_node": b, "order_idx": 0, "edge_type": "jump",
                          "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
        return ids

    main = group(MAIN, "end_true")
    staff = group(STAFF, "end_good")
    parts = [
        {"id": "part_main", "title": "第一部　正篇（椿篇・玛丽篇・终章）", "entry": main[0]},
        {"id": "part_staff", "title": "附录　Staff Room（制作后记与声优感言）", "entry": staff[0], "standalone": True},
    ]
    routes = [
        {"id": "part_main", "part_title": parts[0]["title"], "divider_title": "■ 正篇",
         "entry": main[0], "target_ends": [main[-1]], "clear_effects": {}},
        {"id": "part_staff", "part_title": parts[1]["title"], "divider_title": "■ Staff Room",
         "entry": staff[0], "target_ends": [staff[-1]], "standalone": True, "clear_effects": {}},
    ]
    return {"book_id": BOOK_ID, "title": BOOK_TITLE, "engine": "majiro", "entry_node": main[0],
            "config": {"is_kinetic": True, "long_fork_chars": 100000, "parts": parts,
                       "walkthrough_routes": routes},
            "nodes": nodes, "edges": edges, "assets": assets}


def main() -> int:
    p = build()
    db = StoryGraphDB(DEFAULT_DB_PATH)
    import time, sqlite3
    for i in range(8):
        try:
            db.replace_book(book_id=p["book_id"], title=p["title"], engine=p["engine"],
                            entry_node=p["entry_node"], config=p["config"], nodes=p["nodes"],
                            edges=p["edges"], assets=p["assets"])
            break
        except sqlite3.OperationalError:
            time.sleep(2 * (i + 1))
    print(json.dumps(db.get_stats(BOOK_ID), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


