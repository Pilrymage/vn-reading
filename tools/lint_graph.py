#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""StoryGraph Input Contract & Readiness Gate linter.

Evaluates a book in StoryGraphDB across 6 dimensions and assigns a Readiness Tier:
  - Tier 0 (Blocked): Fatal defects; cannot compile in any mode.
  - Tier 1 (Linear / Tree-only): Compiles in `tree` mode, lacks full Tier 2 requirements.
  - Tier 2 (Walkthrough-ready): Passes all 6 dimensions; ready for `walkthrough` mode.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from graph_compile import (  # noqa: E402
    _compute_reachability,
    _eval_condition,
    _extract_condition_vars,
    _extract_event_heading,
    _is_fallback_condition,
)
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

TIER_LABELS = {
    0: "Blocked",
    1: "Linear/Tree-only",
    2: "Walkthrough-ready",
}

_ALLOWED_WHITESPACE_CTRL = {"\n", "\r", "\t"}


def _count_control_chars(text: str) -> int:
    count = 0
    for ch in text:
        code = ord(ch)
        if (code < 32 and ch not in _ALLOWED_WHITESPACE_CTRL) or code == 127:
            count += 1
    return count


def _find_nontrivial_sccs(
    reachable: set[str],
    out_edges: dict[str, list[dict[str, Any]]],
) -> list[set[str]]:
    """Iterative Tarjan's SCC over `reachable` nodes, returning cyclic SCCs."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    sccs: list[set[str]] = []

    for start in sorted(reachable):
        if start in indices:
            continue
        call_stack: list[tuple[str, list[str], int]] = []
        indices[start] = lowlink[start] = index_counter
        index_counter += 1
        tarjan_stack.append(start)
        on_stack.add(start)
        neighbors = [
            e["dst_node"]
            for e in out_edges.get(start, [])
            if e["dst_node"] in reachable
        ]
        call_stack.append((start, neighbors, 0))

        while call_stack:
            v, nbrs, idx = call_stack[-1]
            if idx < len(nbrs):
                call_stack[-1] = (v, nbrs, idx + 1)
                w = nbrs[idx]
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    tarjan_stack.append(w)
                    on_stack.add(w)
                    w_nbrs = [
                        e["dst_node"]
                        for e in out_edges.get(w, [])
                        if e["dst_node"] in reachable
                    ]
                    call_stack.append((w, w_nbrs, 0))
                elif w in on_stack:
                    if indices[w] < lowlink[v]:
                        lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
                if lowlink[v] == indices[v]:
                    comp: set[str] = set()
                    while True:
                        w = tarjan_stack.pop()
                        on_stack.remove(w)
                        comp.add(w)
                        if w == v:
                            break
                    has_self_loop = any(
                        e["dst_node"] == v for e in out_edges.get(v, [])
                    )
                    if len(comp) > 1 or has_self_loop:
                        sccs.append(comp)
    return sccs


def _collect_extra_entries(config: dict[str, Any]) -> list[str]:
    extra: list[str] = []
    for item in (config.get("walkthrough_routes") or []) + (config.get("parts") or []):
        if isinstance(item, dict) and item.get("standalone"):
            if item.get("entry"):
                extra.append(str(item["entry"]))
            for se in item.get("extra_entries") or []:
                se_e = se.get("entry") if isinstance(se, dict) else se
                if se_e:
                    extra.append(str(se_e))
    return extra


def lint_book(
    book: dict[str, Any] | str,
    *,
    db_path: Path | str | None = DEFAULT_DB_PATH,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Evaluate a StoryGraphDB book against the 6-dimension Input Contract."""
    if isinstance(book, str):
        book = StoryGraphDB(db_path).load_book(book)

    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    book_id = str(book.get("book_id") or "")
    title = str(book.get("title") or book_id)
    entry_node = str(book.get("entry_node") or "")
    config = book.get("config") or {}
    if not isinstance(config, dict):
        config = {}
    nodes: dict[str, dict[str, Any]] = book.get("nodes") or {}
    edges: list[dict[str, Any]] = list(book.get("edges") or [])
    assets: list[dict[str, Any]] = list(book.get("assets") or [])

    tier0_errors: list[str] = []
    tier2_errors: list[str] = []
    warnings: list[str] = []

    is_kinetic = bool(config.get("is_kinetic"))
    has_loop_mode = bool(config.get("loop_mode")) or any(
        isinstance(item, dict) and bool(item.get("loop_mode"))
        for item in (config.get("walkthrough_routes") or []) + (config.get("parts") or [])
    )

    # ------------------------------------------------------------------
    # 1. Text Integrity
    # ------------------------------------------------------------------
    d1_t0: list[str] = []
    d1_t2: list[str] = []
    d1_warn: list[str] = []

    node_count = len(nodes)
    total_chars = sum(int(n.get("char_count") or 0) for n in nodes.values())
    ufffd_count = title.count("\ufffd")
    control_char_count = _count_control_chars(title)
    raw_untitled_pagebreaks = 0

    for n in nodes.values():
        ntitle = str(n.get("title") or "")
        ufffd_count += ntitle.count("\ufffd")
        control_char_count += _count_control_chars(ntitle)
        for r in n.get("records") or []:
            for fld in ("text", "speaker", "title", "chapter_title", "caption"):
                val = r.get(fld)
                if val:
                    sval = str(val)
                    ufffd_count += sval.count("\ufffd")
                    control_char_count += _count_control_chars(sval)
            if (
                r.get("kind") == "pagebreak"
                and not r.get("soft")
                and not str(r.get("chapter_title") or "").strip()
            ):
                raw_untitled_pagebreaks += 1

    if node_count == 0 or total_chars == 0:
        d1_t0.append(f"Empty book content (nodes={node_count}, total_chars={total_chars})")
    if ufffd_count > 0:
        d1_t0.append(f"Found {ufffd_count} replacement character(s) U+FFFD")
    if control_char_count > 0:
        d1_t0.append(f"Found {control_char_count} disallowed control character(s)")
    if raw_untitled_pagebreaks > 0:
        msg = f"{raw_untitled_pagebreaks} raw untitled hard pagebreak(s) remain inside nodes"
        d1_t2.append(msg)
        d1_warn.append(f"{msg} (softened at compile time for Tier 1)")

    import_meta = config.get("import_meta")
    if isinstance(import_meta, dict) and import_meta:
        parsed_scripts = import_meta.get("parsed_scripts")
        total_scripts = import_meta.get("total_story_scripts")
        if parsed_scripts is not None and total_scripts is not None:
            if int(parsed_scripts) <= 0:
                d1_t0.append("import_meta.parsed_scripts == 0")
            elif int(parsed_scripts) < int(total_scripts):
                d1_t2.append(
                    f"import_meta incomplete scripts: {parsed_scripts}/{total_scripts}"
                )
        unresolved_jumps = int(import_meta.get("unresolved_jumps") or 0)
        if unresolved_jumps > 0:
            d1_t2.append(f"import_meta.unresolved_jumps == {unresolved_jumps} (expected 0)")
        label_mismatches = int(import_meta.get("label_mismatches") or 0)
        if label_mismatches > 0:
            d1_t2.append(f"import_meta.label_mismatches == {label_mismatches} (expected 0)")

    # ------------------------------------------------------------------
    # 2. Control-Flow Topology (CFG)
    # ------------------------------------------------------------------
    d2_t0: list[str] = []
    d2_t2: list[str] = []
    d2_warn: list[str] = []

    out_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    in_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    dangling_edges = 0
    choice_edges = 0

    for e in edges:
        src = str(e.get("src_node") or "")
        dst = str(e.get("dst_node") or "")
        if src not in nodes or dst not in nodes:
            dangling_edges += 1
            continue
        out_edges[src].append(e)
        in_edges[dst].append(e)
        if e.get("edge_type") == "choice":
            choice_edges += 1

    if dangling_edges > 0:
        d2_t0.append(f"{dangling_edges} edge(s) reference missing src/dst node(s)")

    if not entry_node or entry_node not in nodes:
        d2_t0.append(f"Missing or unknown entry_node: {entry_node!r}")
        reachable, surviving_nodes, dead_end_nodes = set(), set(), set()
    else:
        extra_entries = _collect_extra_entries(config)
        reachable, surviving_nodes, dead_end_nodes = _compute_reachability(
            entry_node, nodes, out_edges, in_edges, extra_entries=extra_entries
        )
        if not reachable:
            d2_t0.append("Zero reachable nodes from entry_node")

    unreachable_nodes = max(0, node_count - len(reachable))
    orphan_allowance = max(5, int(0.02 * node_count))
    if node_count > 0 and reachable and unreachable_nodes > 0:
        if unreachable_nodes > orphan_allowance:
            d2_t2.append(
                f"{unreachable_nodes}/{node_count} unreachable nodes (exceeds {orphan_allowance} orphan allowance)"
            )
        else:
            d2_warn.append(
                f"{unreachable_nodes} unreachable orphan node(s) (< 2% of graph)"
            )

    has_branching = is_kinetic or any(len(out_edges[nid]) > 1 for nid in nodes)
    if not is_kinetic and choice_edges == 0:
        d2_t2.append("choice_edges == 0 (non-kinetic book requires interactive choices)")
    if not has_branching:
        d2_t2.append("No branching nodes (out_deg > 1) and is_kinetic is False")

    end_true_count = sum(1 for n in nodes.values() if n.get("node_type") == "end_true")
    end_good_count = sum(1 for n in nodes.values() if n.get("node_type") == "end_good")
    end_bad_count = sum(1 for n in nodes.values() if n.get("node_type") == "end_bad")
    good_or_true_ends = end_true_count + end_good_count
    if good_or_true_ends == 0:
        d2_t2.append("No end_true or end_good terminal node marked")

    sccs = _find_nontrivial_sccs(reachable, out_edges) if reachable else []
    unguarded_cycles = 0
    for comp in sccs:
        internal = [
            e for u in comp for e in out_edges.get(u, []) if e["dst_node"] in comp
        ]
        exits = [
            e for u in comp for e in out_edges.get(u, []) if e["dst_node"] not in comp
        ]
        has_guard = any(
            (e.get("condition") or "").strip()
            and not _is_fallback_condition(e.get("condition") or "")
            for e in internal + exits
        )
        has_effect = any(bool(e.get("effects")) for e in internal)
        if not exits or (not has_guard and not has_effect):
            unguarded_cycles += 1
    if unguarded_cycles > 0 and not has_loop_mode:
        d2_t2.append(
            f"{unguarded_cycles} unguarded cycle(s) detected without loop_mode"
        )

    # ------------------------------------------------------------------
    # 3. State Semantics
    # ------------------------------------------------------------------
    d3_t0: list[str] = []
    d3_t2: list[str] = []
    d3_warn: list[str] = []

    cond_edges = 0
    invalid_cond_edges = 0
    invalid_effects_edges = 0

    for e in edges:
        eff = e.get("effects")
        if eff is not None and not isinstance(eff, dict):
            invalid_effects_edges += 1
        eff_json = e.get("effects_json")
        if eff_json:
            try:
                parsed_eff = json.loads(eff_json)
                if not isinstance(parsed_eff, dict):
                    invalid_effects_edges += 1
            except Exception:
                invalid_effects_edges += 1

        if e.get("edge_type") == "cond":
            cond_edges += 1
            cond = str(e.get("condition") or "").strip()
            if not cond:
                invalid_cond_edges += 1
                continue
            if not _is_fallback_condition(cond):
                try:
                    _eval_condition(cond, {})
                    clauses = _extract_condition_vars(cond)
                    if not clauses:
                        invalid_cond_edges += 1
                except Exception:
                    invalid_cond_edges += 1

    if invalid_cond_edges > 0:
        d3_t0.append(f"{invalid_cond_edges} cond edge(s) have empty or unparseable condition")
    if invalid_effects_edges > 0:
        d3_t0.append(f"{invalid_effects_edges} edge(s) have invalid effects/effects_json")

    # ------------------------------------------------------------------
    # 4. Scene & Event Signals
    # ------------------------------------------------------------------
    d4_t0: list[str] = []
    d4_t2: list[str] = []
    d4_warn: list[str] = []

    scene_sep_count = 0
    leading_scene_sep_nodes = 0
    trailing_scene_sep_nodes = 0
    adjacent_image_scene_sep = 0
    l1_heading_count = 0

    for n in nodes.values():
        if _extract_event_heading(n) is not None:
            l1_heading_count += 1
        recs = n.get("records") or []
        if recs:
            if recs[0].get("kind") == "section" and recs[0].get("role") == "scene_sep":
                leading_scene_sep_nodes += 1
            if recs[-1].get("kind") == "section" and recs[-1].get("role") == "scene_sep":
                trailing_scene_sep_nodes += 1
        for i, r in enumerate(recs):
            k = r.get("kind")
            if k == "pagebreak" and str(r.get("chapter_title") or "").strip():
                l1_heading_count += 1
            if k == "section" and r.get("role") == "scene_sep":
                scene_sep_count += 1
                prev_is_img = i > 0 and recs[i - 1].get("kind") == "image"
                next_is_img = i + 1 < len(recs) and recs[i + 1].get("kind") == "image"
                if prev_is_img or next_is_img:
                    adjacent_image_scene_sep += 1

    if scene_sep_count == 0:
        d4_t2.append("scene_sep_count == 0 (missing — ✦ — scene separators)")
    else:
        chars_per_sep = total_chars / scene_sep_count
        if chars_per_sep < 300 or chars_per_sep > 8000:
            d4_warn.append(
                f"Scene separator density {chars_per_sep:.0f} chars/sep outside 300..8000 range"
            )
    if leading_scene_sep_nodes > 0:
        d4_t2.append(f"{leading_scene_sep_nodes} node(s) start with a leading scene_sep")
    if trailing_scene_sep_nodes > 0:
        d4_t2.append(f"{trailing_scene_sep_nodes} node(s) end with a trailing scene_sep")
    if adjacent_image_scene_sep > 0:
        d4_t2.append(
            f"{adjacent_image_scene_sep} scene_sep record(s) immediately adjacent to image"
        )
    if l1_heading_count == 0:
        d4_t2.append("l1_heading_count == 0 (no recognizable L1 event heading or chapter_title)")

    # ------------------------------------------------------------------
    # 5. Visual Assets & Inline CG (HARD Tier 2 requirement)
    # ------------------------------------------------------------------
    d5_t0: list[str] = []
    d5_t2: list[str] = []
    d5_warn: list[str] = []

    asset_map: dict[str, dict[str, Any]] = {}
    has_cover = False
    cg_asset_count = 0
    missing_asset_files = 0

    for a in assets:
        aid = str(a.get("asset_id") or "").strip()
        rel_path = str(a.get("rel_path") or "").strip()
        if aid:
            asset_map[aid] = a
        if a.get("is_cover"):
            has_cover = True
        else:
            cg_asset_count += 1
        if not rel_path or not (root / rel_path).is_file():
            missing_asset_files += 1

    inline_cg_count = 0
    broken_asset_refs = 0
    for n in nodes.values():
        for r in n.get("records") or []:
            if r.get("kind") == "image":
                inline_cg_count += 1
                aid = str(r.get("asset_id") or "").strip()
                asset_row = asset_map.get(aid) if aid else None
                if not asset_row:
                    broken_asset_refs += 1
                else:
                    rp = str(asset_row.get("rel_path") or "").strip()
                    if not rp or not (root / rp).is_file():
                        broken_asset_refs += 1

    if broken_asset_refs > 0:
        d5_t0.append(
            f"{broken_asset_refs} inline image record(s) have broken asset_id or missing file"
        )
    if not has_cover:
        d5_t2.append("Missing cover asset (has_cover == False)")
    if cg_asset_count == 0:
        d5_t2.append("cg_asset_count == 0 (no non-cover Event CG assets)")
    if inline_cg_count == 0:
        d5_t2.append("inline_cg_count == 0 (no inline kind='image' CGs mounted in nodes)")
    if missing_asset_files > 0:
        d5_t2.append(f"{missing_asset_files} registered asset file(s) missing on disk")

    # ------------------------------------------------------------------
    # 6. Minimal Route Config
    # ------------------------------------------------------------------
    d6_t0: list[str] = []
    d6_t2: list[str] = []
    d6_warn: list[str] = []

    walkthrough_routes = config.get("walkthrough_routes") or []
    parts_cfg = config.get("parts") or []
    has_walkthrough_routes = isinstance(walkthrough_routes, list) and len(walkthrough_routes) > 0
    has_parts = isinstance(parts_cfg, list) and len(parts_cfg) > 0

    if not has_walkthrough_routes and not is_kinetic and not has_parts:
        d6_t2.append("Missing walkthrough_routes (and neither is_kinetic nor parts configured)")
    elif not has_walkthrough_routes and not is_kinetic:
        d6_warn.append("No explicit walkthrough_routes (compiler will infer routes from parts)")

    missing_cfg_entries = 0
    for item in list(walkthrough_routes) + list(parts_cfg):
        if not isinstance(item, dict):
            continue
        ent = str(item.get("entry") or "").strip()
        if ent and ent not in nodes:
            missing_cfg_entries += 1
        for se in item.get("extra_entries") or []:
            se_e = str(se.get("entry") if isinstance(se, dict) else se).strip()
            if se_e and se_e not in nodes:
                missing_cfg_entries += 1
    if missing_cfg_entries > 0:
        d6_t2.append(f"{missing_cfg_entries} configured route/part entry node(s) missing in nodes")

    # ------------------------------------------------------------------
    # Aggregate Tier & Dimension Status
    # ------------------------------------------------------------------
    def _dim(t0: list[str], t2: list[str], w: list[str]) -> dict[str, Any]:
        if t0 or t2:
            status = "fail"
        elif w:
            status = "warn"
        else:
            status = "pass"
        return {
            "status": status,
            "tier0_ok": len(t0) == 0,
            "tier2_ok": len(t0) == 0 and len(t2) == 0,
            "tier0_errors": t0,
            "tier2_errors": t2,
            "warnings": w,
        }

    dimensions = {
        "text_integrity": _dim(d1_t0, d1_t2, d1_warn),
        "cfg_topology": _dim(d2_t0, d2_t2, d2_warn),
        "state_semantics": _dim(d3_t0, d3_t2, d3_warn),
        "scene_event_signals": _dim(d4_t0, d4_t2, d4_warn),
        "visual_assets_cg": _dim(d5_t0, d5_t2, d5_warn),
        "minimal_route_config": _dim(d6_t0, d6_t2, d6_warn),
    }

    for dim in dimensions.values():
        tier0_errors.extend(dim["tier0_errors"])
        tier2_errors.extend(dim["tier2_errors"])
        warnings.extend(dim["warnings"])

    if tier0_errors:
        tier = 0
    elif tier2_errors:
        tier = 1
    else:
        tier = 2

    chars_per_scene_sep = round(total_chars / scene_sep_count, 1) if scene_sep_count > 0 else None

    return {
        "book_id": book_id,
        "title": title,
        "tier": tier,
        "tier_label": TIER_LABELS[tier],
        "errors": tier0_errors + tier2_errors,
        "tier0_errors": tier0_errors,
        "tier2_errors": tier2_errors,
        "warnings": warnings,
        "dimensions": dimensions,
        "metrics": {
            "node_count": node_count,
            "edge_count": len(edges),
            "total_chars": total_chars,
            "ufffd_count": ufffd_count,
            "control_char_count": control_char_count,
            "raw_untitled_pagebreaks": raw_untitled_pagebreaks,
            "reachable_nodes": len(reachable),
            "surviving_nodes": len(surviving_nodes),
            "dead_end_nodes": len(dead_end_nodes),
            "unreachable_nodes": unreachable_nodes,
            "dangling_edges": dangling_edges,
            "choice_edges": choice_edges,
            "has_branching": has_branching,
            "is_kinetic": is_kinetic,
            "loop_mode": has_loop_mode,
            "end_true_count": end_true_count,
            "end_good_count": end_good_count,
            "end_bad_count": end_bad_count,
            "good_or_true_end_count": good_or_true_ends,
            "scc_count": len(sccs),
            "unguarded_cycles": unguarded_cycles,
            "cond_edges": cond_edges,
            "invalid_cond_edges": invalid_cond_edges,
            "invalid_effects_edges": invalid_effects_edges,
            "scene_sep_count": scene_sep_count,
            "chars_per_scene_sep": chars_per_scene_sep,
            "leading_scene_sep_nodes": leading_scene_sep_nodes,
            "trailing_scene_sep_nodes": trailing_scene_sep_nodes,
            "adjacent_image_scene_sep": adjacent_image_scene_sep,
            "l1_heading_count": l1_heading_count,
            "has_cover": has_cover,
            "cg_asset_count": cg_asset_count,
            "inline_cg_count": inline_cg_count,
            "broken_asset_refs": broken_asset_refs,
            "missing_asset_files": missing_asset_files,
            "has_walkthrough_routes": has_walkthrough_routes,
            "has_parts": has_parts,
        },
    }


