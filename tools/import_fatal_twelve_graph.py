#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 075-Fatal Twelve (JA) into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 29 `.rpyc` scripts from `scenario.rpa` and character definitions from
`system.rpa!characters.rpyc`, resolving:
  - Japanese speaker display names from `characters.rpyc`
  - True Menu choices, conditional branches (`flags_mhr_koukando`, `flags_route_A..H`),
    and endings (`fTRUE`, `fMIHARU`, `fUNHAPPY`, `fBAD_01..04`, standalone `fNG_plus`)
  - Scene separators (`— ✦ —`) on `Scene` background/time transitions
  - Inline Event CGs matching `data/cg_assets/075-Fatal Twelve/manifest.json`
  - Ruby tag cleanup (`{rb}base{/rb}{rt}reading{/rt}` -> `base`)
"""
from __future__ import annotations

import argparse
import io
import json
import pickletools
import re
import sys
import time
import zlib
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_renpy as RN  # noqa: E402
import engine_renpy_ast as RA  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "075-Fatal Twelve"
BOOK_TITLE = "Fatal Twelve"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\075-Fatal Twelve\Fatal Twelve\game")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_RUBY_RT_RE = re.compile(r"\{rt\}[^{}]*\{/rt\}")
_RUBY_RB_RE = re.compile(r"\{rb\}([^{}]*)\{/rb\}")
_TAG_RE = re.compile(r"\{[^{}]{0,60}\}")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")


class _RichStub(RA.Stub):
    def __setstate__(self, state: Any) -> None:
        if isinstance(state, tuple):
            for part in state:
                if isinstance(part, dict):
                    self.__dict__.update(part)
            self._state_tuple = state
        else:
            super().__setstate__(state)


class _RichUnpickler(RA.StubUnpickler):
    def find_class(self, module: str, name: str):
        if name in RA.CONTAINERS:
            return RA.CONTAINERS[name]
        if module.startswith("renpy"):
            return type(name, (_RichStub,), {})
        if module in ("collections", "builtins", "copyreg"):
            return super(_RichUnpickler, self).find_class(module, name)
        return type(name, (_RichStub,), {})


def _load_rich_ast(blob: bytes) -> Any:
    if blob[: len(RA.MAGIC)] != RA.MAGIC:
        return None
    tbl = RA.slots(blob)
    if 1 not in tbl:
        return None
    off, ln = tbl[1]
    data = zlib.decompress(blob[off : off + ln])
    return _RichUnpickler(io.BytesIO(data), encoding="utf-8").load()


def _load_char_map(system_rpa: Path) -> dict[str, str]:
    raw = system_rpa.read_bytes()
    idx = RN.read_index(raw)
    blob = b"".join(raw[o : o + ln] for o, ln in idx["characters.rpyc"])
    tbl = RA.slots(blob)
    pdata = zlib.decompress(blob[tbl[1][0] : tbl[1][0] + tbl[1][1]])
    strs = [
        arg
        for op, arg, _pos in pickletools.genops(pdata)
        if op.name in ("SHORT_BINUNICODE", "BINUNICODE", "UNICODE")
        and isinstance(arg, str)
        and "FATAL TWELVE" not in arg
        and "characters.rpy" not in arg
    ]
    cmap: dict[str, str] = {}
    for i in range(len(strs) - 1):
        m = re.search(r'Character\s*\(\s*name\s*=\s*_\("([^"]+)"\)', strs[i])
        if m:
            cmap[strs[i + 1]] = m.group(1)
    return cmap


def _clean_text(text: str) -> str:
    s = _RUBY_RT_RE.sub("", text or "")
    s = _RUBY_RB_RE.sub(r"\1", s)
    s = _TAG_RE.sub("", s)
    s = _CTRL_RE.sub("", s)
    s = s.replace("\\", "").strip()
    return s


def _py_source(node: Any) -> str:
    code = getattr(node, "code", None)
    st = getattr(code, "_state_tuple", None)
    if st and len(st) > 1 and isinstance(st[1], str):
        return st[1]
    return ""


def _if_cond_str(cond_obj: Any) -> str:
    if isinstance(cond_obj, RA.Stub):
        args = getattr(cond_obj, "_args", None)
        if args and isinstance(args[0], str):
            return args[0]
    if isinstance(cond_obj, str):
        return cond_obj
    return ""


def _resolve_cg(
    imspec_head: tuple[Any, ...],
    asset_map: dict[str, dict[str, Any]],
    prefix_map: dict[str, list[str]],
) -> str | None:
    if not imspec_head or str(imspec_head[0]) != "ecg":
        return None
    raw_id = "_".join(str(x) for x in imspec_head)
    if raw_id in asset_map:
        return raw_id
    # Try dropping trailing expression/size token or matching shared base prefix
    parts = [str(x) for x in imspec_head]
    for k in range(len(parts), 1, -1):
        cand = "_".join(parts[:k])
        if cand in asset_map:
            return cand
        if cand in prefix_map:
            return prefix_map[cand][0]
    # Try base stem without trailing digits/letters (e.g. ecg_familyrestaurantA1 -> ecg_familyrestaurant)
    if len(parts) >= 2:
        stem = re.sub(r"[A-Z0-9]+$", "", parts[1])
        cand = f"ecg_{stem}"
        if cand in asset_map:
            return cand
        if cand in prefix_map:
            return prefix_map[cand][0]
    return None


def _finalize_records(
    raw_events: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build clean node records: no leading/trailing/adjacent-to-image scene_sep."""
    # First collapse consecutive seps and deduplicate identical consecutive CGs
    filtered: list[dict[str, Any]] = []
    last_cg_group: str | None = None
    for ev in raw_events:
        kind = ev["kind"]
        if kind == "sep":
            if filtered and filtered[-1]["kind"] not in ("sep", "image"):
                filtered.append(ev)
        elif kind == "image":
            aid = ev["asset_id"]
            grp = str((asset_map.get(aid) or {}).get("group_id") or aid)
            if grp == last_cg_group:
                continue
            last_cg_group = grp
            # Drop immediately preceding sep so scene_sep is never adjacent to image
            if filtered and filtered[-1]["kind"] == "sep":
                filtered.pop()
            filtered.append(ev)
        else:
            last_cg_group = None if len(ev["text"]) > 40 else last_cg_group
            filtered.append(ev)

    # Trim leading/trailing sep and sep immediately following an image
    while filtered and filtered[0]["kind"] == "sep":
        filtered.pop(0)
    while filtered and filtered[-1]["kind"] == "sep":
        filtered.pop()

    out: list[dict[str, Any]] = []
    for i, ev in enumerate(filtered):
        if ev["kind"] == "sep":
            prev_img = i > 0 and filtered[i - 1]["kind"] == "image"
            next_img = i + 1 < len(filtered) and filtered[i + 1]["kind"] == "image"
            if prev_img or next_img:
                continue
            if out and out[-1].get("role") == "scene_sep":
                continue
            out.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
        elif ev["kind"] == "image":
            out.append({
                "kind": "image",
                "asset_id": ev["asset_id"],
                "caption": ev.get("caption") or ev["asset_id"],
            })
        else:
            out.append({
                "kind": ev["kind"],
                "speaker": ev.get("speaker", ""),
                "text": ev["text"],
            })

    while out and out[0].get("role") == "scene_sep":
        out.pop(0)
    while out and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


