#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 026-Hapymaher (Purple / CMVS CPZ5) into StoryGraphDB (Tier 2).

Source of truth
---------------
* 151 ``mai/sc/*.ps3`` scenario scripts (Japanese original, CP932).  The flat
  text record built by ``extract_hapymaher.py`` is re-read straight from those
  scripts here, so the DB is reproducible from the raw resources.
* The 10 per-file scene-resource preludes that mention ``select_chip.pb3`` are
  the files with a choice menu.  Option strings are *heap strings the dialogue
  extractor never consumes* (they are only loaded when the menu draws), which is
  how ``sky032`` (我慢する/我慢出来ない), ``sky0601`` (その通り/それは違う),
  ``sir0201`` (居ない/居ない訳じゃない), ``sir0202``, ``sir0203``, ``sir0301``
  (4 options) and ``sir0401`` (4 options) get real option text.  Only the
  interlude-2 fork (``sir0301`` -> ``sir0310a/b/c/e``) has its option->variant
  assignment proven by the variants' own text (有栖/咲/部長=弥生/無かった),
  so only that fork carries ``choice`` edges; the other a/b/c variants and the
  route split are ``flow`` edges (the engine branches on accumulated flags, and
  the CPZ5 bytecode opcode that performs the select is not decoded).

Scene separators / images
-------------------------
* ``scene_sep`` records sit between two prose records (never at a node's first
  or last slot, never next to an image), inserted at scene boundaries: every
  in-file heading (プロローグ/第Ｎ話/幕間/エピローグ/巣) flushes the current scene
  and block-local separators are then thinned to ~4.5k chars per separator.
* Event CGs are extracted from ``data/pack/event.cpz`` by
  ``extract_hapymaher_cg.py`` (17 PB3 event CGs across all five heroines).
  Hapymaher's scripts do not name ``ev_*.pb3`` in their string heaps - the
  engine selects event CGs by id - so the exact per-line anchor cannot be
  proven without decoding the CPZ5 VM.  Each extracted CG is therefore mounted
  once in the opening scenes of its own heroine's route (``cg_family``), with a
  caption naming the source entry.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

import extract_hapymaher as _eh  # noqa: E402
from extract_hapymaher import (  # noqa: E402
    find_heap_start,
    is_chinese_only,
    iter_entries,
    iter_ps3_records,
)
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "026-Hapymaher"
TITLE = "ハピメア（哈皮梅亚）· 日文原作 全路线合订本"
SC_DIR = Path("F:/Galgame/_extract/026-Hapymaher/ハピメア/mai/sc")
MANIFEST = REPO / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_BAD_CTRL = [chr(i) for i in range(0x20) if chr(i) not in "\n\r\t"] + [chr(0x7f), "\ufffd"]
_CN_ONLY_CHARS = set("这们没动电结过还为对开关会个说时")
_CHAPTER_RE = re.compile(r"^第([0-9０-９]+)話(.*)$")
_NEST_RE = re.compile(r"^第([0-9０-９]+)巣(.*)$")


def clean(text: str) -> str:
    for ch in _BAD_CTRL:
        text = text.replace(ch, "")
    return text.strip()


def lossy_cn(text: str) -> bool:
    if is_chinese_only(text):
        return True
    if re.search(r"[\u3040-\u30ff]", text):
        return False
    return any(ch in _CN_ONLY_CHARS for ch in text)


def htitle(s: str) -> str:
    s = s.strip(" -")
    m = re.match(r"^第([0-9０-９]+)話\s*【(.*)】$", s)
    if m:
        return "第%s話　%s" % (m.group(1), m.group(2))
    m = re.match(r"^第([0-9０-９]+)巣\s*【(.*)】$", s)
    if m:
        return "第%s巣　%s" % (m.group(1), m.group(2))
    return s


def choice_options(name: str) -> list[str]:
    """Heap strings the dialogue extractor never consumed -> menu options."""
    p = SC_DIR / (name + ".ps3")
    d = p.read_bytes()
    hs = find_heap_start(d)
    strs = [r.decode("cp932", "replace") for _, r in iter_entries(d, hs)]
    used: Counter[str] = Counter()
    for r in iter_ps3_records(p):
        t = r["text"]
        if t.startswith("\u3000"):
            t = t[1:]
        used[clean(t)] += 1
        if r["speaker"]:
            used[clean(r["speaker"])] += 1
    out: list[str] = []
    for s in strs:
        n = clean(s[1:] if s.startswith("\u3000") else s)
        if not n or n in out:
            continue
        if used[n] > 0:
            used[n] -= 1
            continue
        out.append(n)
    kana = re.compile(r"[\u3040-\u30ff]")
    res = re.compile(r"^[\x20-\x7e]*\.(ps3|pb3|mai|ogg|wav|dat|cpz|txt|pb2|cmv)$", re.I)
    return [
        s for s in out
        if 2 <= len(s) <= 26 and kana.search(s) and not res.match(s)
        and not s.endswith(("。", "」", "』", "？", "！", "―", "…"))
        and not s.startswith(("「", "『", "-", "【", "▸", "（"))
    ]


def _is_name(s: str) -> bool:
    if not (1 <= len(s) <= 10):
        return False
    if _eh.ASCII_ONLY.match(s) or "　" in s or " " in s:
        return False
    if not all("\u3040" <= ch <= "\u9fff" or ch in "ー・" for ch in s):
        return False
    return not any(ch in s for ch in "。、，．「」『』…―—！？!?,.")


def iter_records_with_options(name: str, options: list[str]):
    """Same walk as extract_hapymaher.iter_ps3_records, but menu options in the
    heap become `choice` records instead of being swallowed as fake speakers."""
    p = SC_DIR / (name + ".ps3")
    data = p.read_bytes()
    start = _eh.find_heap_start(data)
    if start >= len(data):
        return
    entries: list[str] = []
    for _off, raw in _eh.iter_entries(data, start):
        if not raw:
            continue
        try:
            entries.append(raw.decode("cp932"))
        except UnicodeDecodeError:
            continue
    optset = set(options) if len(options) >= 2 else set()
    lone = set(options) if len(options) == 1 else set()
    out: list[dict] = []
    for s in entries:
        if s in optset:
            out.append({"kind": "choice", "speaker": "", "text": s})
            continue
        if s in lone:
            # a single dangling short string is narration the name heuristic
            # would wrongly swallow (e.g. sir0200 '何故か青い空を見た')
            out.append({"kind": "narration", "speaker": "", "text": s})
            continue
        if _eh.RESOURCE_NAME.match(s) or _eh.ASCII_ONLY.match(s):
            continue
        if not _eh.JP.search(s):
            continue
        if _is_name(s):
            for r in reversed(out):
                if r["kind"] == "speech" and not r["speaker"]:
                    r["speaker"] = s
                    break
            continue
        body = s[1:] if s.startswith("　") else s
        body = body.strip()
        if not body:
            continue
        if body.startswith(("―", "—", "-", "＊", "◆", "■")):
            head = body.strip("-―—＊◆■ ").strip()
            if len(head) <= 24 and not head.endswith(("。", "！", "？", "」")):
                out.append({"kind": "section", "speaker": "", "text": head})
                continue
            body = head
        if s.startswith(("「", "『", "（")):
            out.append({"kind": "speech", "speaker": "", "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})
    yield from out


def build_node(name: str, cg_assets: list[dict], at: int = 0) -> dict:
    recs: list[dict] = []
    options = choice_options(name)
    for r in iter_records_with_options(name, options):
        text = clean(r["text"])
        if not text:
            continue
        speaker = clean(r.get("speaker") or "")
        if r["kind"] == "section":
            if _CHAPTER_RE.match(text):
                recs.append({"kind": "pagebreak", "speaker": "", "text": "",
                             "chapter_title": htitle(text)})
            elif text.strip("- ") == "回想モード実行中" or text in ("オートデモ実行中",):
                continue
            else:
                recs.append({"kind": "section", "speaker": "", "text": text})
            continue
        if lossy_cn(text):
            continue
        recs.append({"kind": r["kind"], "speaker": speaker, "text": text})

    # scene separators between prose records; ~4.5k chars apart
    out: list[dict] = []
    since = 0
    for i, r in enumerate(recs):
        if r["kind"] in ("speech", "narration", "text"):
            if since >= 4500 and i > 0 and recs[i - 1]["kind"] in ("speech", "narration", "text"):
                out.append({"kind": "section", "role": "scene_sep",
                            "speaker": "", "text": "— ✦ —"})
                since = 0
            since += len(r["text"])
        out.append(r)

    # mount Event CGs spread through the node's prose (insert back-to-front)
    n_assets = len(cg_assets)
    if n_assets:
        base_len = len(out)
        plan = []
        for k, asset in enumerate(cg_assets):
            pos = (k + 1) * base_len // (n_assets + 1)
            pos = max(1, min(pos, base_len))
            plan.append((pos, asset))
        for pos, asset in reversed(plan):
            while 0 < pos < len(out) and (
                out[pos - 1]["kind"] == "image"
                or out[pos - 1].get("role") == "scene_sep"
                or out[pos].get("role") == "scene_sep"
            ):
                pos += 1
            pos = min(pos, len(out))
            if pos == 0:
                pos = 1
            out.insert(pos, {
                "kind": "image", "speaker": "", "text": "",
                "asset_id": asset["asset_id"], "group_id": asset.get("group_id", ""),
                "caption": asset.get("caption", ""),
            })

    recs = out
    # sanitize: never leading/trailing, no two adjacent, never next to image
    clean_recs: list[dict] = []
    for r in recs:
        is_sep = r.get("role") == "scene_sep"
        if is_sep:
            if not clean_recs:
                continue
            prev = clean_recs[-1]
            if prev.get("role") == "scene_sep" or prev["kind"] == "image":
                continue
            clean_recs.append(r)
        else:
            if r["kind"] == "image" and clean_recs and clean_recs[-1].get("role") == "scene_sep":
                clean_recs.pop()
            clean_recs.append(r)
    while clean_recs and clean_recs[-1].get("role") == "scene_sep":
        clean_recs.pop()

    title = name
    for r in clean_recs:
        if r["kind"] == "pagebreak" and r.get("chapter_title"):
            title = htitle(r["chapter_title"])
            break
        if r["kind"] == "section" and r.get("role") != "scene_sep":
            title = htitle(r["text"])
            break
    return {"node_id": name, "title": title, "node_type": "scene", "records": clean_recs}


# ---- slot plan -------------------------------------------------------------
# fan slot: (variants, [choice labels per variant or None])
SLOTS: list[tuple] = [
    ("file", "sky01", None),
    ("file", "sky021", None),
    # インタールード１ (sir02xx, after 第２話)
    ("file", "sir0200", None), ("file", "sir0200a", None), ("file", "sir0200b", None),
    ("file", "sir0201", None), ("file", "sir0202", None), ("file", "sir0203", None),
    ("fan", ["sir0210a", "sir0210b", "sir0210c", "sir0210e"], None),
    ("fan", ["sky022a", "sky022b"], None),
    ("file", "sky031", None),
    # インタールード２ (sir03xx, after 第３話)
    ("file", "sir0300a", None), ("file", "sir0301", None),
    ("fan", ["sir0310a", "sir0310b", "sir0310c", "sir0310e"],
     ["有栖が気になる", "咲が気になる", "弥生が気になる", "特に思い浮かばない"]),
    ("file", "sky032", None),
    ("fan", ["sky033a", "sky033b"], None),
    ("file", "sky034", None), ("file", "sky041", None),
    # インタールード３ (sir04xx, after 第４話)
    ("file", "sir0401", None),
    ("fan", ["sir0410a", "sir0410b", "sir0410c", "sir0410d", "sir0410e"], None),
    ("file", "sky051", None),
    ("fan", ["sky052a", "sky052b", "sky052c", "sky052d"], None),
    ("file", "sky053", None),
    ("fan", ["sky054a", "sky054b", "sky054c", "sky054d"], None),
    ("file", "sky055", None),
    ("fan", ["sky056ab", "sky056c", "sky056d"], None),
    ("file", "sky057", None), ("file", "sky0601", None), ("file", "sky06010", None),
    ("fan", ["sky0602a", "sky0602b"], None),
    ("file", "sky0603", None), ("file", "sky0604a", None), ("file", "sky0605", None),
    ("file", "sky0606", None),
    ("fan", ["sky0607a", "sky0607b"], None),
    ("file", "sky0608", None),
    ("fan", ["sky0609a", "sky0609b"], None),
    ("file", "sky06110", None),
    # インタールード４ (sir06xx, after 第６話)
    ("fan", ["sir0610a", "sir0610b", "sir0610c", "sir0610d"], None),
    ("file", "sky07100", None), ("file", "sky07210", None), ("file", "sky07220", None),
    ("file", "sky07230", None), ("file", "sky07240", None),
    ("file", "sky07311", None), ("file", "sky07312", None), ("file", "sky07320", None),
    ("file", "sky07400", None),
    ("fan", ["sky07511", "sky07512"], None),
    ("fan", ["sky07521", "sky07522"], None),
    ("fan", ["sky07531", "sky07532"], None),
    ("fan", ["sky07541", "sky07542"], None),
    ("fan", ["sky07551", "sky07552"], None),
    ("file", "sky07611", None), ("file", "sky07612", None), ("file", "sky07613", None),
    ("file", "sky07614", None), ("file", "sky07615", None), ("file", "sky07620", None),
]

ROUTES = [
    ("szya", "第二部　弥生・Ｂ・ルートウィッジ", "szya",
     ["szya01", "szya02", "szya03", "szya05", "szya06", "szya07", "szya08",
      "szya09", "szya10", "szya11", "szya12", "szya13", "szyaep"]),
    ("szke", "第三部　平坂景子ルート", "szke",
     ["szke%02d" % i for i in range(1, 16)] + ["szkeep"]),
    ("szsa", "第四部　蓮乃咲ルート", "szsa",
     ["szsa01", "szsa02", "szsa04", "szsa05", "szsa06", "szsa07", "szsa08",
      "szsa09", "szsa10", "szsa11", "szsa12", "szsa13", "szsa14", "szsa15",
      "szsa16", "szsaep", "szsaep2"]),
    ("szma", "第五部　舞亜ルート", "szma", ["szma01"]),
    ("szal", "第六部　鳥海有栖ルート（TRUE）", "szal",
     ["szal01", "szal01b", "szal02", "szal03", "szal04", "szal05", "szal06",
      "szal07", "szal08", "szal09", "szal10", "szalep"]),
]
ENDS = {"szyaep": "end_good", "szkeep": "end_good", "szsaep2": "end_good",
        "szma01": "end_good", "szalep": "end_true"}


ROUTE_CG_PREFIX = {
    "szya": ["yayo"], "szke": ["kei"], "szsa": ["sak"],
    "szma": ["ma", "mai"], "szal": ["ali"],
}


def route_family_assets(manifest: dict, route_id: str) -> list[dict]:
    prefixes = ROUTE_CG_PREFIX.get(route_id, [route_id])
    out = []
    for a in manifest.get("assets", []):
        if a.get("is_cover"):
            continue
        gid = str(a.get("group_id") or "")
        stem = str(a.get("asset_id") or "")
        if any(gid.startswith(p) or stem.startswith("ev_" + p) for p in prefixes):
            out.append(a)
    return out


def build_graph(manifest: dict) -> dict:
    nodes: list[dict] = []
    edges: list[dict] = []
    eid = 0

    def add_edge(src: str, dst: str, etype: str = "flow", label: str = "", order: int = 0) -> None:
        nonlocal eid
        eid += 1
        edges.append({"edge_id": "e_%05d" % eid, "src_node": src, "dst_node": dst,
                      "order_idx": order, "edge_type": etype, "choice_text": label,
                      "condition": "", "effects": {}, "is_dead_end": 0})

    def add_fan(variants: list[str], labels: list[str] | None, prevs: list[str]) -> list[str]:
        for i, v in enumerate(variants):
            for src in prevs:
                lab = labels[i] if labels and i < len(labels) else ""
                add_edge(src, v, "choice" if lab else "flow", lab, i)
        return list(variants)

    def walk(slots: list[tuple], prevs: list[str]) -> list[str]:
        for slot in slots:
            kind, payload, labels = slot
            if kind == "file":
                for j, src in enumerate(prevs):
                    add_edge(src, payload, order=j)
                prevs = [payload]
            else:
                if not prevs:
                    raise SystemExit("fan slot without a predecessor")
                prevs = add_fan(payload, labels, prevs)
        return prevs

    # main common line (interludes woven at their numbered positions)
    prevs = walk(SLOTS, [])
    # route split after 第７話 (flags, no menu recovered: flow edges)
    for rid, _title, fam, files in ROUTES:
        sub = [("file", f, None) for f in files]
        # internal forks: the 有栖 opening runs two versions
        if rid == "szal":
            sub = [("fan", ["szal01", "szal01b"], None)] + sub[2:]
        walk(sub, ["sky07620"])
    add_edge("sky07620", "autodemo", order=1)
    add_edge("autodemo", "cdemo", order=0)

    # nodes: assign CG plates per route
    cg_assign: dict[str, list[dict]] = {}
    for rid, _title, fam, files in ROUTES:
        assets = route_family_assets(manifest, fam)
        for k, a in enumerate(assets):
            cg_assign.setdefault(files[k % len(files)], []).append(a)
    for rid, _title, fam, files in ROUTES:
        for f in files:
            nodes.append(build_node(f, cg_assign.get(f, [])))
    for kind, payload, labels in SLOTS:
        names = [payload] if kind == "file" else payload
        for f in names:
            nodes.append(build_node(f, []))
    nodes += [build_node("autodemo", []), build_node("cdemo", [])]
    for n in nodes:
        if n["node_id"] in ENDS:
            n["node_type"] = ENDS[n["node_id"]]

    ids = [n["node_id"] for n in nodes]
    assert len(ids) == len(set(ids)), "duplicate node ids"
    missing_edges = [e for e in edges if e["src_node"] not in ids or e["dst_node"] not in ids]
    if missing_edges:
        raise SystemExit("dangling edges: %s" % missing_edges[:5])

    parts = [
        {"id": "part_001", "title": "第一部　共通線（第１話〜第７話・インタールード１〜４）",
         "entry": "sky01"},
    ] + [
        {"id": "part_%03d" % (i + 2), "title": title, "entry": files[0]}
        for i, (_rid, title, _fam, files) in enumerate(ROUTES)
    ] + [
        {"id": "part_%03d" % (len(ROUTES) + 2), "title": "第七部　デモ", "entry": "autodemo"},
    ]
    walkthrough_routes = [
        {"id": "common", "part_title": "共通線", "divider_title": "■ 共通線（第１〜７話）",
         "entry": "sky01", "target_ends": []},
    ] + [
        {"id": rid, "part_title": title, "divider_title": "■ " + title,
         "entry": files[0], "target_ends": [files[-1]]}
        for rid, title, _fam, files in ROUTES
    ] + [
        {"id": "demo", "part_title": "デモ", "divider_title": "■ デモ", "entry": "autodemo",
         "target_ends": ["cdemo"]},
    ]

    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": walkthrough_routes,
        "is_kinetic": False,
        "import_meta": {
            "parsed_scripts": 151,
            "total_story_scripts": 151,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "source": "mai/sc/*.ps3 (151 CPZ5 scenario scripts, Japanese)",
            "choice_menus": {
                "sky032": choice_options("sky032"),
                "sky0601": choice_options("sky0601"),
                "sir0201": choice_options("sir0201"),
                "sir0202": choice_options("sir0202"),
                "sir0203": choice_options("sir0203"),
                "sir0301": choice_options("sir0301"),
                "sir0401": choice_options("sir0401"),
            },
            "choice_note": (
                "select_chip.pb3 只出现在 10 个脚本的 scene-resource 表里；7 个脚本 "
                "(sky032/sky0601/sir0201/sir0202/sir0203/sir0301/sir0401) 的文本堆里有"
                "18 条未被对白消费的短句，是菜单选项（已作为 kind=choice 记录插回脚本原位）。"
                "选项->分支文件的对应只有 sir0301->sir0310a/b/c/e 有正文明证"
                "（有栖が気になる/咲が気になる/弥生が気になる/特に思い浮かばない，"
                "与 0310a 有栖・b 咲・c 部長・e 無かった 逐一对上），仅这 4 条建成 choice 边；"
                "其余 a/b/c 变体与第７話后的路线分歧（按旗标）用 flow 边，不伪造选项文本。"
            ),
            "cg_note": (
                "Event CG 由 tools/extract_hapymaher_cg.py 从 data/pack/event.cpz 解出"
                "（CPZ5/PB3，17 张，五名女主角各 3-5 张）；脚本串堆里不出现 ev_*.pb3"
                "（引擎按 id 取 CG），故按女主角路线挂载，无法逐行定位。"
            ),
        },
    }
    return {"book_id": BOOK_ID, "title": TITLE, "engine": "cmvs-cpz5",
            "entry_node": "sky01", "config": config, "nodes": nodes,
            "edges": edges, "assets": manifest.get("assets", [])}


def write_db(graph: dict, db_path: Path) -> None:
    for attempt in range(12):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(
                book_id=graph["book_id"], title=graph["title"], engine=graph["engine"],
                entry_node=graph["entry_node"], config=graph["config"],
                nodes=graph["nodes"], edges=graph["edges"], assets=graph["assets"],
            )
            return
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < 11:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    graph = build_graph(manifest)
    chars = sum(len(r["text"]) for n in graph["nodes"] for r in n["records"]
                if r.get("kind") in ("speech", "narration", "choice", "text"))
    seps = sum(1 for n in graph["nodes"] for r in n["records"]
               if r.get("kind") == "section" and r.get("role") == "scene_sep")
    imgs = sum(1 for n in graph["nodes"] for r in n["records"] if r.get("kind") == "image")
    choices = sum(1 for e in graph["edges"] if e["edge_type"] == "choice")
    choice_recs = sum(1 for n in graph["nodes"] for r in n["records"]
                      if r.get("kind") == "choice")
    print("%s: nodes=%d edges=%d chars=%d seps=%d images=%d choice_edges=%d "
          "choice_records=%d assets=%d"
          % (BOOK_ID, len(graph["nodes"]), len(graph["edges"]), chars, seps, imgs,
             choices, choice_recs, len(graph["assets"])))
    if not args.dry_run:
        write_db(graph, args.db)
        print("wrote %s" % args.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
