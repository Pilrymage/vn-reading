#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 077-Aoishiro (アオイシロ HD) into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses `StreamingAssets/SCRIPT/AS_zh_cn/AS/` UTF-8 `.as` scripts directly:
  - Expands `sce_scr.as` + all 23 `*_root.as` scripts into a unified statement CFG
  - Resolves `x_cpy`/`x_org`/`y_blank` stubs to the 880 prose `.as` scenes
  - Preserves all prose records (`WIN_MES`/`WIN_MES_V`/`CHA_MES`), mounts 220
    Event CGs (`ev*`/`ea*`) inline, and emits `— ✦ —` scene separators on BG changes
  - Disambiguates multi-call shared scenes cleanly with `SITE_<scene>` variables
  - Configures 6 main route playthroughs (保美/奈美/汀/夏夜/琥珀/グランド True End)
    plus standalone `seal_*` & `g_omake_*` bonus stories.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_aoishiro as A  # noqa: E402
import extract_unity_aoishiro as X  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "077-Aoishiro"
BOOK_TITLE = "AOISHIRO HD"
DEFAULT_AS_ROOT = A.AS_ROOT
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_CMD_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)")
_SCRWORK_ADD_RE = re.compile(r"^ScrWork_Add\s*\(\s*([A-Za-z0-9_]+)\s*,\s*(-?\d+)\s*\)")
_END_FLAG_RE = re.compile(r"^SSF_END_(\d+)$")

_GOOD_END_STEMS = {"a5_24_00", "b5_18_00", "c5_20_00", "d5_16_00", "e5_18_00"}
_TRUE_END_STEM = "f5_16_00"
_DAY_ENTRY_TITLES = {
    "a1_01_00": "第1日　それは物語の欠片",
    "a2_01_00": "第2日　共通・午前",
    "a2_08_01": "第2日　Ａ側（保美・奈美・グランド）",
    "c2_01_00": "第2日　Ｃ側（汀・夏夜・琥珀）",
    "a3_01_00": "第3日　保美ルート",
    "b3_01_00": "第3日　奈美ルート",
    "c3_01_00": "第3日　汀ルート",
    "d3_01_00": "第3日　夏夜ルート",
    "e3_01_00": "第3日　琥珀ルート",
    "f3_01_00": "第3日　グランドルート",
    "a4_01_00": "第4日　保美ルート",
    "b4_01_00": "第4日　奈美ルート",
    "c4_01_00": "第4日　汀ルート",
    "d4_01_00": "第4日　夏夜ルート",
    "e4_01_00": "第4日　琥珀ルート",
    "f4_01_00": "第4日　グランドルート",
    "a5_01_00": "第5日　保美ルート",
    "b5_01_00": "第5日　奈美ルート",
    "c5_01_00": "第5日　汀ルート",
    "d5_01_00": "第5日　夏夜ルート",
    "e5_01_00": "第5日　琥珀ルート",
    "f5_01_00": "第5日　グランドルート",
    "seal_b1": "第1话　封印解除・奈美",
    "g_omake_1": "第1话　番外・おまけ１",
}


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev_rec = cleaned[-1]
            if prev_rec.get("kind") == "image":
                continue
            if prev_rec.get("kind") == "section" and prev_rec.get("role") == "scene_sep":
                continue
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _parse_scene_file(
    path: Path,
    asset_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        text = path.read_bytes().decode("gb18030", "replace")
    text = _CTRL_RE.sub("", text)

    raw_recs: list[dict[str, Any]] = []
    title = ""
    depth = 0
    cur: dict[str, Any] | None = None
    seen_groups: set[str] = set()
    prev_bg = ""
    lines_since_sep = 0

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        m = X.MES_RE.match(stripped)
        if m and depth == 0:
            head, args = m.group(1), m.group(2).strip()
            first = args.split(",")[0].strip() if args else ""
            if head.startswith("CHA_"):
                kind, speaker = "speech", first
            else:
                kind, speaker = "narration", ""
                if head.startswith("WIN_") and first not in X.NOT_NAMES and X.NAME_OK.match(first):
                    kind, speaker = "speech", first
            cur = {"kind": kind, "speaker": speaker, "buf": []}
            depth = 1
            continue

        if cur is not None:
            if stripped == "}":
                body = "\n".join(x for x in cur["buf"] if x)
                body = _CTRL_RE.sub("", X.clean(body))
                if body and len(body) >= 2:
                    raw_recs.append({"kind": cur["kind"], "speaker": cur["speaker"], "text": body})
                    lines_since_sep += 1
                cur = None
                depth = 0
                continue
            if stripped.startswith("//"):
                continue
            if stripped == "{":
                depth += 1
                continue
            cand = _CTRL_RE.sub("", X.clean(line))
            if cand and X.is_prose(cand):
                cur["buf"].append(cand)
            continue

        mt = X.TITLE_RE.match(stripped)
        if mt:
            t = _CTRL_RE.sub("", mt.group(1).strip())
            if t and not re.fullmatch(r"[―—\-\s]+", t):
                if not title or t.startswith("◇"):
                    title = t.lstrip("◇").strip()
            continue

        if stripped.startswith("//"):
            continue

        mc = _CMD_RE.match(stripped)
        if mc:
            args = mc.group(2)
            for p in args.split(","):
                tok = p.strip().strip('"').lower()
                if tok in asset_map:
                    gid = str(asset_map[tok].get("group_id") or tok)
                    if gid not in seen_groups:
                        seen_groups.add(gid)
                        raw_recs.append({
                            "kind": "image",
                            "asset_id": tok,
                            "caption": str(asset_map[tok].get("caption") or tok),
                            "speaker": "",
                            "text": "",
                        })
                        lines_since_sep = 0
                    prev_bg = tok
                elif re.match(r"^(bg|eb|ec|ed|ef)[0-9a-z_]+$", tok):
                    if tok != prev_bg and lines_since_sep >= 4:
                        raw_recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": "— ✦ —",
                        })
                        lines_since_sep = 0
                    prev_bg = tok

    return _sanitize_records(raw_recs), title


