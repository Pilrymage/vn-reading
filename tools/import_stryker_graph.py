
#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Build the StoryGraph for 062-Chou Dengeki Stryker (超电激冲锋卫士, BGI/Ethornell).

Source (nothing else is read):

* F:\Galgame\_extract_zh\062-Chou Dengeki Stryker\超电激冲锋卫士\BGI_CHS.EXE
  Virtual filesystem 'EVB' + NUL in PE section .ABGICHS (+0xA0), unpacked by
  evbunpack with a pure-python aPLib shim (extract_stryker.load_bgi_scripts)
  -> 177 BurikoCompiledScriptVer1.00 scripts, GB18030 (measured: 0 U+FFFD,
  0 kana among message strings, so the CHS build really is Chinese).
* data/cg_assets/062-Chou Dengeki Stryker/manifest.json (221 assets: 1 cover +
  220 Event CGs, produced by extract_stryker_cg.py from data02000/data02001.arc).

Bytecode evidence used here (reproduce with --probe):

* [push str A][push str B][0x140]  -> a line, A = speaker, B = text.
* [push str A][0x140]              -> narration (no speaker).
* [push str A][0x09]               -> one option of a select menu.
  Keeping only "contains hanzi and no underscore" drops the battle cut-in
  tables (cut_0_06_020x02, ef06_010s), which use the same opcode pair.
  Result: 7 menus / 15 options.
* [push str bg...] / [push str black]  -> background change (the bg name itself
  is still Shift-JIS inside the CHS build; only the prefix is used).
* [push str evNNNx]                -> Event CG, matched against manifest ids.
* [push str N_NN_NNN]              -> gosub of another script: the only
  script-level jump visible in a string table (6 hits, all 0_XX_YYY -> 8_XX_YYY).

Menu branching: every menu with real alternatives is followed by sibling
scripts numbered base[:-1] + 1..k:
    0_03_000 -> 0_03_001 / 0_03_002 -> 0_03_010
    0_04_000 -> 0_04_001 / 0_04_002 -> 0_04_010
    0_05_000 -> 0_05_001 / 0_05_002 -> 0_05_010
    4_05_050 -> 4_05_051 / 052 / 053 -> 4_06_010
    6_02_000 -> 6_02_001 / 6_02_002 -> 6_02_010
    6_04_000 -> 6_04_001 / 6_04_002 -> 6_04_010
Where no such siblings exist (0_05_010, upstairs/downstairs) the menu branches
inside the script and reconverges, so every option edge points at the same
continuation node.

Route structure: the first digit of a script name is the route group; groups
1/2/4/5/6/7 are routes that start mid-story (chapter 01/05/06/06/10). The route
dispatch is a chapter-select screen, not a scripted menu (no menu on the last
common-route script, no script-name reference to a route opener anywhere), so
it is expressed as parts + walkthrough_routes entries instead of invented edges.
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

import extract_stryker as XS  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "062-Chou Dengeki Stryker"
BOOK_TITLE = "超电激冲锋卫士（Chou Dengeki Stryker）"
ENGINE = "bgi-ethornell"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

SCENE_SEP_TEXT = "— ✦ —"
# Minimum prose characters between two scene separators.  549k chars of story /
# 900 gives at most ~610 separators, i.e. >= 900 chars per separator, comfortably
# inside the 300..8000 contract window.
MIN_SEP_GAP = 900

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_BG_RE = re.compile(rb"^(bg[\x80-\xff]|bg_|black$)")
_SCRIPT_NAME_RE = re.compile(r"^\d_[0-9a-z_]+$")

# Script-name prefix -> (part id, part title).  Heroine attribution inside the
# titles is the dominant heroine of that group's text (measured with --probe),
# never a guess: group 0 common, 1 沙耶香, 2 春奈, 3 the two stand-alone extras,
# 4 the neighbour bridge, 5 希露可, 6 琳/克莉耶, 7 the Barbora finale, 8 the
# short scenes that common-route scripts gosub into.
PARTS: dict[str, tuple[str, str]] = {
    "0": ("part_common", "共通篇 · 序章～第 11 话"),
    "1": ("part_sayaka", "沙耶香篇 · 第 06～10 话"),
    "2": ("part_haruna", "春奈篇 · 第 10～13 话"),
    "3": ("part_extra", "番外篇 · 春奈 EX／沙耶香 EX"),
    "4": ("part_neighbour", "邻人篇 · 第 05～06 话"),
    "5": ("part_circe", "希露可篇 · 第 06～10 话"),
    "6": ("part_rin", "琳篇 · 第 01～09 话"),
    "7": ("part_final", "决战篇 · 第 01～04 话"),
    "8": ("part_common", "共通篇 · 追加短篇"),
}

