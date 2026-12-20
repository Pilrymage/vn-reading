#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Build the Tier 2 StoryGraph for 080-Kira Kira (KIRA☆KIRA, BGI/Ethornell).

Everything here comes out of the game's own compiled scripts, not from a text
dump:

* data01000.arc holds 217 "DSC FORMAT 1.00" entries; engine_arc_dsc decrypts
  and Huffman-expands them to BurikoCompiledScriptVer1.00 bytecode, which
  engine_arc_bgi_code then parses instruction by instruction (statement split
  on the (0x7F, "name.bss") footer, 0x03 <abs> string pushes, 0x3F argc fn
  builtins, 0x0F0 script transfer, 0x09 select-menu option marker).
* Story order is read from the game's own dispatchers: main / amain / bmain /
  cmain / dmain carry no prose at all, only "push <script> / 0x0F0" transfer
  lists (87 / 34 / 36 / 37 / 9 entries).
* Menus: 17 scripts really open a select menu (push str / 0x09). Every
  option -> target pairing was verified by matching the option string against
  the first message of the candidate target script.
* Event CGs: 0x280 / 0x281 / 0x284 (set background) with an イベント_*
  argument; those bitmaps are decoded out of data02000.arc by
  extract_kirakira_cg.py and embedded at the exact script position where the
  game shows them.
* Scene separators are inserted at real background changes that are not a CG
  display and not a black/white fade, and only once MIN_SEP_GAP characters
  have accumulated.

Usage::

    python tools/import_kirakira_graph.py --dry-run   # report only, no DB write
    python tools/import_kirakira_graph.py             # write data/story_graphs.sqlite
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_arc_bgi_code as CODE  # noqa: E402
import engine_arc_dsc as D  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "080-Kira Kira"
TITLE = "KIRA☆KIRA 煌煌舞台"
ENGINE = "bgi-ethornell"
GAME_DIR = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")
SCRIPT_ARC = GAME_DIR / "data01000.arc"
CG_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

MIN_SEP_GAP = 320
SEP_TEXT = "— ✦ —"
FADE_BG = {"black", "white", ""}

# ---- menu hosts: option targets verified against each target's first message --
MENUS: dict[str, list[str]] = {
    "2010": ["2021", "2022"],
    "2060": ["2071", "2072"],
    "2110": ["2121", "2122"],
    "2130": ["2141", "2142"],
    "3010": ["3021", "3022"],
    "3030": ["3041", "3042", "3043"],
    "3110": ["3121", "3122"],
    "3121": ["3131", "3132"],
    "3122": ["3131", "3132"],
    "3170": ["3181", "3182", "3183"],
    "3190": ["3200", "e020"],
    "3280": ["3291", "3292"],
    "a030": ["a041", "a050"],
    "b050": ["b061", "b062"],
    "b230": ["b241", "b242"],
    "c040": ["c051", "c052"],
    "c130": ["e040", "c140"],
    "a180": ["a410", "a190"],           # 结局分岔（amain 旗标判定）
    "3300": ["a010", "b010", "c010", "e030"],   # 路线分岔（main 旗标判定）
}

A_BRANCH_HOST = "a180"

# ---- terminals (each script ends with its ending movie / 0xF4) ----------------
NODE_TYPES = {
    "a310": "end_true",   # きらり END2 (Movie_end02) -- the documented TRUE end
    "a490": "end_good",   # きらり END1 (Movie_end03)
    "b360": "end_good",   # 石動千絵 END (Movie_end04)
    "c350": "end_good",   # 樺原紗理奈 END (Movie_end01)
    "e030": "end_good",   # ノーマル END (智さん)
    "e020": "end_bad",    # 恩田 END (3190 で「恩田の手を取る」)
    "e040": "end_bad",    # 紗理奈線で「出来ない」を選んだ場合の中断 END
}
ENDS = set(NODE_TYPES)

DISPATCHERS = {"main", "amain", "bmain", "cmain", "dmain"}
NON_STORY_PREFIX = ("live_", "gallery_", "setupfor", "makerlogo")
APPENDIX = ["9020"]              # 回想 copy of the 1080 live scene
SKIP_DUPLICATES = {"e021"}       # byte-identical duplicate of e020 (恩田 END)