class _ScriptExtractor:
    """Walk AST nodes within a label/script and extract linear or route-filtered events."""

    def __init__(
        self,
        char_map: dict[str, str],
        asset_map: dict[str, dict[str, Any]],
        prefix_map: dict[str, list[str]],
    ) -> None:
        self.char_map = char_map
        self.asset_map = asset_map
        self.prefix_map = prefix_map

    def collect_labels(self, body: Any) -> dict[str, list[Any]]:
        """Collect top-level and nested Label blocks in script."""
        labels: dict[str, list[Any]] = {}
        seen: set[int] = set()

        def walk(node: Any) -> None:
            if node is None:
                return
            if isinstance(node, (list, tuple)):
                for item in node:
                    walk(item)
                return
            if not isinstance(node, RA.Stub) or id(node) in seen:
                return
            seen.add(id(node))
            if type(node).__name__ == "Label":
                nm = getattr(node, "name", "")
                blk = getattr(node, "block", None)
                if nm and isinstance(blk, list):
                    labels[nm] = blk
                walk(blk)
                return
            for k, v in node.__dict__.items():
                if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                    walk(v)

        walk(body)
        return labels

    def extract_block(
        self,
        stmts: list[Any],
        *,
        active_flags: dict[str, bool] | None = None,
        stop_at_menu: bool = False,
        skip_labels: set[str] | None = None,
    ) -> tuple[list[dict[str, Any]], list[tuple[str, str, dict[str, str]]] | None]:
        """Extract events from `stmts`, optionally stopping at first Menu.

        Returns (raw_events, menu_options) where menu_options is list of
        (choice_text, target_label, effects_dict) if stopped at Menu.
        """
        events: list[dict[str, Any]] = []
        last_bg: str | None = None
        menu_out: list[tuple[str, str, dict[str, str]]] | None = None
        seen: set[int] = set()

        def eval_cond(cond: str) -> bool:
            if active_flags is None:
                return True
            c = cond.strip()
            if not c or c == "True":
                return True
            if c == "False":
                return False
            if c == "not _in_replay" or "_in_replay" in c or "config.is_trial" in c:
                return False
            if "persistent." in c:
                return False
            # Evaluate boolean expressions over flags_route_*
            for k, v in active_flags.items():
                c = re.sub(rf"\b{re.escape(k)}\b", str(v), c)
            if re.search(r"\bflags_\w+", c):
                # Unknown flag defaults False unless negated
                c = re.sub(r"\bflags_\w+\b", "False", c)
            try:
                return bool(eval(c, {"__builtins__": {}}, {}))
            except Exception:
                return True

        def walk_list(lst: Any) -> bool:
            nonlocal last_bg, menu_out
            if not isinstance(lst, (list, tuple)):
                return False
            for node in lst:
                if not isinstance(node, RA.Stub) or id(node) in seen:
                    continue
                seen.add(id(node))
                t = type(node).__name__
                if t == "Label":
                    nm = getattr(node, "name", "")
                    if skip_labels and nm in skip_labels:
                        return True
                    # Do not auto-enter nested labels when they belong to separate CFG nodes
                    continue
                elif t == "Say":
                    what = _clean_text(getattr(node, "what", "") or "")
                    who_var = getattr(node, "who", None)
                    speaker = self.char_map.get(str(who_var), "") if who_var else ""
                    if what:
                        kind = "speech" if speaker or what.startswith(("「", "『")) else "narration"
                        events.append({"kind": kind, "speaker": speaker, "text": what})
                elif t == "Scene":
                    imp = getattr(node, "imspec", None)
                    if imp and imp[0]:
                        head = imp[0]
                        if head[0] == "ecg":
                            aid = _resolve_cg(head, self.asset_map, self.prefix_map)
                            if aid:
                                cap = (self.asset_map[aid].get("caption") or aid).strip()
                                events.append({"kind": "image", "asset_id": aid, "caption": cap})
                        else:
                            bg_key = "_".join(str(x) for x in head[:2])
                            if bg_key != last_bg:
                                if last_bg is not None:
                                    events.append({"kind": "sep"})
                                last_bg = bg_key
                elif t == "Show":
                    imp = getattr(node, "imspec", None)
                    if imp and imp[0] and imp[0][0] == "ecg":
                        aid = _resolve_cg(imp[0], self.asset_map, self.prefix_map)
                        if aid:
                            cap = (self.asset_map[aid].get("caption") or aid).strip()
                            events.append({"kind": "image", "asset_id": aid, "caption": cap})
                elif t == "Python":
                    src = _py_source(node)
                    if "set_info_scene" in src or "set_info_date" in src:
                        if events and events[-1]["kind"] not in ("sep", "image"):
                            events.append({"kind": "sep"})
                elif t == "Menu":
                    opts: list[tuple[str, str, dict[str, str]]] = []
                    for it in getattr(node, "items", []) or []:
                        if not isinstance(it, (list, tuple)) or len(it) < 3 or not it[2]:
                            continue
                        cap = _clean_text(str(it[0] or ""))
                        tgt = ""
                        eff: dict[str, str] = {}

                        def scan_choice(blk: Any) -> None:
                            nonlocal tgt
                            if isinstance(blk, (list, tuple)):
                                for x in blk:
                                    scan_choice(x)
                                return
                            if not isinstance(blk, RA.Stub):
                                return
                            ct = type(blk).__name__
                            if ct == "Jump" and not tgt:
                                tgt = str(getattr(blk, "target", ""))
                            elif ct == "Python":
                                psrc = _py_source(blk)
                                if "flags_mhr_koukando += 1" in psrc:
                                    eff["海晴好感度"] = "+1"
                                elif "flags_mhr_koukando = 0" in psrc:
                                    eff["海晴好感度"] = "0"
                            for kv in blk.__dict__.values():
                                if isinstance(kv, (RA.Stub, list, tuple)):
                                    scan_choice(kv)

                        scan_choice(it[2])
                        if cap and tgt:
                            opts.append((cap, tgt, eff))
                    if opts and stop_at_menu:
                        menu_out = opts
                        return True
                elif t == "If":
                    for cond_obj, blk in getattr(node, "entries", []) or []:
                        cstr = _if_cond_str(cond_obj)
                        if eval_cond(cstr):
                            if walk_list(blk):
                                return True
                            break
            return False

        walk_list(stmts)
        return events, menu_out