def _format_single_report(res: dict[str, Any]) -> str:
    m = res["metrics"]
    lines = [
        f"Book: {res['book_id']} ({res['title']})",
        f"Readiness: Tier {res['tier']} — {res['tier_label']}",
        "",
        "Dimensions:",
    ]
    dim_names = [
        ("text_integrity", "1. Text Integrity"),
        ("cfg_topology", "2. Control-Flow Topology"),
        ("state_semantics", "3. State Semantics"),
        ("scene_event_signals", "4. Scene & Event Signals"),
        ("visual_assets_cg", "5. Visual Assets & Inline CG"),
        ("minimal_route_config", "6. Minimal Route Config"),
    ]
    for key, label in dim_names:
        d = res["dimensions"][key]
        tag = d["status"].upper()
        lines.append(f"  [{tag:4}] {label}")
        for e in d["tier0_errors"]:
            lines.append(f"         ERROR (Tier 0): {e}")
        for e in d["tier2_errors"]:
            lines.append(f"         ERROR (Tier 2): {e}")
        for w in d["warnings"]:
            lines.append(f"         WARN: {w}")

    lines.extend([
        "",
        "Key Metrics:",
        f"  nodes={m['node_count']} (reach={m['reachable_nodes']}, unreach={m['unreachable_nodes']}), "
        f"edges={m['edge_count']} (choice={m['choice_edges']}, cond={m['cond_edges']}), chars={m['total_chars']:,}",
        f"  ends: true={m['end_true_count']} good={m['end_good_count']} bad={m['end_bad_count']}; "
        f"sccs={m['scc_count']} (unguarded={m['unguarded_cycles']})",
        f"  scene_sep={m['scene_sep_count']} (chars/sep={m['chars_per_scene_sep']}), "
        f"l1_headings={m['l1_heading_count']}, raw_pb={m['raw_untitled_pagebreaks']}",
        f"  assets: cover={m['has_cover']}, cg_assets={m['cg_asset_count']}, "
        f"inline_cgs={m['inline_cg_count']}, broken_refs={m['broken_asset_refs']}",
        f"  config: is_kinetic={m['is_kinetic']}, loop_mode={m['loop_mode']}, "
        f"walkthrough_routes={m['has_walkthrough_routes']}, parts={m['has_parts']}",
    ])
    return "\n".join(lines)