# route dispatch at 3300 (main reads flags 100/101/102 == 2; no 0x09 menu there)
ROUTE_TARGETS = {
    "a010": "椎野きらりルートへ（旗標100 = 2）",
    "b010": "石動千絵ルートへ（旗標101 = 2）",
    "c010": "樺原紗理奈ルートへ（旗標102 = 2）",
    "e030": "ノーマルエンドへ（いずれのルート旗標も不成立）",
}
# ending split inside the a-route (amain reads flags 1/2/3/200/204)
A_END_TARGETS = {
    "a410": "きらり END１ へ（a410〜a490 / Movie_end03）",
    "a190": "きらり END２ へ（a190〜a310 / Movie_end02・TRUE）",
}

# Branches that fall through into another branch instead of merging back:
# amain runs `a041` and then `a050` in the same block (the second option jumps
# straight to a050), so the "give up" branch continues into a050.
MERGE_CHAIN = {"a041": "a050"}

# branch hosts whose split is a flag test in the dispatcher, not a 0x09 menu
FLAG_BRANCH: dict[str, dict[str, str]] = {
    "3300": ROUTE_TARGETS,
    "a180": A_END_TARGETS,
}

CHAPTERS = {
    "1010": ("第一部", "共通線 第１章（1010〜1080）", "■ 第 一 部 ・ 共 通 線 第 １ 章"),
    "2010": ("第二部", "共通線 第２章（2010〜2230）", "■ 第 二 部 ・ 共 通 線 第 ２ 章"),
    "3010": ("第三部", "共通線 第３章（3010〜3300）", "■ 第 三 部 ・ 共 通 線 第 ３ 章"),
    "a010": ("第四部", "椎野きらりルート（a010〜a490）", "■ 第 四 部 ・ 椎 野 き ら り ル ー ト"),
    "b010": ("第五部", "石動千絵ルート（b010〜b360）", "■ 第 五 部 ・ 石 動 千 絵 ル ー ト"),
    "c010": ("第六部", "樺原紗理奈ルート（c010〜c350）", "■ 第 六 部 ・ 樺 原 紗 理 奈 ル ー ト"),
    "e030": ("第七部", "ノーマルエンド（e030）", "■ 第 七 部 ・ ノ ー マ ル エ ン ド"),
    "9020": ("第八部", "附録 回想（9020）", "■ 第 八 部 ・ 附 録"),
}

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")


def clean_text(raw: str) -> str:
    """Drop control bytes / U+FFFD, keep the prose itself intact."""
    return _CTRL_RE.sub("", raw or "").strip("\r\n")


def is_speech(text: str) -> bool:
    body = text.lstrip("\u3000 \t")
    return bool(body) and body[0] in "「『"


def load_cg_index() -> dict[str, str]:
    """asset_id (script spelling) -> manifest asset_id, from the CG extractor."""
    path = CG_DIR / "manifest.json"
    if not path.is_file():
        return {}
    man = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for a in man.get("assets") or []:
        if a.get("is_cover"):
            continue
        aid = str(a.get("asset_id") or "")
        if aid:
            out[aid] = aid
    return out