def _slice_after_label(stmts: list[Any], after_label: str) -> list[Any]:
    """Return statements inside `stmts` appearing after nested `Label(after_label)`."""
    for i, node in enumerate(stmts):
        if isinstance(node, RA.Stub) and type(node).__name__ == "Label" and getattr(node, "name", "") == after_label:
            return stmts[i + 1 :]
    return stmts


def _slice_between_labels(stmts: list[Any], start_label: str | None, end_label: str | None) -> list[Any]:
    """Return statements between `start_label` (or start) and `end_label` (or end)."""
    lo = 0
    if start_label:
        for i, node in enumerate(stmts):
            if isinstance(node, RA.Stub) and type(node).__name__ == "Label" and getattr(node, "name", "") == start_label:
                lo = i + 1
                break
    hi = len(stmts)
    if end_label:
        for i in range(lo, len(stmts)):
            node = stmts[i]
            if isinstance(node, RA.Stub) and type(node).__name__ == "Label" and getattr(node, "name", "") == end_label:
                hi = i
                break
    return stmts[lo:hi]


def _slice_menu_segment(stmts: list[Any], after_label: str | None, menu_idx: int) -> list[Any]:
    """Return statements starting after `after_label` up through the `menu_idx`-th Menu."""
    sub = _slice_after_label(stmts, after_label) if after_label else stmts
    seen_menus = 0
    for i, node in enumerate(sub):
        if isinstance(node, RA.Stub) and type(node).__name__ == "Menu":
            if seen_menus == menu_idx:
                return sub[: i + 1]
            seen_menus += 1
    return sub