EX_CHAPTER_TITLES: dict[str, str] = {
    "3_ex_haruna": "番外 · 春奈",
    "3_ex_sayaka": "番外 · 沙耶香",
}
NARRATOR_SPEAKERS = {"旁白"}


# --------------------------------------------------------------------------- #
# bytecode scanning
# --------------------------------------------------------------------------- #
def _read_cstr(data: bytes, off: int) -> str:
    end = data.find(b"\x00", off)
    if end < 0:
        end = len(data)
    return data[off:end].decode("gb18030", "replace")


def _clean_text(text: str) -> tuple[str, bool]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    had_amp = text.rstrip().endswith("&")
    if had_amp:
        text = re.sub(r"[\s\u3000]*&[\s\u3000]*$", "", text)
    text = _CTRL_RE.sub("", text).strip()
    return text, had_amp


def _code_bounds(data: bytes) -> tuple[int, int]:
    """Return (code_start, string_table_start) for one BGI script."""
    hdr_size = struct.unpack_from("<I", data, 28)[0]
    code_start = 28 + hdr_size
    starts: list[int] = []
    for i in range(code_start, len(data) - 12, 4):
        if struct.unpack_from("<I", data, i)[0] == 3:
            arg = struct.unpack_from("<I", data, i + 4)[0]
            nxt = struct.unpack_from("<I", data, i + 8)[0]
            if nxt in XS.STRING_CONSUMER_OPS and code_start < code_start + arg < len(data):
                starts.append(code_start + arg)
    return code_start, (min(starts) if starts else len(data))


def scan_script(data: bytes, asset_ids: set[str]) -> dict[str, Any]:
    """Pull text lines, menu options, bg/CG markers and gosub refs out of a script."""
    code_start, tbl = _code_bounds(data)
    events: list[tuple[int, dict[str, Any]]] = []
    options: list[tuple[int, str]] = []
    script_refs: list[str] = []

    i = code_start
    limit = max(code_start, tbl - 8)
    while i < limit:
        op = struct.unpack_from("<I", data, i)[0]
        if op == 3:
            arg1 = struct.unpack_from("<I", data, i + 4)[0]
            str1_ok = 0 < arg1 < len(data) - code_start
            nxt = struct.unpack_from("<I", data, i + 8)[0] if i + 12 <= len(data) else -1
            if nxt == 3 and str1_ok and i + 20 <= len(data):
                arg2 = struct.unpack_from("<I", data, i + 12)[0]
                nxt2 = struct.unpack_from("<I", data, i + 16)[0]
                if nxt2 == 0x140 and 0 < arg2 < len(data) - code_start:
                    speaker = _read_cstr(data, code_start + arg1).strip("\u3000 \t")
                    text, had_amp = _clean_text(_read_cstr(data, code_start + arg2))
                    if text and not XS.is_engine_junk(text):
                        narr = (not speaker) or speaker in NARRATOR_SPEAKERS
                        events.append((i, {
                            "kind": "narration" if narr else "speech",
                            "speaker": "" if narr else speaker,
                            "text": text,
                            "amp": had_amp,
                        }))
                    i += 20
                    continue
            if str1_ok:
                end = data.find(b"\x00", code_start + arg1)
                raw = data[code_start + arg1:end if end >= 0 else len(data)]
                if nxt == 0x140:
                    text, had_amp = _clean_text(_read_cstr(data, code_start + arg1))
                    if text and not XS.is_engine_junk(text):
                        events.append((i, {
                            "kind": "narration",
                            "speaker": "",
                            "text": text,
                            "amp": had_amp,
                        }))
                    i += 12
                    continue
                if nxt == 9:
                    opt, _ = _clean_text(_read_cstr(data, code_start + arg1))
                    if opt and _HAN_RE.search(opt) and "_" not in opt and not XS.is_engine_junk(opt):
                        options.append((i, opt))
                    i += 12
                    continue
                if raw and _BG_RE.match(raw):
                    events.append((i, {"kind": "bg", "name": raw}))
                else:
                    try:
                        ascii_name = raw.decode("ascii")
                    except UnicodeDecodeError:
                        ascii_name = ""
                    if ascii_name:
                        if ascii_name in asset_ids:
                            events.append((i, {"kind": "cg", "asset_id": ascii_name}))
                        elif _SCRIPT_NAME_RE.match(ascii_name):
                            script_refs.append(ascii_name)
        i += 4

    events.sort(key=lambda pair: pair[0])
    return {"events": events, "options": options, "script_refs": script_refs}


