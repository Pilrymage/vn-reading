#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generic directed-multigraph -> standard VN records compiler.

Compiles a book loaded from `StoryGraphDB` into a flat list of `emit.py`
records suitable for `emit.write_book()` and `make_epub.build()`.

All branching logic is driven purely by graph topology and the book's
declarative `config` (no title-specific hardcoding):
  1. Parallel edges between the same (src, dst) list all choices/conditions
     without duplicating the target node body.
  2. Dead-end / Bad-End subgraphs (marked `is_dead_end=1`, `node_type='end_bad'`,
     or unable to reach any non-bad terminal) are extracted into an appendix
     with bidirectional jump links.
  3. Reconverging bubbles are classified by character budget (`long_fork_chars`)
     or explicit `long_forks` config:
       - Short bubbles expand inline (with SequenceMatcher variant diffing for
         highly similar 2-way branches).
       - Long mid-story forks (Plan A) stay in-place as a dedicated TOC chapter
         (`pagebreak` + `chapter_title`) with per-branch anchors and automatic
         cross-links to/from downstream routes.
  4. Irreversible divergence points split cleanly into `part`s with jump links.
  5. Every reachable surviving node is emitted at most once (zero duplication).
"""
from __future__ import annotations

import argparse
import difflib
import heapq
import json
import re
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import branch_judger  # noqa: E402
import emit  # noqa: E402
import make_epub  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402


def _format_edge_label(edge: dict[str, Any], default: str = "继续") -> str:
    choice = (edge.get("choice_text") or "").strip()
    cond = (edge.get("condition") or "").strip()
    effects = edge.get("effects") or {}
    eff_parts = []
    if isinstance(effects, dict):
        for k, v in effects.items():
            eff_parts.append(f"{k}:{v}")
    elif isinstance(effects, list):
        eff_parts.extend(str(x) for x in effects)

    if choice:
        tags = []
        if cond:
            tags.append(f"条件: {cond}")
        if eff_parts:
            tags.append(f"效果: {', '.join(eff_parts)}")
        return f"{choice}（{'；'.join(tags)}）" if tags else choice

    if cond:
        if eff_parts:
            return f"{cond}（效果: {', '.join(eff_parts)}）"
        return cond

    if eff_parts:
        return f"{default}（效果: {', '.join(eff_parts)}）"
    return default


def _format_edges_summary(edges: list[dict[str, Any]], default: str) -> str:
    labels = [_format_edge_label(e, default=default) for e in edges]
    seen: list[str] = []
    for lb in labels:
        if lb not in seen:
            seen.append(lb)
    return " / ".join(seen) if seen else default


_EVENT_DAY_RE = re.compile(
    r"^(序章|终章|第\s*([0-9]+|[一二三四五六七八九十百]+)\s*([日章话幕天]))(?=$|[·・:\s：])"
)
_EVENT_NIGHT_RE = re.compile(
    r"^第\s*([0-9]+|[一二三四五六七八九十百]+)\s*夜(?=$|[·・:\s：])"
)


def _extract_event_heading(node: dict[str, Any]) -> tuple[str, str] | None:
    """Extract a canonical (event_key, chapter_title) for L1 narrative transitions."""
    ntype = (node.get("node_type") or "").strip()
    if ntype in ("hub", "end_bad"):
        return None
    raw_title = (node.get("title") or "").strip()
    if not raw_title:
        return None
    if ntype in ("end_true", "end_good"):
        return (f"end:{raw_title}", raw_title)
    m_night = _EVENT_NIGHT_RE.match(raw_title)
    if m_night:
        return (f"夜:{m_night.group(1)}", raw_title)
    if raw_title == "宵梦月":
        return ("yoiyumetsuki", raw_title)
    if raw_title.startswith(("夏之名残", "知得留老师教室", "琥珀的问答")):
        return (f"extra:{raw_title}", raw_title)
    m = _EVENT_DAY_RE.match(raw_title)
    if not m:
        return None
    head = m.group(1)
    if head == "序章":
        return ("prologue", "序章")
    if head == "终章":
        return ("epilogue", "终章")
    num_str, unit = m.group(2), m.group(3)
    if num_str.isdigit():
        num_val = int(num_str)
        return (f"{unit}:{num_val}", f"第 {num_val} {unit}")
    return (f"{unit}:{num_str}", f"第{num_str}{unit}")


def _compute_reachability(
    entry_node: str,
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    in_edges: dict[str, list[dict[str, Any]]],
    *,
    extra_entries: list[str] | tuple[str, ...] | None = None,
) -> tuple[set[str], set[str], set[str]]:
    """Return (reachable, surviving_nodes, dead_end_nodes)."""
    seeds = [s for s in ([entry_node] + list(extra_entries or ())) if s and s in nodes]
    if not seeds:
        return set(), set(), set()

    reachable: set[str] = set()
    q = deque(seeds)
    while q:
        u = q.popleft()
        if u in reachable or u not in nodes:
            continue
        reachable.add(u)
        for e in out_edges.get(u, []):
            v = e["dst_node"]
            if v in nodes and v not in reachable:
                q.append(v)

    good_terminals = {
        n
        for n in reachable
        if nodes[n]["node_type"] in ("end_true", "end_good")
        or (len(out_edges.get(n, [])) == 0 and nodes[n]["node_type"] != "end_bad")
    }

    if not good_terminals:
        surviving = {n for n in reachable if nodes[n]["node_type"] != "end_bad"}
    else:
        surviving = set(good_terminals)
        rq = deque(good_terminals)
        while rq:
            v = rq.popleft()
            for e in in_edges.get(v, []):
                if e.get("is_dead_end"):
                    continue
                u = e["src_node"]
                if u in reachable and u not in surviving and nodes[u]["node_type"] != "end_bad":
                    surviving.add(u)
                    rq.append(u)

    dead_ends = reachable - surviving
    return reachable, surviving, dead_ends


def _reachable_within(
    start: str,
    out_edges: dict[str, list[dict[str, Any]]],
    allowed: set[str],
    stop_nodes: set[str],
) -> tuple[set[str], dict[str, int]]:
    """BFS from `start` within `allowed`, stopping when hitting `stop_nodes`."""
    dist: dict[str, int] = {}
    if start not in allowed:
        return set(), dist
    q = deque([(start, 0)])
    dist[start] = 0
    while q:
        u, d = q.popleft()
        if u in stop_nodes and u != start:
            continue
        for e in out_edges.get(u, []):
            if e.get("is_dead_end"):
                continue
            v = e["dst_node"]
            if v in allowed and v not in dist:
                dist[v] = d + 1
                q.append((v, d + 1))
    return set(dist.keys()), dist


def _find_reconvergence(
    branch_dsts: list[str],
    out_edges: dict[str, list[dict[str, Any]]],
    allowed: set[str],
    stop_nodes: set[str],
    already_emitted: set[str],
) -> str | None:
    """Find the earliest common descendant of all `branch_dsts`."""
    reach_sets: list[set[str]] = []
    dists: list[dict[str, int]] = []
    for dst in branch_dsts:
        rset, dmap = _reachable_within(dst, out_edges, allowed, stop_nodes)
        reach_sets.append(rset)
        dists.append(dmap)

    if not reach_sets:
        return None
    common = set.intersection(*reach_sets)
    common -= already_emitted
    # A merge point cannot be inside stop_nodes unless it's a valid convergence target,
    # Wait: if branches stop AT stop_nodes, a stop_node itself is not part of the bubble interior.
    common -= stop_nodes
    if not common:
        return None

    # Prefer true reconvergence points (post-dominators that cannot be bypassed
    # by any branch to reach nodes strictly downstream of `m`).
    true_merges: set[str] = set()
    for m in common:
        after_m, _ = _reachable_within(m, out_edges, allowed, stop_nodes)
        after_m -= {m}
        if not after_m:
            true_merges.add(m)
            continue
        bypassed = False
        allowed_wo = allowed - {m}
        for dst in branch_dsts:
            r_wo, _ = _reachable_within(dst, out_edges, allowed_wo, stop_nodes)
            if r_wo & after_m:
                bypassed = True
                break
        if not bypassed:
            true_merges.add(m)

    pool = true_merges if true_merges else common

    # Prefer a pool node not reachable from any other pool node (earliest in topological order)
    # Tie-break by minimum total BFS distance from branch entries.
    candidates = sorted(
        pool,
        key=lambda m: (sum(d.get(m, 10**6) for d in dists), m),
    )
    for m in candidates:
        # Check if any other pool node c can reach m without passing through m
        is_earliest = True
        for c in pool:
            if c == m:
                continue
            r_c, _ = _reachable_within(c, out_edges, allowed, stop_nodes | {m})
            if m in r_c:
                is_earliest = False
                break
        if is_earliest:
            return m
    return candidates[0]


def _collect_bubble_interior(
    start: str,
    merge_node: str | None,
    out_edges: dict[str, list[dict[str, Any]]],
    allowed: set[str],
    stop_nodes: set[str],
    already_emitted: set[str],
) -> set[str]:
    """Nodes reachable from `start` strictly before `merge_node` and `stop_nodes`."""
    stops = set(stop_nodes)
    if merge_node:
        stops.add(merge_node)
    if start in stops:
        return set()
    rset, _ = _reachable_within(start, out_edges, allowed, stops)
    return {x for x in rset if x not in stops and x not in already_emitted}


_FALLBACK_COND_RE = re.compile(r"^(?:否则(?:（[^）]*）)?)?$")
_OP_NORMALIZE = {
    "=": "==",
    "≠": "!=",
    "≥": ">=",
    "≤": "<=",
}


def _is_fallback_condition(cond: str) -> bool:
    return bool(_FALLBACK_COND_RE.match((cond or "").strip()))


def _extract_condition_vars(cond_str: str) -> list[dict[str, Any]]:
    """Extract referenced variable names, operators, and thresholds from `cond_str`."""
    c = (cond_str or "").strip()
    if _is_fallback_condition(c):
        return []
    if c.startswith("若"):
        c = c[1:].strip()
    clauses: list[dict[str, Any]] = []
    for raw_cl in re.split(r"\s+且\s+|\s*&&\s*", c):
        cl = re.sub(r"（[^）]*）$", "", raw_cl.strip()).strip()
        if not cl:
            continue
        m_not = re.match(r"^未达成「(.+)」$", cl)
        if m_not:
            clauses.append({
                "var": m_not.group(1).strip(),
                "op": "==",
                "threshold": 0,
                "rhs_var": None,
            })
            continue
        m_cmp = re.match(
            r"^(.+?)\s*(=|≠|≥|≤|>|<|==|!=|>=|<=)\s*(-?\d+|.+)$",
            cl,
        )
        if m_cmp:
            lhs = m_cmp.group(1).strip()
            op = _OP_NORMALIZE.get(m_cmp.group(2), m_cmp.group(2))
            rhs = m_cmp.group(3).strip()
            if re.match(r"^-?\d+$", rhs):
                clauses.append({
                    "var": lhs,
                    "op": op,
                    "threshold": int(rhs),
                    "rhs_var": None,
                })
            else:
                clauses.append({
                    "var": lhs,
                    "op": op,
                    "threshold": None,
                    "rhs_var": rhs,
                })
            continue
        clauses.append({
            "var": cl,
            "op": "!=",
            "threshold": 0,
            "rhs_var": None,
        })
    return clauses


def _eval_condition_clause(
    clause: str,
    state: dict[str, int],
    *,
    unwritable_vars: set[str] | None = None,
) -> bool:
    """Evaluate one atomic condition clause against integer variable `state`."""
    c = re.sub(r"（[^）]*）$", "", clause.strip()).strip()
    if not c:
        return True
    m_not = re.match(r"^未达成「(.+)」$", c)
    if m_not:
        v = m_not.group(1).strip()
        if unwritable_vars and v in unwritable_vars:
            return True
        return state.get(v, 0) == 0
    m_cmp = re.match(
        r"^(.+?)\s*(=|≠|≥|≤|>|<|==|!=|>=|<=)\s*(-?\d+|.+)$",
        c,
    )
    if m_cmp:
        lhs = m_cmp.group(1).strip()
        op = m_cmp.group(2)
        rhs = m_cmp.group(3).strip()
        is_rhs_int = bool(re.match(r"^-?\d+$", rhs))
        if unwritable_vars and (lhs in unwritable_vars or (not is_rhs_int and rhs in unwritable_vars)):
            return True
        lv = state.get(lhs, 0)
        rv = int(rhs) if is_rhs_int else state.get(rhs, 0)
        if op in ("=", "=="):
            return lv == rv
        if op in ("≠", "!="):
            return lv != rv
        if op in ("≥", ">="):
            return lv >= rv
        if op in ("≤", "<="):
            return lv <= rv
        if op == ">":
            return lv > rv
        if op == "<":
            return lv < rv
    if unwritable_vars and c in unwritable_vars:
        return True
    return state.get(c, 0) != 0


def _eval_condition(
    cond: str,
    state: dict[str, int],
    *,
    unwritable_vars: set[str] | None = None,
) -> bool:
    """Evaluate a readable condition expression (e.g. `若A ≥ 1 且 B = 0`)."""
    c = (cond or "").strip()
    if _is_fallback_condition(c):
        return True
    if c.startswith("若"):
        c = c[1:].strip()
    clauses = [p.strip() for p in re.split(r"\s+且\s+|\s*&&\s*", c) if p.strip()]
    return all(_eval_condition_clause(cl, state, unwritable_vars=unwritable_vars) for cl in clauses)


def _apply_effects(
    effects: Any,
    state: dict[str, int],
    *,
    skip_vars: set[str] | None = None,
) -> dict[str, int]:
    """Return updated variable state after applying edge `effects`."""
    if not isinstance(effects, dict) or not effects:
        return state
    ns = dict(state)
    for k, v in effects.items():
        if str(k).startswith("%clear_"):
            continue
        if skip_vars and k in skip_vars:
            continue
        vs = str(v).strip()
        try:
            if vs.startswith("+"):
                ns[k] = ns.get(k, 0) + int(vs[1:])
            elif vs.startswith("-"):
                ns[k] = ns.get(k, 0) - int(vs[1:])
            elif vs.startswith("="):
                ns[k] = int(vs[1:])
            else:
                ns[k] = int(vs)
        except ValueError:
            continue
    return ns


def _analyze_def_use(
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    entry_node: str,
) -> tuple[set[str], dict[str, list[tuple[str, str, str]]], dict[str, list[tuple[str, str, dict[str, Any]]]]]:
    """Run single-pass Def-Use analysis from `entry_node` (excluding back-edges).

    Returns `(v_persist, defs, uses)` where `v_persist` contains all variables
    whose write happens outside a single-pass forward path to a downstream read,
    or whose required threshold exceeds the maximum gain along any single DAG path.
    """
    if not entry_node or entry_node not in nodes:
        return set(), {}, {}

    # 1. Identify back-edges via DFS from entry_node
    dfs_state: dict[str, int] = {}
    back_edges: set[tuple[str, int]] = set()
    sys.setrecursionlimit(max(sys.getrecursionlimit(), len(nodes) + 500))

    def _dfs_back(u: str) -> None:
        dfs_state[u] = 1
        for idx, e in enumerate(out_edges.get(u, [])):
            v = e["dst_node"]
            if v not in nodes:
                continue
            st = dfs_state.get(v, 0)
            if st == 1:
                back_edges.add((u, idx))
            elif st == 0:
                _dfs_back(v)
        dfs_state[u] = 2

    _dfs_back(entry_node)

    # 2. Build forward DAG excluding back-edges
    fwd_adj: dict[str, list[str]] = defaultdict(list)
    fwd_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for u, elist in out_edges.items():
        for idx, e in enumerate(elist):
            v = e["dst_node"]
            if v not in nodes or (u, idx) in back_edges:
                continue
            fwd_adj[u].append(v)
            fwd_edges[u].append(e)

    reach_cache: dict[str, set[str]] = {}

    def _reach(start: str) -> set[str]:
        if start in reach_cache:
            return reach_cache[start]
        seen = {start}
        dq = deque([start])
        while dq:
            x = dq.popleft()
            for y in fwd_adj.get(x, []):
                if y not in seen:
                    seen.add(y)
                    dq.append(y)
        reach_cache[start] = seen
        return seen

    main_nodes = _reach(entry_node)

    # 3. Collect all defs and uses on edges reachable from entry_node
    defs: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    uses: dict[str, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)
    for u in main_nodes:
        for e in out_edges.get(u, []):
            v = e["dst_node"]
            if v not in nodes:
                continue
            for k, val in (e.get("effects") or {}).items():
                if not str(k).startswith("%clear_"):
                    defs[str(k)].append((u, v, str(val)))
            for cl in _extract_condition_vars(e.get("condition") or ""):
                uses[cl["var"]].append((u, v, cl))
                if cl["rhs_var"]:
                    uses[cl["rhs_var"]].append((u, v, cl))

    # 4. Topological order for single-path max accumulation check
    in_deg: dict[str, int] = {u: 0 for u in main_nodes}
    for u in main_nodes:
        for v in fwd_adj.get(u, []):
            if v in in_deg:
                in_deg[v] += 1
    topo: list[str] = []
    dq_topo = deque([u for u, d in in_deg.items() if d == 0])
    while dq_topo:
        u = dq_topo.popleft()
        topo.append(u)
        for v in fwd_adj.get(u, []):
            if v in in_deg:
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    dq_topo.append(v)

    def _max_single_path_gain(var: str, target_u: str) -> int:
        best: dict[str, int] = {entry_node: 0}
        for u in topo:
            if u not in best or u == target_u:
                continue
            bu = best[u]
            for e in fwd_edges.get(u, []):
                v = e["dst_node"]
                delta = 0
                raw_val = (e.get("effects") or {}).get(var)
                if raw_val is not None:
                    vs = str(raw_val).strip()
                    try:
                        if vs.startswith("+"):
                            delta = int(vs[1:])
                        elif vs.startswith("="):
                            delta = int(vs[1:]) - bu
                    except ValueError:
                        delta = 0
                if bu + delta > best.get(v, -10**9):
                    best[v] = bu + delta
        return best.get(target_u, 0)

    # 5. Classify cross-loop persistent variables
    v_persist: set[str] = set()
    for var, def_list in defs.items():
        if var not in uses:
            continue
        use_list = uses[var]
        for _u1, v1, _val in def_list:
            r_v1 = _reach(v1)
            for u2, _v2, cl in use_list:
                if u2 not in r_v1:
                    v_persist.add(var)
                    break
                if cl["var"] == var and cl["threshold"] is not None and cl["op"] in (">=", ">"):
                    tgt = cl["threshold"] + (1 if cl["op"] == ">" else 0)
                    if tgt > 1 and _max_single_path_gain(var, u2) < tgt:
                        v_persist.add(var)
                        break
            if var in v_persist:
                break

    return v_persist, dict(defs), dict(uses)


def _discover_persistent_vars(
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    entry_node: str,
) -> set[str]:
    """Return the set of cross-loop persistent variable names discovered by Def-Use analysis."""
    v_persist, _, _ = _analyze_def_use(nodes, out_edges, entry_node)
    return v_persist


def _available_walkthrough_edges(
    u: str,
    out_edges: dict[str, list[dict[str, Any]]],
    surviving_nodes: set[str],
    state: dict[str, int],
    *,
    ignore_conditions: bool = False,
    unwritable_vars: set[str] | None = None,
    allow_bad_end: bool = False,
    nodes: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return outgoing surviving edges available from `u` under `state`."""
    elist = [
        e for e in out_edges.get(u, [])
        if not e.get("is_dead_end")
        and e["dst_node"] in surviving_nodes
        and (allow_bad_end or nodes is None or nodes[e["dst_node"]].get("node_type") != "end_bad")
    ]
    if ignore_conditions:
        return elist

    pre_conds = [
        e for e in elist
        if not (e.get("choice_text") or "").strip()
        and not _is_fallback_condition(e.get("condition") or "")
    ]
    for e in pre_conds:
        if _eval_condition(e.get("condition") or "", state):
            return [e]

    choices = [e for e in elist if (e.get("choice_text") or "").strip()]
    if choices:
        return [
            e for e in choices
            if _eval_condition(e.get("condition") or "", state, unwritable_vars=unwritable_vars)
        ]

    fallbacks = [
        e for e in elist
        if not (e.get("choice_text") or "").strip()
        and _is_fallback_condition(e.get("condition") or "")
    ]
    if fallbacks:
        return fallbacks[:1]

    if unwritable_vars:
        for e in pre_conds:
            if _eval_condition(e.get("condition") or "", state, unwritable_vars=unwritable_vars):
                return [e]
    return []