def build_graph(game_dir: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map: dict[str, dict[str, Any]] = {a["asset_id"]: a for a in assets if a.get("asset_id")}

    prefix_map: dict[str, list[str]] = {}
    for aid in sorted(asset_map):
        if aid == "cover":
            continue
        parts = aid.split("_")
        for k in range(2, len(parts)):
            prefix_map.setdefault("_".join(parts[:k]), []).append(aid)

    char_map = _load_char_map(game_dir / "system.rpa")
    sraw = (game_dir / "scenario.rpa").read_bytes()
    sidx = RN.read_index(sraw)

    ext = _ScriptExtractor(char_map, asset_map, prefix_map)

    all_labels: dict[str, list[Any]] = {}
    parsed_scripts = 0
    for k, segs in sorted(sidx.items()):
        if not k.endswith(".rpyc"):
            continue
        blob = b"".join(sraw[o : o + ln] for o, ln in segs)
        ast = _load_rich_ast(blob)
        if ast is None:
            continue
        parsed_scripts += 1
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        lbls = ext.collect_labels(body)
        all_labels.update(lbls)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    order_counter: dict[str, int] = {}

    def add_node(
        node_id: str,
        title: str,
        stmts: list[Any],
        *,
        node_type: str = "scene",
        active_flags: dict[str, bool] | None = None,
        stop_at_menu: bool = False,
        extra_events: list[dict[str, Any]] | None = None,
    ) -> list[tuple[str, str, dict[str, str]]] | None:
        raw_ev, menu = ext.extract_block(
            stmts,
            active_flags=active_flags,
            stop_at_menu=stop_at_menu,
        )
        if extra_events:
            raw_ev.extend(extra_events)
        recs = _finalize_records(raw_ev, asset_map)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": f"（{title}）"}]
        chars = sum(len(r.get("text") or "") for r in recs if r.get("kind") in ("speech", "narration", "text"))
        nodes[node_id] = {
            "node_id": node_id,
            "title": title,
            "node_type": node_type,
            "char_count": chars,
            "record_count": len(recs),
            "records": recs,
        }
        return menu

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "seq",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        idx = order_counter.get(src, 0)
        order_counter[src] = idx + 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": idx,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Helper for linear-menu-chain chapters (001, 002, 003, 004, 005_1, 005_2, 008)
    def add_menu_chapter(
        base_label: str,
        chapter_title: str,
        sub_title_prefix: str,
        menu_labels: list[str],  # e.g. ["f001", "f001.s1_end", "f001.s2_end"]
        tail_label: str,
        extra_tail_labels: list[str] | None = None,
        next_target: str | None = None,
    ) -> None:
        for idx, seg_lbl in enumerate(menu_labels):
            seg_stmts = all_labels[seg_lbl]
            seg_title = chapter_title if idx == 0 else f"{sub_title_prefix}（分歧 {idx + 1}）"
            menu = add_node(seg_lbl, seg_title, seg_stmts, stop_at_menu=True)
            assert menu, f"Expected menu in {seg_lbl}"
            next_seg = menu_labels[idx + 1] if idx + 1 < len(menu_labels) else f"{base_label}.tail"
            for cap, tgt, eff in menu:
                add_node(tgt, f"{sub_title_prefix} · {cap}", all_labels[tgt])
                add_edge(seg_lbl, tgt, edge_type="choice", choice_text=cap, effects=eff)
                add_edge(tgt, next_seg)

        tail_stmts = list(all_labels[tail_label])
        for ex in extra_tail_labels or []:
            tail_stmts.extend(all_labels[ex])
        tail_nid = f"{base_label}.tail"
        add_node(tail_nid, f"{sub_title_prefix}（選定）", tail_stmts)
        if next_target:
            add_edge(tail_nid, next_target)

    # 001 (3 menus -> sentei1 -> f002)
    add_menu_chapter(
        "f001",
        "第 1 章 · 第一輪",
        "第一輪",
        ["f001", "f001.s1_end", "f001.s2_end"],
        "f001.s3_end",
        ["sentei1"],
        next_target="f002",
    )

    # 002 (1 menu -> sentei2 -> f003)
    add_menu_chapter(
        "f002",
        "第 2 章 · 第二輪",
        "第二輪",
        ["f002"],
        "f002.s1_end",
        ["sentei2"],
        next_target="f003",
    )

    # 003 (1 menu -> sentei3 -> f004)
    add_menu_chapter(
        "f003",
        "第 3 章 · 第三輪",
        "第三輪",
        ["f003"],
        "f003.s1_end",
        ["sentei3"],
        next_target="f004",
    )

    # 004 (2 menus -> sentei4 -> f005_1)
    add_menu_chapter(
        "f004",
        "第 4 章 · 第四輪",
        "第四輪",
        ["f004", "f004.s1_end"],
        "f004.s2_end",
        ["sentei4"],
        next_target="f005_1",
    )

    # 005_1 (1 menu -> f005_2)
    add_menu_chapter(
        "f005_1",
        "第 5 章 · 第五輪（前篇）",
        "第五輪",
        ["f005_1"],
        "f005_1.s1_end",
        [],
        next_target="f005_2",
    )

    # 005_2 (2 menus -> sentei5 -> f006)
    add_menu_chapter(
        "f005_2",
        "第五輪（後篇）",
        "第五輪",
        ["f005_2", "f005_2.s1_end"],
        "f005_2.s2_end",
        ["sentei5"],
        next_target="f006",
    )

    # 006 (linear -> sentei6 -> f007_1)
    add_node("f006", "第 6 章 · 第六輪", list(all_labels["f006"]) + list(all_labels["sentei6"]))
    add_edge("f006", "f007_1")

    # 007_1: conditional on 海晴好感度 < 6 vs choice in f007_1.s1_start
    add_node("f007_1", "第 7 章 · 第七輪（前篇）", all_labels["f007_1"])
    s1_menu = add_node(
        "f007_1.s1_start",
        "第七輪 · 命运的抉择",
        all_labels["f007_1.s1_start"],
        stop_at_menu=True,
    )
    add_node("f007_1.s1_end_A", "第七輪 · 拒绝条件（Route A）", all_labels["f007_1.s1_end_A"])
    add_node("f007_1.s1_end_B", "第七輪 · 接受条件（Route B）", all_labels["f007_1.s1_end_B"])

    add_edge(
        "f007_1",
        "f007_1.s1_end_B",
        edge_type="cond",
        condition="若海晴好感度 < 6",
        effects={"路线B": "1"},
    )
    add_edge(
        "f007_1",
        "f007_1.s1_start",
        edge_type="cond",
        condition="否则（海晴好感度 ≥ 6）",
    )
    assert s1_menu
    for cap, tgt, _ in s1_menu:
        if tgt == "f007_1.s1_end_A":
            add_edge("f007_1.s1_start", tgt, edge_type="choice", choice_text=cap, effects={"路线A": "1"})
        else:
            add_edge("f007_1.s1_start", tgt, edge_type="choice", choice_text=cap, effects={"路线B": "1"})

    # 007_2 split cleanly into Route A (to f008) and Route B (to fBAD_01)
    f007_2_stmts = list(all_labels["f007_2"]) + list(all_labels["sentei7"])
    add_node(
        "f007_2_A",
        "第七輪（Route A · 選定）",
        f007_2_stmts,
        active_flags={"flags_route_A": True, "flags_route_B": False},
    )
    add_node(
        "f007_2_B",
        "第七輪（Route B · 選定）",
        f007_2_stmts,
        active_flags={"flags_route_A": False, "flags_route_B": True},
    )
    add_edge("f007_1.s1_end_A", "f007_2_A")
    add_edge("f007_1.s1_end_B", "f007_2_B")
    add_edge("f007_2_A", "f008")
    add_edge("f007_2_B", "fBAD_01", is_dead_end=1)

    # 008 (1 menu with 3 choices -> sentei8 -> f009)
    add_menu_chapter(
        "f008",
        "第 8 章 · 第八輪",
        "第八輪",
        ["f008"],
        "f008.s1_end",
        ["sentei8"],
        next_target="f009",
    )

    # 009: Menu 1 -> C (s1_1 -> s1_end_1 -> s1_end_2 (Menu 2)) vs D (s1_2 -> s1_end_2 -> route_D -> sentei9 -> fBAD_02)
    m1_009 = add_node(
        "f009",
        "第 9 章 · 第九輪",
        all_labels["f009"],
        stop_at_menu=True,
    )
    assert m1_009
    add_node("f009.s1_1", "第九輪 · 联系海晴", all_labels["f009.s1_1"])
    add_node("f009.s1_2", "第九輪 · 不联系海晴", all_labels["f009.s1_2"])
    add_edge("f009", "f009.s1_1", edge_type="choice", choice_text=m1_009[0][0], effects={"路线C": "1"})
    add_edge("f009", "f009.s1_2", edge_type="choice", choice_text=m1_009[1][0], effects={"路线D": "1"})

    # Route C continuation: s1_end_1 + s1_end_2 (up to Menu 2)
    m2_009 = add_node(
        "f009.c_m2",
        "第九輪 · 来电抉择",
        list(all_labels["f009.s1_end_1"]) + list(all_labels["f009.s1_end_2"]),
        active_flags={"flags_route_C": True, "flags_route_D": False, "flags_route_E": False},
        stop_at_menu=True,
    )
    assert m2_009
    add_edge("f009.s1_1", "f009.c_m2")

    # Menu 2: 出ない -> s2_1 -> root_E -> fBAD_03; 出る -> s2_2 -> s2_end (Menu 3)
    add_node("f009.s2_1", "第九輪 · 不接电话", all_labels["f009.s2_1"])
    add_node("f009.s2_2", "第九輪 · 接听电话", all_labels["f009.s2_2"])
    add_edge("f009.c_m2", "f009.s2_1", edge_type="choice", choice_text=m2_009[0][0], effects={"路线E": "1"})
    add_edge("f009.c_m2", "f009.s2_2", edge_type="choice", choice_text=m2_009[1][0])

    m3_009 = add_node(
        "f009.s2_end",
        "第九輪 · 通话抉择",
        all_labels["f009.s2_end"],
        stop_at_menu=True,
    )
    assert m3_009
    add_edge("f009.s2_2", "f009.s2_end")

    add_node("f009.s3_1", "第九輪 · 挂断电话", all_labels["f009.s3_1"])
    add_node("f009.s3_2", "第九輪 · 不挂电话", all_labels["f009.s3_2"])
    add_edge("f009.s2_end", "f009.s3_1", edge_type="choice", choice_text=m3_009[0][0])
    add_edge("f009.s2_end", "f009.s3_2", edge_type="choice", choice_text=m3_009[1][0], effects={"路线E": "1"})

    # s3_end + route_D(C branch) + sentei9 -> f010
    c_tail_stmts = (
        list(all_labels["f009.s3_end"])
        + list(all_labels["f009.route_D"])
        + list(all_labels["sentei9"])
    )
    add_node(
        "f009.tail_C",
        "第九輪（選定）",
        c_tail_stmts,
        active_flags={"flags_route_C": True, "flags_route_D": False, "flags_route_E": False},
    )
    add_edge("f009.s3_1", "f009.tail_C")
    add_edge("f009.tail_C", "f010")

    # root_E -> fBAD_03
    add_node(
        "f009.root_E",
        "第九輪（Route E）",
        all_labels["f009.root_E"],
        active_flags={"flags_route_C": True, "flags_route_D": False, "flags_route_E": True},
    )
    add_edge("f009.s2_1", "f009.root_E")
    add_edge("f009.s3_2", "f009.root_E")
    add_edge("f009.root_E", "fBAD_03", is_dead_end=1)

    # Route D -> s1_end_2 -> route_D -> sentei9 -> fBAD_02
    d_tail_stmts = (
        list(all_labels["f009.s1_end_2"])
        + list(all_labels["f009.route_D"])
        + list(all_labels["sentei9"])
    )
    add_node(
        "f009.tail_D",
        "第九輪（Route D · 選定）",
        d_tail_stmts,
        active_flags={"flags_route_C": False, "flags_route_D": True, "flags_route_E": False},
    )
    add_edge("f009.s1_2", "f009.tail_D")
    add_edge("f009.tail_D", "fBAD_02", is_dead_end=1)

    # 010 (linear -> sentei10 -> f011_01)
    add_node("f010", "第 10 章 · 第十輪", list(all_labels["f010"]) + list(all_labels["sentei10"]))
    add_edge("f010", "f011_01")

    # 011_01: Menu 1 -> s1_1 (Menu 2: s2_1 -> G, s2_2 -> H) vs s1_2 (-> F)
    m1_011 = add_node("f011_01", "第 11 章 · 第十一輪（告白）", all_labels["f011_01"], stop_at_menu=True)
    assert m1_011
    m2_011 = add_node("f011_01.s1_1", "第十一輪 · 回应告白", all_labels["f011_01.s1_1"], stop_at_menu=True)
    assert m2_011
    add_node("f011_01.s1_2", "第十一輪 · 无法回应（Route F）", all_labels["f011_01.s1_2"])
    add_node("f011_01.s2_1", "第十一輪 · 与海晴交往（Route G）", all_labels["f011_01.s2_1"])
    add_node("f011_01.s2_2", "第十一輪 · 无法交往（Route H）", all_labels["f011_01.s2_2"])

    # Note exact flags verified from AST: s1_2 sets flags_route_F! s2_1 sets flags_route_G! s2_2 sets flags_route_H!
    add_edge("f011_01", "f011_01.s1_1", edge_type="choice", choice_text=m1_011[0][0])
    add_edge("f011_01", "f011_01.s1_2", edge_type="choice", choice_text=m1_011[1][0], effects={"路线F": "1"})
    add_edge("f011_01.s1_1", "f011_01.s2_1", edge_type="choice", choice_text=m2_011[0][0], effects={"路线G": "1"})
    add_edge("f011_01.s1_1", "f011_01.s2_2", edge_type="choice", choice_text=m2_011[1][0], effects={"路线H": "1"})

    add_node("f011_01F", "第十一輪 · F支（凛火线）", all_labels["f011_01F"])
    add_node("f011_01G", "第十一輪 · G支（海晴线）", all_labels["f011_01G"])
    add_node("f011_01H", "第十一輪 · H支", all_labels["f011_01H"])
    add_edge("f011_01.s1_2", "f011_01F")
    add_edge("f011_01.s2_1", "f011_01G")
    add_edge("f011_01.s2_2", "f011_01H")

    # 011_02 (選定 11) -> F goes to f012_01F; G goes to f011_02GH_G -> f012_01GH_G; H goes to f011_02GH_H -> fBAD_04
    add_node("f011_02", "第十一輪 · 選定 11", list(all_labels["f011_02"]) + list(all_labels["sentei11"]))
    add_edge("f011_01F", "f011_02")
    add_edge("f011_01G", "f011_02")
    add_edge("f011_01H", "f011_02")

    add_node(
        "f011_02GH_G",
        "第十一輪（Route G）",
        all_labels["f011_02GH"],
        active_flags={"flags_route_G": True, "flags_route_H": False},
    )
    add_node(
        "f011_02GH_H",
        "第十一輪（Route H）",
        all_labels["f011_02GH"],
        active_flags={"flags_route_G": False, "flags_route_H": True},
    )
    add_edge("f011_02", "f012_01F", edge_type="cond", condition="若路线F ≠ 0")
    add_edge("f011_02", "f011_02GH_G", edge_type="cond", condition="若路线G ≠ 0")
    add_edge("f011_02", "f011_02GH_H", edge_type="cond", condition="否则（路线H）")

    # 012_01F -> sentei12 -> 012_02 -> fTRUE
    add_node(
        "f012_01F",
        "第 12 章 · 第十二輪（凛火线）",
        list(all_labels["f012_01F"]) + list(all_labels["sentei12"]),
    )
    add_node("f012_02", "第十二輪 · 決戦", all_labels["f012_02"])
    add_edge("f012_01F", "f012_02")
    add_edge("f012_02", "fTRUE")

    # 012_01GH_H -> fBAD_04
    add_node(
        "f012_01GH_H",
        "第 12 章 · 第十二輪（Route H）",
        all_labels["f012_01GH"],
        active_flags={"flags_route_G": False, "flags_route_H": True},
    )
    add_edge("f011_02GH_H", "f012_01GH_H")
    add_edge("f012_01GH_H", "fBAD_04", is_dead_end=1)

    # 012_01GH_G -> Menu 1 -> Menu 2 -> fUNHAPPY / fMIHARU
    m1_gh = add_node(
        "f012_01GH_G",
        "第 12 章 · 第十二輪（海晴线）",
        all_labels["f012_01GH"],
        active_flags={"flags_route_G": True, "flags_route_H": False},
        stop_at_menu=True,
    )
    add_edge("f011_02GH_G", "f012_01GH_G")
    assert m1_gh
    add_node("f012_01GH.s1_1", "第十二輪 · 注意到了", all_labels["f012_01GH.s1_1"])
    add_node("f012_01GH.s1_2", "第十二輪 · 没有注意到", all_labels["f012_01GH.s1_2"])
    add_edge("f012_01GH_G", "f012_01GH.s1_1", edge_type="choice", choice_text=m1_gh[0][0])
    add_edge("f012_01GH_G", "f012_01GH.s1_2", edge_type="choice", choice_text=m1_gh[1][0])

    m2_gh = add_node(
        "f012_01GH.s1_end",
        "第十二輪 · 最终抉择",
        all_labels["f012_01GH.s1_end"],
        stop_at_menu=True,
    )
    assert m2_gh
    add_edge("f012_01GH.s1_1", "f012_01GH.s1_end")
    add_edge("f012_01GH.s1_2", "f012_01GH.s1_end")

    add_node("f012_01GH.s2_1", "第十二輪 · 改变命运", all_labels["f012_01GH.s2_1"])
    add_node("f012_01GH.s2_2", "第十二輪 · 顺其自然", all_labels["f012_01GH.s2_2"])
    add_edge("f012_01GH.s1_end", "f012_01GH.s2_1", edge_type="choice", choice_text=m2_gh[0][0])
    add_edge("f012_01GH.s1_end", "f012_01GH.s2_2", edge_type="choice", choice_text=m2_gh[1][0])
    add_edge("f012_01GH.s2_1", "fUNHAPPY")
    add_edge("f012_01GH.s2_2", "fMIHARU")

    # Endings
    add_node("fTRUE", "TRUE END · 終章", all_labels["fTRUE"], node_type="end_true")
    add_node("fMIHARU", "MIHARU END · 海晴结局", all_labels["fMIHARU"], node_type="end_good")
    add_node("fUNHAPPY", "UNHAPPY END · 未完的命运", all_labels["fUNHAPPY"], node_type="end_good")
    add_node("fBAD_01", "BAD END 01", all_labels["fBAD_01"], node_type="end_bad")
    add_node("fBAD_02", "BAD END 02", all_labels["fBAD_02"], node_type="end_bad")
    add_node("fBAD_03", "BAD END 03", all_labels["fBAD_03"], node_type="end_bad")
    add_node("fBAD_04", "BAD END 04", all_labels["fBAD_04"], node_type="end_bad")
    add_node("fNG_plus", "NG+ · 二周目开场（真央视角）", all_labels["fNG_plus"], node_type="end_good")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(game_dir / "scenario.rpa"),
            "parsed_scripts": parsed_scripts,
            "total_story_scripts": 29,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_01", "title": "第一部　第一輪（001）", "entry": "f001", "stop_nodes": ["f002"]},
            {"id": "part_02", "title": "第二部　第二輪（002）", "entry": "f002", "stop_nodes": ["f003"]},
            {"id": "part_03", "title": "第三部　第三輪（003）", "entry": "f003", "stop_nodes": ["f004"]},
            {"id": "part_04", "title": "第四部　第四輪（004）", "entry": "f004", "stop_nodes": ["f005_1"]},
            {"id": "part_05", "title": "第五部　第五輪（005）", "entry": "f005_1", "stop_nodes": ["f006"]},
            {"id": "part_06", "title": "第六部　第六輪（006）", "entry": "f006", "stop_nodes": ["f007_1"]},
            {"id": "part_07", "title": "第七部　第七輪（007）", "entry": "f007_1", "stop_nodes": ["f008", "fBAD_01"]},
            {"id": "part_08", "title": "第八部　第八輪（008）", "entry": "f008", "stop_nodes": ["f009"]},
            {"id": "part_09", "title": "第九部　第九輪（009）", "entry": "f009", "stop_nodes": ["f010", "fBAD_02", "fBAD_03"]},
            {"id": "part_10", "title": "第十部　第十輪（010）", "entry": "f010", "stop_nodes": ["f011_01"]},
            {"id": "part_11", "title": "第十一部　第十一輪（011）", "entry": "f011_01", "stop_nodes": ["f012_01F", "f012_01GH_G", "f012_01GH_H"]},
            {"id": "part_12", "title": "第十二部　第十二輪（012）", "entry": "f012_01F", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_true",
                "part_title": "第一部　凛火线（True End）",
                "divider_title": "■ 凛火线（True End）",
                "entry": "f001",
                "target_ends": ["fTRUE"],
            },
            {
                "id": "route_miharu",
                "part_title": "第二部　海晴线（Miharu End）",
                "divider_title": "■ 海晴线（Miharu End）",
                "entry": "f001",
                "target_ends": ["fMIHARU"],
            },
            {
                "id": "route_unhappy",
                "part_title": "第三部　悲剧结局（Unhappy End）",
                "divider_title": "■ Unhappy End",
                "entry": "f001",
                "target_ends": ["fUNHAPPY"],
            },
            {
                "id": "route_ng_plus",
                "part_title": "第四部　二周目开场（NG+）",
                "divider_title": "■ 二周目开场（NG+）",
                "entry": "fNG_plus",
                "target_ends": ["fNG_plus"],
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "renpy",
        "entry_node": "f001",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 075-Fatal Twelve StoryGraph into SQLite")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.game_dir, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(5):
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
            if attempt < 4 and ("locked" in str(exc).lower() or "busy" in str(exc).lower()):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise

    chars = sum(n["char_count"] for n in book["nodes"].values())
    cgs = sum(sum(1 for r in n["records"] if r.get("kind") == "image") for n in book["nodes"].values())
    seps = sum(sum(1 for r in n["records"] if r.get("role") == "scene_sep") for n in book["nodes"].values())
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}, inline_cgs={cgs}, scene_seps={seps}, chars={chars:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
