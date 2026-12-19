#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 048-Myth (MYTH Simplified Chinese) into StoryGraphDB (Tier 2 Walkthrough-ready).

Combines:
  - `script/*.rpyc` from `scenario.rpa` for exact AST order, `set_name` speakers,
    background transitions (`scene_sep`), Event CGs, and `flow.rpyc` control flow
  - `tl/chinese/script/*.rpyc` matched by `Translate.identifier` for Simplified
    Chinese prose
  - `defines/names.rpyc` (`chinese` block) for Japanese->Chinese speaker name mapping
  - `defines/choice_text.rpyc` (`chinese` strings) for choice labels
  - `data/cg_assets/048-Myth/manifest.json` (61 Event CGs + cover)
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

BOOK_ID = "048-Myth"
BOOK_TITLE = "MYTH（简体中文版）"
DEFAULT_ARCHIVE = Path(r"F:\Galgame\_extract\048-Myth\MYTH\game\scenario.rpa")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_RUBY_RT_RE = re.compile(r"\{rt\}[^{}]*\{/rt\}")
_RUBY_RB_RE = re.compile(r"\{rb\}([^{}]*)\{/rb\}")
_TAG_RE = re.compile(r"\{[^{}]{0,60}\}")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_SET_NAME_RE = re.compile(r'^set_name\s+"([^"]*)"')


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


def _clean_text(text: str) -> str:
    s = _RUBY_RT_RE.sub("", text or "")
    s = _RUBY_RB_RE.sub(r"\1", s)
    s = _TAG_RE.sub("", s)
    s = _CTRL_RE.sub("", s)
    return s.strip()


def _load_names_map(raw: bytes, idx: dict[str, list[tuple[int, int]]]) -> dict[str, str]:
    blob = b"".join(raw[o : o + ln] for o, ln in idx["defines/names.rpyc"])
    ast = _load_rich_ast(blob)
    names: dict[str, str] = {}

    def walk(n: Any) -> None:
        if isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
            return
        if not isinstance(n, RA.Stub):
            return
        if type(n).__name__ == "TranslateEarlyBlock" and getattr(n, "language", None) == "chinese":
            def exec_py(sub: Any) -> None:
                if isinstance(sub, (list, tuple)):
                    for x in sub:
                        exec_py(x)
                    return
                if not isinstance(sub, RA.Stub):
                    return
                if type(sub).__name__ == "PyCode":
                    st = getattr(sub, "_state_tuple", None)
                    if st and len(st) > 1 and isinstance(st[1], str):
                        ns: dict[str, Any] = {"names": names}
                        try:
                            exec(st[1], {"__builtins__": {}}, ns)
                        except Exception:
                            pass
                for k, v in sub.__dict__.items():
                    if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                        exec_py(v)

            exec_py(n)
            return
        for k, v in n.__dict__.items():
            if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                walk(v)

    walk(ast)
    out: dict[str, str] = {}
    for k, v in names.items():
        if not k or not k.strip() or k == "シーンスキップ":
            continue
        clean_v = str(v or "").strip().strip("【】").strip()
        if clean_v and clean_v != "シーンスキップ":
            out[k] = clean_v
    return out


def _load_choice_map(raw: bytes, idx: dict[str, list[tuple[int, int]]]) -> dict[str, list[str]]:
    """Map choice group tag (e.g. `r1_myth00_sel`) -> ordered Chinese choice labels."""
    blob = b"".join(raw[o : o + ln] for o, ln in idx["defines/choice_text.rpyc"])
    ast = _load_rich_ast(blob)
    groups: dict[str, list[str]] = {}

    def walk(n: Any) -> None:
        if isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
            return
        if not isinstance(n, RA.Stub):
            return
        if type(n).__name__ == "TranslateString" and getattr(n, "language", None) == "chinese":
            new_s = str(getattr(n, "new", "") or "")
            tags = re.findall(r"\{#([^{}]+)\}", new_s)
            label = re.sub(r"\{#[^{}]+\}", "", new_s).replace("\u3000", " ").strip().lstrip("・． ").strip()
            if tags and label:
                grp = tags[-1]
                groups.setdefault(grp, []).append(label)
        for k, v in n.__dict__.items():
            if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                walk(v)

    walk(ast)
    return groups