def _can_reach_target_end(
    start: str,
    target_ends: set[str],
    init_state: dict[str, int],
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    surviving_nodes: set[str],
    *,
    ignore_conditions: bool = False,
) -> bool:
    """Return True if any node in `target_ends` is reachable from `start` under `init_state`."""
    if not target_ends or start in target_ends:
        return True
    stack: list[tuple[str, dict[str, int]]] = [(start, init_state)]
    visited: set[tuple[str, tuple[tuple[str, int], ...]]] = set()
    steps = 0
    while stack:
        u, st = stack.pop()
        steps += 1
        if steps > 50000:
            break
        if u in target_ends:
            return True
        st_key = (u, tuple(sorted((k, v) for k, v in st.items() if v != 0)))
        if st_key in visited:
            continue
        visited.add(st_key)
        for e in reversed(
            _available_walkthrough_edges(
                u, out_edges, surviving_nodes, st, ignore_conditions=ignore_conditions
            )
        ):
            v = e["dst_node"]
            if v not in nodes or nodes[v]["node_type"] == "end_bad":
                continue
            stack.append((v, _apply_effects(e.get("effects"), st)))
    return False


def _solve_pre_route_path(
    entry_node: str,
    route_entry: str,
    target_ends: set[str],
    init_persistent: dict[str, int],
    forbidden_entries: set[str],
    prior_paths: list[list[tuple[str, dict[str, Any], str]]],
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    surviving_nodes: set[str],
) -> tuple[list[tuple[str, dict[str, Any], str]], dict[str, int]]:
    """Find a valid linear path from `entry_node` to `route_entry` maximizing reuse of `prior_paths`."""
    prior_edges_by_src: dict[str, set[str]] = defaultdict(set)
    prior_nodes: set[str] = set()
    for p in prior_paths:
        for u, _, v in p:
            prior_edges_by_src[u].add(v)
            prior_nodes.add(u)
            prior_nodes.add(v)

    def _run_search(*, ignore_conditions: bool) -> tuple[list[tuple[str, dict[str, Any], str]], dict[str, int]] | None:
        init_state = dict(init_persistent)
        # Cost tuple: (novel_nodes, divergences_from_prior, choice_order_sum, steps, tie)
        pq: list[tuple[int, int, int, int, int, str, dict[str, int], list[tuple[str, dict[str, Any], str]]]] = [
            (0, 0, 0, 0, 0, entry_node, init_state, [])
        ]
        visited: set[tuple[str, tuple[tuple[str, int], ...]]] = set()
        counter = 0
        while pq:
            novel, div_cnt, ord_sum, steps, _, u, st, path = heapq.heappop(pq)
            if u == route_entry:
                if _can_reach_target_end(
                    route_entry,
                    target_ends,
                    st,
                    nodes,
                    out_edges,
                    surviving_nodes,
                    ignore_conditions=ignore_conditions,
                ):
                    return path, st
                continue
            if u in forbidden_entries and u != entry_node:
                continue
            st_key = (u, tuple(sorted((k, v) for k, v in st.items() if v != 0)))
            if st_key in visited:
                continue
            visited.add(st_key)

            avail = _available_walkthrough_edges(
                u, out_edges, surviving_nodes, st, ignore_conditions=ignore_conditions
            )
            for idx, e in enumerate(avail):
                v = e["dst_node"]
                if v not in nodes or nodes[v]["node_type"] == "end_bad":
                    continue
                nst = _apply_effects(e.get("effects"), st)
                is_novel = 1 if (prior_paths and v not in prior_nodes) else 0
                is_div = 1 if (u in prior_edges_by_src and v not in prior_edges_by_src[u]) else 0
                counter += 1
                heapq.heappush(
                    pq,
                    (novel + is_novel, div_cnt + is_div, ord_sum + idx, steps + 1, counter, v, nst, path + [(u, e, v)]),
                )
        return None

    res = _run_search(ignore_conditions=False)
    if res is not None:
        return res
    res = _run_search(ignore_conditions=True)
    if res is not None:
        return res
    raise RuntimeError(f"Could not find valid pre-route path from {entry_node!r} to {route_entry!r}")


_CN_NUMS = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]


def _cn_part_num(idx: int) -> str:
    if 1 <= idx <= 10:
        return _CN_NUMS[idx]
    return str(idx)