def build(scripts: dict[str, bytes], cg_index: dict[str, str]) -> dict[str, Any]:
    """Return the book dict (nodes/edges/assets/config) for StoryGraphDB."""
    # ---------- 1. story order, straight from the dispatcher call lists ------
    # 23 of the 217 scripts carry no message at all (the 5 dispatchers, the
    # live_* staging shells, gallery/replay helpers): they are pure call
    # bridges, so they get no node and are spliced out of the order lists.
    shells: set[str] = {
        n for n, b in scripts.items()
        if not any(ev["kind"] == "message" for ev in CODE.parse_events(b))
    }

    def expand(names: list[str], depth: int = 0) -> list[str]:
        """Inline shell scripts (0 messages) so their targets keep their real slot.

        `bmain` never lists `b230`: it lists `b225`, a 0-message wrapper whose
        only job is `push "b230" / 0x0F0`. Splicing keeps b230 in the right place.
        """
        out: list[str] = []
        for nm in names:
            if nm in DISPATCHERS or nm in SKIP_DUPLICATES or nm in APPENDIX:
                continue
            if nm.startswith(NON_STORY_PREFIX) or nm not in scripts:
                continue
            if nm in shells:
                if depth < 8:
                    out.extend(expand(CODE.script_calls(scripts[nm]), depth + 1))
                continue
            if nm not in out:
                out.append(nm)
        return out

    def order_of(disp: str) -> list[str]:
        return expand(CODE.script_calls(scripts[disp]))

    orders = {d: order_of(d) for d in ("main", "amain", "bmain", "cmain", "dmain")}
    variants = {t for ts in MENUS.values() for t in ts}
    main_order = orders["main"]

    ch1 = [n for n in main_order if n.isdigit() and 1000 <= int(n) < 2000]
    ch2 = [n for n in main_order if n.isdigit() and 2000 <= int(n) < 3000]
    ch3 = [n for n in main_order if n.isdigit() and 3000 <= int(n) < 4000]
    a_order = orders["amain"]
    if A_BRANCH_HOST in a_order:
        idx = a_order.index(A_BRANCH_HOST)
        a_main_spine, a_end2_spine = a_order[: idx + 1], a_order[idx + 1:]
    else:                                  # defensive: keep the route linear
        a_main_spine, a_end2_spine = a_order, []

    blocks: list[tuple[str, list[str]]] = [
        ("main", main_order),
        ("a", a_main_spine), ("d", orders["dmain"]), ("a2", a_end2_spine),
        ("b", orders["bmain"]), ("c", orders["cmain"]),
    ]
    spine_nodes = [n for _, sp in blocks for n in sp]
    all_spine = set(spine_nodes)

    # ---------- 2. edges ---------------------------------------------------
    edges: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    def add_edge(src: str, dst: str, kind: str = "flow", text: str = "") -> None:
        if src == dst or (src, dst) in seen_pairs:
            return
        seen_pairs.add((src, dst))
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges),
            "edge_type": kind,
            "choice_text": text,
            "condition": "",
            "effects": {},
            "is_dead_end": False,
        })

    # a route entry / ending branch opens its own block, so it gets no merge edge
    BRANCH_ENTRIES = set(ROUTE_TARGETS) | set(A_END_TARGETS)

    def wire(host: str, cont: str | None, depth: int = 0) -> None:
        """Emit the real 0x09 menu edges of `host`, then merge every branch into `cont`."""
        targets = MENUS.get(host) or []
        if host == A_BRANCH_HOST:
            labels = [A_END_TARGETS.get(t, "") for t in targets]
        elif host in FLAG_BRANCH:
            labels = [FLAG_BRANCH[host].get(t, "") for t in targets]
        else:
            opts = CODE.menu_options(scripts[host])
            labels = [opts[i] if i < len(opts) else "" for i in range(len(targets))]
        for tgt, label in zip(targets, labels):
            add_edge(host, tgt, "choice", label)
            if tgt in MENUS and depth < 4:               # nested menu (3121 / 3122)
                wire(tgt, cont, depth + 1)
                continue
            if tgt in ENDS or tgt in BRANCH_ENTRIES:
                continue
            nxt = MERGE_CHAIN.get(tgt) or cont
            if nxt:
                add_edge(tgt, nxt, "flow")

    for _, sp in blocks:
        for host in MENUS:
            if host not in sp:
                continue
            rest = sp[sp.index(host) + 1:]
            cont = next((n for n in rest if n not in variants and n not in ENDS), None)
            wire(host, cont)
        for a, b in zip(sp, sp[1:]):
            if a in MENUS or a in ENDS:
                continue                 # menu host: choice edges; terminal: nothing follows
            if b in variants:
                continue                 # branch-only entry
            add_edge(a, b, "flow")

    # ---------- 3. node records -------------------------------------------
    stats = {"narration": 0, "speech": 0, "no_speaker": 0, "seps": 0,
             "images": 0, "chars": 0, "dropped_seps": 0}
    nodes: dict[str, dict[str, Any]] = {}

    def node_records(script: str) -> list[dict[str, Any]]:
        recs: list[dict[str, Any]] = []
        since_sep = 0
        prev_img = ""
        heading = CHAPTERS.get(script)
        if heading:
            recs.append({
                "kind": "pagebreak",
                "chapter_title": heading[0] + "　" + heading[1],
            })
        for ev in CODE.parse_events(scripts[script]):
            kind = ev["kind"]
            if kind == "message":
                text = clean_text(ev["text"])
                if not text:
                    continue
                n = len(text)
                stats["chars"] += n
                since_sep += n
                if is_speech(text):
                    spk = (ev.get("speaker") or "").strip()
                    recs.append({"kind": "speech", "speaker": spk, "text": text})
                    stats["speech"] += 1
                    if not spk:
                        stats["no_speaker"] += 1
                else:
                    recs.append({"kind": "narration", "text": text})
                    stats["narration"] += 1
            elif kind == "bg":
                name = ev["name"].strip()
                if name.startswith("イベント_"):
                    aid = cg_index.get(name)
                    if aid and aid != prev_img:
                        recs.append({"kind": "image", "asset_id": aid})
                        prev_img = aid
                        since_sep = 0
                        stats["images"] += 1
                    continue
                if name in FADE_BG or name.startswith("mask"):
                    continue
                if since_sep >= MIN_SEP_GAP and recs:
                    recs.append({"kind": "section", "role": "scene_sep", "text": SEP_TEXT})
                    since_sep = 0
                    stats["seps"] += 1
        while recs and recs[-1].get("role") == "scene_sep":
            recs.pop()
            stats["dropped_seps"] += 1
        while recs and recs[0].get("role") == "scene_sep":
            recs.pop(0)
            stats["dropped_seps"] += 1
        cleaned: list[dict[str, Any]] = []
        for i, r in enumerate(recs):
            if r.get("role") == "scene_sep":
                near_img = (i > 0 and recs[i - 1].get("kind") == "image") or (
                    i + 1 < len(recs) and recs[i + 1].get("kind") == "image"
                )
                if near_img:
                    stats["dropped_seps"] += 1
                    continue
            cleaned.append(r)
        return cleaned

    node_scripts = spine_nodes + [t for ts in MENUS.values() for t in ts]
    node_scripts += [e for e in ENDS] + APPENDIX
    seen_nodes: set[str] = set()
    ordered: list[str] = []
    for script in node_scripts:
        if script in seen_nodes or script not in scripts:
            continue
        seen_nodes.add(script)
        ordered.append(script)
    for script in ordered:
        recs = node_records(script)
        if not recs:
            continue
        chars = sum(len(r.get("text") or "") for r in recs)
        nodes[script] = {
            "node_id": script,
            "title": script,
            "node_type": NODE_TYPES.get(script, "scene"),
            "records": recs,
            "char_count": chars,
        }

    # ---------- 4. config --------------------------------------------------
    routes: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    for entry, (num, label, divider) in CHAPTERS.items():
        if entry not in nodes:
            continue
        standalone = entry in ("e030", "9020")
        routes.append({
            "id": "route_" + entry,
            "part_title": num + "　" + label,
            "divider_title": divider,
            "entry": entry,
            "standalone": standalone,
        })
        parts.append({
            "id": "part_" + entry,
            "title": num + "　" + label,
            "entry": entry,
            "standalone": standalone,
        })

    config = {
        "walkthrough_routes": routes,
        "parts": parts,
        "long_fork_chars": 100000,
        "import_meta": {
            "engine": "BGI/Ethornell (DSC FORMAT 1.00 -> BurikoCompiledScriptVer1.00)",
            "script_archive": "data01000.arc (217 entries, cp932)",
            "image_archive": "data02000.arc (1243 entries, CompressedBG___)",
            "order_source": "main/amain/bmain/cmain/dmain 0x0F0 transfer lists",
            "choice_source": "17 scripts carrying real 0x09 select-menu options",
            "choice_edges": sum(1 for e in edges if e["edge_type"] == "choice"),
            "scene_sep_rule": str(MIN_SEP_GAP) + " chars since last sep, real bg change, "
                              "not a CG display, not a black/white fade",
            "cg_source": "0x280/0x281/0x284 イベント_* background calls",
            "skipped_duplicate": sorted(SKIP_DUPLICATES),
            "notes": (
                "3300 的路线派发是旗标判定（main 读 100/101/102 == 2），那一段没有 0x09 菜单，"
                "故以三条带旗标说明的分支边表示；a180 的结局分岔同理（amain 读旗标 1/2/3/200/204）。"
                "e021 与 e020 逐字相同，未单独建节点。live_* 演出壳无正文，未建节点。"
            ),
        },
    }

    assets: list[dict[str, Any]] = []
    man = CG_DIR / "manifest.json"
    if man.is_file():
        assets = json.loads(man.read_text(encoding="utf-8")).get("assets") or []

    return {
        "book_id": BOOK_ID,
        "title": TITLE,
        "engine": ENGINE,
        "entry_node": "1010",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
        "_stats": stats,
        "_spines": {"ch1": ch1, "ch2": ch2, "ch3": ch3,
                    "a": a_main_spine, "a2": a_end2_spine, "d": orders["dmain"],
                    "b": orders["bmain"], "c": orders["cmain"]},
    }