# --------------------------------------------------------------------------- #
# records
# --------------------------------------------------------------------------- #
def _merge_amp(events: list[tuple[int, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Fold ampersand continuations into one record, the way the engine renders them."""
    out: list[dict[str, Any]] = []
    pending_amp = False
    for _, ev in events:
        if ev["kind"] not in ("speech", "narration"):
            out.append(ev)
            pending_amp = False
            continue
        if (pending_amp and out and out[-1]["kind"] == ev["kind"]
                and out[-1].get("speaker") == ev["speaker"]):
            sep = "" if out[-1]["text"].endswith(("……", "…", "—", "！", "？", "」")) else "\u3000"
            out[-1]["text"] = out[-1]["text"] + sep + ev["text"]
        else:
            out.append({"kind": ev["kind"], "speaker": ev["speaker"], "text": ev["text"]})
        pending_amp = bool(ev.get("amp"))
    return out


def _sanitize_seps(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A scene_sep may never lead, trail, repeat, or sit next to an image."""
    cleaned: list[dict[str, Any]] = []
    for rec in recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if (prev.get("kind") == "section" and prev.get("role") == "scene_sep") or prev.get("kind") == "image":
                continue
            cleaned.append(rec)
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
        else:
            cleaned.append(rec)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _records_for_script(
    events: list[tuple[int, dict[str, Any]]],
    node_title: str,
    asset_caps: dict[str, str],
) -> list[dict[str, Any]]:
    recs: list[dict[str, Any]] = []
    prev_bg: bytes | None = None
    prev_cg = ""
    since_sep = 0
    for ev in _merge_amp(events):
        kind = ev["kind"]
        if kind in ("speech", "narration"):
            recs.append({"kind": kind, "speaker": ev["speaker"], "text": ev["text"]})
            since_sep += len(ev["text"])
        elif kind == "cg":
            aid = ev["asset_id"]
            if aid == prev_cg:
                continue
            recs.append({
                "kind": "image",
                "asset_id": aid,
                "caption": asset_caps.get(aid) or (node_title + " · 事件 CG（" + aid + "）"),
                "speaker": "",
                "text": "",
            })
            prev_cg = aid
            prev_bg = None  # a CG replaces the background; the next bg is a new scene
            since_sep = 0
        elif kind == "bg":
            name = ev["name"]
            if prev_bg is not None and name != prev_bg and since_sep >= MIN_SEP_GAP:
                recs.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": SCENE_SEP_TEXT,
                })
                since_sep = 0
            prev_bg = name
            prev_cg = ""
    return _sanitize_seps(recs)


# --------------------------------------------------------------------------- #
# graph
# --------------------------------------------------------------------------- #
def _split(name: str) -> tuple[str, str]:
    parts = name.split("_", 2)
    grp = parts[0]
    chap = parts[1] if len(parts) > 1 else ""
    return grp, chap


def _chapter_label(name: str) -> str:
    if name in EX_CHAPTER_TITLES:
        return EX_CHAPTER_TITLES[name]
    _, chap = _split(name)
    if chap.isdigit():
        num = int(chap)
        return "序章" if num == 0 else "第 " + format(num, "02d") + " 话"
    return "第 " + chap + " 节"


def _flow(scripts: dict[str, bytes], callee_map: dict[str, list[str]]) -> list[str]:
    """Reading order: name order inside a group, with gosub targets spliced in."""
    ordered = sorted(scripts, key=XS._script_sort_key)
    by_group: dict[str, list[str]] = {}
    for name in ordered:
        grp, _ = _split(name)
        by_group.setdefault(grp, []).append(name)

    flow: list[str] = []
    seen: set[str] = set()
    for grp in ("0", "1", "2", "3", "4", "5", "6", "7"):
        for name in by_group.get(grp, []):
            if name in seen:
                continue
            flow.append(name)
            seen.add(name)
            for callee in callee_map.get(name, []):
                if callee in scripts and callee not in seen:
                    flow.append(callee)
                    seen.add(callee)
    for name in ordered:
        if name not in seen:
            flow.append(name)
            seen.add(name)
    return flow


def _menu_children(name: str, k: int, available: set[str]) -> list[str] | None:
    """Sibling scripts that implement the k options of a menu, when they exist."""
    stem = name[:-1]
    kids = [stem + str(j) for j in range(1, k + 1)]
    return kids if all(kid in available for kid in kids) else None


def build_graph(manifest_path: Path) -> dict[str, Any]:
    scripts = XS.load_bgi_scripts()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    asset_ids = {str(a["asset_id"]) for a in assets if not a.get("is_cover")}
    asset_caps = {str(a["asset_id"]): str(a.get("caption") or "") for a in assets}

    scanned = {name: scan_script(data, asset_ids) for name, data in scripts.items()}
    callee_map: dict[str, list[str]] = {}
    for name, info in scanned.items():
        refs = [r for r in info["script_refs"] if r != name and r in scripts]
        if refs:
            callee_map[name] = list(dict.fromkeys(refs))

    flow = _flow(scripts, callee_map)
    available = set(scripts)
    node_id = {name: "n_" + name for name in flow}

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []

    cur_part = ""
    cur_chap = ""
    for name in flow:
        grp, chap = _split(name)
        chap_label = _chapter_label(name)
        pid, ptitle = PARTS.get(grp, ("part_" + grp, "第 " + grp + " 组"))
        node_title = chap_label + " · " + name
        if pid != cur_part:
            cur_part = pid
            cur_chap = ""
            parts.append({"id": pid, "title": ptitle, "entry": node_id[name], "stop_nodes": []})
        if chap != cur_chap:
            if cur_chap and nodes:
                nodes[-1]["records"].append({
                    "kind": "pagebreak",
                    "speaker": "",
                    "text": "",
                    "chapter_title": chap_label,
                })
                parts[-1]["stop_nodes"].append(node_id[name])
            cur_chap = chap
        recs = _records_for_script(scanned[name]["events"], node_title, asset_caps)
        recs.insert(0, {
            "kind": "section",
            "speaker": "",
            "text": "【" + name + "】",
            "chapter_title": node_title,
        })
        nodes.append({
            "node_id": node_id[name],
            "title": node_title,
            "node_type": "scene",
            "records": recs,
        })

    def add_edge(src: str, dst: str, edge_type: str = "flow", choice_text: str = "") -> None:
        edges.append({
            "src_node": node_id[src],
            "dst_node": node_id[dst],
            "order_idx": sum(1 for e in edges if e["src_node"] == node_id[src]),
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    menu_stats: list[dict[str, Any]] = []
    i = 0
    while i < len(flow):
        name = flow[i]
        opts = scanned[name]["options"]
        nxt_idx = i + 1
        if opts:
            k = len(opts)
            kids = _menu_children(name, k, available)
            if kids and flow[i + 1:i + 1 + k] == kids:
                after_idx = i + 1 + k
                for j, kid in enumerate(kids):
                    add_edge(name, kid, "choice", opts[j][1])
                if after_idx < len(flow):
                    for kid in kids:
                        add_edge(kid, flow[after_idx])
                menu_stats.append({
                    "script": name,
                    "options": [o[1] for o in opts],
                    "children": kids,
                    "rejoin": flow[after_idx] if after_idx < len(flow) else "",
                })
                i = after_idx
                continue
            if nxt_idx < len(flow):
                for _, opt in opts:
                    add_edge(name, flow[nxt_idx], "choice", opt)
            menu_stats.append({
                "script": name,
                "options": [o[1] for o in opts],
                "children": [],
                "rejoin": flow[nxt_idx] if nxt_idx < len(flow) else "",
            })
        elif nxt_idx < len(flow):
            add_edge(name, flow[nxt_idx])
        i += 1

    terminal_names = [
        "8_11_000",    # 共通篇 last scene (gosub target of 0_11_000)
        "1_10_000",    # 沙耶香篇
        "2_13_000",    # 春奈篇
        "3_ex_haruna",
        "3_ex_sayaka",
        "4_06_010",    # 邻人篇
        "5_10_030",    # 希露可篇
        "6_09_050",    # 琳篇
        "7_04_040",    # 决战篇
    ]
    terminal_ids = {node_id[n] for n in terminal_names if n in node_id}
    for n in nodes:
        if n["node_id"] in terminal_ids:
            n["node_type"] = "end_good"

    route_specs = [
        ("route_common", "共通篇（序章～第 11 话）", "共 通 篇", "0_00_000", ["8_11_000"]),
        ("route_sayaka", "沙耶香篇（第 06～10 话）", "沙 耶 香 篇", "1_06_010", ["1_10_000"]),
        ("route_haruna", "春奈篇（第 10～13 话）", "春 奈 篇", "2_10_000", ["2_13_000"]),
        ("route_ex_haruna", "番外 · 春奈", "番外 · 春奈", "3_ex_haruna", ["3_ex_haruna"]),
        ("route_ex_sayaka", "番外 · 沙耶香", "番外 · 沙耶香", "3_ex_sayaka", ["3_ex_sayaka"]),
        ("route_neighbour", "邻人篇（第 05～06 话）", "邻 人 篇", "4_05_050", ["4_06_010"]),
        ("route_circe", "希露可篇（第 06～10 话）", "希 露 可 篇", "5_06_000", ["5_10_030"]),
        ("route_rin", "琳篇（第 01～09 话）", "琳 篇", "6_01_000battle", ["6_09_050"]),
        ("route_final", "决战篇（第 01～04 话）", "决 战 篇", "7_01_000", ["7_04_040"]),
    ]
    routes: list[dict[str, Any]] = []
    for rid, ptitle, dtitle, entry, targets in route_specs:
        if entry not in node_id:
            raise KeyError("route entry " + entry + " missing")
        routes.append({
            "id": rid,
            "part_title": ptitle,
            "divider_title": "■ " + dtitle,
            "entry": node_id[entry],
            "target_ends": [node_id[t] for t in targets if t in node_id],
        })

    total_chars = sum(
        len(r.get("text") or "")
        for n in nodes for r in n["records"]
        if r.get("kind") in ("speech", "narration", "choice", "text")
    )
    seps = sum(1 for n in nodes for r in n["records"]
               if r.get("kind") == "section" and r.get("role") == "scene_sep")
    images = sum(1 for n in nodes for r in n["records"] if r.get("kind") == "image")
    choice_edges = sum(1 for e in edges if e["edge_type"] == "choice")
    used_assets = {r["asset_id"] for n in nodes for r in n["records"] if r.get("kind") == "image"}
    for a in assets:
        aid = str(a["asset_id"])
        if aid in used_assets:
            a["caption"] = "事件 CG（" + aid + "）"

    config = {
        "is_kinetic": False,
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": routes,
        "import_meta": {
            "source": "BGI_CHS.EXE!EVB(.ABGICHS+0xA0)/BurikoCompiledScriptVer1.00 (GB18030)",
            "parsed_scripts": len(scripts),
            "flow_scripts": len(flow),
            "menu_points": len(menu_stats),
            "menu_options": sum(len(m["options"]) for m in menu_stats),
            "menus": menu_stats,
            "gosub_refs": callee_map,
            "scene_seps": seps,
            "inline_cgs": images,
            "cg_assets_used": len(used_assets),
            "total_chars": total_chars,
            "choice_edges": choice_edges,
        },
    }
    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": node_id[flow[0]],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def write_db(graph: dict[str, Any], db_path: Path) -> None:
    db = StoryGraphDB(db_path)
    db.replace_book(
        book_id=graph["book_id"],
        title=graph["title"],
        engine=graph["engine"],
        entry_node=graph["entry_node"],
        config=graph["config"],
        nodes=graph["nodes"],
        edges=graph["edges"],
        assets=graph["assets"],
    )


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Import 062-Chou Dengeki Stryker into StoryGraphDB")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--probe", action="store_true", help="print menus/gosubs and exit")
    args = ap.parse_args(argv)

    graph = build_graph(args.manifest)
    meta = graph["config"]["import_meta"]
    print("scripts=", meta["parsed_scripts"], "flow=", meta["flow_scripts"],
          "nodes=", len(graph["nodes"]), "edges=", len(graph["edges"]))
    print("menus=", meta["menu_points"], "/", meta["menu_options"], "options",
          "choice_edges=", meta["choice_edges"])
    print("chars=", format(meta["total_chars"], ","), "seps=", meta["scene_seps"],
          "chars/sep=", round(meta["total_chars"] / max(1, meta["scene_seps"])),
          "inline_cgs=", meta["inline_cgs"],
          "assets_used=", meta["cg_assets_used"], "/", len(graph["assets"]))
    if args.probe:
        for m in meta["menus"]:
            print("  menu", m["script"], m["options"], "->", m["children"] or ("rejoin " + m["rejoin"]))
        print("  gosub", meta["gosub_refs"])
    if args.dry_run:
        return 0
    write_db(graph, args.db)
    print("wrote", args.db, "::", graph["book_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