def _resolve_walkthrough_routes(
    book: dict[str, Any],
    config: dict[str, Any],
    nodes: dict[str, dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    surviving_nodes: set[str],
) -> list[dict[str, Any]]:
    """Resolve ordered walkthrough routes from explicit config or leaf parts."""
    entry_node = book.get("entry_node") or ""
    title = book.get("title") or book["book_id"]

    raw_routes = config.get("walkthrough_routes") or []
    routes: list[dict[str, Any]] = []
    if raw_routes:
        for idx, r in enumerate(raw_routes, 1):
            r_entry = r.get("entry") or ""
            if not r_entry or r_entry not in nodes:
                continue
            p_title = r.get("part_title") or r.get("title") or f"第{_cn_part_num(idx)}部　{r_entry}"
            raw_div = r.get("divider_title") or ""
            if not raw_div:
                clean_t = re.sub(r"^第[一二三四五六七八九十\d]+部[\s　]*", "", p_title).strip()
                raw_div = f"■ {clean_t}" if clean_t else f"■ {p_title}"
            raw_extras = []
            for se in r.get("extra_entries") or []:
                if isinstance(se, str):
                    se = {"entry": se}
                se_entry = se.get("entry") or ""
                if not se_entry or se_entry not in nodes:
                    continue
                se_div = se.get("divider_title") or se.get("title") or nodes[se_entry].get("title") or f"■ {se_entry}"
                if not se_div.startswith("■"):
                    se_div = f"■ {se_div}"
                raw_extras.append({
                    "entry": se_entry,
                    "divider_title": se_div,
                    "target_ends": set(se.get("target_ends") or []),
                    "clear_effects": dict(se.get("clear_effects") or {}),
                })
            routes.append({
                "id": str(r.get("id") or f"route_{idx}"),
                "part_title": p_title,
                "divider_title": raw_div,
                "entry": r_entry,
                "target_ends": set(r.get("target_ends") or []),
                "clear_effects": dict(r.get("clear_effects") or {}),
                "standalone": bool(r.get("standalone")),
                "loop_mode": bool(r.get("loop_mode")),
                "loop_hub": str(r.get("loop_hub") or ""),
                "extra_entries": raw_extras,
                "avoid_nodes": set(r.get("avoid_nodes") or []),
            })
    else:
        raw_parts = config.get("parts") or []
        leaf_parts = [
            p for p in raw_parts
            if p.get("entry") and p["entry"] in nodes and not p.get("stop_nodes")
        ]
        if len(leaf_parts) > 1:
            leaf_parts = [p for p in leaf_parts if p["entry"] != entry_node] or leaf_parts
        if not leaf_parts and entry_node and entry_node in nodes:
            v_p, _, uses_p = _analyze_def_use(nodes, out_edges, entry_node)
            has_multi_wave = len(v_p) >= 2 and any(
                sum(
                    1 for e in el
                    if not e.get("is_dead_end")
                    and e.get("edge_type") == "cond"
                    and any(cl["var"] in v_p for cl in _extract_condition_vars(e.get("condition") or ""))
                ) >= 2
                for el in out_edges.values()
            )
            leaf_parts = [{
                "id": "main",
                "title": title,
                "entry": entry_node,
                "loop_mode": has_multi_wave,
            }]
        for idx, p in enumerate(leaf_parts, 1):
            raw_t = (p.get("title") or p.get("id") or f"路线 {idx}").strip()
            clean_t = re.sub(r"^(?:第[一二三四五六七八九十\d]+部[\s　]*|[^：:]+[：:])", "", raw_t).strip() or raw_t
            p_title = f"第{_cn_part_num(idx)}部　{clean_t}"
            routes.append({
                "id": str(p.get("id") or f"route_{idx}"),
                "part_title": p_title,
                "divider_title": f"■ {clean_t}",
                "entry": p["entry"],
                "target_ends": set(p.get("target_ends") or []),
                "clear_effects": dict(p.get("clear_effects") or {}),
                "standalone": bool(p.get("standalone")),
                "loop_mode": bool(p.get("loop_mode")),
                "loop_hub": str(p.get("loop_hub") or ""),
                "extra_entries": [],
            })

    all_entries = {r["entry"] for r in routes} | {
        se["entry"] for r in routes for se in r.get("extra_entries") or []
    }

    def _infer_entry_meta(entry_nid: str, target_ends: set[str], clear_effects: dict[str, str]) -> tuple[set[str], dict[str, str]]:
        other_entries = all_entries - {entry_nid}
        if not target_ends or not clear_effects:
            sub_nodes: set[str] = set()
            q = deque([entry_nid])
            while q:
                u = q.popleft()
                if u in sub_nodes or u not in surviving_nodes:
                    continue
                if u != entry_nid and u in other_entries:
                    continue
                sub_nodes.add(u)
                for e in out_edges.get(u, []):
                    if not e.get("is_dead_end") and e["dst_node"] in surviving_nodes:
                        q.append(e["dst_node"])
            if not target_ends:
                true_ends = {u for u in sub_nodes if nodes[u]["node_type"] == "end_true"}
                if not true_ends:
                    true_ends = {u for u in sub_nodes if nodes[u]["node_type"] == "end_good"}
                if not true_ends:
                    true_ends = {
                        u for u in sub_nodes
                        if not any(
                            not e.get("is_dead_end") and e["dst_node"] in surviving_nodes
                            for e in out_edges.get(u, [])
                        )
                    }
                target_ends = true_ends
            if not clear_effects:
                inferred_eff: dict[str, str] = {}
                for te in sorted(target_ends):
                    for e in out_edges.get(te, []):
                        for k, v in (e.get("effects") or {}).items():
                            if "通关" in str(k) or "clear" in str(k).lower():
                                inferred_eff[k] = str(v)
                    if inferred_eff:
                        break
                clear_effects = inferred_eff
        return target_ends, clear_effects

    for r in routes:
        r["target_ends"], r["clear_effects"] = _infer_entry_meta(
            r["entry"], r["target_ends"], r["clear_effects"]
        )
        for se in r.get("extra_entries") or []:
            se["target_ends"], se["clear_effects"] = _infer_entry_meta(
                se["entry"], se["target_ends"], se["clear_effects"]
            )
    return routes


_TEXT_KINDS = {"speech", "narration", "choice", "text"}


def _norm_text(txt: str) -> str:
    return re.sub(r"\s+", " ", (txt or "").strip())


def _char_bigrams(txt: str) -> set[str]:
    if len(txt) < 2:
        return {txt} if txt else set()
    return {txt[i : i + 2] for i in range(len(txt) - 1)}


def _bigram_jaccard(bg_a: set[str], bg_b: set[str]) -> float:
    if not bg_a or not bg_b:
        return 0.0
    inter = len(bg_a & bg_b)
    if not inter:
        return 0.0
    return inter / (len(bg_a) + len(bg_b) - inter)


def _text_fuzzy_sim(ta: str, tb: str, bg_a: set[str] | None = None, bg_b: set[str] | None = None) -> float:
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 1.0
    bga = bg_a if bg_a is not None else _char_bigrams(ta)
    bgb = bg_b if bg_b is not None else _char_bigrams(tb)
    jacc = _bigram_jaccard(bga, bgb)
    # Fast reject for clearly unrelated strings of non-trivial length
    if jacc < 0.15 and len(ta) > 6 and len(tb) > 6:
        return jacc
    seq = difflib.SequenceMatcher(None, ta, tb).ratio()
    return max(jacc, seq)


def _img_group_key(rec: dict[str, Any]) -> str:
    return str(rec.get("group_id") or rec.get("asset_id") or rec.get("src") or "").strip()


def _record_fuzzy_sim(
    ra: dict[str, Any],
    rb: dict[str, Any],
    ta: str,
    tb: str,
    bga: set[str],
    bgb: set[str],
) -> float:
    ka = ra.get("kind", "text")
    kb = rb.get("kind", "text")
    if ka == "image" or kb == "image":
        if ka == "image" and kb == "image":
            ga = _img_group_key(ra)
            gb = _img_group_key(rb)
            return 1.0 if (ga and ga == gb) else 0.0
        return 0.0
    if ka not in _TEXT_KINDS or kb not in _TEXT_KINDS:
        if ka == kb == "section":
            return 1.0 if ((ra.get("role") or "") == (rb.get("role") or "") and ta == tb) else 0.0
        return 1.0 if (ka == kb and ta == tb) else 0.0
    sa = (ra.get("speaker") or "").strip()
    sb = (rb.get("speaker") or "").strip()
    if sa and sb and sa != sb:
        if _text_fuzzy_sim(sa, sb) < 0.5:
            return 0.0
    return _text_fuzzy_sim(ta, tb, bga, bgb)


def _fuzzy_align_opcodes(
    recs_a: list[dict[str, Any]],
    recs_b: list[dict[str, Any]],
    sim_threshold: float = 0.45,
) -> list[tuple[str, int, int, int, int]]:
    """Banded DP alignment using character-level fuzzy similarity.

    Returns SequenceMatcher-style opcodes: ("equal"|"diff", i1, i2, j1, j2).
    """
    m, n = len(recs_a), len(recs_b)
    if m == 0 and n == 0:
        return []
    if m == 0:
        return [("diff", 0, 0, 0, n)]
    if n == 0:
        return [("diff", 0, m, 0, 0)]

    ta_list = [_norm_text(r.get("text") or "") for r in recs_a]
    tb_list = [_norm_text(r.get("text") or "") for r in recs_b]
    bga_list = [_char_bigrams(t) for t in ta_list]
    bgb_list = [_char_bigrams(t) for t in tb_list]

    band = max(80, abs(m - n) + 50)
    # dp[(i, j)] stored per row as dict for banded O(m * band) memory/time
    dp: list[dict[int, float]] = [dict() for _ in range(m + 1)]
    bt: list[dict[int, int]] = [dict() for _ in range(m + 1)]  # 0=diag, 1=up(skip a), 2=left(skip b)

    dp[0][0] = 0.0
    for j in range(1, min(n, band) + 1):
        dp[0][j] = 0.0
        bt[0][j] = 2

    for i in range(1, m + 1):
        center = round(i * n / max(m, 1))
        j_lo = max(0, center - band)
        j_hi = min(n, center + band)
        row_prev = dp[i - 1]
        row_cur = dp[i]
        bt_cur = bt[i]
        ra = recs_a[i - 1]
        ta = ta_list[i - 1]
        bga = bga_list[i - 1]

        for j in range(j_lo, j_hi + 1):
            best_score = -1e18
            best_op = 1

            # Skip a[i-1]
            if j in row_prev:
                s_up = row_prev[j]
                if s_up > best_score:
                    best_score = s_up
                    best_op = 1

            # Skip b[j-1]
            if (j - 1) in row_cur:
                s_left = row_cur[j - 1]
                if s_left > best_score:
                    best_score = s_left
                    best_op = 2

            # Match a[i-1] with b[j-1]
            if j > 0 and (j - 1) in row_prev:
                sim = _record_fuzzy_sim(ra, recs_b[j - 1], ta, tb_list[j - 1], bga, bgb_list[j - 1])
                if sim >= sim_threshold:
                    s_diag = row_prev[j - 1] + 1.0 + 0.5 * sim
                    if s_diag > best_score:
                        best_score = s_diag
                        best_op = 0

            row_cur[j] = best_score
            bt_cur[j] = best_op

    # Backtrack from (m, n)
    matched_pairs: list[tuple[int, int]] = []
    i, j = m, n
    while i > 0 or j > 0:
        op = bt[i].get(j)
        if op is None:
            if i > 0 and (j in dp[i - 1]):
                op = 1
            elif j > 0 and ((j - 1) in dp[i]):
                op = 2
            else:
                if i > 0:
                    i -= 1
                elif j > 0:
                    j -= 1
                continue
        if op == 0:
            matched_pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif op == 1:
            i -= 1
        else:
            j -= 1
    matched_pairs.reverse()

    raw_ops: list[tuple[str, int, int, int, int]] = []
    cur_i, cur_j = 0, 0
    for mi, mj in matched_pairs:
        if mi > cur_i or mj > cur_j:
            raw_ops.append(("diff", cur_i, mi, cur_j, mj))
        if raw_ops and raw_ops[-1][0] == "equal" and raw_ops[-1][2] == mi and raw_ops[-1][4] == mj:
            _, si1, _, sj1, _ = raw_ops[-1]
            raw_ops[-1] = ("equal", si1, mi + 1, sj1, mj + 1)
        else:
            raw_ops.append(("equal", mi, mi + 1, mj, mj + 1))
        cur_i, cur_j = mi + 1, mj + 1
    if cur_i < m or cur_j < n:
        raw_ops.append(("diff", cur_i, m, cur_j, n))

    # Post-pass: absorb sentence splits/merges (e.g. 1 line in A == 2 lines in B)
    merged_ops: list[tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in raw_ops:
        if tag == "diff" and i2 > i1 and j2 > j1:
            has_img = any(r.get("kind") == "image" for r in recs_a[i1:i2]) or any(
                r.get("kind") == "image" for r in recs_b[j1:j2]
            )
            if not has_img:
                ca = "".join(ta_list[i1:i2])
                cb = "".join(tb_list[j1:j2])
                if ca and cb and _text_fuzzy_sim(ca, cb) >= 0.50:
                    tag = "equal"
        if merged_ops and merged_ops[-1][0] == tag and merged_ops[-1][2] == i1 and merged_ops[-1][4] == j1:
            _, pi1, _, pj1, _ = merged_ops[-1]
            merged_ops[-1] = (tag, pi1, i2, pj1, j2)
        else:
            merged_ops.append((tag, i1, i2, j1, j2))
    return merged_ops


def _format_diff_hunk(
    hunk: list[dict[str, Any]],
    label: str,
    *,
    links: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Format a contiguous diff hunk into compact EPUB-friendly records without per-line spam."""
    if not hunk:
        return []
    if len(hunk) == 1 and hunk[0].get("kind") != "image":
        r = dict(hunk[0])
        if not r.get("variant"):
            r["variant"] = label
        if links:
            r["links"] = list(r.get("links") or []) + links
        return [r]

    out: list[dict[str, Any]] = [
        {
            "kind": "section",
            "role": "branch_item",
            "text": f"【条件差分：{label}】",
            **({"links": links} if links else {}),
        }
    ]
    for rec in hunk:
        out.append(dict(rec))
    return out


def _records_to_judge_lines(recs: list[dict[str, Any]]) -> list[str]:
    """Extract normalized non-empty text lines matching branch_judger.extract_node_lines."""
    lines: list[str] = []
    for r in recs:
        if r.get("kind", "text") not in _TEXT_KINDS:
            continue
        txt = _norm_text(r.get("text") or "")
        if not txt:
            continue
        spk = (r.get("speaker") or "").strip()
        lines.append(f"{spk}：{txt}" if spk else txt)
    return lines


def _node_has_substantive_body(node: dict[str, Any]) -> bool:
    """Return True if the node contains any readable body text or image records."""
    for r in node.get("records") or []:
        kind = r.get("kind", "text")
        if kind == "image" and (r.get("src") or "").strip():
            return True
        if kind in _TEXT_KINDS and (r.get("text") or "").strip():
            return True
    return False


def _clean_node_raw_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop legacy untitled hard pagebreaks at node boundaries; soften mid-body ones.

    Inter-node chapter breaks are managed by `_prepare_node_boundary` and `make_epub.group()`.
    Legacy untitled `{"kind": "pagebreak"}` records at the start (including right after opening
    `section` headings) or end of a node would otherwise orphan headings/jump links or shatter
    multi-node routes into tiny chapters. Titled (`chapter_title`) and `soft=True` pagebreaks
    are preserved verbatim.
    """
    substantive_idxs = [
        idx
        for idx, r in enumerate(raw_recs)
        if (r.get("kind") == "image" and (r.get("src") or "").strip())
        or (r.get("kind", "text") in _TEXT_KINDS and (r.get("text") or "").strip())
    ]
    first_sub = substantive_idxs[0] if substantive_idxs else len(raw_recs)
    last_sub = substantive_idxs[-1] if substantive_idxs else -1

    cleaned: list[dict[str, Any]] = []
    for idx, r in enumerate(raw_recs):
        if (
            r.get("kind") == "pagebreak"
            and not r.get("soft")
            and not (r.get("chapter_title") or "").strip()
        ):
            if first_sub < idx < last_sub:
                soft_pb = dict(r)
                soft_pb["soft"] = True
                cleaned.append(soft_pb)
            continue
        cleaned.append(dict(r))
    return cleaned


def _extract_variant_diff_hunks(
    base_recs: list[dict[str, Any]],
    var_recs: list[dict[str, Any]],
    *,
    sim_threshold: float = 0.45,
    book_id: str = "",
    base_node: str = "",
    var_node: str = "",
    db: StoryGraphDB | Path | str | None = None,
    use_llm: bool = False,
    bridge_max_lines: int = 4,
) -> tuple[list[list[dict[str, Any]]], int]:
    """Return (contiguous diff hunks from var_recs, skipped_count) relative to base_recs.

    1. Extracts aligned raw diff/equal segments.
    2. Merges adjacent diff segments separated by <= `bridge_max_lines` shared lines.
    3. Filters synonymous replace hunks via `branch_judger.judge_diff_hunks`.
    """
    opcodes = _fuzzy_align_opcodes(base_recs, var_recs, sim_threshold=sim_threshold)
    base_img_groups = {
        _img_group_key(r) for r in base_recs if r.get("kind") == "image" and _img_group_key(r)
    }

    total_meaningful = sum(
        1
        for r in var_recs
        if r.get("kind") == "image" or (r.get("text") or "").strip()
    )

    segments: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            eq_recs: list[dict[str, Any]] = []
            eq_has_img = False
            for rec in var_recs[j1:j2]:
                if rec.get("kind") == "image":
                    eq_has_img = True
                    gk = _img_group_key(rec)
                    if gk and gk in base_img_groups:
                        continue
                    eq_recs.append(dict(rec))
                elif (rec.get("text") or "").strip():
                    eq_recs.append(dict(rec))
            segments.append({
                "kind": "eq",
                "i1": i1,
                "i2": i2,
                "j1": j1,
                "j2": j2,
                "recs": eq_recs,
                "has_img": eq_has_img,
            })
            continue

        cur_hunk: list[dict[str, Any]] = []
        has_uniq_img = False
        for rec in var_recs[j1:j2]:
            if rec.get("kind") == "image":
                gk = _img_group_key(rec)
                if gk and gk in base_img_groups:
                    continue
                has_uniq_img = True
                cur_hunk.append(dict(rec))
            elif (rec.get("text") or "").strip():
                cur_hunk.append(dict(rec))
        while cur_hunk and cur_hunk[0].get("kind") == "section" and cur_hunk[0].get("role") == "scene_sep":
            cur_hunk.pop(0)
        while cur_hunk and cur_hunk[-1].get("kind") == "section" and cur_hunk[-1].get("role") == "scene_sep":
            cur_hunk.pop()
        if any(not (r.get("kind") == "section" and r.get("role") == "scene_sep") for r in cur_hunk):
            segments.append({
                "kind": "diff",
                "i1": i1,
                "i2": i2,
                "j1": j1,
                "j2": j2,
                "recs": cur_hunk,
                "has_uniq_img": has_uniq_img,
            })

    # Merge adjacent diff segments separated by <= bridge_max_lines shared body lines
    merged_segs: list[dict[str, Any]] = []
    idx = 0
    while idx < len(segments):
        seg = segments[idx]
        if seg["kind"] == "diff":
            while (
                idx + 2 < len(segments)
                and segments[idx + 1]["kind"] == "eq"
                and segments[idx + 2]["kind"] == "diff"
                and not segments[idx + 1]["has_img"]
                and len(segments[idx + 1]["recs"]) <= bridge_max_lines
            ):
                nxt_diff = segments[idx + 2]
                seg = {
                    "kind": "diff",
                    "i1": seg["i1"],
                    "i2": nxt_diff["i2"],
                    "j1": seg["j1"],
                    "j2": nxt_diff["j2"],
                    "recs": seg["recs"] + segments[idx + 1]["recs"] + nxt_diff["recs"],
                    "has_uniq_img": seg["has_uniq_img"] or nxt_diff["has_uniq_img"],
                }
                idx += 2
            merged_segs.append(seg)
        else:
            merged_segs.append(seg)
        idx += 1

    diff_segs = [s for s in merged_segs if s["kind"] == "diff"]
    candidate_hunks: list[dict[str, Any]] = []
    seg_hashes: dict[int, str] = {}
    for d_idx, seg in enumerate(diff_segs):
        if seg["has_uniq_img"]:
            continue
        base_lines = _records_to_judge_lines(base_recs[seg["i1"] : seg["i2"]])
        var_lines = _records_to_judge_lines(seg["recs"])
        if base_lines and var_lines:
            hhash = branch_judger.compute_hunk_hash(base_lines, var_lines)
            seg_hashes[d_idx] = hhash
            candidate_hunks.append({
                "hunk_hash": hhash,
                "base_lines": base_lines,
                "var_lines": var_lines,
            })

    sm_map: dict[str, bool] = {}
    if candidate_hunks:
        sm_map = branch_judger.judge_diff_hunks(
            book_id or "_anon_",
            base_node or "_base_",
            var_node or "_var_",
            candidate_hunks,
            db=db,
            use_llm=use_llm,
        )

    hunks: list[list[dict[str, Any]]] = []
    for d_idx, seg in enumerate(diff_segs):
        hhash = seg_hashes.get(d_idx)
        if hhash and sm_map.get(hhash, False):
            continue
        hunks.append(seg["recs"])

    kept_count = sum(len(h) for h in hunks)
    skipped = max(0, total_meaningful - kept_count)
    return hunks, skipped


def _hunk_signature_text(hunk: list[dict[str, Any]]) -> str:
    return "".join(
        _norm_text(r.get("text") or "") or _img_group_key(r)
        for r in hunk
    )


def _build_nway_inline_diff(
    branch_items: list[tuple[list[dict[str, Any]], str]],
    sim_threshold: float = 0.45,
    *,
    book_id: str = "",
    branch_node_ids: list[str] | None = None,
    db: StoryGraphDB | Path | str | None = None,
    use_llm: bool = False,
    bridge_max_lines: int = 4,
) -> tuple[list[dict[str, Any]], int] | None:
    """Build inline fuzzy diff records across N >= 2 single-node branches.

    Returns (compiled_records, deduped_record_count) or None if no shared trunk.
    """
    if len(branch_items) < 2:
        return None
    recs_0, lbl_0 = branch_items[0]
    if not recs_0 or any(not recs for recs, _ in branch_items[1:]):
        return None

    m = len(recs_0)
    n_branches = len(branch_items)
    base_img_groups = {
        _img_group_key(r) for r in recs_0 if r.get("kind") == "image" and _img_group_key(r)
    }
    base_nid = branch_node_ids[0] if branch_node_ids and len(branch_node_ids) > 0 else "_base_"
    matched_0: list[list[bool]] = [[False] * m for _ in range(n_branches)]
    # Map anchor pos i in [0..m] -> list of (branch_idx, i1, i2, hunk_recs)
    branch_hunks_at: dict[int, list[tuple[int, int, int, list[dict[str, Any]]]]] = defaultdict(list)
    any_shared = False

    for b_idx in range(1, n_branches):
        recs_k, _ = branch_items[b_idx]
        var_nid = (
            branch_node_ids[b_idx]
            if branch_node_ids and b_idx < len(branch_node_ids)
            else f"_var_{b_idx}"
        )
        raw_ops = _fuzzy_align_opcodes(recs_0, recs_k, sim_threshold=sim_threshold)
        has_eq = any(tag == "equal" and i2 > i1 for tag, i1, i2, _, _ in raw_ops)
        if not has_eq:
            return None
        any_shared = True

        # First batch-judge raw replace diff ops for synonymous phrasing so they
        # turn into "equal" before merging adjacent genuine diff blocks.
        cand_hunks: list[dict[str, Any]] = []
        op_hashes: dict[int, str] = {}
        for idx_op, (tag, i1, i2, j1, j2) in enumerate(raw_ops):
            if tag != "diff" or i2 <= i1 or j2 <= j1:
                continue
            has_uniq_img = any(
                r.get("kind") == "image" and _img_group_key(r) not in base_img_groups
                for r in recs_k[j1:j2]
            )
            if has_uniq_img:
                continue
            b_lines = _records_to_judge_lines(recs_0[i1:i2])
            v_lines = _records_to_judge_lines(recs_k[j1:j2])
            if b_lines and v_lines:
                hhash = branch_judger.compute_hunk_hash(b_lines, v_lines)
                op_hashes[idx_op] = hhash
                cand_hunks.append({
                    "hunk_hash": hhash,
                    "base_lines": b_lines,
                    "var_lines": v_lines,
                })

        sm_map: dict[str, bool] = {}
        if cand_hunks:
            sm_map = branch_judger.judge_diff_hunks(
                book_id or "_anon_",
                base_nid,
                var_nid,
                cand_hunks,
                db=db,
                use_llm=use_llm,
            )

        filtered_ops: list[tuple[str, int, int, int, int]] = []
        for idx_op, (tag, i1, i2, j1, j2) in enumerate(raw_ops):
            hhash = op_hashes.get(idx_op)
            eff_tag = "equal" if (tag == "equal" or (hhash and sm_map.get(hhash, False))) else "diff"
            if filtered_ops and filtered_ops[-1][0] == eff_tag and filtered_ops[-1][2] == i1 and filtered_ops[-1][4] == j1:
                _, pi1, _, pj1, _ = filtered_ops[-1]
                filtered_ops[-1] = (eff_tag, pi1, i2, pj1, j2)
            else:
                filtered_ops.append((eff_tag, i1, i2, j1, j2))

        # Merge remaining adjacent diff opcodes separated by <= bridge_max_lines shared lines
        ops: list[tuple[str, int, int, int, int]] = []
        op_idx = 0
        while op_idx < len(filtered_ops):
            op = filtered_ops[op_idx]
            if op[0] == "diff":
                cur_tag, ci1, ci2, cj1, cj2 = op
                while (
                    op_idx + 2 < len(filtered_ops)
                    and filtered_ops[op_idx + 1][0] == "equal"
                    and filtered_ops[op_idx + 2][0] == "diff"
                ):
                    _, ei1, ei2, ej1, ej2 = filtered_ops[op_idx + 1]
                    eq_has_img = any(
                        r.get("kind") == "image" for r in recs_0[ei1:ei2]
                    ) or any(r.get("kind") == "image" for r in recs_k[ej1:ej2])
                    if eq_has_img or (ei2 - ei1) > bridge_max_lines or (ej2 - ej1) > bridge_max_lines:
                        break
                    _, _, ni2, _, nj2 = filtered_ops[op_idx + 2]
                    ci2, cj2 = ni2, nj2
                    op_idx += 2
                ops.append((cur_tag, ci1, ci2, cj1, cj2))
            else:
                ops.append(op)
            op_idx += 1

        for tag, i1, i2, j1, j2 in ops:
            if tag == "equal":
                for i in range(i1, i2):
                    matched_0[b_idx][i] = True
            else:
                hunk = [dict(r) for r in recs_k[j1:j2]]
                while hunk and hunk[0].get("kind") == "section" and hunk[0].get("role") == "scene_sep":
                    hunk.pop(0)
                while hunk and hunk[-1].get("kind") == "section" and hunk[-1].get("role") == "scene_sep":
                    hunk.pop()
                if any(not (r.get("kind") == "section" and r.get("role") == "scene_sep") for r in hunk):
                    branch_hunks_at[i1].append((b_idx, i1, i2, hunk))

    if not any_shared:
        return None

    all_matched = [
        all(matched_0[b_idx][i] for b_idx in range(1, n_branches))
        for i in range(m)
    ]

    out: list[dict[str, Any]] = []
    emitted_hunks: set[tuple[int, int]] = set()  # (b_idx, idx_in_list)

    def _flush_branch_hunks_for_span(span_start: int, span_end: int) -> None:
        # Collect all pending branch hunks anchored in [span_start, span_end]
        raw_entries: list[tuple[str, list[dict[str, Any]]]] = []
        for pos in range(span_start, span_end + 1):
            for entry_idx, (b_idx, _i1, _i2, hunk) in enumerate(branch_hunks_at.get(pos, [])):
                if (b_idx, pos * 10000 + entry_idx) in emitted_hunks:
                    continue
                emitted_hunks.add((b_idx, pos * 10000 + entry_idx))
                raw_entries.append((branch_items[b_idx][1], hunk))
        # Coalesce identical/nearly-identical hunks from multiple branches
        grouped: list[tuple[list[str], list[dict[str, Any]]]] = []
        for lbl, hunk in raw_entries:
            sig = _hunk_signature_text(hunk)
            placed = False
            for glbls, ghunk in grouped:
                gsig = _hunk_signature_text(ghunk)
                if sig == gsig or (sig and gsig and _text_fuzzy_sim(sig, gsig) >= 0.85):
                    if lbl not in glbls:
                        glbls.append(lbl)
                    placed = True
                    break
            if not placed:
                grouped.append(([lbl], hunk))
        for glbls, hunk in grouped:
            out.extend(_format_diff_hunk(hunk, " / ".join(glbls)))

    i = 0
    while i < m:
        # Flush pure insertions anchored right before i (when i is shared)
        if all_matched[i]:
            pure_ins = [
                (b_idx, i1, i2, h)
                for b_idx, i1, i2, h in branch_hunks_at.get(i, [])
                if i1 == i2
            ]
            if pure_ins:
                _flush_branch_hunks_for_span(i, i)
            out.append(dict(recs_0[i]))
            i += 1
            continue

        # Contiguous region in recs_0 where at least one branch differs
        start_i = i
        while i < m and not all_matched[i]:
            i += 1
        end_i = i

        base_slice = [dict(r) for r in recs_0[start_i:end_i]]
        if base_slice and all(r.get("kind") == "section" and r.get("role") == "scene_sep" for r in base_slice):
            out.extend(base_slice)
            _flush_branch_hunks_for_span(start_i, end_i - 1)
            continue

        # Determine which branches share recs_0[start_i:end_i]
        sharing_lbls = [lbl_0]
        for b_idx in range(1, n_branches):
            if all(matched_0[b_idx][k] for k in range(start_i, end_i)):
                lbl_k = branch_items[b_idx][1]
                if lbl_k not in sharing_lbls:
                    sharing_lbls.append(lbl_k)
        out.extend(_format_diff_hunk(base_slice, " / ".join(sharing_lbls)))
        _flush_branch_hunks_for_span(start_i, end_i - 1)

    # Trailing pure insertions at pos == m
    if m in branch_hunks_at:
        _flush_branch_hunks_for_span(m, m)

    total_other = sum(len(recs) for recs, _ in branch_items[1:])
    extra_emitted = max(0, len(out) - m)
    deduped = max(0, total_other - extra_emitted)
    return out, deduped


def compile_book(
    book: dict[str, Any],
    *,
    db_path: Path | str | None = DEFAULT_DB_PATH,
    use_llm: bool = True,
    judgments: dict[tuple[str, str], dict[str, Any]] | None = None,
    mode: str = "tree",
    strict_contract: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compile a StoryGraphDB book dict into standard `emit` records + report.

    `mode` may be `"tree"` (default tree-merged edition) or `"walkthrough"`
    (route-by-route walkthrough edition with save points, fast-forward compression,
    and unread-choice appendix).

    Pre-compile readiness gate:
      - `tier == 0` (Blocked) always raises `ValueError` in every mode.
      - `mode == "walkthrough"` defaults `strict_contract=True`, raising `ValueError`
        when `tier < 2` unless `strict_contract=False` is passed explicitly.
    """
    if mode not in ("tree", "walkthrough"):
        raise ValueError(f"Unsupported compilation mode: {mode!r}")
    book_id = book["book_id"]

    import lint_graph  # local import avoids circular dependency with graph_compile helpers

    enforce_tier2 = (mode == "walkthrough") if strict_contract is None else bool(strict_contract)
    contract_report = lint_graph.lint_book(book, db_path=db_path)
    if contract_report["tier"] == 0:
        raise ValueError(
            f"[{book_id}] Blocked by StoryGraph Input Contract (Tier 0): "
            + "; ".join(contract_report["tier0_errors"] or contract_report["errors"])
        )
    if enforce_tier2 and contract_report["tier"] < 2:
        raise ValueError(
            f"[{book_id}] Blocked by StoryGraph Input Contract "
            f"(Tier {contract_report['tier']}, requires Tier 2 for walkthrough): "
            + "; ".join(contract_report["tier2_errors"] or contract_report["errors"])
        )
    title = book.get("title") or book_id
    entry_node = book.get("entry_node") or ""
    config = book.get("config") or {}
    nodes: dict[str, dict[str, Any]] = book.get("nodes") or {}
    edges: list[dict[str, Any]] = sorted(
        book.get("edges") or [],
        key=lambda e: (e["src_node"], e.get("order_idx", 0), e.get("edge_id", 0)),
    )

    out_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    in_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        out_edges[e["src_node"]].append(e)
        in_edges[e["dst_node"]].append(e)

    extra_seed_entries: list[str] = []
    for item in (config.get("walkthrough_routes") or []) + (config.get("parts") or []):
        if item.get("standalone"):
            if item.get("entry"):
                extra_seed_entries.append(item["entry"])
            for se in item.get("extra_entries") or []:
                se_e = se.get("entry") if isinstance(se, dict) else se
                if se_e:
                    extra_seed_entries.append(se_e)

    reachable, surviving_nodes, dead_end_nodes = _compute_reachability(
        entry_node, nodes, out_edges, in_edges, extra_entries=extra_seed_entries
    )

    long_fork_chars = int(config.get("long_fork_chars", 3000))
    soft_pagebreak_scene_sep = bool(config.get("soft_pagebreak_scene_sep"))
    optional_walkthrough_nodes: set[str] = (
        set(config.get("walkthrough_optional_nodes") or [])
        if mode == "walkthrough"
        else set()
    )

    walkthrough_routes: list[dict[str, Any]] = []
    if mode == "walkthrough":
        walkthrough_routes = _resolve_walkthrough_routes(
            book, config, nodes, out_edges, surviving_nodes
        )
        parts_cfg = [
            {
                "id": r["id"],
                "title": r["part_title"],
                "entry": r["entry"],
                "extra_entries": [se["entry"] for se in r.get("extra_entries") or []],
            }
            for r in walkthrough_routes
        ]
    else:
        raw_parts = config.get("parts") or []
        if not raw_parts:
            parts_cfg = [{"id": "main", "title": title, "entry": entry_node}]
        else:
            parts_cfg = list(raw_parts)

    part_by_entry: dict[str, dict[str, Any]] = {}
    part_by_id: dict[str, dict[str, Any]] = {}
    for p in parts_cfg:
        pid = str(p.get("id") or p.get("title") or p.get("entry") or "part")
        p_norm = dict(p)
        p_norm["_id"] = pid
        p_norm["_anchor"] = p.get("anchor") or f"part-{pid}"
        part_by_id[pid] = p_norm
        if p.get("entry"):
            part_by_entry[p["entry"]] = p_norm
        for ex_e in p.get("extra_entries") or []:
            if ex_e:
                part_by_entry[ex_e] = p_norm

    divergences_cfg: dict[str, dict[str, Any]] = {}
    long_forks_cfg: dict[str, dict[str, Any]] = {}
    if mode == "tree":
        for d in config.get("divergences") or []:
            if d.get("node_id"):
                divergences_cfg[d["node_id"]] = d

        raw_lf = config.get("long_forks") or []
        if isinstance(raw_lf, dict):
            long_forks_cfg = dict(raw_lf)
        else:
            for lf in raw_lf:
                if lf.get("src_node"):
                    long_forks_cfg[lf["src_node"]] = lf

    # Asset / CG index for inline dedup and gallery compilation
    asset_map: dict[str, dict[str, Any]] = {}
    group_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cover_path = ""
    for a in book.get("assets") or []:
        aid = str(a.get("asset_id") or "").strip()
        rel_path = str(a.get("rel_path") or "").strip()
        if not aid or not rel_path:
            continue
        a_copy = dict(a)
        asset_map[aid] = a_copy
        if a_copy.get("is_cover"):
            if not cover_path:
                cover_path = rel_path
        else:
            gid = str(a_copy.get("group_id") or aid).strip()
            group_map[gid].append(a_copy)
    for gid in group_map:
        group_map[gid].sort(key=lambda x: (int(x.get("variant_idx", 0)), str(x.get("asset_id", ""))))

    occ_counter = 0
    l1_deduped_count = 0
    folded_count = 0
    merged_nodes_count = 0
    deduped_records_count = 0
    short_window_cg_refs_count = 0
    group_occurrences: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    group_first_seen_order: list[str] = []
    seen_group_set: set[str] = set()
    # group_id -> (record_pos, occ_anchor, bubble_id, label)
    last_cg_info: dict[str, tuple[int, str, str, str]] = {}

    # Resolve branch judgments (LLM cached in branch_judgments or heuristic fallback)
    if judgments is not None:
        active_judgments: dict[tuple[str, str], dict[str, Any]] = {
            (min(a, b), max(a, b)): dict(v) for (a, b), v in judgments.items() if a != b
        }
    else:
        sibling_pairs: list[tuple[str, str]] = []
        for u, elist in out_edges.items():
            dsts = list(dict.fromkeys(
                e["dst_node"] for e in elist if not e.get("is_dead_end") and e["dst_node"] in nodes
            ))
            if len(dsts) >= 2:
                for idx_a in range(len(dsts)):
                    for idx_b in range(idx_a + 1, len(dsts)):
                        sibling_pairs.append((dsts[idx_a], dsts[idx_b]))
        active_judgments = branch_judger.judge_book(
            book,
            db_path=db_path,
            use_llm=use_llm,
            extra_pairs=sibling_pairs,
        )

    merge_diff_nodes: set[str] = set()
    for (na, nb), jinfo in active_judgments.items():
        if jinfo.get("merge_mode") == "merge_diff":
            merge_diff_nodes.add(na)
            merge_diff_nodes.add(nb)

    def _is_merge_diff(nid_a: str, nid_b: str, *, allow_small_heuristic: bool = False) -> bool:
        if nid_a == nid_b:
            return False
        key = (nid_a, nid_b) if nid_a < nid_b else (nid_b, nid_a)
        j = active_judgments.get(key)
        if j is not None:
            return j.get("merge_mode") == "merge_diff"
        if allow_small_heuristic:
            la = branch_judger.extract_node_lines(nodes[nid_a])
            lb = branch_judger.extract_node_lines(nodes[nid_b])
            if la and lb:
                bga = branch_judger._char_bigrams("".join(la))
                bgb = branch_judger._char_bigrams("".join(lb))
                lsim, csim = branch_judger.compute_pair_similarity(la, bga, lb, bgb)
                return (lsim >= 0.45) or (csim >= 0.55)
        return False

    records: list[dict[str, Any]] = []
    emitted_main: set[str] = set()
    emitted_dead: set[str] = set()
    emitted_in_part: dict[str, list[str]] = defaultdict(list)
    emitted_pre_order: list[str] = []
    node_anchor_map: dict[str, str] = {}
    pending_node_anchors: dict[str, str] = {}
    emission_counts: dict[str, int] = defaultdict(int)
    current_bubble_id = ""

    # Dead-end tracking: entry_node -> list of (src_node, src_title, src_anchor)
    dead_end_queue: list[str] = []
    dead_backlinks: dict[str, list[tuple[str, str]]] = defaultdict(list)

    # Long-fork -> downstream route backlinks: part_id -> list of (branch_anchor, branch_title)
    route_backlinks: dict[str, list[tuple[str, str]]] = defaultdict(list)

    report: dict[str, Any] = {
        "book_id": book_id,
        "total_nodes": len(nodes),
        "reachable_nodes": len(reachable),
        "surviving_nodes": len(surviving_nodes),
        "dead_end_nodes_count": len(dead_end_nodes),
        "parallel_edge_groups": 0,
        "short_bubbles": 0,
        "long_forks": 0,
        "dead_ends": 0,
        "superset_collapsed": 0,
    }
    superset_unlock_hints: dict[tuple[str, str], str] = {}
    save_nodes_routes: dict[str, list[str]] = defaultdict(list)
    sp_num_by_node: dict[str, int] = {}
    sp_counter = 0
    save_points_report: list[dict[str, Any]] = []
    active_event_key: str | None = None
    chapter_has_body = False
    chapter_body_chars = 0
    pending_pre_title = ""

    def _register_save_marker(sp_nid: str, choice_note: str = "") -> str:
        nonlocal sp_counter
        if sp_nid in sp_num_by_node:
            return f"save-{sp_num_by_node[sp_nid]:02d}"
        sp_counter += 1
        sp_num = sp_counter
        sp_num_by_node[sp_nid] = sp_num
        sp_anchor = f"save-{sp_num:02d}"
        target_desc = "、".join(save_nodes_routes.get(sp_nid, []))
        marker_txt = (
            f"◆存档 {sp_num:02d}（后续分歧：{target_desc}）"
            if target_desc
            else f"◆存档 {sp_num:02d}"
        )
        records.append({
            "kind": "section",
            "role": "branch_item",
            "anchor": sp_anchor,
            "text": marker_txt,
        })
        save_points_report.append({
            "save_no": f"{sp_num:02d}",
            "anchor": sp_anchor,
            "node_id": sp_nid,
            "node_title": display_title(sp_nid),
            "routes": list(save_nodes_routes.get(sp_nid, [])),
        })
        return sp_anchor

    def _emit_soft_pagebreak() -> None:
        if not chapter_has_body or not records:
            return
        last = records[-1]
        if last.get("kind") in ("part", "pagebreak"):
            return
        if last.get("kind") == "section" and last.get("role") in (
            "branch_start",
            "branch_item",
            "badend_head",
        ):
            return
        records.append({"kind": "pagebreak", "soft": True})

    def _prepare_node_boundary(
        nid: str,
        *,
        allow_l1_events: bool = True,
        allow_soft: bool = True,
        part_key: str = "",
        search_pre_global: bool = False,
        min_l1_split_chars: int = 0,
    ) -> None:
        nonlocal active_event_key, chapter_has_body, chapter_body_chars, pending_pre_title
        node = nodes[nid]
        if not _node_has_substantive_body(node):
            return

        is_merge_diff_dup = (
            _find_emitted_merge_base(nid, part_key, search_pre_global=search_pre_global)
            is not None
        )
        evt = (
            _extract_event_heading(node)
            if (allow_l1_events and not is_merge_diff_dup)
            else None
        )
        if evt is not None:
            evt_key, evt_title = evt
            if evt_key != active_event_key:
                active_event_key = evt_key
                if not chapter_has_body and pending_pre_title:
                    pending_pre_title = ""
                    records.append({
                        "kind": "pagebreak",
                        "chapter_title": evt_title,
                    })
                    chapter_body_chars = 0
                    return
                if chapter_has_body:
                    if min_l1_split_chars > 0 and chapter_body_chars < min_l1_split_chars:
                        if allow_soft:
                            _emit_soft_pagebreak()
                        return
                    records.append({
                        "kind": "pagebreak",
                        "chapter_title": evt_title,
                    })
                    chapter_has_body = False
                    chapter_body_chars = 0
                    return
                if records and records[-1].get("kind") == "part":
                    records.append({
                        "kind": "pagebreak",
                        "chapter_title": evt_title,
                    })
                    chapter_body_chars = 0
                    return
                return

        if pending_pre_title:
            records.append({
                "kind": "pagebreak",
                "chapter_title": pending_pre_title,
            })
            pending_pre_title = ""
            chapter_has_body = False
            chapter_body_chars = 0
            return

        if allow_soft:
            if (
                soft_pagebreak_scene_sep
                and chapter_has_body
                and records
                and records[-1].get("kind") not in ("part", "pagebreak")
                and not (
                    records[-1].get("kind") == "section"
                    and records[-1].get("role") in (
                        "scene_sep",
                        "branch_start",
                        "branch_item",
                        "badend_head",
                    )
                )
            ):
                records.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "text": "— ✦ —",
                })
            _emit_soft_pagebreak()

    title_counts = Counter(
        (nodes[n].get("title") or n).strip() for n in reachable if n in nodes
    )

    def display_title(nid: str) -> str:
        if nid not in nodes:
            return nid
        raw_t = (nodes[nid].get("title") or nid).strip()
        if title_counts.get(raw_t, 0) > 1:
            return f"{raw_t}（{nid}）"
        return raw_t

    def _bracket_heading(title_txt: str) -> str:
        t = title_txt.strip()
        if t.startswith("【") and t.endswith("】"):
            return t
        return f"【{t}】"

    def _process_node_images(
        node_recs: list[dict[str, Any]],
        part_title: str,
        scene_title: str,
        bubble_id: str = "",
    ) -> list[dict[str, Any]]:
        """Apply L1 consecutive dedup, L2 same-group folding, and short-window/same-bubble anti-spam."""
        nonlocal occ_counter, l1_deduped_count, folded_count, short_window_cg_refs_count

        # L1: collapse consecutive identical image records
        l1_recs: list[dict[str, Any]] = []
        prev_img_key: str | None = None
        for r in node_recs:
            if r.get("kind") == "image":
                img_key = str(r.get("asset_id") or r.get("src") or "").strip()
                if img_key and img_key == prev_img_key:
                    l1_deduped_count += 1
                    continue
                prev_img_key = img_key
            else:
                prev_img_key = None
            l1_recs.append(r)

        # L2: keep at most 1 representative image per group_id within this node
        out_recs: list[dict[str, Any]] = []
        seen_groups_in_node: set[str] = set()
        active_bubble = bubble_id or current_bubble_id
        for r in l1_recs:
            if r.get("kind") != "image":
                out_recs.append(r)
                continue
            aid = str(r.get("asset_id") or "").strip()
            asset = asset_map.get(aid) if aid else None
            src = str(r.get("src") or (asset.get("rel_path") if asset else "") or "").strip()
            if not src:
                continue
            gid = str(r.get("group_id") or (asset.get("group_id") if asset else "") or aid or src).strip()
            if gid in seen_groups_in_node:
                folded_count += 1
                continue
            seen_groups_in_node.add(gid)

            caption = str(r.get("caption") or r.get("text") or (asset.get("caption") if asset else "") or "").strip()
            cur_pos = len(records) + len(out_recs)

            # Short-window (<80 records) or same-bubble CG anti-spam
            prev_info = last_cg_info.get(gid)
            if prev_info is not None:
                prev_pos, prev_anchor, prev_bubble, prev_label = prev_info
                in_same_bubble = bool(active_bubble and prev_bubble == active_bubble)
                in_short_window = (cur_pos - prev_pos) < 80
                if in_same_bubble or in_short_window:
                    short_window_cg_refs_count += 1
                    lbl = caption or prev_label or gid
                    ref_links: list[dict[str, str]] = [
                        {"label": f"↩ 查看前图：{lbl}", "target": prev_anchor}
                    ]
                    if gid in group_map and len(group_map[gid]) > 1:
                        total_n = len(group_map[gid])
                        ref_links.append({
                            "label": f"→ 查看本组全部 {total_n} 张差分 CG（画廊）",
                            "target": f"cggroup-{gid}",
                        })
                    out_recs.append({
                        "kind": "section",
                        "role": "jump_note",
                        "text": f"【配图同前：{lbl}】",
                        "links": ref_links,
                    })
                    continue

            occ_counter += 1
            occ_anchor = str(r.get("anchor") or "").strip() or f"cgocc-{occ_counter}"

            out_r = dict(r)
            out_r["kind"] = "image"
            out_r["src"] = src
            if aid:
                out_r["asset_id"] = aid
            if gid:
                out_r["group_id"] = gid
            if caption:
                out_r["caption"] = caption
            out_r["anchor"] = occ_anchor

            last_cg_info[gid] = (cur_pos, occ_anchor, active_bubble, caption or gid)
            group_occurrences[gid].append((occ_anchor, part_title, scene_title))
            if gid not in seen_group_set:
                seen_group_set.add(gid)
                group_first_seen_order.append(gid)

            if gid in group_map and len(group_map[gid]) > 1:
                total_n = len(group_map[gid])
                links = list(out_r.get("links") or [])
                links.append({
                    "label": f"→ 查看本组全部 {total_n} 张差分 CG（画廊）",
                    "target": f"cggroup-{gid}",
                })
                out_r["links"] = links

            out_recs.append(out_r)
        return out_recs

    def _find_emitted_merge_base(
        nid: str,
        part_key: str,
        *,
        search_pre_global: bool = False,
    ) -> str | None:
        if not part_key and not search_pre_global:
            return None
        seen_cands: set[str] = set()
        if part_key:
            for base_nid in emitted_in_part.get(part_key, []):
                seen_cands.add(base_nid)
                if _is_merge_diff(base_nid, nid):
                    return base_nid
        if search_pre_global:
            for base_nid in emitted_pre_order:
                if base_nid in seen_cands:
                    continue
                if _is_merge_diff(base_nid, nid):
                    return base_nid
        return None

    def emit_node_body(
        nid: str,
        preferred_anchor: str | None = None,
        part_title: str = "",
        part_key: str = "",
        *,
        force_anchor: bool | None = None,
        search_pre_global: bool = False,
    ) -> str:
        """Emit records of node `nid` once (or compact fuzzy diff if merge_diff with prior node)."""
        nonlocal merged_nodes_count, deduped_records_count
        if force_anchor is None:
            force_anchor = (mode == "walkthrough")
        node = nodes[nid]
        anchor = (
            preferred_anchor
            or pending_node_anchors.pop(nid, None)
            or node_anchor_map.get(nid)
        )
        if not anchor and (
            force_anchor
            or len(in_edges.get(nid, [])) > 1
            or nid in part_by_entry
            or nid in merge_diff_nodes
        ):
            anchor = f"node-{nid}"

        # Cross-branch subsequent node deduplication within the same part/bubble (or global pre-route)
        base_nid = _find_emitted_merge_base(
            nid, part_key, search_pre_global=search_pre_global
        )
        if base_nid is not None:
            merged_nodes_count += 1
            base_recs = _clean_node_raw_records(nodes[base_nid].get("records") or [])
            var_recs = _clean_node_raw_records(node.get("records") or [])
            diff_hunks, skipped_cnt = _extract_variant_diff_hunks(
                base_recs,
                var_recs,
                book_id=book_id,
                base_node=base_nid,
                var_node=nid,
                db=db_path,
                use_llm=use_llm,
            )
            deduped_records_count += skipped_cnt

            base_title = display_title(base_nid)
            base_anchor = node_anchor_map.get(base_nid) or f"node-{base_nid}"
            if not anchor:
                anchor = f"node-{nid}"

            if not diff_hunks:
                lbl = f"↩ 本分支与前文「{base_title}」一致，无新增差分"
                records.append({
                    "kind": "section",
                    "role": "jump_only",
                    "anchor": anchor,
                    "text": lbl,
                    "links": [{"label": lbl, "target": base_anchor}],
                })
            else:
                lbl = f"【条件差分（基于前文「{base_title}」）】↩ 回看基准剧情"
                records.append({
                    "kind": "section",
                    "role": "jump_only",
                    "anchor": anchor,
                    "text": lbl,
                    "links": [{"label": lbl, "target": base_anchor}],
                })
                for h_idx, hunk in enumerate(diff_hunks):
                    proc_hunk = _process_node_images(
                        hunk, part_title, display_title(nid), bubble_id=current_bubble_id
                    )
                    if h_idx > 0 and proc_hunk:
                        records.append({
                            "kind": "section",
                            "role": "diff_sep",
                            "text": "· · ·",
                        })
                    records.extend(proc_hunk)

            node_anchor_map[nid] = anchor
            emission_counts[nid] += 1
            return anchor

        raw_recs = _clean_node_raw_records(node.get("records") or [])
        node_recs = _process_node_images(
            raw_recs, part_title, display_title(nid), bubble_id=current_bubble_id
        )
        if not node_recs:
            title_txt = _bracket_heading(node.get("title") or nid)
            rec: dict[str, Any] = {"kind": "section", "text": title_txt}
            if anchor:
                rec["anchor"] = anchor
            records.append(rec)
        else:
            first_anchored = False
            for r in node_recs:
                if not first_anchored and anchor and r.get("kind") != "pagebreak":
                    if not r.get("anchor"):
                        r["anchor"] = anchor
                    else:
                        # Record already has an anchor; keep it and map node to it if needed
                        anchor = r["anchor"]
                    first_anchored = True
                records.append(r)
            if anchor and not first_anchored:
                title_txt = _bracket_heading(node.get("title") or nid)
                records.append({"kind": "section", "text": title_txt, "anchor": anchor})

        if anchor:
            node_anchor_map[nid] = anchor
        if part_key:
            emitted_in_part[part_key].append(nid)
        emission_counts[nid] += 1
        return anchor or ""

    def emit_dead_triggers(u: str, dead_edges: list[dict[str, Any]]) -> None:
        if not dead_edges:
            return
        u_title = display_title(u)
        # Group by dst_node so multiple parallel dead-end edges share one appendix backlink
        for idx, de in enumerate(dead_edges):
            dst = de["dst_node"]
            src_anchor = f"deadsrc-{u}-{dst}"
            bad_anchor = f"badend-{dst}"
            dst_title = display_title(dst)
            label = _format_edge_label(de, default=f"分支：{dst_title}")
            rec: dict[str, Any] = {
                "kind": "choice",
                "text": f"{label}（Bad End / 死胡同）",
                "links": [
                    {
                        "label": f"→ 查看附录：{dst_title}",
                        "target": bad_anchor,
                    }
                ],
            }
            if idx == 0 or all(prev["dst_node"] != dst for prev in dead_edges[:idx]):
                rec["anchor"] = src_anchor
                pending_node_anchors.setdefault(dst, bad_anchor)
                dead_backlinks[dst].append((u_title, src_anchor))
                if dst not in dead_end_queue:
                    dead_end_queue.append(dst)
            records.append(rec)

    def resolve_divergence_target(u: str, edge: dict[str, Any]) -> dict[str, Any] | None:
        dst = edge["dst_node"]
        if u in divergences_cfg:
            for br in divergences_cfg[u].get("branches") or []:
                if br.get("dst_node") == dst:
                    pid = br.get("part_id")
                    if pid and pid in part_by_id:
                        return part_by_id[pid]
        if dst in part_by_entry:
            return part_by_entry[dst]
        return None

    def compile_segment(
        start: str,
        cur_part: dict[str, Any],
        stop_nodes: set[str],
        merge_stop: str | None = None,
        *,
        allow_l1_events: bool = True,
        inside_bubble: bool = False,
    ) -> None:
        nonlocal current_bubble_id, merged_nodes_count, deduped_records_count
        nonlocal active_event_key, chapter_has_body
        cur: str | None = start
        part_key = str(cur_part.get("_id") or cur_part.get("id") or "main")
        other_part_entries = set(part_by_entry.keys()) - {cur_part.get("entry")}

        def _format_src_edge(src_nid: str, edge: dict[str, Any], default: str = "继续") -> str:
            lbl = _format_edge_label(edge, default=default)
            hint = superset_unlock_hints.get((src_nid, edge["dst_node"]))
            if hint and not (edge.get("condition") or "").strip() and hint not in lbl:
                return f"{lbl}（{hint}）"
            return lbl

        def _format_src_edges_summary(src_nid: str, elist: list[dict[str, Any]], default: str) -> str:
            labels = [_format_src_edge(src_nid, e, default=default) for e in elist]
            seen: list[str] = []
            for lb in labels:
                if lb not in seen:
                    seen.append(lb)
            return " / ".join(seen) if seen else default

        def _classify_surv_edges(u: str) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]], list[dict[str, Any]]]:
            dead_edges: list[dict[str, Any]] = []
            div_edges: list[tuple[dict[str, Any], dict[str, Any]]] = []
            surv_edges: list[dict[str, Any]] = []
            for e in out_edges.get(u, []):
                dst = e["dst_node"]
                if e.get("is_dead_end") or dst in dead_end_nodes:
                    if dst in nodes:
                        dead_edges.append(e)
                    continue
                if dst not in surviving_nodes:
                    continue
                target_p = resolve_divergence_target(u, e)
                if target_p is not None and target_p["_id"] != cur_part["_id"]:
                    div_edges.append((e, target_p))
                    continue
                if dst in other_part_entries:
                    continue
                if (
                    optional_walkthrough_nodes
                    and cur_part.get("_id") != "appendix_unread"
                    and dst in optional_walkthrough_nodes
                ):
                    continue
                surv_edges.append(e)
            return dead_edges, div_edges, surv_edges

        def _try_collapse_superset_gate(gate_nid: str) -> str | None:
            """Collapse a conditional gate (including nested gates) into its superset child `S`."""
            if (
                gate_nid not in nodes
                or gate_nid not in surviving_nodes
                or gate_nid in emitted_main
                or gate_nid in stop_nodes
                or gate_nid == merge_stop
                or gate_nid in save_nodes_routes
            ):
                return None
            if _node_has_substantive_body(nodes[gate_nid]):
                return None

            dead_e, div_e, surv_e = _classify_surv_edges(gate_nid)
            if dead_e or div_e or not surv_e:
                return None
            if any((e.get("choice_text") or "").strip() for e in surv_e):
                return None
            distinct_dsts = list(dict.fromkeys(e["dst_node"] for e in surv_e))
            if len(distinct_dsts) < 2:
                return None

            # Unfold nested gate nodes recursively
            collapsed_gates: list[str] = [gate_nid]
            visited_gates: set[str] = {gate_nid}
            leaf_children: list[str] = []
            leaf_seen: set[str] = set()
            leaf_in_conds: dict[str, list[str]] = defaultdict(list)

            def _expand_gate(g_nid: str, inherited_conds: list[str]) -> bool:
                _, _, g_surv = _classify_surv_edges(g_nid)
                for e in g_surv:
                    d = e["dst_node"]
                    c_txt = (e.get("condition") or "").strip()
                    next_conds = inherited_conds + ([c_txt] if c_txt else [])
                    if d in visited_gates:
                        return False
                    # Check if `d` is itself an empty conditional gate
                    if (
                        d in nodes
                        and d in surviving_nodes
                        and d not in emitted_main
                        and d not in stop_nodes
                        and d != merge_stop
                        and not _node_has_substantive_body(nodes[d])
                    ):
                        d_dead, d_div, d_surv = _classify_surv_edges(d)
                        d_dsts = list(dict.fromkeys(se["dst_node"] for se in d_surv))
                        if (
                            not d_dead
                            and not d_div
                            and len(d_dsts) >= 2
                            and not any((se.get("choice_text") or "").strip() for se in d_surv)
                        ):
                            visited_gates.add(d)
                            collapsed_gates.append(d)
                            if not _expand_gate(d, next_conds):
                                return False
                            continue
                    if d not in leaf_seen:
                        leaf_seen.add(d)
                        leaf_children.append(d)
                    for nc in next_conds:
                        if nc not in leaf_in_conds[d]:
                            leaf_in_conds[d].append(nc)
                return True

            if not _expand_gate(gate_nid, []):
                return None
            if len(leaf_children) < 2:
                return None
            if any(
                c not in nodes
                or c not in surviving_nodes
                or c in emitted_main
                or c in stop_nodes
                or c == merge_stop
                or c in save_nodes_routes
                for c in leaf_children
            ):
                return None

            def _direct_targets(nid_x: str) -> set[str]:
                _, _, sx = _classify_surv_edges(nid_x)
                return {se["dst_node"] for se in sx}

            direct_map = {c: _direct_targets(c) for c in leaf_children}
            order_map = {c: idx for idx, c in enumerate(leaf_children)}
            candidates = sorted(
                leaf_children,
                key=lambda c: (-len(direct_map[c]), -nodes[c].get("char_count", 0), order_map[c]),
            )

            chosen_superset: str | None = None
            for cand in candidates:
                s_direct = direct_map[cand]
                if not s_direct:
                    continue
                s_one_step = set(s_direct)
                for t in s_direct:
                    for e2 in out_edges.get(t, []):
                        if not e2.get("is_dead_end") and e2["dst_node"] in surviving_nodes:
                            s_one_step.add(e2["dst_node"])

                ok = True
                for other in leaf_children:
                    if other == cand:
                        continue
                    if not (direct_map[other] <= s_one_step):
                        ok = False
                        break
                    if _node_has_substantive_body(nodes[other]) and not _is_merge_diff(
                        cand, other, allow_small_heuristic=True
                    ):
                        ok = False
                        break
                if ok:
                    chosen_superset = cand
                    break

            if chosen_superset is None:
                return None

            s_node = chosen_superset
            common_targets = set.intersection(*(direct_map[c] for c in leaf_children))
            s_conds = [c for c in leaf_in_conds.get(s_node, []) if c]
            short_cond = " / ".join(s_conds)
            unlock_hint = short_cond if (short_cond and len(short_cond) <= 28) else "条件解锁"
            for t in direct_map[s_node] - common_targets:
                superset_unlock_hints.setdefault((s_node, t), unlock_hint)

            s_anchor = (
                pending_node_anchors.pop(gate_nid, None)
                or pending_node_anchors.get(s_node)
                or node_anchor_map.get(s_node)
                or f"node-{s_node}"
            )
            pending_node_anchors[s_node] = s_anchor

            collapsed_count = 0
            for nid_c in collapsed_gates + [c for c in leaf_children if c != s_node]:
                pending_node_anchors.pop(nid_c, None)
                if nid_c not in emitted_main:
                    emitted_main.add(nid_c)
                    emission_counts[nid_c] += 1
                    collapsed_count += 1
                node_anchor_map[nid_c] = s_anchor
            report["superset_collapsed"] += collapsed_count
            return s_node

        def emit_stop_jump(dst: str) -> None:
            dst_title = display_title(dst)
            if dst in emitted_main:
                target_a = node_anchor_map.get(dst)
                if target_a:
                    lbl = f"→ 合流至「{dst_title}」"
                    records.append({
                        "kind": "section",
                        "role": "jump_only",
                        "text": lbl,
                        "links": [{"label": lbl, "target": target_a}],
                    })
                return
            if dst in surviving_nodes and dst not in other_part_entries:
                target_a = node_anchor_map.get(dst) or pending_node_anchors.setdefault(dst, f"node-{dst}")
                lbl = f"→ 衔接至「{dst_title}」"
                records.append({
                    "kind": "section",
                    "role": "jump_only",
                    "text": lbl,
                    "links": [{"label": lbl, "target": target_a}],
                })

        while cur is not None:
            if cur not in nodes or cur not in surviving_nodes:
                break
            if cur == merge_stop:
                break
            if cur in stop_nodes:
                emit_stop_jump(cur)
                break
            if cur in emitted_main:
                target_a = node_anchor_map.get(cur)
                if target_a:
                    cur_title = display_title(cur)
                    lbl = f"→ 合流至「{cur_title}」"
                    records.append({
                        "kind": "section",
                        "role": "jump_only",
                        "text": lbl,
                        "links": [{"label": lbl, "target": target_a}],
                    })
                break

            superset_next = _try_collapse_superset_gate(cur)
            if superset_next is not None:
                cur = superset_next
                continue

            _prepare_node_boundary(
                cur,
                allow_l1_events=allow_l1_events,
                allow_soft=not inside_bubble,
                part_key=part_key,
                search_pre_global=False,
            )
            emitted_main.add(cur)
            emit_node_body(
                cur,
                part_title=cur_part.get("title") or "",
                part_key=part_key,
            )
            if _node_has_substantive_body(nodes[cur]):
                chapter_has_body = True
            if mode == "walkthrough" and cur in save_nodes_routes and cur not in sp_num_by_node:
                sp_a = _register_save_marker(cur)
                if cur not in node_anchor_map:
                    node_anchor_map[cur] = sp_a

            dead_edges, div_edges, surv_edges = _classify_surv_edges(cur)

            emit_dead_triggers(cur, dead_edges)

            for e, target_p in div_edges:
                if (
                    e.get("edge_type") == "next"
                    and not (e.get("choice_text") or "").strip()
                    and not (e.get("condition") or "").strip()
                ):
                    lbl = f"→ 进入「{target_p['title']}」"
                    records.append({
                        "kind": "section",
                        "role": "jump_only",
                        "text": lbl,
                        "links": [{"label": lbl, "target": target_p["_anchor"]}],
                    })
                else:
                    label = _format_edge_label(e, default=f"进入{target_p['title']}")
                    records.append({
                        "kind": "choice",
                        "text": label,
                        "links": [
                            {
                                "label": f"→ 进入「{target_p['title']}」",
                                "target": target_p["_anchor"],
                            }
                        ],
                    })

            if not surv_edges:
                break

            # Group surviving intra-part edges by dst_node in first-seen order
            dst_groups: list[tuple[str, list[dict[str, Any]]]] = []
            group_idx: dict[str, int] = {}
            for e in surv_edges:
                d = e["dst_node"]
                if d not in group_idx:
                    group_idx[d] = len(dst_groups)
                    dst_groups.append((d, [e]))
                else:
                    dst_groups[group_idx[d]][1].append(e)

            if len(dst_groups) == 1:
                dst, elist = dst_groups[0]
                if len(elist) > 1:
                    report["parallel_edge_groups"] += 1
                    for e in elist:
                        records.append({
                            "kind": "choice",
                            "text": _format_src_edge(cur, e, default=display_title(dst)),
                        })
                elif elist[0].get("choice_text") or elist[0].get("condition") or (cur, dst) in superset_unlock_hints:
                    records.append({
                        "kind": "choice",
                        "text": _format_src_edge(cur, elist[0]),
                    })

                if dst == merge_stop:
                    break
                if dst in stop_nodes:
                    emit_stop_jump(dst)
                    break
                cur = dst
                continue

            # Multiple distinct destinations -> Fork!
            branch_dsts = [d for d, _ in dst_groups]
            allowed = surviving_nodes - other_part_entries - stop_nodes
            merge_node = _find_reconvergence(
                branch_dsts, out_edges, allowed, stop_nodes, emitted_main
            )

            interiors = [
                _collect_bubble_interior(
                    d, merge_node, out_edges, allowed, stop_nodes, emitted_main
                )
                for d in branch_dsts
            ]
            bubble_chars = sum(
                nodes[x]["char_count"] for bset in interiors for x in bset
            )
            lf_cfg = long_forks_cfg.get(cur)
            is_long_fork = (lf_cfg is not None) or (
                merge_node is not None and bubble_chars > long_fork_chars
            )

            if is_long_fork:
                report["long_forks"] += 1
                lf_cfg = lf_cfg or {}
                fork_title = (
                    lf_cfg.get("chapter_title")
                    or f"【选项分歧点：{display_title(cur)}】"
                )
                fork_anchor = f"fork-{cur}"
                records.append({
                    "kind": "pagebreak",
                    "chapter_title": fork_title,
                    "anchor": fork_anchor,
                })
                chapter_has_body = False
                saved_fork_event_key = active_event_key

                merge_anchor = f"merge-{merge_node}" if merge_node else ""
                if merge_node:
                    pending_node_anchors[merge_node] = merge_anchor
                    node_anchor_map[merge_node] = merge_anchor

                backlinks_cfg = lf_cfg.get("backlinks") or {}
                branch_titles_cfg = lf_cfg.get("branch_titles") or {}

                for dst, elist in dst_groups:
                    if len(elist) > 1:
                        report["parallel_edge_groups"] += 1
                    if chapter_has_body:
                        _emit_soft_pagebreak()
                    active_event_key = saved_fork_event_key
                    b_anchor = f"fork-{cur}-{dst}"
                    b_title = branch_titles_cfg.get(dst) or _format_src_edges_summary(
                        cur, elist, display_title(dst)
                    )
                    records.append({
                        "kind": "section",
                        "role": "branch_item",
                        "text": f"【分支：{b_title}】",
                        "anchor": b_anchor,
                    })
                    if dst in branch_titles_cfg and len(elist) > 1:
                        for e in elist:
                            records.append({
                                "kind": "choice",
                                "text": _format_src_edge(cur, e, default=b_title),
                            })

                    compile_segment(
                        dst,
                        cur_part,
                        stop_nodes,
                        merge_stop=merge_node,
                        allow_l1_events=allow_l1_events,
                        inside_bubble=False,
                    )

                    end_links: list[dict[str, str]] = []
                    if merge_node:
                        m_title = display_title(merge_node)
                        end_links.append({
                            "label": f"→ 合流继续主线：{m_title}",
                            "target": merge_anchor,
                        })

                    linked_pids = backlinks_cfg.get(dst)
                    if isinstance(linked_pids, str):
                        linked_pids = [linked_pids]
                    for pid in linked_pids or []:
                        if pid in part_by_id:
                            tp = part_by_id[pid]
                            route_backlinks[pid].append((b_anchor, b_title))
                            end_links.append({
                                "label": f"→ 前往「{tp['title']}」",
                                "target": tp["_anchor"],
                            })

                    if end_links:
                        records.append({
                            "kind": "section",
                            "role": "fork_note",
                            "text": f"【分歧「{b_title}」结束】",
                            "links": end_links,
                        })

                if merge_node:
                    m_title = (
                        lf_cfg.get("merge_title")
                        or display_title(merge_node)
                        or f"合流：{merge_node}"
                    )
                    records.append({
                        "kind": "pagebreak",
                        "chapter_title": m_title,
                        "anchor": merge_anchor,
                    })
                    chapter_has_body = False
                    active_event_key = saved_fork_event_key
                    records.append({
                        "kind": "section",
                        "role": "branch_end",
                        "text": "【长分流结束·合流】",
                    })
                    cur = merge_node
                    continue
                active_event_key = saved_fork_event_key
                break

            # Short reconverging bubble (or inline non-reconverging short branches)
            report["short_bubbles"] += 1
            if not inside_bubble:
                _emit_soft_pagebreak()
            saved_bubble_event_key = active_event_key
            prev_bubble_id = current_bubble_id
            current_bubble_id = f"bubble-{cur}"
            has_choice = any(
                (e.get("choice_text") or "").strip()
                for _, elist in dst_groups
                for e in elist
            )
            start_text = "【选项分支开始】" if has_choice else "【条件分支开始】"
            end_text = "【选项结束】" if has_choice else "【条件分支结束】"
            records.append({
                "kind": "section",
                "role": "branch_start",
                "text": start_text,
            })

            # General N-way inline fuzzy diff on reconverging single-node bubbles
            did_inline_diff = False
            if (
                merge_node is not None
                and len(dst_groups) >= 2
                and all(len(interiors[idx]) == 1 for idx in range(len(dst_groups)))
                and all(dst not in emitted_main for dst, _ in dst_groups)
            ):
                all_single_exit = all(
                    {
                        e["dst_node"]
                        for e in out_edges.get(dst, [])
                        if not e.get("is_dead_end")
                    }
                    <= {merge_node}
                    for dst, _ in dst_groups
                )
                if all_single_exit:
                    base_d = dst_groups[0][0]
                    all_mergeable = all(
                        _is_merge_diff(base_d, dst_groups[k][0], allow_small_heuristic=True)
                        for k in range(1, len(dst_groups))
                    )
                    if all_mergeable:
                        branch_items = [
                            (
                                nodes[dst].get("records") or [],
                                _format_src_edges_summary(cur, elist, display_title(dst)),
                            )
                            for dst, elist in dst_groups
                        ]
                        nway_res = _build_nway_inline_diff(
                            branch_items,
                            book_id=book_id,
                            branch_node_ids=[dst for dst, _ in dst_groups],
                            db=db_path,
                            use_llm=use_llm,
                        )
                        if nway_res is not None:
                            diff_recs, nway_deduped = nway_res
                            if has_choice:
                                for (dst, elist), (_, lbl) in zip(dst_groups, branch_items):
                                    for e in elist:
                                        records.append({
                                            "kind": "choice",
                                            "text": _format_src_edge(cur, e, default=lbl),
                                        })
                            for _, elist in dst_groups:
                                if len(elist) > 1:
                                    report["parallel_edge_groups"] += 1
                            for dst, _ in dst_groups:
                                emitted_main.add(dst)
                                emission_counts[dst] += 1
                            if base_d in merge_diff_nodes and not node_anchor_map.get(base_d):
                                base_anchor = f"node-{base_d}"
                                for r in diff_recs:
                                    if r.get("kind") != "pagebreak":
                                        r.setdefault("anchor", base_anchor)
                                        node_anchor_map[base_d] = r["anchor"]
                                        break
                            emitted_in_part[part_key].append(base_d)
                            merged_nodes_count += len(dst_groups) - 1
                            deduped_records_count += nway_deduped

                            diff_recs = _process_node_images(
                                diff_recs,
                                cur_part.get("title") or "",
                                " / ".join(display_title(d) for d, _ in dst_groups),
                                bubble_id=current_bubble_id,
                            )
                            records.extend(diff_recs)
                            did_inline_diff = True

            if not did_inline_diff:
                for b_idx, (dst, elist) in enumerate(dst_groups, 1):
                    if len(elist) > 1:
                        report["parallel_edge_groups"] += 1
                    branch_label = _format_src_edges_summary(cur, elist, display_title(dst))

                    if dst in emitted_main and node_anchor_map.get(dst):
                        lbl = f"【分支 {b_idx}：{branch_label} → 合流至「{display_title(dst)}」】"
                        records.append({
                            "kind": "section",
                            "role": "jump_only",
                            "text": lbl,
                            "links": [{"label": lbl, "target": node_anchor_map[dst]}],
                        })
                        continue
                    if dst in stop_nodes and dst in surviving_nodes and dst not in other_part_entries:
                        target_a = node_anchor_map.get(dst) or pending_node_anchors.setdefault(dst, f"node-{dst}")
                        lbl = f"【分支 {b_idx}：{branch_label} → 衔接至「{display_title(dst)}」】"
                        records.append({
                            "kind": "section",
                            "role": "jump_only",
                            "text": lbl,
                            "links": [{"label": lbl, "target": target_a}],
                        })
                        continue
                    if dst == merge_node:
                        records.append({
                            "kind": "section",
                            "role": "branch_item",
                            "text": f"【分支 {b_idx}：{branch_label} → 直接合流】",
                        })
                        continue

                    branch_header_idx = len(records)
                    is_terminal_end_branch = (
                        merge_node is None
                        and allow_l1_events
                        and dst in nodes
                        and (nodes[dst].get("node_type") or "") in ("end_true", "end_good")
                    )
                    if is_terminal_end_branch:
                        end_evt = _extract_event_heading(nodes[dst])
                        if end_evt is not None and end_evt[0] != active_event_key:
                            active_event_key = end_evt[0]
                            records.append({
                                "kind": "pagebreak",
                                "chapter_title": end_evt[1],
                            })
                            chapter_has_body = False
                    records.append({
                        "kind": "section",
                        "role": "branch_item",
                        "text": f"【分支 {b_idx}：{branch_label}】",
                    })
                    active_event_key = (
                        active_event_key if is_terminal_end_branch else saved_bubble_event_key
                    )
                    compile_segment(
                        dst,
                        cur_part,
                        stop_nodes,
                        merge_stop=merge_node,
                        allow_l1_events=(allow_l1_events and merge_node is None),
                        inside_bubble=(merge_node is not None),
                    )
                    emitted_slice = records[branch_header_idx + 1 :]
                    if (
                        len(emitted_slice) == 1
                        and emitted_slice[0].get("kind") == "section"
                        and emitted_slice[0].get("role") == "jump_only"
                        and emitted_slice[0].get("links")
                    ):
                        jrec = emitted_slice[0]
                        jtxt = (jrec.get("text") or "").lstrip("→↩ ").strip()
                        lbl = f"【分支 {b_idx}：{branch_label} → {jtxt}】"
                        collapsed_rec: dict[str, Any] = {
                            "kind": "section",
                            "role": "jump_only",
                            "text": lbl,
                            "links": [{"label": lbl, "target": jrec["links"][0]["target"]}],
                        }
                        if jrec.get("anchor"):
                            collapsed_rec["anchor"] = jrec["anchor"]
                        records[branch_header_idx:] = [collapsed_rec]

            current_bubble_id = prev_bubble_id
            active_event_key = saved_bubble_event_key

            if merge_node and merge_node not in stop_nodes:
                records.append({
                    "kind": "section",
                    "role": "branch_end",
                    "text": end_text,
                })
                cur = merge_node
                continue
            break

    if mode == "walkthrough":
        has_loop_route = any(
            r.get("loop_mode") and not r.get("standalone")
            for r in walkthrough_routes
        )
        fallback_anchor_map: dict[str, str] = {}
        last_valid_anchor = ""
        ff_blocks_by_route: dict[str, int] = defaultdict(int)

        if has_loop_route:
            def _find_best_loop_run(
                run_start: str,
                pstate: dict[str, int],
                fired_persist_edges: set[tuple[str, str]],
                planned_emitted: set[str],
                hub_milestones: set[str],
                blocked_needs: dict[str, int],
                v_persist: set[str],
                unwritable_vars: set[str],
            ) -> tuple[list[tuple[str, dict[str, Any], str]], dict[str, int]]:
                all_non_end_hub_done = all(
                    (m in planned_emitted)
                    or any(
                        nodes[m].get("node_type") == "end_true"
                        or (
                            not e.get("is_dead_end")
                            and nodes.get(e["dst_node"], {}).get("node_type") == "end_true"
                        )
                        for e in out_edges.get(m, [])
                    )
                    for m in hub_milestones
                )

                def _apply_run_eff(
                    effs: Any,
                    st: dict[str, int],
                    edge_key: tuple[str, str],
                ) -> dict[str, int]:
                    if not isinstance(effs, dict) or not effs:
                        return st
                    ns = dict(st)
                    for k, val in effs.items():
                        if str(k).startswith("%clear_"):
                            continue
                        if k in v_persist and edge_key in fired_persist_edges:
                            continue
                        vs = str(val).strip()
                        try:
                            if vs.startswith("+"):
                                ns[k] = ns.get(k, 0) + int(vs[1:])
                            elif vs.startswith("-"):
                                ns[k] = ns.get(k, 0) - int(vs[1:])
                            elif vs.startswith("="):
                                ns[k] = int(vs[1:])
                            else:
                                ns[k] = int(vs)
                        except ValueError:
                            continue
                    return ns

                best_seen: dict[tuple[str, tuple[tuple[str, int], ...], tuple[str, ...]], tuple[int, int]] = {}
                terminals: list[tuple[list[tuple[str, dict[str, Any], str]], dict[str, int], frozenset[str], int, int]] = []
                dq_run: deque[
                    tuple[
                        str,
                        dict[str, int],
                        list[tuple[str, dict[str, Any], str]],
                        set[str],
                        frozenset[str],
                        int,
                        int,
                    ]
                ] = deque()

                init_hub = frozenset({run_start} & hub_milestones)
                init_ur = 1 if (run_start not in planned_emitted and _node_has_substantive_body(nodes[run_start])) else 0
                init_rp = 1 if (run_start in planned_emitted and _node_has_substantive_body(nodes[run_start])) else 0
                dq_run.append((run_start, dict(pstate), [], {run_start}, init_hub, init_ur, init_rp))

                while dq_run:
                    u, st, path, seen_in_run, hh, ur, rp = dq_run.popleft()
                    st_key = (
                        u,
                        tuple(sorted((k, v) for k, v in st.items() if v != 0)),
                        tuple(sorted(hh - planned_emitted)),
                    )
                    prev_score = best_seen.get(st_key)
                    if prev_score is not None and prev_score >= (ur, -rp):
                        continue
                    best_seen[st_key] = (ur, -rp)

                    av = _available_walkthrough_edges(
                        u,
                        out_edges,
                        surviving_nodes,
                        st,
                        unwritable_vars=unwritable_vars,
                        nodes=nodes,
                    )
                    if not av:
                        terminals.append((path, st, hh, ur, rp))
                        continue
                    expanded = False
                    for e in av:
                        v = e["dst_node"]
                        if v in seen_in_run:
                            continue
                        expanded = True
                        nst = _apply_run_eff(e.get("effects"), st, (u, v))
                        nhh = hh | ({v} if v in hub_milestones else set())
                        is_sub = _node_has_substantive_body(nodes[v])
                        nur = ur + (1 if (v not in planned_emitted and is_sub) else 0)
                        nrp = rp + (1 if (v in planned_emitted and is_sub) else 0)
                        dq_run.append((v, nst, path + [(u, e, v)], seen_in_run | {v}, nhh, nur, nrp))
                    if not expanded:
                        terminals.append((path, st, hh, ur, rp))

                def _score_terminal(
                    item: tuple[list[tuple[str, dict[str, Any], str]], dict[str, int], frozenset[str], int, int],
                ) -> tuple[int, int, int, int, int, int, int]:
                    path, end_st, hh, ur, rp = item
                    end_nid = path[-1][2] if path else run_start
                    hits_end_true = (
                        1
                        if (nodes[end_nid].get("node_type") == "end_true" and end_nid not in planned_emitted)
                        else 0
                    )
                    new_hub = len(hh - planned_emitted)
                    new_flags = 0
                    point_gain = 0
                    for k, tgt in blocked_needs.items():
                        old_v = pstate.get(k, 0)
                        new_v = min(end_st.get(k, 0), tgt)
                        if new_v > old_v:
                            if tgt == 1:
                                new_flags += 1
                            else:
                                point_gain += new_v - old_v
                    return (
                        1 if (hits_end_true and all_non_end_hub_done) else 0,
                        new_hub,
                        1 if new_flags > 0 else 0,
                        new_flags,
                        point_gain,
                        ur,
                        -rp,
                    )

                if not terminals:
                    return [], dict(pstate)
                best_path, best_st, _, _, _ = max(terminals, key=_score_terminal)
                return best_path, best_st

            part_counter = 0
            loop_reports: list[dict[str, Any]] = []

            for r in walkthrough_routes:
                rid = r["id"]
                r_entry = r["entry"]
                if r.get("standalone"):
                    part_counter += 1
                    p_title = r["part_title"]
                    if not re.match(r"^第[一二三四五六七八九十\d]+部", p_title):
                        p_title = f"第{_cn_part_num(part_counter)}部　{p_title}"
                    p_norm = dict(part_by_id[rid])
                    p_norm["title"] = p_title
                    records.append({
                        "kind": "part",
                        "text": p_title,
                        "anchor": p_norm["_anchor"],
                    })
                    active_event_key = None
                    chapter_has_body = False
                    chapter_body_chars = 0
                    pending_pre_title = ""
                    sub_list = [r_entry] + [se["entry"] for se in r.get("extra_entries") or []]
                    for s_i, s_entry in enumerate(sub_list):
                        if s_i > 0:
                            if _extract_event_heading(nodes[s_entry]) is None:
                                s_div = next(
                                    (se["divider_title"] for se in r.get("extra_entries") or [] if se["entry"] == s_entry),
                                    display_title(s_entry),
                                )
                                records.append({
                                    "kind": "pagebreak",
                                    "chapter_title": s_div,
                                    "anchor": f"route-entry-{s_entry}",
                                })
                                chapter_has_body = False
                                chapter_body_chars = 0
                            elif chapter_has_body:
                                _emit_soft_pagebreak()
                        compile_segment(s_entry, p_norm, set())
                    continue

                if not r.get("loop_mode"):
                    part_counter += 1
                    p_norm = dict(part_by_id[rid])
                    records.append({
                        "kind": "part",
                        "text": r["part_title"],
                        "anchor": p_norm["_anchor"],
                    })
                    active_event_key = None
                    chapter_has_body = False
                    chapter_body_chars = 0
                    pending_pre_title = ""
                    compile_segment(r_entry, p_norm, set())
                    continue

                # Loop-root automatic fixed-point unrolling
                v_persist, defs_map, uses_map = _analyze_def_use(nodes, out_edges, r_entry)
                unwritable_vars = {v for v in uses_map if v not in defs_map}
                main_reach, _ = _reachable_within(r_entry, out_edges, surviving_nodes, set())

                loop_hub = r.get("loop_hub") or ""
                if not loop_hub or loop_hub not in nodes:
                    # Auto-detect the first node reachable from r_entry with >=2 V_persist cond edges
                    dq_hub = deque([r_entry])
                    seen_hub: set[str] = set()
                    loop_hub = r_entry
                    while dq_hub:
                        cand = dq_hub.popleft()
                        if cand in seen_hub:
                            continue
                        seen_hub.add(cand)
                        cond_persist_cnt = sum(
                            1 for e in out_edges.get(cand, [])
                            if not e.get("is_dead_end")
                            and e.get("edge_type") == "cond"
                            and any(cl["var"] in v_persist for cl in _extract_condition_vars(e.get("condition") or ""))
                        )
                        if cond_persist_cnt >= 2:
                            loop_hub = cand
                            break
                        for e in out_edges.get(cand, []):
                            if not e.get("is_dead_end") and e["dst_node"] in surviving_nodes:
                                dq_hub.append(e["dst_node"])

                hub_milestones = {
                    e["dst_node"]
                    for e in out_edges.get(loop_hub, [])
                    if not e.get("is_dead_end")
                    and e.get("edge_type") == "cond"
                    and e["dst_node"] in surviving_nodes
                    and nodes[e["dst_node"]].get("node_type") != "end_bad"
                } | {
                    e["dst_node"]
                    for e in out_edges.get(r_entry, [])
                    if not e.get("is_dead_end")
                    and not _is_fallback_condition(e.get("condition") or "")
                    and e["dst_node"] in surviving_nodes
                    and nodes[e["dst_node"]].get("node_type") != "end_bad"
                }

                # Phase-starting milestones: hub milestones that continue back into the loop OR reach end_true
                phase_milestones: set[str] = set()
                for m in hub_milestones:
                    has_surv_out = any(
                        not e.get("is_dead_end") and e["dst_node"] in surviving_nodes
                        for e in out_edges.get(m, [])
                    )
                    if has_surv_out or nodes[m].get("node_type") == "end_true":
                        phase_milestones.add(m)

                pstate: dict[str, int] = {}
                fired_persist_edges: set[tuple[str, str]] = set()
                planned_emitted: set[str] = set()
                planned_runs: list[dict[str, Any]] = []
                max_runs = 60

                for run_idx in range(1, max_runs + 1):
                    entry_av = _available_walkthrough_edges(
                        r_entry,
                        out_edges,
                        surviving_nodes,
                        pstate,
                        unwritable_vars=unwritable_vars,
                        nodes=nodes,
                    )
                    entry_has_new = any(
                        e["dst_node"] not in planned_emitted
                        and not _is_fallback_condition(e.get("condition") or "")
                        for e in entry_av
                    )
                    run_start = r_entry if (run_idx == 1 or entry_has_new or not loop_hub) else loop_hub

                    blocked_needs: dict[str, int] = defaultdict(int)
                    for u in main_reach:
                        for e in out_edges.get(u, []):
                            v_dst = e["dst_node"]
                            if (
                                e.get("is_dead_end")
                                or v_dst not in surviving_nodes
                                or nodes[v_dst].get("node_type") == "end_bad"
                            ):
                                continue
                            cond_s = e.get("condition") or ""
                            if not _eval_condition(cond_s, pstate, unwritable_vars=unwritable_vars):
                                for cl in _extract_condition_vars(cond_s):
                                    cv = cl["var"]
                                    if cv in v_persist and cl["threshold"] is not None and cl["op"] in (">=", ">"):
                                        tgt = cl["threshold"] + (1 if cl["op"] == ">" else 0)
                                        if pstate.get(cv, 0) < tgt:
                                            blocked_needs[cv] = max(blocked_needs[cv], tgt)

                    best_path, best_end_st = _find_best_loop_run(
                        run_start,
                        pstate,
                        fired_persist_edges,
                        planned_emitted,
                        hub_milestones,
                        blocked_needs,
                        v_persist,
                        unwritable_vars,
                    )
                    run_nodes = [run_start] + [v for _, _, v in best_path] if best_path else [run_start]
                    new_nodes = [x for x in run_nodes if x not in planned_emitted]
                    new_persist_delta = {
                        k: best_end_st[k]
                        for k in v_persist
                        if best_end_st.get(k, 0) != pstate.get(k, 0)
                    }
                    new_phase_hits = [
                        x for x in run_nodes
                        if (x in phase_milestones or nodes[x].get("node_type") == "end_true")
                        and x not in planned_emitted
                    ]
                    new_hub_hits = [
                        x for x in run_nodes
                        if x in hub_milestones and x not in planned_emitted
                    ]

                    for u, e, v in best_path:
                        if any(k in v_persist for k in (e.get("effects") or {})):
                            fired_persist_edges.add((u, v))
                    for k in v_persist:
                        if k in best_end_st:
                            pstate[k] = best_end_st[k]
                    planned_emitted.update(run_nodes)

                    end_nid = run_nodes[-1]
                    hit_end_true = any(nodes[x].get("node_type") == "end_true" for x in run_nodes)
                    planned_runs.append({
                        "run_no": run_idx,
                        "start": run_start,
                        "end": end_nid,
                        "path": best_path,
                        "run_nodes": run_nodes,
                        "new_persist": new_persist_delta,
                        "new_phase_hits": new_phase_hits,
                        "new_hub_hits": new_hub_hits,
                        "hit_end_true": hit_end_true,
                    })

                    end_true_visited = any(
                        nodes[x].get("node_type") == "end_true" for x in planned_emitted
                    )
                    if end_true_visited and all(m in planned_emitted for m in hub_milestones):
                        break
                    if not new_persist_delta and not new_nodes:
                        break

                # Group runs into Phases
                clean_base = re.sub(r"^第[一二三四五六七八九十\d]+部[\s　]*", "", r["part_title"]).strip() or "本篇"
                phases: list[list[dict[str, Any]]] = []
                for pr in planned_runs:
                    if not phases:
                        phases.append([pr])
                    elif pr["new_phase_hits"] or pr["hit_end_true"]:
                        phases.append([pr])
                    else:
                        phases[-1].append(pr)

                # Compute divergence save points across all runs (ensuring no unemitted prefix node is skipped)
                earlier_nodes_loop: set[str] = set()
                earlier_edges_loop: dict[str, set[str]] = defaultdict(set)
                run_save_step: dict[int, int] = {}

                for p_idx_l, phase_runs in enumerate(phases, 1):
                    phase_label = f"第{_cn_part_num(p_idx_l)}阶段"
                    for pr in phase_runs:
                        rno = pr["run_no"]
                        path = pr["path"]
                        if rno > 1 and path:
                            # Valid save indices cannot skip any unemitted node at i <= sp_idx
                            max_safe_i = -1
                            for idx_i, (u_i, _e_i, _v_i) in enumerate(path):
                                if u_i in earlier_nodes_loop:
                                    max_safe_i = idx_i
                                else:
                                    break
                            sp_idx: int | None = None
                            for idx_i in range(max_safe_i, -1, -1):
                                u_i, _e_i, v_i = path[idx_i]
                                if v_i not in earlier_edges_loop[u_i]:
                                    sp_idx = idx_i
                                    break
                            if sp_idx is None and max_safe_i >= 0:
                                sp_idx = max_safe_i
                            if sp_idx is not None:
                                run_save_step[rno] = sp_idx
                                sp_nid = path[sp_idx][0]
                                target_nid = next(
                                    (x for x in pr["run_nodes"][sp_idx + 1 :] if x not in earlier_nodes_loop and _node_has_substantive_body(nodes[x])),
                                    path[sp_idx][2],
                                )
                                tag = f"{phase_label}·{display_title(target_nid)}"
                                if tag not in save_nodes_routes[sp_nid]:
                                    save_nodes_routes[sp_nid].append(tag)
                        for u_i, _e_i, v_i in path:
                            earlier_nodes_loop.add(u_i)
                            earlier_nodes_loop.add(v_i)
                            earlier_edges_loop[u_i].add(v_i)
                        if not path:
                            earlier_nodes_loop.add(pr["start"])

                # Emit Phases and runs linearly
                for p_idx_l, phase_runs in enumerate(phases, 1):
                    part_counter += 1
                    phase_title = f"第{_cn_part_num(part_counter)}部　{clean_base}・第{_cn_part_num(p_idx_l)}阶段"
                    phase_anchor = f"part-phase-{part_counter}"
                    records.append({
                        "kind": "part",
                        "text": phase_title,
                        "anchor": phase_anchor,
                    })
                    active_event_key = None
                    chapter_has_body = False
                    chapter_body_chars = 0
                    pending_pre_title = ""

                    # Pick initial chapter title if Phase opens with a non-event milestone or end_true
                    first_pr = phase_runs[0]
                    if first_pr["hit_end_true"]:
                        et_nid = next(
                            (x for x in first_pr["run_nodes"] if nodes[x].get("node_type") == "end_true"),
                            first_pr["end"],
                        )
                        et_evt = _extract_event_heading(nodes[et_nid])
                        et_title = et_evt[1] if et_evt else display_title(et_nid)
                        active_event_key = et_evt[0] if et_evt else f"end:{et_title}"
                        records.append({"kind": "pagebreak", "chapter_title": et_title})
                    elif first_pr["new_phase_hits"]:
                        m_nid = first_pr["new_phase_hits"][0]
                        if _extract_event_heading(nodes[m_nid]) is None:
                            records.append({
                                "kind": "pagebreak",
                                "chapter_title": display_title(m_nid),
                            })

                    for pr_idx, pr in enumerate(phase_runs):
                        rno = pr["run_no"]
                        path = pr["path"]
                        run_nodes = pr["run_nodes"]

                        if pr_idx > 0 and chapter_has_body:
                            records.append({
                                "kind": "section",
                                "role": "scene_sep",
                                "text": "— ✦ —",
                            })
                            _emit_soft_pagebreak()

                        start_step = 0
                        if rno in run_save_step:
                            sp_idx = run_save_step[rno]
                            sp_nid, sp_edge, _ = path[sp_idx]
                            sp_num = sp_num_by_node.get(sp_nid)
                            if sp_num is not None:
                                sp_anchor = f"save-{sp_num:02d}"
                                sp_title = display_title(sp_nid)
                                cont_lbl = f"◆从「存档 {sp_num:02d}」继续（{sp_title}） ↩"
                                records.append({
                                    "kind": "section",
                                    "role": "jump_only",
                                    "text": cont_lbl,
                                    "links": [{"label": cont_lbl, "target": sp_anchor}],
                                })
                                sp_choice = (sp_edge.get("choice_text") or "").strip()
                                if sp_choice:
                                    records.append({"kind": "choice", "text": sp_choice})
                            start_step = sp_idx + 1

                        skipped_run: list[str] = []

                        def _flush_loop_skipped() -> None:
                            if not skipped_run:
                                return
                            sub_nids = [
                                x for x in skipped_run if _node_has_substantive_body(nodes[x])
                            ]
                            first_anchor = ""
                            for x in sub_nids:
                                if node_anchor_map.get(x):
                                    first_anchor = node_anchor_map[x]
                                    break
                            if not first_anchor:
                                for x in skipped_run:
                                    first_anchor = node_anchor_map.get(x) or fallback_anchor_map.get(x) or ""
                                    if first_anchor:
                                        break
                            if sub_nids and first_anchor:
                                if len(sub_nids) == 1:
                                    ff_lbl = f"▸ [快进略过已读：「{display_title(sub_nids[0])}」 ↩]"
                                else:
                                    ff_lbl = (
                                        f"▸ [快进略过已读：「{display_title(sub_nids[0])}」～"
                                        f"「{display_title(sub_nids[-1])}」（共 {len(sub_nids)} 节） ↩]"
                                    )
                                records.append({
                                    "kind": "section",
                                    "role": "jump_only",
                                    "text": ff_lbl,
                                    "links": [{"label": ff_lbl, "target": first_anchor}],
                                })
                                ff_blocks_by_route[rid] += 1
                            skipped_run.clear()

                        for step_i in range(start_step, len(run_nodes)):
                            u = run_nodes[step_i]
                            e_out = path[step_i][1] if step_i < len(path) else None
                            choice_txt = (e_out.get("choice_text") or "").strip() if e_out else ""

                            if u in emitted_main:
                                skipped_run.append(u)
                                if choice_txt:
                                    _flush_loop_skipped()
                                    records.append({"kind": "choice", "text": choice_txt})
                                continue

                            _prepare_node_boundary(
                                u,
                                allow_l1_events=True,
                                allow_soft=True,
                                part_key=f"loop_{rid}_p{p_idx_l}",
                                search_pre_global=True,
                                min_l1_split_chars=500,
                            )
                            _flush_loop_skipped()
                            emitted_main.add(u)

                            if not _node_has_substantive_body(nodes[u]):
                                emission_counts[u] += 1
                                if u in save_nodes_routes and u not in sp_num_by_node:
                                    sp_a = _register_save_marker(u)
                                    node_anchor_map[u] = sp_a
                                    last_valid_anchor = sp_a
                                if choice_txt:
                                    ch_rec: dict[str, Any] = {"kind": "choice", "text": choice_txt}
                                    if u not in node_anchor_map:
                                        u_a = f"node-{u}"
                                        ch_rec["anchor"] = u_a
                                        node_anchor_map[u] = u_a
                                        last_valid_anchor = u_a
                                    records.append(ch_rec)
                                elif u not in node_anchor_map and last_valid_anchor:
                                    fallback_anchor_map[u] = last_valid_anchor
                                continue

                            u_anchor = emit_node_body(
                                u,
                                part_title=phase_title,
                                part_key=f"loop_{rid}_p{p_idx_l}",
                                force_anchor=True,
                                search_pre_global=True,
                            )
                            chapter_has_body = True
                            chapter_body_chars += int(nodes[u].get("char_count") or 0)
                            emitted_pre_order.append(u)
                            if u_anchor:
                                last_valid_anchor = u_anchor

                            for de in out_edges.get(u, []):
                                d_dst = de["dst_node"]
                                if (de.get("is_dead_end") or d_dst in dead_end_nodes) and d_dst in nodes:
                                    pending_node_anchors.setdefault(d_dst, f"badend-{d_dst}")
                                    if u_anchor:
                                        dead_backlinks[d_dst].append((display_title(u), u_anchor))
                                    if d_dst not in dead_end_queue:
                                        dead_end_queue.append(d_dst)

                            if u in save_nodes_routes and u not in sp_num_by_node:
                                _register_save_marker(u)
                            if choice_txt:
                                records.append({"kind": "choice", "text": choice_txt})

                        _flush_loop_skipped()

                loop_reports.append({
                    "route_id": rid,
                    "entry_node": r_entry,
                    "loop_hub": loop_hub,
                    "discovered_persistent_vars": sorted(v_persist),
                    "total_runs": len(planned_runs),
                    "phases_count": len(phases),
                    "runs": [
                        {
                            "run_no": pr["run_no"],
                            "start": pr["start"],
                            "end": pr["end"],
                            "nodes_count": len(pr["run_nodes"]),
                            "new_persistent_vars": pr["new_persist"],
                            "new_hub_hits": pr["new_hub_hits"],
                            "hit_end_true": pr["hit_end_true"],
                        }
                        for pr in planned_runs
                    ],
                })
            report["loop_unrolling"] = loop_reports
        else:
            # 1. Solve pre-route paths sequentially, propagating clear flags
            all_route_entries = {r["entry"] for r in walkthrough_routes} | {
                se["entry"] for r in walkthrough_routes for se in r.get("extra_entries") or []
            }
            persistent_state: dict[str, int] = {}
            prior_paths: list[list[tuple[str, dict[str, Any], str]]] = []
            solved_subroutes: list[tuple[int, int, dict[str, Any], dict[str, Any], list[tuple[str, dict[str, Any], str]]]] = []

            flat_subs: list[tuple[int, int, dict[str, Any], dict[str, Any]]] = []
            for r_idx, r in enumerate(walkthrough_routes):
                sub_list = [
                    {
                        "entry": r["entry"],
                        "divider_title": r["divider_title"],
                        "target_ends": r["target_ends"],
                        "clear_effects": r["clear_effects"],
                    }
                ] + list(r.get("extra_entries") or [])
                for sub_idx, sub in enumerate(sub_list):
                    flat_subs.append((r_idx, sub_idx, r, sub))

            for seq_idx, (r_idx, sub_idx, r, sub) in enumerate(flat_subs):
                if r.get("standalone"):
                    path: list[tuple[str, dict[str, Any], str]] = []
                else:
                    later_entries = ({
                        s_sub["entry"]
                        for s_i, (_, _, s_r, s_sub) in enumerate(flat_subs)
                        if s_i > seq_idx and not s_r.get("standalone")
                    } | set(r.get("avoid_nodes") or ()) | optional_walkthrough_nodes) - {sub["entry"]}
                    path, _ = _solve_pre_route_path(
                        entry_node,
                        sub["entry"],
                        sub["target_ends"],
                        persistent_state,
                        later_entries,
                        prior_paths,
                        nodes,
                        out_edges,
                        surviving_nodes,
                    )
                    prior_paths.append(path)
                    persistent_state = _apply_effects(sub["clear_effects"], persistent_state)
                solved_subroutes.append((r_idx, sub_idx, r, sub, path))

            # 2. Compute save points across earlier pre-route paths and route interiors
            earlier_edges: dict[str, set[str]] = defaultdict(set)
            earlier_nodes: set[str] = set()
            route_save_step: dict[tuple[int, int], int] = {}

            def _collect_route_interior(sub_entry: str) -> tuple[set[str], list[tuple[str, str]]]:
                other_entries = all_route_entries - {sub_entry}
                seen_sub: set[str] = set()
                edges_sub: list[tuple[str, str]] = []
                dq_sub = deque([sub_entry])
                while dq_sub:
                    u = dq_sub.popleft()
                    if u in seen_sub or u not in surviving_nodes:
                        continue
                    if u != sub_entry and u in other_entries:
                        continue
                    seen_sub.add(u)
                    for e in out_edges.get(u, []):
                        if e.get("is_dead_end"):
                            continue
                        v = e["dst_node"]
                        if v not in surviving_nodes:
                            continue
                        if v in other_entries or v in optional_walkthrough_nodes:
                            continue
                        edges_sub.append((u, v))
                        if v not in seen_sub:
                            dq_sub.append(v)
                return seen_sub, edges_sub

            for seq_idx, (r_idx, sub_idx, r, sub, path) in enumerate(solved_subroutes):
                if r.get("standalone"):
                    continue
                if seq_idx > 0 and path:
                    first_novel = next(
                        (
                            i for i, (_u, _e, v) in enumerate(path)
                            if v not in earlier_nodes and _node_has_substantive_body(nodes[v])
                        ),
                        None,
                    )
                    max_sp = first_novel if first_novel is not None else (len(path) - 1)
                    sp_idx: int | None = None
                    for step_i in range(max_sp, -1, -1):
                        u, _e, v = path[step_i]
                        if u in earlier_nodes and v not in earlier_edges[u]:
                            sp_idx = step_i
                            break
                    if sp_idx is None:
                        for step_i in range(max_sp, -1, -1):
                            if path[step_i][0] in earlier_nodes:
                                sp_idx = step_i
                                break
                    if sp_idx is not None:
                        route_save_step[(r_idx, sub_idx)] = sp_idx
                        sp_nid = path[sp_idx][0]
                        r_short = re.sub(r"^■\s*", "", sub["divider_title"]).strip()
                        if r_short not in save_nodes_routes[sp_nid]:
                            save_nodes_routes[sp_nid].append(r_short)
                for u, _e, v in path:
                    earlier_edges[u].add(v)
                    earlier_nodes.add(u)
                    earlier_nodes.add(v)
                int_nodes, int_edges = _collect_route_interior(sub["entry"])
                earlier_nodes.update(int_nodes)
                for u, v in int_edges:
                    earlier_edges[u].add(v)

            # 3. Compile each walkthrough route in order
            cur_emitted_r_idx: int | None = None
            for r_idx, sub_idx, r, sub, path in solved_subroutes:
                rid = r["id"]
                p_norm = part_by_id[rid]
                r_entry = sub["entry"]
                if cur_emitted_r_idx != r_idx:
                    cur_emitted_r_idx = r_idx
                    records.append({
                        "kind": "part",
                        "text": r["part_title"],
                        "anchor": p_norm["_anchor"],
                    })
                    active_event_key = None
                    chapter_has_body = False
                    chapter_body_chars = 0
                    pending_pre_title = ""

                if r.get("standalone"):
                    if sub_idx > 0:
                        if _extract_event_heading(nodes[r_entry]) is None:
                            records.append({
                                "kind": "pagebreak",
                                "chapter_title": sub["divider_title"],
                                "anchor": f"route-entry-{r_entry}",
                            })
                            chapter_has_body = False
                            chapter_body_chars = 0
                        elif chapter_has_body:
                            _emit_soft_pagebreak()
                    compile_segment(r_entry, p_norm, set())
                    continue

                skipped_run_nonloop: list[str] = []

                def _flush_skipped_run() -> None:
                    if not skipped_run_nonloop:
                        return
                    sub_nids = [
                        x for x in skipped_run_nonloop if _node_has_substantive_body(nodes[x])
                    ]
                    first_anchor = ""
                    for x in sub_nids:
                        if node_anchor_map.get(x):
                            first_anchor = node_anchor_map[x]
                            break
                    if not first_anchor:
                        for x in skipped_run_nonloop:
                            first_anchor = node_anchor_map.get(x) or fallback_anchor_map.get(x) or ""
                            if first_anchor:
                                break
                    if sub_nids and first_anchor:
                        if len(sub_nids) == 1:
                            ff_lbl = f"▸ [快进略过已读：「{display_title(sub_nids[0])}」 ↩]"
                        else:
                            ff_lbl = (
                                f"▸ [快进略过已读：「{display_title(sub_nids[0])}」～"
                                f"「{display_title(sub_nids[-1])}」（共 {len(sub_nids)} 节） ↩]"
                            )
                        records.append({
                            "kind": "section",
                            "role": "jump_only",
                            "text": ff_lbl,
                            "links": [{"label": ff_lbl, "target": first_anchor}],
                        })
                        ff_blocks_by_route[rid] += 1
                    skipped_run_nonloop.clear()

                save_banner_rec: tuple[dict[str, Any], dict[str, Any] | None] | None = None
                if (r_idx, sub_idx) in route_save_step:
                    sp_idx = route_save_step[(r_idx, sub_idx)]
                    sp_nid, sp_edge, _ = path[sp_idx]
                    sp_num = sp_num_by_node.get(sp_nid)
                    if sp_num is not None:
                        sp_anchor = f"save-{sp_num:02d}"
                        sp_title = display_title(sp_nid)
                        cont_lbl = f"◆从「存档 {sp_num:02d}」继续（{sp_title}） ↩"
                        jump_rec = {
                            "kind": "section",
                            "role": "jump_only",
                            "text": cont_lbl,
                            "links": [{"label": cont_lbl, "target": sp_anchor}],
                        }
                        sp_choice = (sp_edge.get("choice_text") or "").strip()
                        ch_rec_sp = {"kind": "choice", "text": sp_choice} if sp_choice else None
                        has_unemitted_tail = any(
                            path[i][0] not in emitted_main for i in range(sp_idx + 1, len(path))
                        )
                        if sub_idx == 0 or has_unemitted_tail:
                            records.append({
                                "kind": "pagebreak",
                                "chapter_title": f"前导剧情（从存档 {sp_num:02d} 继续）",
                            })
                            records.append(jump_rec)
                            if ch_rec_sp is not None:
                                records.append(ch_rec_sp)
                        else:
                            save_banner_rec = (jump_rec, ch_rec_sp)
                    start_step = sp_idx + 1
                else:
                    if path and sub_idx == 0:
                        pending_pre_title = "前导剧情（序章～共通线）"
                    start_step = 0

                for step_i in range(start_step, len(path)):
                    u, e, _v = path[step_i]
                    choice_txt = (e.get("choice_text") or "").strip()

                    if u in emitted_main:
                        skipped_run_nonloop.append(u)
                        if choice_txt:
                            _flush_skipped_run()
                            records.append({"kind": "choice", "text": choice_txt})
                        continue

                    _prepare_node_boundary(
                        u,
                        allow_l1_events=True,
                        allow_soft=True,
                        part_key=f"pre_{rid}",
                        search_pre_global=True,
                    )
                    _flush_skipped_run()
                    emitted_main.add(u)

                    if not _node_has_substantive_body(nodes[u]):
                        emission_counts[u] += 1
                        if u in save_nodes_routes and u not in sp_num_by_node:
                            sp_a = _register_save_marker(u)
                            node_anchor_map[u] = sp_a
                            last_valid_anchor = sp_a
                        if choice_txt:
                            ch_rec_nl: dict[str, Any] = {"kind": "choice", "text": choice_txt}
                            if u not in node_anchor_map:
                                u_a = f"node-{u}"
                                ch_rec_nl["anchor"] = u_a
                                node_anchor_map[u] = u_a
                                last_valid_anchor = u_a
                            records.append(ch_rec_nl)
                        elif u not in node_anchor_map and last_valid_anchor:
                            fallback_anchor_map[u] = last_valid_anchor
                        continue

                    u_anchor = emit_node_body(
                        u,
                        part_title=r["part_title"],
                        part_key=f"pre_{rid}",
                        force_anchor=True,
                        search_pre_global=True,
                    )
                    chapter_has_body = True
                    chapter_body_chars += int(nodes[u].get("char_count") or 0)
                    emitted_pre_order.append(u)
                    if u_anchor:
                        last_valid_anchor = u_anchor

                    # Silently queue dead ends branching off pre-route nodes with backlinks
                    for de in out_edges.get(u, []):
                        d_dst = de["dst_node"]
                        if (de.get("is_dead_end") or d_dst in dead_end_nodes) and d_dst in nodes:
                            pending_node_anchors.setdefault(d_dst, f"badend-{d_dst}")
                            if u_anchor:
                                dead_backlinks[d_dst].append((display_title(u), u_anchor))
                            if d_dst not in dead_end_queue:
                                dead_end_queue.append(d_dst)

                    if u in save_nodes_routes and u not in sp_num_by_node:
                        _register_save_marker(u)
                    if choice_txt:
                        records.append({"kind": "choice", "text": choice_txt})

                _flush_skipped_run()

                # Enter personal route divider & expand multi-choice / diff branches
                pending_pre_title = ""
                records.append({
                    "kind": "pagebreak",
                    "chapter_title": sub["divider_title"],
                    "anchor": f"route-entry-{r_entry}",
                })
                if save_banner_rec is not None:
                    records.append(save_banner_rec[0])
                    if save_banner_rec[1] is not None:
                        records.append(save_banner_rec[1])
                chapter_has_body = False
                chapter_body_chars = 0
                compile_segment(r_entry, p_norm, set())

        # 4. Appendix 1: Unread choices & unvisited pre-route variants (sorted ascending by unread chars)
        unread_nodes = surviving_nodes - emitted_main
        unread_branches_meta: list[dict[str, Any]] = []
        if unread_nodes:
            records.append({
                "kind": "part",
                "text": "附录：未读选项拾遗",
                "anchor": "appendix-unread",
            })
            active_event_key = None
            chapter_has_body = False
            pending_pre_title = ""
            unread_part = {
                "_id": "appendix_unread",
                "title": "附录：未读选项拾遗",
                "entry": "",
                "_anchor": "appendix-unread",
            }
            parents_by_dst: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
            for u in sorted(emitted_main):
                for e in out_edges.get(u, []):
                    dst = e["dst_node"]
                    if not e.get("is_dead_end") and dst in unread_nodes:
                        parents_by_dst[dst].append((u, e))

            def _unread_subgraph_chars(start_dst: str, pool: set[str]) -> int:
                seen_sub: set[str] = set()
                dq_sub = deque([start_dst])
                while dq_sub:
                    x = dq_sub.popleft()
                    if x in seen_sub or x not in pool:
                        continue
                    seen_sub.add(x)
                    for ex in out_edges.get(x, []):
                        if not ex.get("is_dead_end") and ex["dst_node"] in pool:
                            dq_sub.append(ex["dst_node"])
                return sum(nodes[x]["char_count"] for x in seen_sub)

            ranked_dsts = sorted(
                parents_by_dst.keys(),
                key=lambda d: (_unread_subgraph_chars(d, unread_nodes), d),
            )

            for dst in ranked_dsts:
                if dst in emitted_main:
                    continue
                live_pool = surviving_nodes - emitted_main
                live_chars = _unread_subgraph_chars(dst, live_pool)

                choice_labels: list[str] = []
                back_links: list[dict[str, str]] = []
                seen_targets: set[str] = set()
                for p_nid, p_edge in parents_by_dst[dst]:
                    lbl = (
                        (p_edge.get("choice_text") or "").strip()
                        or (p_edge.get("condition") or "").strip()
                        or display_title(dst)
                    )
                    if lbl not in choice_labels:
                        choice_labels.append(lbl)
                    p_anchor = node_anchor_map.get(p_nid) or fallback_anchor_map.get(p_nid) or ""
                    if p_anchor and p_anchor not in seen_targets:
                        seen_targets.add(p_anchor)
                        back_links.append({
                            "label": f"↩ 返回分歧点：{display_title(p_nid)}",
                            "target": p_anchor,
                        })

                if chapter_has_body:
                    records.append({"kind": "pagebreak", "soft": True})
                summary_lbl = " / ".join(choice_labels) if choice_labels else display_title(dst)
                item_anchor = f"unread-{dst}"
                head_rec: dict[str, Any] = {
                    "kind": "section",
                    "role": "branch_item",
                    "anchor": item_anchor,
                    "text": f"【{summary_lbl}（未读 {live_chars} 字）】",
                }
                if back_links:
                    head_rec["links"] = back_links
                records.append(head_rec)

                unread_branches_meta.append({
                    "dst_node": dst,
                    "label": summary_lbl,
                    "unread_chars": live_chars,
                })
                compile_segment(dst, unread_part, set(), allow_l1_events=False)

            # Safety sweep for any surviving node not reached via direct parent edges
            leftover = sorted(surviving_nodes - emitted_main)
            for nid in leftover:
                if nid not in emitted_main:
                    if chapter_has_body:
                        records.append({"kind": "pagebreak", "soft": True})
                    compile_segment(nid, unread_part, set(), allow_l1_events=False)

        report["mode"] = "walkthrough"
        report["save_points"] = save_points_report
        report["fast_forward_blocks"] = dict(ff_blocks_by_route)
        report["unread_branches_count"] = len(unread_branches_meta)
        if unread_branches_meta:
            char_vals = [x["unread_chars"] for x in unread_branches_meta]
            report["unread_char_range"] = [min(char_vals), max(char_vals)]
        else:
            report["unread_char_range"] = [0, 0]
    else:
        report["mode"] = "tree"
        # Compile all configured parts in order
        for p in parts_cfg:
            pid = str(p.get("id") or p.get("title") or p.get("entry") or "part")
            p_norm = part_by_id[pid]
            p_entry = p_norm.get("entry") or entry_node
            if not p_entry or p_entry not in nodes:
                continue

            part_rec: dict[str, Any] = {
                "kind": "part",
                "text": p_norm.get("title") or pid,
                "anchor": p_norm["_anchor"],
            }
            # Attach automatic backlinks from long forks + any static related_forks
            back_links: list[dict[str, str]] = []
            seen_targets: set[str] = set()
            for b_anchor, b_title in route_backlinks.get(pid, []):
                if b_anchor not in seen_targets:
                    seen_targets.add(b_anchor)
                    back_links.append({
                        "label": f"↩ 回看前情分歧点：{b_title}",
                        "target": b_anchor,
                    })
            for rf in p_norm.get("related_forks") or []:
                if isinstance(rf, dict) and rf.get("target") and rf["target"] not in seen_targets:
                    seen_targets.add(rf["target"])
                    back_links.append({
                        "label": rf.get("label") or f"↩ 回看前情分歧点：{rf['target']}",
                        "target": rf["target"],
                    })
                elif isinstance(rf, str) and rf not in seen_targets:
                    seen_targets.add(rf)
                    back_links.append({"label": f"↩ 回看前情分歧点：{rf}", "target": rf})
            if back_links:
                part_rec["links"] = back_links

            records.append(part_rec)
            active_event_key = None
            chapter_has_body = False
            pending_pre_title = ""
            p_stops = set(p_norm.get("stop_nodes") or [])
            compile_segment(p_entry, p_norm, p_stops)

        # Safety sweep: if any surviving reachable nodes were not reached by configured parts
        unemitted_surviving = sorted(surviving_nodes - emitted_main)
        if unemitted_surviving:
            extra_part = {"_id": "extra", "title": "其他未归类分支", "entry": "", "_anchor": "part-extra"}
            records.append({"kind": "part", "text": extra_part["title"], "anchor": extra_part["_anchor"]})
            active_event_key = None
            chapter_has_body = False
            pending_pre_title = ""
            for nid in unemitted_surviving:
                if nid not in emitted_main:
                    compile_segment(nid, extra_part, set())

    # Emit Dead-End / Bad-End Appendix
    # Also sweep any dead_end_nodes not explicitly queued (if any)
    for dnid in sorted(dead_end_nodes):
        if dnid not in dead_end_queue and any(e["src_node"] in surviving_nodes for e in in_edges.get(dnid, [])):
            dead_end_queue.append(dnid)

    if dead_end_queue:
        records.append({
            "kind": "part",
            "text": "附录：Bad End 与死胡同分支",
            "anchor": "appendix-badends",
        })
        active_event_key = None
        chapter_has_body = False
        pending_pre_title = ""
        for entry_dead in dead_end_queue:
            if entry_dead in emitted_dead or entry_dead not in nodes:
                continue
            if report["dead_ends"] > 0:
                records.append({"kind": "pagebreak", "soft": True})
            report["dead_ends"] += 1
            bad_anchor = f"badend-{entry_dead}"
            pending_node_anchors.pop(entry_dead, None)
            node_anchor_map[entry_dead] = bad_anchor
            records.append({
                "kind": "section",
                "role": "badend_head",
                "text": f"【Bad End：{display_title(entry_dead)}】",
                "anchor": bad_anchor,
            })

            # Traverse this dead-end subgraph in BFS order
            dq = deque([entry_dead])
            subgraph_nodes: list[str] = []
            while dq:
                dn = dq.popleft()
                if dn in emitted_dead or dn not in dead_end_nodes:
                    continue
                emitted_dead.add(dn)
                subgraph_nodes.append(dn)
                emit_node_body(
                    dn,
                    preferred_anchor=bad_anchor if dn == entry_dead else None,
                    part_title="附录：Bad End 与死胡同分支",
                    part_key="__dead__",
                )
                for e in out_edges.get(dn, []):
                    nxt = e["dst_node"]
                    if nxt in dead_end_nodes:
                        if nxt not in emitted_dead:
                            if e.get("choice_text") or e.get("condition"):
                                records.append({
                                    "kind": "choice",
                                    "text": _format_edge_label(e),
                                })
                            dq.append(nxt)
                        else:
                            nxt_anchor = node_anchor_map.get(nxt) or f"badend-{nxt}"
                            nxt_title = display_title(nxt)
                            lbl = f"→ 后续同附录「{nxt_title}」"
                            records.append({
                                "kind": "section",
                                "role": "jump_only",
                                "text": lbl,
                                "links": [{"label": lbl, "target": nxt_anchor}],
                            })

            ret_links: list[dict[str, str]] = []
            seen_ret: set[str] = set()
            for dn in subgraph_nodes:
                for src_title, src_anchor in dead_backlinks.get(dn, []):
                    if src_anchor not in seen_ret:
                        seen_ret.add(src_anchor)
                        ret_links.append({"label": f"↩ 返回正文分歧点：{src_title}", "target": src_anchor})
            records.append({
                "kind": "section",
                "role": "badend_end",
                "text": "【Bad End 结束】",
                **({"links": ret_links} if ret_links else {}),
            })

    # Emit Event CG Gallery Appendix if non-cover assets exist
    if group_map:
        seen_order = [gid for gid in group_first_seen_order if gid in group_map]
        unseen_order = sorted(gid for gid in group_map if gid not in seen_group_set)
        ordered_gids = seen_order + unseen_order

        records.append({
            "kind": "part",
            "text": "附录：CG 画廊",
            "anchor": "appendix-cg-gallery",
        })
        gallery_chunk_imgs = 18
        gallery_imgs_in_chap = 0
        gallery_sec_idx = 1
        records.append({
            "kind": "pagebreak",
            "chapter_title": f"CG 画廊（第 {gallery_sec_idx} 节）",
        })

        for g_idx, gid in enumerate(ordered_gids, 1):
            variants = group_map[gid]
            if gallery_imgs_in_chap > 0 and (
                gallery_imgs_in_chap >= 15 or gallery_imgs_in_chap + len(variants) > gallery_chunk_imgs
            ):
                gallery_sec_idx += 1
                records.append({
                    "kind": "pagebreak",
                    "chapter_title": f"CG 画廊（第 {gallery_sec_idx} 节）",
                })
                gallery_imgs_in_chap = 0

            n_vars = len(variants)
            group_caption = (
                next(
                    ((v.get("caption") or "").strip() for v in variants if (v.get("caption") or "").strip()),
                    "",
                )
                or gid
            )
            occs = group_occurrences.get(gid, [])
            count_suffix = f"（共 {n_vars} 张）" if n_vars > 1 else ""
            unseen_suffix = "（未在本路径出场 / 隐藏 CG）" if not occs else ""
            records.append({
                "kind": "section",
                "role": "branch_item",
                "anchor": f"cggroup-{gid}",
                "text": f"【CG {g_idx:03d}：{group_caption}{count_suffix}】{unseen_suffix}",
            })

            for v_idx, v in enumerate(variants, 1):
                v_cap = (v.get("caption") or "").strip()
                if n_vars > 1:
                    img_cap = f"差分 {v_idx}/{n_vars}" + (
                        f"：{v_cap}" if v_cap and v_cap != group_caption else ""
                    )
                else:
                    img_cap = v_cap
                records.append({
                    "kind": "image",
                    "asset_id": v["asset_id"],
                    "group_id": gid,
                    "src": v["rel_path"],
                    "caption": img_cap,
                })
                gallery_imgs_in_chap += 1

            if occs:
                back_links: list[dict[str, str]] = []
                for occ_a, p_title, s_title in occs[:5]:
                    loc = (
                        f"{p_title} · {s_title}"
                        if p_title and s_title
                        else (s_title or p_title or occ_a)
                    )
                    back_links.append({
                        "label": f"↩ 跳转至出场剧情：{loc}",
                        "target": occ_a,
                    })
                note_txt = (
                    f"【本组 CG 共在正文出场 {len(occs)} 处（仅列出前 5 处）】"
                    if len(occs) > 5
                    else "【出场剧情回跳】"
                )
                records.append({
                    "kind": "section",
                    "role": "fork_note",
                    "text": note_txt,
                    "links": back_links,
                })
            else:
                records.append({
                    "kind": "section",
                    "role": "fork_note",
                    "text": "【未在本路径出场 / 隐藏 CG】",
                })

    unique_emitted = set(emission_counts.keys())
    duplicates = [nid for nid, cnt in emission_counts.items() if cnt > 1]
    missing_reachable = sorted(reachable - unique_emitted)
    report.update({
        "emitted_main_nodes": len(emitted_main),
        "emitted_dead_nodes": len(emitted_dead),
        "unique_emitted_nodes": len(unique_emitted),
        "duplicate_emissions": len(duplicates),
        "duplicate_node_ids": duplicates,
        "missing_reachable_nodes": missing_reachable,
        "coverage_pct": round(100.0 * len(unique_emitted) / max(len(reachable), 1), 2),
        "emitted_record_count": len(records),
        "cover": cover_path,
        "gallery_stats": {
            "total_assets": len(asset_map),
            "non_cover_assets": sum(len(vs) for vs in group_map.values()),
            "total_groups": len(group_map),
            "appeared_groups": sum(1 for gid in group_map if gid in group_occurrences),
            "unseen_groups": sum(1 for gid in group_map if gid not in group_occurrences),
            "inline_occurrences": occ_counter,
            "folded_variants": folded_count,
            "l1_deduped": l1_deduped_count,
            "merged_nodes": merged_nodes_count,
            "deduped_records": deduped_records_count,
            "short_window_cg_refs": short_window_cg_refs_count,
        },
    })
    return records, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile a StoryGraphDB book to records/EPUB")
    parser.add_argument("book_id", help="Book ID in StoryGraphDB")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    parser.add_argument("--emit", action="store_true", help="Write compiled records via emit.write_book")
    parser.add_argument("--out-root", help="Override output root name for --emit")
    parser.add_argument("--epub", type=Path, help="Build EPUB directly to this path")
    parser.add_argument("--no-llm", action="store_true", help="Disable live magpie LLM calls (use cache + heuristic)")
    parser.add_argument(
        "--mode",
        choices=("tree", "walkthrough"),
        default="tree",
        help="Compilation mode: tree (default) or walkthrough",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Bypass the Tier 2 contract gate in walkthrough mode (Tier 0 is still blocked)",
    )
    args = parser.parse_args(argv)

    db = StoryGraphDB(args.db)
    book = db.load_book(args.book_id)
    records, report = compile_book(
        book,
        db_path=args.db,
        use_llm=not args.no_llm,
        mode=args.mode,
        strict_contract=False if args.allow_incomplete else None,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.emit:
        out_root = args.out_root or (
            f"{book['book_id']}-walkthrough" if args.mode == "walkthrough" else book["book_id"]
        )
        emit.write_book(
            root=out_root,
            records=records,
            file=f"story_graph:{book['book_id']}",
            engine=book.get("engine") or "",
            title=book.get("title") or "",
            cover=report.get("cover") or None,
        )
    if args.epub:
        body, status = emit.normalise(records)
        make_epub.build(
            body + status,
            args.epub,
            title=book.get("title") or book["book_id"],
            cover=report.get("cover") or None,
        )
        print(f"Built EPUB: {args.epub}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