def _parse_root_stmts(path: Path) -> tuple[list[tuple], dict[str, int]]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    stmts: list[tuple] = []
    labels: dict[str, int] = {}
    i = 0
    while i < len(lines):
        line = A.strip_comment(lines[i])
        i += 1
        if not line:
            continue
        ml = A.LABEL.match(line)
        if ml and line.split(":")[0].strip() == ml.group(1):
            labels[ml.group(1)] = len(stmts)
            continue
        mg = A.GOSUB.match(line)
        if mg:
            stmts.append(("gosub", mg.group(1)))
            continue
        mgt = A.GOTO.match(line)
        if mgt:
            stmts.append(("goto", mgt.group(1)))
            continue
        mc = A.COND.match(line)
        if mc:
            stmts.append(("cond", mc.group(1), mc.group(2), mc.group(3)))
            continue
        mf = A.FLAGSET.match(line)
        if mf:
            stmts.append(("flag", mf.group(1), mf.group(2)))
            continue
        msw = _SCRWORK_ADD_RE.match(line)
        if msw:
            stmts.append(("add", msw.group(1), int(msw.group(2))))
            continue
        mm = A.MENU.match(line)
        if mm:
            opts: list[str] = []
            while i < len(lines):
                t = A.strip_comment(lines[i])
                i += 1
                if t == "}":
                    break
                if t:
                    opts.append(_CTRL_RE.sub("", t))
            stmts.append(("menu", opts))
            continue
        ms = A.SWITCH.match(line)
        if ms:
            tgts: list[str] = []
            while i < len(lines):
                t = A.strip_comment(lines[i])
                i += 1
                if t == "}":
                    break
                tgts.extend(t.split())
            stmts.append(("switch", tgts))
            continue
    return stmts, labels


def _cond_str(fn: str, arg: str) -> str:
    fn_u = fn.upper()
    if fn_u in ("IF_FLAG_ON", "IF_SYS_FLAG_ON", "IF_DIC_ON"):
        v = arg.split(",")[0].strip()
        return f"若{v} = 1"
    if fn_u in ("IF_FLAG_OFF", "IF_SYS_FLAG_OFF"):
        v = arg.split(",")[0].strip()
        return f"若{v} = 0"
    if fn == "if_ScrWork_Lt":
        parts = [p.strip() for p in arg.split(",")]
        if len(parts) >= 2:
            return f"若{parts[0]} < {parts[1]}"
    return f"若{arg.strip()} = 1"