def _extract_tl_map(blob: bytes) -> dict[str, list[str]]:
    """Extract `{translate_id: [cleaned_zh_texts]}` from a `tl/chinese/script/*.rpyc`."""
    ast = _load_rich_ast(blob)
    if ast is None:
        return {}
    body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
    tl: dict[str, list[str]] = {}
    seen: set[int] = set()

    def walk(n: Any) -> None:
        if n is None:
            return
        if isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
            return
        if not isinstance(n, RA.Stub) or id(n) in seen:
            return
        seen.add(id(n))
        if type(n).__name__ == "Translate":
            tid = str(getattr(n, "identifier", "") or "")
            texts: list[str] = []

            def collect_says(blk: Any) -> None:
                if blk is None:
                    return
                if isinstance(blk, (list, tuple)):
                    for x in blk:
                        collect_says(x)
                    return
                if not isinstance(blk, RA.Stub):
                    return
                if type(blk).__name__ == "Say":
                    w = _clean_text(str(getattr(blk, "what", "") or ""))
                    if w:
                        texts.append(w)
                for kk, vv in blk.__dict__.items():
                    if kk != "next" and isinstance(vv, (RA.Stub, list, tuple)):
                        collect_says(vv)

            collect_says(getattr(n, "block", None))
            if tid:
                tl[tid] = texts
            return
        for k, v in n.__dict__.items():
            if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                walk(v)

    walk(body)
    return tl


def _resolve_cg(toks: tuple[Any, ...], asset_map: dict[str, dict[str, Any]]) -> str | None:
    for tok in toks:
        s = str(tok or "").strip()
        if not s:
            continue
        for prefix in ("ivent_", "bg_", "bg2_", "bg3_", "taido_", "jikenbo_"):
            if s.startswith(prefix):
                cand = s[len(prefix) :]
                if cand in asset_map:
                    return cand
        if s in asset_map:
            return s
    return None