def report(book: dict[str, Any]) -> None:
    nodes, edges = book["nodes"], book["edges"]
    stats = book["_stats"]
    print("[%s] nodes=%d edges=%d chars=%s" % (
        BOOK_ID, len(nodes), len(edges), format(stats["chars"], ",")))
    print("  edges by type:", dict(Counter(e["edge_type"] for e in edges)))
    print("  node types:", dict(Counter(n["node_type"] for n in nodes.values())))
    print("  records: narration={narration:,} speech={speech:,} (no speaker "
          "{no_speaker:,}) images={images} scene_sep={seps} dropped_sep="
          "{dropped_seps}".format(**stats))
    if stats["seps"]:
        print("  chars/sep = %s" % format(stats["chars"] // stats["seps"], ","))
    for key, sp in book["_spines"].items():
        chars = sum(nodes[n]["char_count"] for n in sp if n in nodes)
        print("  spine %3s: %3d nodes %8s chars  %s" % (
            key, len(sp), format(chars, ","), " ".join(sp[:4]) + (" …" if len(sp) > 4 else "")))
    have = {a["asset_id"] for a in book["assets"]}
    missing = sorted({r["asset_id"] for n in nodes.values() for r in n["records"]
                      if r.get("kind") == "image" and r["asset_id"] not in have})
    if missing:
        print("  !! image records without manifest asset:", missing[:6])
    no_records = [n for n, v in nodes.items() if not v["records"]]
    if no_records:
        print("  !! nodes with no records:", no_records)


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 080-Kira Kira into StoryGraphDB")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--db", default=str(DEFAULT_DB_PATH))
    args = ap.parse_args()

    tab = read_bgi(SCRIPT_ARC)
    scripts: dict[str, bytes] = {}
    for name in tab:
        try:
            scripts[name] = D.decompress(tab[name])
        except D.DscError as exc:  # pragma: no cover - all 217 decode today
            print("  !! %s: %s" % (name, exc))
    print("decoded %d scripts from %s" % (len(scripts), SCRIPT_ARC.name))

    cg_index = load_cg_index()
    print("CG manifest: %d イベント_* assets" % len(cg_index))

    book = build(scripts, cg_index)
    report(book)
    if args.dry_run:
        return 0

    db = StoryGraphDB(args.db)
    db.replace_book(
        book_id=book["book_id"],
        title=book["title"],
        engine=book["engine"],
        entry_node=book["entry_node"],
        config=book["config"],
        nodes=list(book["nodes"].values()),
        edges=book["edges"],
        assets=book["assets"],
    )
    print("wrote %s to %s" % (book["book_id"], args.db))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