def _format_all_report(results: list[dict[str, Any]]) -> str:
    counts = {0: 0, 1: 0, 2: 0}
    for r in results:
        counts[r["tier"]] += 1

    lines = [
        f"StoryGraph Contract Summary ({len(results)} books)",
        f"  Tier 2 (Walkthrough-ready): {counts[2]}",
        f"  Tier 1 (Linear/Tree-only) : {counts[1]}",
        f"  Tier 0 (Blocked)          : {counts[0]}",
        "",
        "| Book ID | Tier | Nodes | Unreach | RawPB | Sep | L1 | Cov | cgA | inCG | Ch | gtEnd | Wk | Missing / Top Errors |",
        "| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :---: | :--- |",
    ]
    for r in results:
        m = r["metrics"]
        errs = r["errors"][:2]
        err_str = "; ".join(errs)
        if len(r["errors"]) > 2:
            err_str += f" (+{len(r['errors']) - 2} more)"
        if not err_str and r["warnings"]:
            err_str = f"WARN: {r['warnings'][0]}"
        lines.append(
            f"| {r['book_id']} | T{r['tier']} | {m['node_count']} | {m['unreachable_nodes']} | "
            f"{m['raw_untitled_pagebreaks']} | {m['scene_sep_count']} | {m['l1_heading_count']} | "
            f"{'Y' if m['has_cover'] else 'N'} | {m['cg_asset_count']} | {m['inline_cg_count']} | "
            f"{m['choice_edges']} | {m['good_or_true_end_count']} | {'Y' if m['has_walkthrough_routes'] else 'N'} | "
            f"{err_str or 'OK'} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Lint StoryGraphDB books against the Input Contract")
    parser.add_argument("book_id", nargs="?", help="Book ID to lint")
    parser.add_argument("--all", action="store_true", help="Lint all books in the database")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of formatted text")
    args = parser.parse_args(argv)

    if not args.all and not args.book_id:
        parser.error("Provide <book_id> or --all")

    db = StoryGraphDB(args.db)
    if args.all:
        books_meta = db.list_books()
        results = [lint_book(db.load_book(bm["book_id"]), db_path=args.db) for bm in books_meta]
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            print(_format_all_report(results))
        return 1 if any(r["tier"] == 0 for r in results) else 0

    book = db.load_book(args.book_id)
    res = lint_book(book, db_path=args.db)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(_format_single_report(res))
    return 0 if res["tier"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