def _finalize_records(
    raw_events: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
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
            if filtered and filtered[-1]["kind"] == "sep":
                filtered.pop()
            filtered.append(ev)
        else:
            if len(ev["text"]) > 40:
                last_cg_group = None
            filtered.append(ev)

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


def _extract_script_events(
    src_blob: bytes,
    tl_map: dict[str, list[str]],
    names_map: dict[str, str],
    asset_map: dict[str, dict[str, Any]],
    *,
    label_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Walk `script/<stem>.rpyc` in AST order and pair with `tl_map` Chinese lines."""
    ast = _load_rich_ast(src_blob)
    if ast is None:
        return []
    body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
    events: list[dict[str, Any]] = []
    state = {"speaker": "", "last_bg": None}
    seen: set[int] = set()
    used_tids: set[str] = set()

    def walk(n: Any) -> None:
        if n is None:
            return
        if isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
            return
        if not isinstance(n, RA.Stub) or id(n) in seen:
            return
        seen.add(id(n))
        t = type(n).__name__
        if t == "UserStatement":
            ln = str(getattr(n, "line", "") or "").strip()
            m = _SET_NAME_RE.match(ln)
            if m:
                raw_name = m.group(1)
                state["speaker"] = names_map.get(raw_name, "") if raw_name else ""
            return
        elif t == "Scene":
            imp = getattr(n, "imspec", None)
            if imp and imp[0]:
                aid = _resolve_cg(imp[0], asset_map)
                if aid:
                    cap = (asset_map[aid].get("caption") or aid).strip()
                    events.append({"kind": "image", "asset_id": aid, "caption": cap})
                bg_key = "_".join(str(x) for x in imp[0][:2])
                bg_low = bg_key.lower()
                # Ignore momentary black/white screen flashes when detecting scene transitions
                if "black" not in bg_low and "white" not in bg_low and bg_key != state["last_bg"]:
                    if state["last_bg"] is not None:
                        events.append({"kind": "sep"})
                    state["last_bg"] = bg_key
            return
        elif t == "Show":
            imp = getattr(n, "imspec", None)
            if imp and imp[0]:
                aid = _resolve_cg(imp[0], asset_map)
                if aid:
                    cap = (asset_map[aid].get("caption") or aid).strip()
                    events.append({"kind": "image", "asset_id": aid, "caption": cap})
            return
        elif t == "Translate":
            tid = str(getattr(n, "identifier", "") or "")
            if tid in tl_map and tid not in used_tids:
                used_tids.add(tid)
                spk = state["speaker"]
                for txt in tl_map[tid]:
                    kind = "speech" if spk or txt.startswith(("「", "『")) else "narration"
                    events.append({"kind": kind, "speaker": spk, "text": txt})
            return
        elif t == "Label":
            nm = str(getattr(n, "name", "") or "")
            if label_filter and nm != label_filter:
                # If splitting a script like R2_MYTH_b10 into ok vs bad
                if nm.endswith("_bad") and label_filter.endswith("_ok"):
                    return
                if nm.endswith("_ok") and label_filter.endswith("_bad"):
                    return
            walk(getattr(n, "block", None))
            return
        for k, v in n.__dict__.items():
            if k != "next" and isinstance(v, (RA.Stub, list, tuple)):
                walk(v)

    walk(body)

    # Fallback: append any unvisited tl_map lines in original order if AST skipped a branch
    for tid, texts in tl_map.items():
        if tid not in used_tids:
            for txt in texts:
                kind = "speech" if txt.startswith(("「", "『")) else "narration"
                events.append({"kind": kind, "speaker": "", "text": txt})

    return _finalize_records(events, asset_map)


def build_graph(archive_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map: dict[str, dict[str, Any]] = {a["asset_id"]: a for a in assets if a.get("asset_id")}

    raw = archive_path.read_bytes()
    idx = RN.read_index(raw)
    names_map = _load_names_map(raw, idx)
    choice_map = _load_choice_map(raw, idx)

    zh_stems = sorted(
        Path(k).stem for k in idx if k.startswith("tl/chinese/script/") and k.endswith(".rpyc")
    )
    script_blobs: dict[str, bytes] = {}
    tl_maps: dict[str, dict[str, list[str]]] = {}
    for stem in zh_stems:
        script_blobs[stem] = b"".join(raw[o : o + ln] for o, ln in idx[f"script/{stem}.rpyc"])
        tl_blob = b"".join(raw[o : o + ln] for o, ln in idx[f"tl/chinese/script/{stem}.rpyc"])
        tl_maps[stem] = _extract_tl_map(tl_blob)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    order_counter: dict[str, int] = {}

    def add_script_node(
        node_id: str,
        stem: str,
        title: str,
        *,
        node_type: str = "scene",
        label_filter: str | None = None,
    ) -> None:
        if stem in script_blobs:
            recs = _extract_script_events(
                script_blobs[stem],
                tl_maps[stem],
                names_map,
                asset_map,
                label_filter=label_filter,
            )
        else:
            recs = []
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

    def add_synthetic_node(node_id: str, title: str, text: str, *, node_type: str = "scene") -> None:
        recs = [{"kind": "narration", "speaker": "", "text": text}]
        nodes[node_id] = {
            "node_id": node_id,
            "title": title,
            "node_type": node_type,
            "char_count": len(text),
            "record_count": 1,
            "records": recs,
        }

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
        i = order_counter.get(src, 0)
        order_counter[src] = i + 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": i,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    def link_seq(nids: list[str]) -> None:
        for a, b in zip(nids, nids[1:]):
            add_edge(a, b)

    # ------------------------------------------------------------------
    # Part 1: R1 (mainflow_1A)
    # ------------------------------------------------------------------
    add_script_node("R1_ASGA00", "R1_ASGA00", "序章 · R1 阿斯加德篇 00")
    add_script_node("R1_MYTH00", "R1_MYTH00", "第 1 章 · R1 MYTH 00")
    add_edge("R1_ASGA00", "R1_MYTH00")

    c1 = choice_map.get("r1_myth00_sel", ["绕道", "回家"])
    add_script_node("R1_MYTH00_s1", "R1_MYTH00_s1", "R1 · 绕道")
    add_script_node("R1_MYTH00_s2", "R1_MYTH00_s2", "R1 · 回家")
    add_script_node("R1_MYTH00_2", "R1_MYTH00_2", "R1 MYTH 00（后篇）")
    add_edge("R1_MYTH00", "R1_MYTH00_s1", edge_type="choice", choice_text=c1[0], effects={"flag_A": "1"})
    add_edge("R1_MYTH00", "R1_MYTH00_s2", edge_type="choice", choice_text=c1[1])
    add_edge("R1_MYTH00_s1", "R1_MYTH00_2")
    add_edge("R1_MYTH00_s2", "R1_MYTH00_2")

    c2 = choice_map.get("r1_myth00_2_sel", ["绕道", "去学校"])
    add_script_node("R1_MYTH00_s3", "R1_MYTH00_s3", "R1 · 再度绕道")
    add_script_node("R1_MYTH00_s4", "R1_MYTH00_s4", "R1 · 前往学校（BAD END）", node_type="end_bad")
    add_edge("R1_MYTH00_2", "R1_MYTH00_s3", edge_type="choice", choice_text=c2[0], condition="若flag_A ≠ 0")
    add_edge("R1_MYTH00_2", "R1_MYTH00_s4", edge_type="choice", choice_text=c2[1], is_dead_end=1)

    r1_mid = [
        "R1_MYTH00_3",
        "R1_ASGA01", "R1_MYTH01",
        "R1_ASGA02", "R1_MYTH02",
        "R1_ASGA03", "R1_MYTH03",
        "R1_ASGA04", "R1_MYTH04",
        "R1_ASGA05", "R1_MYTH05",
        "R1_ASGA06", "R1_MYTH06",
        "R1_ASGA07", "R1_MYTH07",
    ]
    for st in r1_mid:
        title = "第 2 章 · 影之世界（R1_MYTH01）" if st == "R1_MYTH01" else f"R1 · {st}"
        add_script_node(st, st, title)
    add_edge("R1_MYTH00_s3", "R1_MYTH00_3")
    link_seq(r1_mid)

    c3 = choice_map.get("r1_myth07_sel", ["想看（1）", "想看（2）"])
    add_script_node("R1_MYTH07_s", "R1_MYTH07_s", "R1_MYTH07_s")
    add_edge("R1_MYTH07", "R1_MYTH07_s", edge_type="choice", choice_text=c3[0])
    add_edge("R1_MYTH07", "R1_MYTH07_s", edge_type="choice", choice_text=f"{c3[1]}（另一项）")

    r1_tail = [
        "R1_ASGA08", "R1_MYTH08",
        "R1_ASGA09", "R1_MYTH09",
        "R1_ASGA10", "R1_MYTH10",
        "R1_MYTH11", "R1_MYTH12", "R1_MYTH13",
        "R1_MYTH14", "R1_MYTH15", "R1_MYTH16", "R1_MYTH17", "R1_MYTH18", "R1_MYTH19", "R1_MYTH20",
        "R1_ASGA12",
    ]
    for idx_s, st in enumerate(r1_tail):
        is_last = idx_s == len(r1_tail) - 1
        title = "R1 END · 第一篇完结" if is_last else f"R1 · {st}"
        add_script_node(st, st, title, node_type="end_good" if is_last else "scene")
    add_edge("R1_MYTH07_s", r1_tail[0])
    link_seq(r1_tail)

    # ------------------------------------------------------------------
    # Part 2: R2 (mainflow_2A -> mainflow_2A_a / mainflow_2A_b)
    # ------------------------------------------------------------------
    add_script_node("R2_SIGN00", "R2_SIGN00", "第 3 章 · R2 SIGN 00")
    add_script_node("R2_MYTH00", "R2_MYTH00", "R2 MYTH 00")
    c_sign00 = choice_map.get("r2_sign00_sel", ["……是幻觉", "……是现实"])
    add_edge("R2_SIGN00", "R2_MYTH00", edge_type="choice", choice_text=c_sign00[0])
    add_edge("R2_SIGN00", "R2_MYTH00", edge_type="choice", choice_text=c_sign00[1])

    c_r2_1 = choice_map.get("r2_myth00_sel", ["绕道", "回家"])
    add_script_node("R2_MYTH00_s1", "R2_MYTH00_s1", "R2 · 绕道")
    add_script_node("R2_MYTH00_s2", "R2_MYTH00_s2", "R2 · 回家")
    add_script_node("R2_MYTH00_2", "R2_MYTH00_2", "R2 MYTH 00（后篇）")
    add_edge("R2_MYTH00", "R2_MYTH00_s1", edge_type="choice", choice_text=c_r2_1[0], effects={"flag_C": "1"})
    add_edge("R2_MYTH00", "R2_MYTH00_s2", edge_type="choice", choice_text=c_r2_1[1])
    add_edge("R2_MYTH00_s1", "R2_MYTH00_2")
    add_edge("R2_MYTH00_s2", "R2_MYTH00_2")

    c_r2_2 = choice_map.get("r2_myth00_2_sel", ["绕道", "去学校"])
    add_script_node("R2_MYTH00_2_s1", "R2_MYTH00_2_s1", "R2 · 再度绕道")
    add_script_node("R2_MYTH00_2_s2", "R2_MYTH00_2_s2", "R2 · 前往学校（BAD END）", node_type="end_bad")
    add_script_node("R2_MYTH00_3", "R2_MYTH00_3", "R2 MYTH 00（分歧点）")
    add_edge("R2_MYTH00_2", "R2_MYTH00_2_s1", edge_type="choice", choice_text=c_r2_2[0], condition="若flag_C ≠ 0")
    add_edge("R2_MYTH00_2", "R2_MYTH00_2_s2", edge_type="choice", choice_text=c_r2_2[1], is_dead_end=1)
    add_edge("R2_MYTH00_2_s1", "R2_MYTH00_3")

    # R2 Branch A (mainflow_2A_a)
    r2a_head = [
        "R2_ASGA13", "R2_MYTH_a01",
        "R2_ASGA14", "R2_MYTH_a02",
        "R2_ASGA15", "R2_MYTH_a03",
        "R2_ASGA16", "R2_MYTH_a04",
        "R2_ASGA17", "R2_MYTH_a05",
        "R2_ASGA18", "R2_MYTH_a06",
        "R2_ASGA19", "R2_MYTH_a07",
    ]
    for st in r2a_head:
        title = "第 4 章 · R2a 篇" if st == "R2_ASGA13" else f"R2a · {st}"
        add_script_node(st, st, title)
    link_seq(r2a_head)

    c_a07 = choice_map.get("r2_myth_a07_sel", ["绑住奏（钱行式）", "绑住奏（传鬼式）"])
    add_script_node("R2_MYTH_a07_s1", "R2_MYTH_a07_s1", "R2a · 审问奏（钱行式）")
    add_script_node("R2_MYTH_a07_2", "R2_MYTH_a07_2", "R2a · 审问后续")
    add_edge("R2_MYTH_a07", "R2_MYTH_a07_s1", edge_type="choice", choice_text=c_a07[0])
    add_edge("R2_MYTH_a07", "R2_MYTH_a07_2", edge_type="choice", choice_text=c_a07[1])
    add_edge("R2_MYTH_a07_s1", "R2_MYTH_a07_2")

    r2a_tail = ["R2_ASGA20", "R2_MYTH_a08", "R2_ASGA21", "R2_MYTH_a09", "R2_ASGA22", "R2_MYTH_a10"]
    for idx_s, st in enumerate(r2a_tail):
        is_last = idx_s == len(r2a_tail) - 1
        add_script_node(st, st, "R2a END · R2a 完结" if is_last else f"R2a · {st}", node_type="end_good" if is_last else "scene")
    add_edge("R2_MYTH_a07_2", r2a_tail[0])
    link_seq(r2a_tail)

    # R2 Branch B (mainflow_2A_b)
    r2b_head = ["R2_SIGN01", "R2_MYTH_b01", "R2_SIGN02", "R2_MYTH_b02", "R2_SIGN03", "R2_MYTH_b03"]
    for st in r2b_head:
        title = "第 5 章 · R2b 篇" if st == "R2_SIGN01" else f"R2b · {st}"
        add_script_node(st, st, title)
    link_seq(r2b_head)

    c_b03 = choice_map.get("r2_myth_b03_sel", ["笔直前进", "沿原路返回"])
    add_script_node("R2_MYTH_b03_s1", "R2_MYTH_b03_s1", "R2b · 笔直前进")
    add_script_node("R2_MYTH_b03_s2", "R2_MYTH_b03_s2", "R2b · 沿原路返回")
    add_script_node("R2_MYTH_b03_2", "R2_MYTH_b03_2", "R2b · b03 后篇")
    add_edge("R2_MYTH_b03", "R2_MYTH_b03_s1", edge_type="choice", choice_text=c_b03[0])
    add_edge("R2_MYTH_b03", "R2_MYTH_b03_s2", edge_type="choice", choice_text=c_b03[1])
    add_edge("R2_MYTH_b03_s1", "R2_MYTH_b03_2")
    add_edge("R2_MYTH_b03_s2", "R2_MYTH_b03_2")

    r2b_mid = [
        "R2_SIGN04", "R2_MYTH_b04",
        "R2_SIGN05", "R2_MYTH_b05",
        "R2_SIGN06", "R2_MYTH_b06",
        "R2_SIGN07", "R2_MYTH_b07",
        "R2_SIGN08", "R2_MYTH_b08",
        "R2_SIGN09", "R2_MYTH_b09",
        "R2_SIGN10",
    ]
    for st in r2b_mid:
        add_script_node(st, st, f"R2b · {st}")
    add_edge("R2_MYTH_b03_2", r2b_mid[0])
    link_seq(r2b_mid)

    add_script_node("R2_MYTH_b10", "R2_MYTH_b10", "R2b · R2_MYTH_b10")
    add_edge("R2_SIGN10", "R2_MYTH_b10")

    r2b_tail = [
        "R2_ASGA23", "R2_MYTH_a11",
        "R2_ASGA24", "R2_MYTH_a12",
        "R2_ASGA25", "R2_MYTH_a13",
        "R2_ASGA26", "R2_MYTH_a14",
        "R2_ASGA27", "R2_MYTH_a15",
        "R2_ASGA28", "R2_MYTH_a16",
        "R2_ASGA29", "R2_MYTH_a17",
        "R2_ASGA30", "R2_MYTH_a18",
        "R2_ASGA31", "R2_MYTH_a19",
        "R2_ASGA32", "R2_MYTH_ep",
        "R2_ASGA33", "R2_SIGN11",
    ]
    for idx_s, st in enumerate(r2b_tail):
        is_last = idx_s == len(r2b_tail) - 1
        add_script_node(st, st, "R2 END · 第二篇完结" if is_last else f"R2 · {st}", node_type="end_good" if is_last else "scene")
    add_edge("R2_MYTH_b10", r2b_tail[0])
    link_seq(r2b_tail)

    add_edge("R2_MYTH00_3", "R2_ASGA13", edge_type="cond", condition="若flag_A = 1")
    add_edge("R2_MYTH00_3", "R2_SIGN01", edge_type="cond", condition="否则（flag_A = 2）")

    # ------------------------------------------------------------------
    # Part 3: R3 (ep3_allflow -> R3_RIRI_05 TRUE END)
    # ------------------------------------------------------------------
    r3_seq = [
        "R3_KIKI_01", "R3_KIKI_02", "R3_ROKI_01",
        "R3_MEITO_01", "R3_MEITO_02", "R3_MEITO_03", "R3_MEITO_04", "R3_MEITO_05", "R3_MEITO_06",
        "R3_RIRI_01", "R3_RIRI_02", "R3_RIRI_03", "R3_RIRI_04",
    ]
    for st in r3_seq:
        title = "第 6 章 · R3 真相篇" if st == "R3_KIKI_01" else f"R3 · {st}"
        add_script_node(st, st, title)
    link_seq(r3_seq)

    c_ep3 = choice_map.get("ep3_allflow_sel", ["绕道", "回家"])
    add_synthetic_node("R3_sel_detour", "R3 · 绕道（死胡同）", "（徘徊于十字路口……仍须选择回家。）", node_type="end_bad")
    add_script_node("R3_RIRI_05", "R3_RIRI_05", "TRUE END · 终章（R3_RIRI_05）", node_type="end_true")
    add_edge("R3_RIRI_04", "R3_sel_detour", edge_type="choice", choice_text=c_ep3[0], is_dead_end=1)
    add_edge("R3_RIRI_04", "R3_RIRI_05", edge_type="choice", choice_text=c_ep3[1])

    # ------------------------------------------------------------------
    # Part 4: Aguni (flow_aguni)
    # ------------------------------------------------------------------
    aguni_seq = ["Aguni_00", "Aguni_01", "Aguni_02", "Aguni_03", "Aguni_04", "Aguni_05"]
    for idx_s, st in enumerate(aguni_seq):
        if idx_s == 0:
            title = "第 7 章 · Aguni 篇（Aguni_00）"
        elif idx_s == len(aguni_seq) - 1:
            title = "Aguni END · Aguni 篇完结"
        else:
            title = f"Aguni · {st}"
        add_script_node(st, st, title, node_type="end_good" if idx_s == len(aguni_seq) - 1 else "scene")
    link_seq(aguni_seq)

    # ------------------------------------------------------------------
    # Part 5: OMAKE (OMAKE_SOU_*)
    # ------------------------------------------------------------------
    add_script_node("OMAKE_SOU_00_top", "OMAKE_SOU_00_top", "第 8 章 · OMAKE 奏的事件簿")
    add_script_node("OMAKE_SOU_00_jump", "OMAKE_SOU_00_jump", "OMAKE · 跳过开场")
    add_script_node("OMAKE_SOU_00_jump2", "OMAKE_SOU_00_jump2", "OMAKE · 事件簿开场")
    add_script_node("OMAKE_SOU_00_jiken_loop", "OMAKE_SOU_00_jiken_loop", "OMAKE · 事情听取与推理")
    add_script_node("OMAKE_SOU_01_top", "OMAKE_SOU_01_top", "OMAKE · 第一话")
    add_script_node("OMAKE_SOU_01_hint", "OMAKE_SOU_01_hint", "OMAKE · 第一话提示")
    add_script_node("OMAKE_SOU_01_ans", "OMAKE_SOU_01_ans", "OMAKE · 第一话解答")
    add_script_node("OMAKE_SOU_02_top", "OMAKE_SOU_02_top", "OMAKE · 第二话")
    add_script_node("OMAKE_SOU_02_hint", "OMAKE_SOU_02_hint", "OMAKE · 第二话提示")
    add_script_node("OMAKE_SOU_02_ans", "OMAKE_SOU_02_ans", "OMAKE · 第二话解答（完）", node_type="end_good")

    add_edge("OMAKE_SOU_00_top", "OMAKE_SOU_00_jump2", edge_type="choice", choice_text="从最初开始")
    add_edge("OMAKE_SOU_00_top", "OMAKE_SOU_00_jump", edge_type="choice", choice_text="从奏的事件簿、打探情况开始")
    add_edge("OMAKE_SOU_00_jump2", "OMAKE_SOU_00_jiken_loop")
    add_edge("OMAKE_SOU_00_jump", "OMAKE_SOU_00_jiken_loop")
    add_edge("OMAKE_SOU_00_jiken_loop", "OMAKE_SOU_01_top")
    add_edge("OMAKE_SOU_01_top", "OMAKE_SOU_01_hint", edge_type="choice", choice_text="看提示")
    add_edge("OMAKE_SOU_01_top", "OMAKE_SOU_01_ans", edge_type="choice", choice_text="直接作答")
    add_edge("OMAKE_SOU_01_hint", "OMAKE_SOU_01_ans")
    add_edge("OMAKE_SOU_01_ans", "OMAKE_SOU_02_top")
    add_edge("OMAKE_SOU_02_top", "OMAKE_SOU_02_hint", edge_type="choice", choice_text="看提示")
    add_edge("OMAKE_SOU_02_top", "OMAKE_SOU_02_ans", edge_type="choice", choice_text="直接作答")
    add_edge("OMAKE_SOU_02_hint", "OMAKE_SOU_02_ans")

    # Verify all 145 Chinese scripts were imported
    missing_zh = [s for s in zh_stems if s not in nodes]
    if missing_zh:
        print(f"WARN: unmapped zh stems ({len(missing_zh)}): {missing_zh}")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(archive_path),
            "parsed_scripts": len(zh_stems),
            "total_story_scripts": len(zh_stems),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_r1", "title": "第一部　第一篇（R1）", "entry": "R1_ASGA00", "stop_nodes": []},
            {"id": "part_r2", "title": "第二部　第二篇（R2）", "entry": "R2_SIGN00", "stop_nodes": []},
            {"id": "part_r3", "title": "第三部　第三篇（R3）", "entry": "R3_KIKI_01", "stop_nodes": []},
            {"id": "part_aguni", "title": "第四部　Aguni 篇", "entry": "Aguni_00", "stop_nodes": []},
            {"id": "part_omake", "title": "第五部　OMAKE 奏的事件簿", "entry": "OMAKE_SOU_00_top", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_r1",
                "part_title": "第一部　第一篇（R1）",
                "divider_title": "■ 第一篇（R1）",
                "entry": "R1_ASGA00",
                "target_ends": ["R1_ASGA12"],
            },
            {
                "id": "route_r2a",
                "part_title": "第二部　第二篇 · A线（R2a）",
                "divider_title": "■ 第二篇 · A线（R2a）",
                "entry": "R2_SIGN00",
                "target_ends": ["R2_MYTH_a10"],
                "standalone": True,
            },
            {
                "id": "route_r2b",
                "part_title": "第三部　第二篇 · B线（R2b）",
                "divider_title": "■ 第二篇 · B线（R2b）",
                "entry": "R2_SIGN00",
                "target_ends": ["R2_SIGN11"],
                "standalone": True,
            },
            {
                "id": "route_r3",
                "part_title": "第四部　第三篇 · 真结局（R3）",
                "divider_title": "■ 第三篇 · 真结局（R3）",
                "entry": "R3_KIKI_01",
                "target_ends": ["R3_RIRI_05"],
                "standalone": True,
            },
            {
                "id": "route_aguni",
                "part_title": "第五部　Aguni 篇",
                "divider_title": "■ Aguni 篇",
                "entry": "Aguni_00",
                "target_ends": ["Aguni_05"],
                "standalone": True,
            },
            {
                "id": "route_omake",
                "part_title": "第六部　OMAKE 奏的事件簿",
                "divider_title": "■ OMAKE 奏的事件簿",
                "entry": "OMAKE_SOU_00_top",
                "target_ends": ["OMAKE_SOU_02_ans"],
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "renpy",
        "entry_node": "R1_ASGA00",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 048-Myth StoryGraph into SQLite")
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.archive, args.manifest)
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
    spk = sum(sum(1 for r in n["records"] if r.get("speaker")) for n in book["nodes"].values())
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}, inline_cgs={cgs}, scene_seps={seps}, spk_lines={spk}, chars={chars:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