def build_graph(as_root: Path, manifest_path: Path) -> dict[str, Any]:
    if not as_root.is_dir():
        raise SystemExit(f"Missing AS root: {as_root}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    asset_map = {a["asset_id"].lower(): a for a in (manifest.get("assets") or []) if not a.get("is_cover")}

    # Index all .as files
    all_files: dict[str, Path] = {}
    prose_paths: dict[str, Path] = {}
    for top in sorted(p for p in as_root.iterdir() if p.is_dir()):
        for f in sorted(top.rglob("*.as")):
            all_files[f.stem] = f
            if top.name not in ("x_cpy", "x_org", "y_blank", "w_end"):
                if "MES" in f.read_text(encoding="utf-8", errors="replace"):
                    prose_paths[f.stem] = f
    for f in sorted(as_root.glob("*.as")):
        all_files[f.stem] = f

    root_parsed: dict[str, tuple[list[tuple], dict[str, int]]] = {}
    root_scripts = {"sce_scr"} | set(A.ROOT_ORDER)
    for stem, p in all_files.items():
        if stem in root_scripts or stem in ("x_cpy", "x_org", "y_blank") or p.parent.name in ("x_cpy", "x_org", "y_blank"):
            root_parsed[stem] = _parse_root_stmts(p)

    def resolve_scene(stem: str, depth: int = 0) -> str | None:
        if depth > 6:
            return None
        if stem in prose_paths:
            return stem
        p = all_files.get(stem)
        if not p:
            return None
        if stem not in root_parsed:
            root_parsed[stem] = _parse_root_stmts(p)
        stmts, _ = root_parsed[stem]
        for st in stmts:
            if st[0] == "gosub":
                r = resolve_scene(st[1], depth + 1)
                if r:
                    return r
        return None

    # Flatten sce_scr.as + all *_root.as
    flat: list[tuple] = []
    flat_labels: dict[str, int] = {}

    def expand_root(rname: str) -> None:
        if rname not in root_parsed:
            root_parsed[rname] = _parse_root_stmts(all_files[rname])
        stmts, labels = root_parsed[rname]
        pos_map: dict[int, int] = {}
        for idx, st in enumerate(stmts):
            pos_map[idx] = len(flat)
            if st[0] == "gosub" and st[1] in root_scripts and st[1] != rname:
                expand_root(st[1])
            elif st[0] == "goto":
                flat.append(("goto", f"{rname}:{st[1]}"))
            elif st[0] == "cond":
                flat.append(("cond", st[1], st[2], f"{rname}:{st[3]}"))
            elif st[0] == "switch":
                flat.append(("switch", [f"{rname}:{t}" for t in st[1]]))
            elif st[0] == "gosub":
                if st[1] == "seal_scr":
                    flat.append(("game_end",))
                else:
                    res = resolve_scene(st[1])
                    flat.append(("scene", res, st[1]) if res else ("noop", st[1]))
            else:
                flat.append(st)
        pos_map[len(stmts)] = len(flat)
        for lbl, idx in labels.items():
            flat_labels[f"{rname}:{lbl}"] = pos_map[idx]

    expand_root("sce_scr")
    game_end_pos = flat_labels.get("sce_scr:L_GAME_END", len(flat))

    # Build call-site CFG by stepping forward from position 0
    # Anchor types: ("scene", pos), ("cond", pos), ("switch", pos), ("end", pos)
    def advance_to_anchor(
        start_pos: int,
        in_end: bool = False,
        init_effects: dict[str, str] | None = None,
    ) -> tuple[str, int, dict[str, str], list[str], str, bool]:
        """Follow linear/goto/flag/add statements to next anchor (scene, cond, switch, or end)."""
        pos = start_pos
        eff = dict(init_effects or {})
        last_opts: list[str] = []
        end_flag = ""
        cur_end = in_end
        seen: set[int] = set()
        while 0 <= pos < len(flat) and pos < game_end_pos and pos not in seen:
            seen.add(pos)
            st = flat[pos]
            kind = st[0]
            if kind == "game_end":
                return ("end", pos, eff, last_opts, end_flag, cur_end)
            if kind == "goto":
                pos = flat_labels[st[1]]
                continue
            if kind == "flag":
                fn, arg = st[1].upper(), st[2]
                val = "=1" if fn.endswith("_ON") else "=0"
                eff[arg] = val
                if arg == "SUF_END":
                    cur_end = (val == "=1")
                if _END_FLAG_RE.match(arg):
                    end_flag = arg
                pos += 1
                continue
            if kind == "add":
                eff[st[1]] = f"+{st[2]}"
                pos += 1
                continue
            if kind == "menu":
                last_opts = st[1]
                pos += 1
                continue
            if kind == "noop":
                pos += 1
                continue
            if kind == "scene":
                return ("scene", pos, eff, last_opts, end_flag, cur_end)
            if kind == "cond":
                _, cfn, carg, clbl = st
                if carg == "SUF_END" and cfn.upper() == "IF_FLAG_ON":
                    if cur_end:
                        return ("end", pos, eff, last_opts, end_flag, cur_end)
                    pos += 1
                    continue
                return ("cond", pos, eff, last_opts, end_flag, cur_end)
            if kind == "switch":
                if not last_opts:
                    for back in range(pos - 1, max(-1, pos - 6), -1):
                        if flat[back][0] == "menu":
                            last_opts = flat[back][1]
                            break
                return ("switch", pos, eff, last_opts, end_flag, cur_end)
            pos += 1
        return ("end", pos, eff, last_opts, end_flag, cur_end)

    # Discover all reachable anchors from pos 0
    start_kind, start_pos, start_eff, _, _, start_end = advance_to_anchor(0, False)
    assert start_kind == "scene", f"Unexpected start anchor: {start_kind}"

    # Map each (kind, pos) -> outgoing transitions
    anchor_edges: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    visited_anchors: set[tuple[str, int, bool]] = set()
    q: deque[tuple[str, int, bool]] = deque([(start_kind, start_pos, start_end)])
    call_sites_by_stem: dict[str, list[int]] = defaultdict(list)
    end_scenes: set[str] = set()
    continuing_scenes: set[str] = set()

    while q:
        akind, apos, ain_end = q.popleft()
        if (akind, apos, ain_end) in visited_anchors:
            continue
        visited_anchors.add((akind, apos, ain_end))

        if akind == "scene":
            stem = flat[apos][1]
            if apos not in call_sites_by_stem[stem]:
                call_sites_by_stem[stem].append(apos)
            nk, np, neff, nopts, nef, nend = advance_to_anchor(apos + 1, ain_end)
            if nk == "end":
                end_scenes.add(stem)
                anchor_edges[(akind, apos)].append({"dst": ("end", np), "eff": neff, "end_flag": nef})
            else:
                continuing_scenes.add(stem)
                anchor_edges[(akind, apos)].append({"dst": (nk, np), "eff": neff, "opts": nopts})
                if (nk, np, nend) not in visited_anchors:
                    q.append((nk, np, nend))

        elif akind == "cond":
            _, fn, arg, tgt_lbl = flat[apos]
            tk, tp, teff, topts, tef, tend = advance_to_anchor(flat_labels[tgt_lbl], ain_end)
            fk, fp, feff, fopts, fef, fend = advance_to_anchor(apos + 1, ain_end)
            anchor_edges[(akind, apos)].append({
                "dst": (tk, tp), "cond": _cond_str(fn, arg), "eff": teff, "opts": topts, "end_flag": tef,
            })
            anchor_edges[(akind, apos)].append({
                "dst": (fk, fp), "cond": "否则", "eff": feff, "opts": fopts, "end_flag": fef,
            })
            for ck, cp, cend in ((tk, tp, tend), (fk, fp, fend)):
                if ck != "end" and (ck, cp, cend) not in visited_anchors:
                    q.append((ck, cp, cend))

        elif akind == "switch":
            tgts = flat[apos][1]
            opts = []
            for back in range(apos - 1, max(-1, apos - 6), -1):
                if flat[back][0] == "menu":
                    opts = flat[back][1]
                    break
            for oi, tgt_lbl in enumerate(tgts):
                ctext = opts[oi] if oi < len(opts) else f"选项{oi + 1}"
                ok, op, oeff, oopts, oef, oend = advance_to_anchor(flat_labels[tgt_lbl], ain_end)
                anchor_edges[(akind, apos)].append({
                    "dst": (ok, op), "choice_text": ctext, "eff": oeff, "opts": oopts, "end_flag": oef,
                })
                if ok != "end" and (ok, op, oend) not in visited_anchors:
                    q.append((ok, op, oend))

    # Build nodes for all 880 prose scenes
    nodes: dict[str, dict[str, Any]] = {}
    for stem, p in sorted(prose_paths.items()):
        recs, parsed_title = _parse_scene_file(p, asset_map)
        title = _DAY_ENTRY_TITLES.get(stem) or parsed_title or stem.replace("_", " ")
        ntype = "scene"
        if stem == _TRUE_END_STEM:
            ntype = "end_true"
        elif stem in _GOOD_END_STEMS or stem in ("seal_f2", "g_omake_2"):
            ntype = "end_good"
        elif stem in end_scenes and stem not in continuing_scenes:
            ntype = "end_bad"
        nodes[stem] = {
            "node_id": stem,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Build edges; for non-scene anchors (cond/switch) create lightweight hubs only when needed
    # First determine which shared scenes have >1 distinct outgoing call-site continuation
    shared_multi: dict[str, list[int]] = {}
    for stem, site_list in call_sites_by_stem.items():
        if len(site_list) <= 1:
            continue
        # Compare outgoing targets
        outs = []
        for sp in site_list:
            e_list = anchor_edges[("scene", sp)]
            sig = tuple((e["dst"], json.dumps(e.get("eff") or {}, sort_keys=True)) for e in e_list)
            outs.append(sig)
        if len(set(outs)) > 1:
            shared_multi[stem] = site_list

    hub_counter = 0

    def get_hub(anchor: tuple[str, int]) -> str:
        nonlocal hub_counter
        ak, ap = anchor
        if ak == "scene":
            return flat[ap][1]
        hid = f"hub_{ak}_{ap}"
        if hid not in nodes:
            hub_counter += 1
            nodes[hid] = {
                "node_id": hid,
                "title": f"分支节点 {ap}",
                "node_type": "hub",
                "records": [],
            }
        return hid

    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, str]] = set()

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "normal",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        ekey = (src, dst, choice_text, condition)
        if ekey in seen_edges:
            return
        seen_edges.add(ekey)
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges),
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Emit edges for all reachable anchors
    for (ak, ap), elist in anchor_edges.items():
        if ak == "scene":
            stem = flat[ap][1]
            if stem in shared_multi:
                # Connect via per-site hub if not terminal
                site_idx = shared_multi[stem].index(ap)
                e0 = elist[0]
                if e0["dst"][0] == "end":
                    continue
                cond = f"若SITE_{stem} = {site_idx}" if site_idx < len(shared_multi[stem]) - 1 else "否则"
                dst_anchor = e0["dst"]
                dst_nid = get_hub(dst_anchor)
                eff = dict(e0.get("eff") or {})
                if dst_anchor[0] == "scene" and flat[dst_anchor[1]][1] in shared_multi:
                    dst_stem = flat[dst_anchor[1]][1]
                    eff[f"SITE_{dst_stem}"] = f"={shared_multi[dst_stem].index(dst_anchor[1])}"
                dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                add_edge(stem, dst_nid, edge_type="cond", condition=cond, effects=eff, is_dead_end=dead)
            else:
                e0 = elist[0]
                if e0["dst"][0] == "end":
                    continue
                dst_anchor = e0["dst"]
                dst_nid = get_hub(dst_anchor)
                eff = dict(e0.get("eff") or {})
                if dst_anchor[0] == "scene" and flat[dst_anchor[1]][1] in shared_multi:
                    dst_stem = flat[dst_anchor[1]][1]
                    eff[f"SITE_{dst_stem}"] = f"={shared_multi[dst_stem].index(dst_anchor[1])}"
                dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                add_edge(stem, dst_nid, edge_type="normal", effects=eff, is_dead_end=dead)

        elif ak in ("cond", "switch"):
            src_nid = get_hub((ak, ap))
            for idx_e, e in enumerate(elist):
                dst_anchor = e["dst"]
                if dst_anchor[0] == "end":
                    # Terminal hub path: skip
                    continue
                dst_nid = get_hub(dst_anchor)
                eff = dict(e.get("eff") or {})
                if dst_anchor[0] == "scene" and flat[dst_anchor[1]][1] in shared_multi:
                    dst_stem = flat[dst_anchor[1]][1]
                    eff[f"SITE_{dst_stem}"] = f"={shared_multi[dst_stem].index(dst_anchor[1])}"
                dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                if ak == "switch":
                    add_edge(
                        src_nid, dst_nid, edge_type="choice",
                        choice_text=e["choice_text"], effects=eff, is_dead_end=dead,
                    )
                else:
                    add_edge(
                        src_nid, dst_nid, edge_type="cond",
                        condition=e["cond"], effects=eff, is_dead_end=dead,
                    )

    # Collapse trivial 1-in/1-out cond hubs or merge single-incoming switch hubs onto their parent scene
    # (Optional: keeping hubs is valid, AND collapsing switch hubs directly onto single-parent scenes makes walkthrough choices crystal clear!)
    in_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    out_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        in_map[e["dst_node"]].append(e)
        out_map[e["src_node"]].append(e)

    to_remove: set[str] = set()
    for nid, n in list(nodes.items()):
        if n["node_type"] != "hub":
            continue
        ins = in_map.get(nid, [])
        outs = out_map.get(nid, [])
        if len(ins) == 1 and ins[0]["edge_type"] == "normal" and not ins[0]["condition"] and len(outs) >= 1:
            parent_edge = ins[0]
            p_src = parent_edge["src_node"]
            if p_src not in to_remove:
                p_eff = parent_edge.get("effects") or {}
                for oe in outs:
                    oe["src_node"] = p_src
                    oe["effects"] = {**p_eff, **(oe.get("effects") or {})}
                edges.remove(parent_edge)
                in_map[nid] = []
                out_map[p_src] = [e for e in out_map[p_src] if e is not parent_edge] + outs
                to_remove.add(nid)

    for nid in to_remove:
        nodes.pop(nid, None)

    # Chain standalone extras: seal_b1..seal_f2 and g_omake_1..2
    seal_chain = ["seal_b1", "seal_d1", "seal_d2", "seal_e1", "seal_f1", "seal_f2"]
    for a, b in zip(seal_chain, seal_chain[1:]):
        if a in nodes and b in nodes:
            add_edge(a, b, edge_type="normal")
    if "g_omake_1" in nodes and "g_omake_2" in nodes:
        add_edge("g_omake_1", "g_omake_2", edge_type="normal")

    # Prune any orphaned unreachable hubs if any remain
    entry_node = flat[start_pos][1]
    seeds = [entry_node, "seal_b1", "g_omake_1"]
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj[e["src_node"]].append(e["dst_node"])
    reach: set[str] = set()
    dq = deque([s for s in seeds if s in nodes])
    while dq:
        u = dq.popleft()
        if u in reach:
            continue
        reach.add(u)
        for v in adj.get(u, []):
            if v not in reach:
                dq.append(v)

    for nid in list(nodes):
        if nid not in reach and nodes[nid]["node_type"] == "hub":
            nodes.pop(nid)
    edges = [e for e in edges if e["src_node"] in nodes and e["dst_node"] in nodes]
    for i, e in enumerate(edges):
        e["order_idx"] = i

    walkthrough_routes = [
        {
            "id": "route_yasumi",
            "part_title": "第一部　保美线（第一～五日目）",
            "divider_title": "■ 保美线",
            "entry": entry_node,
            "target_ends": ["a5_24_00"],
        },
        {
            "id": "route_nami",
            "part_title": "第二部　奈美线（第一～五日目）",
            "divider_title": "■ 奈美线",
            "entry": entry_node,
            "clear_effects": {"SSF_FL_NAMI_SEAL1": "=1"},
            "target_ends": ["b5_18_00"],
        },
        {
            "id": "route_migiwa",
            "part_title": "第三部　汀线（第一～五日目）",
            "divider_title": "■ 汀线",
            "entry": entry_node,
            "clear_effects": {"SSF_FL_KAYA_SEAL1": "=1"},
            "target_ends": ["c5_20_00"],
        },
        {
            "id": "route_kaya",
            "part_title": "第四部　夏夜线（第一～五日目）",
            "divider_title": "■ 夏夜线",
            "entry": entry_node,
            "clear_effects": {"SSF_FL_KAYA_SEAL2": "=1"},
            "target_ends": ["d5_16_00"],
        },
        {
            "id": "route_kohaku",
            "part_title": "第五部　琥珀线（第一～五日目）",
            "divider_title": "■ 琥珀线",
            "entry": entry_node,
            "clear_effects": {"SSF_FL_KOHAKU_SEAL1": "=1"},
            "target_ends": ["e5_18_00"],
        },
        {
            "id": "route_ground",
            "part_title": "第六部　グランド线（True End）",
            "divider_title": "■ グランド线（True End）",
            "entry": entry_node,
            "clear_effects": {"SSF_FL_GROUND_SEAL1": "=1", "SSF_FL_GROUND_SEAL2": "=1"},
            "target_ends": ["f5_16_00"],
        },
        {
            "id": "route_extra",
            "part_title": "第七部　封印解除与附录",
            "divider_title": "■ 封印解除与附录",
            "entry": "seal_b1",
            "extra_entries": ["g_omake_1"],
            "standalone": True,
        },
    ]

    parts = [
        {"id": "part_day1", "title": "第一部　共通线（第一日目）", "entry": entry_node, "stop_nodes": ["a2_01_00"]},
        {"id": "part_day2", "title": "第二部　第二日目（Ａ侧・Ｃ侧）", "entry": "a2_01_00", "stop_nodes": ["a3_01_00", "b3_01_00", "c3_01_00", "d3_01_00", "e3_01_00"]},
        {"id": "part_yasumi", "title": "第三部　保美线（第三～五日目）", "entry": "a3_01_00", "stop_nodes": []},
        {"id": "part_nami", "title": "第四部　奈美线（第三～五日目）", "entry": "b3_01_00", "stop_nodes": []},
        {"id": "part_migiwa", "title": "第五部　汀线（第三～五日目）", "entry": "c3_01_00", "stop_nodes": []},
        {"id": "part_kaya", "title": "第六部　夏夜线（第三～五日目）", "entry": "d3_01_00", "stop_nodes": []},
        {"id": "part_kohaku", "title": "第七部　琥珀线（第三～五日目）", "entry": "e3_01_00", "stop_nodes": []},
        {"id": "part_ground", "title": "第八部　グランド线（第四～五日目）", "entry": "f4_01_00", "stop_nodes": []},
        {"id": "part_extra", "title": "第九部　封印解除与附录", "entry": "seal_b1", "extra_entries": ["g_omake_1"], "standalone": True, "stop_nodes": []},
    ]

    db_assets = [
        {
            "asset_id": a["asset_id"],
            "group_id": a["group_id"],
            "variant_idx": int(a.get("variant_idx") or 0),
            "rel_path": a["rel_path"],
            "mime": a.get("mime") or "image/jpeg",
            "width": int(a.get("width") or 0),
            "height": int(a.get("height") or 0),
            "caption": a.get("caption") or "",
            "is_cover": bool(a.get("is_cover")),
        }
        for a in (manifest.get("assets") or [])
    ]

    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": walkthrough_routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "unity-as",
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": db_assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 077-Aoishiro StoryGraph into SQLite")
    parser.add_argument("--as-root", type=Path, default=DEFAULT_AS_ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.as_root, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(4):
        try:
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
            break
        except Exception as exc:
            if attempt < 3 and "locked" in str(exc).lower():
                time.sleep(1.5 * (attempt + 1))
                continue
            raise

    inline_cgs = sum(sum(1 for r in n["records"] if r.get("kind") == "image") for n in book["nodes"].values())
    scene_seps = sum(sum(1 for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep") for n in book["nodes"].values())
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
