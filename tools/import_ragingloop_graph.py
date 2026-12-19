#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 030-Raging Loop (レイジングループ) into StoryGraphDB (Tier 2 Walkthrough-ready).

Reads Japanese scenario TextAssets and C00_01..C07_01 flowchart grids directly
from ``resources.assets`` (原版备份), preserving all 36,914 text records while:
  - Fixing speaker attribution via `#MesName` + ruby cleanup (`clean_name`)
  - Mounting inline Event CGs (`event_01`..`event_65`) via `resourcedef` `@@BACKGROUND`
  - Emitting `— ✦ —` scene separators on non-event `#ImgBack` transitions
  - Constructing the real branching CFG from `C00_01..C07_01` + `#Select`/`#SelectLimited`
  - Unlocking Key/Death flags (`KEY01..KEY20`, `d31..d56`) on edges and configuring
    multi-loop `walkthrough_routes` + standalone `extra01..extra05` side stories.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from build_raging_probe import clean_name  # noqa: E402
from engine_unity_ragingloop import dump  # noqa: E402
from extract_unity_ragingloop import CHAPTERS, EXTRA, INLINE, MESNAME, RUBY, pick  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "030-Raging Loop"
BOOK_TITLE = "レイジングループ"
DEFAULT_SRC = Path(
    r"F:\Galgame\_extract\030-Raging Loop\レイジングループ\黄泉汉化之宴\Raging Loop\补丁\原版备份\resources.assets"
)
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
DEFAULT_TRIAL = REPO_ROOT / "data" / "engine_trials" / "struct_loop.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_LABEL_RE = re.compile(r"^#L\(([^)]*)\)")
_IMGBACK_RE = re.compile(r"^#ImgBack\(([^)]*)\)")
_FLAGCON_RE = re.compile(r"^#FlagCON\((\d+)\)")
_SEL_RE = re.compile(r"^#Select\(([^)]*)\)")
_SELLIM_RE = re.compile(r"^#SelectLimited\(([^)]*)\)")
_JUMPC_RE = re.compile(r"^#JumpC\((\d+),([^)]*)\)")
_JUMPF_RE = re.compile(r"^#JumpF\(([^,]+),([^)]*)\)")
_JUMP_RE = re.compile(r"^#Jump\(([^)]*)\)")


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


def _parse_bg_map(pairs: list[tuple[str, str, dict]]) -> tuple[dict[str, str], dict[str, str]]:
    res_txt = pick(pairs, "resourcedef")
    if not res_txt:
        for nm, txt, _ in pairs:
            if nm == "resourcedef":
                res_txt = txt
                break
    ev_map: dict[str, str] = {}
    all_map: dict[str, str] = {}
    if not res_txt:
        return ev_map, all_map
    in_bg = False
    for line in res_txt.splitlines():
        s = line.strip()
        if s == "@@BACKGROUND":
            in_bg = True
            continue
        if in_bg and s.startswith("@@"):
            break
        if in_bg and "," in s:
            k, v = s.split(",", 1)
            bid = k.strip()
            val = v.strip().split("/")[-1]
            all_map[bid] = val
            if val.startswith("event_"):
                ev_map[bid] = val
    return ev_map, all_map


def _rl_cond_to_expr(cond_tok: str) -> str:
    """Convert `#SelectLimited` flag expression like `f20&d33` into `_eval_condition` format."""
    tok = cond_tok.strip()
    if not tok or tok == "-1":
        return ""
    parts = [p.strip() for p in tok.split("&") if p.strip()]
    clauses: list[str] = []
    for p in parts:
        if p.startswith("f") and p[1:].isdigit():
            clauses.append(f"KEY{int(p[1:]):02d} = 1")
        elif p.startswith("d") and p[1:].isdigit():
            clauses.append(f"d{int(p[1:]):02d} = 1")
        else:
            clauses.append(f"{p} = 1")
    return "若" + " 且 ".join(clauses) if clauses else ""


def _parse_stem_segments(
    stem: str,
    text: str,
    ev_map: dict[str, str],
    asset_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, dict[str, str]]]:
    """Replay one scenario TextAsset preserving exact prose, speakers, CGs, scene_seps, and choices."""
    segments: list[dict[str, Any]] = []
    seg_by_label: dict[str, dict[str, Any]] = {}
    selects_by_label: dict[str, list[dict[str, Any]]] = {}
    flags_by_label: dict[str, dict[str, str]] = {}

    cur_label = ""
    speaker = ""
    in_str = False
    buf: list[str] = []
    buf_kind = ""
    buf_spk = ""
    prev_bg = ""
    lines_since_sep = 0

    def ensure_seg(lbl: str) -> dict[str, Any]:
        if lbl not in seg_by_label:
            seg = {"stem": stem, "label": lbl, "raw_recs": [], "seen_cgs": set()}
            seg_by_label[lbl] = seg
            segments.append(seg)
        return seg_by_label[lbl]

    def flush() -> None:
        nonlocal buf, lines_since_sep
        if not buf:
            return
        joined = "".join(buf)
        joined = re.sub(r"\s+", " ", joined).strip()
        joined = _CTRL_RE.sub("", joined)
        if len(joined) >= 2:
            seg = ensure_seg(cur_label)
            seg["raw_recs"].append({
                "kind": buf_kind,
                "speaker": _CTRL_RE.sub("", clean_name(buf_spk)),
                "text": joined,
            })
            lines_since_sep += 1
        buf = []

    lines = text.splitlines()
    # First pass for prose + CG + scene_sep + flags + selects
    pending_sel: dict[str, Any] | None = None
    jumpc_targets: dict[int, str] = {}
    label_jumpf: dict[str, tuple[str, str]] = {}

    for raw in lines:
        line = raw.strip()
        m_lbl = _LABEL_RE.match(line)
        if m_lbl:
            flush()
            cur_label = m_lbl.group(1).strip()
            lines_since_sep = 0
            continue
        m_jf = _JUMPF_RE.match(line)
        if m_jf and cur_label:
            label_jumpf[cur_label] = (m_jf.group(1).strip(), m_jf.group(2).strip())

    cur_label = ""
    speaker = ""
    in_str = False
    buf = []
    prev_bg = ""
    lines_since_sep = 0

    for raw in lines:
        line = raw.strip()
        if not line:
            flush()
            continue
        m_mes = MESNAME.match(line)
        if m_mes:
            flush()
            speaker = m_mes.group(1).strip()
            continue
        m_lbl = _LABEL_RE.match(line)
        if m_lbl:
            flush()
            cur_label = m_lbl.group(1).strip()
            lines_since_sep = 0
            pending_sel = None
            jumpc_targets = {}
            continue
        m_bg = _IMGBACK_RE.match(line)
        if m_bg:
            flush()
            bid = m_bg.group(1).split(",")[0].strip()
            if bid in ev_map and ev_map[bid] in asset_map:
                aid = ev_map[bid]
                seg = ensure_seg(cur_label)
                if aid not in seg["seen_cgs"]:
                    seg["seen_cgs"].add(aid)
                    seg["raw_recs"].append({
                        "kind": "image",
                        "asset_id": aid,
                        "caption": str(asset_map[aid].get("caption") or aid),
                        "speaker": "",
                        "text": "",
                    })
                    lines_since_sep = 0
                prev_bg = bid
            else:
                if bid != prev_bg and lines_since_sep >= 4 and cur_label in seg_by_label:
                    seg = ensure_seg(cur_label)
                    seg["raw_recs"].append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = bid
            continue

        m_fc = _FLAGCON_RE.match(line)
        if m_fc and cur_label:
            fnum = int(m_fc.group(1))
            if 1 <= fnum <= 20:
                flags_by_label.setdefault(cur_label, {})[f"KEY{fnum:02d}"] = "=1"
            elif 31 <= fnum <= 56:
                flags_by_label.setdefault(cur_label, {})[f"d{fnum:02d}"] = "=1"

        m_sel = _SEL_RE.match(line)
        if m_sel and cur_label:
            parts = [p.strip() for p in m_sel.group(1).split(",")]
            if parts and parts[0].isdigit():
                cnt = int(parts[0])
                opts = [{"text": parts[1 + i], "cond": ""} for i in range(min(cnt, len(parts) - 1))]
                if not any(o["text"] in ("はい", "いいえ", "Yes.", "No.") for o in opts):
                    pending_sel = {"label": cur_label, "opts": opts, "targets": {}}
                    selects_by_label.setdefault(cur_label, []).append(pending_sel)

        m_slim = _SELLIM_RE.match(line)
        if m_slim and cur_label:
            parts = [p.strip() for p in m_slim.group(1).split(",")]
            if parts and parts[0].isdigit():
                cnt = int(parts[0])
                opts = []
                for i in range(cnt):
                    t_idx = 1 + 2 * i
                    c_idx = 2 + 2 * i
                    if c_idx < len(parts):
                        opts.append({"text": parts[t_idx], "cond": _rl_cond_to_expr(parts[c_idx])})
                pending_sel = {"label": cur_label, "opts": opts, "targets": {}}
                selects_by_label.setdefault(cur_label, []).append(pending_sel)

        m_jc = _JUMPC_RE.match(line)
        if m_jc and pending_sel is not None:
            idx = int(m_jc.group(1))
            tgt_lbl = m_jc.group(2).strip()
            resolved: tuple[str, str] = (stem, tgt_lbl)
            if tgt_lbl in label_jumpf:
                resolved = label_jumpf[tgt_lbl]
            elif tgt_lbl.endswith("／前"):
                resolved = (stem, tgt_lbl[:-2])
            pending_sel["targets"][idx] = resolved

        if line.startswith("#"):
            flush()
            continue

        line = INLINE.sub("", line)
        line = RUBY.sub("", line)
        line = line.replace("\u3000", " ").strip()
        if len(line) < 2:
            continue
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", line):
            continue
        if line.startswith("「"):
            flush()
            in_str = True
            body_s = line.strip("「」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            buf, buf_kind, buf_spk = [body_s], kind, spk
        elif in_str:
            closed = line.endswith("」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            if not buf:
                buf, buf_kind, buf_spk = [line.rstrip("」")], kind, spk
            else:
                buf.append(line.rstrip("」"))
            if closed:
                in_str = False
                flush()
        else:
            if buf and buf_kind == "narration":
                buf.append(line)
            else:
                flush()
                buf, buf_kind, buf_spk = [line], "narration", ""
    flush()

    # Keep only non-empty segments (matching struct_loop.json)
    out_segs = [s for s in segments if any(r.get("kind") in ("speech", "narration") for r in s["raw_recs"])]
    return out_segs, selects_by_label, flags_by_label


def _parse_chart_grid(pairs: list[tuple[str, str, dict]]) -> tuple[list[tuple[tuple[str, str], tuple[str, str], str]], dict[tuple[str, str], dict[str, str]]]:
    edges: list[tuple[tuple[str, str], tuple[str, str], str]] = []
    cell_meta: dict[tuple[str, str], dict[str, str]] = {}

    for pi in range(8):
        txt = pick(pairs, f"C{pi:02d}_01")
        if not txt:
            continue
        lines = [l.strip() for l in txt.replace("\r\n", "\n").split("\n") if l.strip()]
        rows = [l.split(",") for l in lines]
        for r in range(0, len(rows), 2):
            crow = rows[r]
            for c, cell in enumerate(crow):
                cell = cell.strip()
                if not cell or cell.startswith(("prev|", "next|")):
                    continue
                parts = cell.split("|")
                if len(parts) >= 5:
                    key = (parts[1], parts[2])
                    cell_meta[key] = {
                        "date": parts[0],
                        "labelref": parts[3],
                        "kind": parts[4],
                        "page": f"C{pi:02d}_01",
                    }
            if r + 2 >= len(rows):
                continue
            conns = rows[r + 1]
            nrow = rows[r + 2]
            for c, cell in enumerate(crow):
                cell = cell.strip()
                if not cell or cell.startswith(("prev|", "next|")):
                    continue
                parts = cell.split("|")
                if len(parts) < 5:
                    continue
                src = (parts[1], parts[2])
                ckind = parts[4]
                conn = conns[c].strip() if c < len(conns) else ""
                targets: list[str] = []
                if conn in ("1", "5"):
                    if c < len(nrow) and nrow[c].strip():
                        targets.append(nrow[c].strip())
                    if conn == "5":
                        cc = c + 1
                        while cc < len(conns):
                            ck = conns[cc].strip()
                            if ck in ("3", "4"):
                                if cc < len(nrow) and nrow[cc].strip():
                                    targets.append(nrow[cc].strip())
                                if ck == "3":
                                    break
                            elif ck == "2":
                                pass
                            else:
                                break
                            cc += 1
                for tgt in targets:
                    tp = tgt.split("|")
                    dst = (tp[2], tp[3]) if tp[0] == "next" else (tp[1], tp[2])
                    edges.append((src, dst, ckind))

    return edges, cell_meta


def build_graph(src_path: Path, manifest_path: Path) -> dict[str, Any]:
    if not src_path.is_file():
        raise SystemExit(f"Missing resources.assets: {src_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    asset_map = {a["asset_id"]: a for a in (manifest.get("assets") or [])}

    pairs = dump(str(src_path))
    ev_map, _ = _parse_bg_map(pairs)
    grid_edges, cell_meta = _parse_chart_grid(pairs)

    all_stems = [s for s, _ in CHAPTERS] + EXTRA
    all_segs: list[dict[str, Any]] = []
    all_selects: dict[tuple[str, str], list[dict[str, Any]]] = {}
    all_flags: dict[tuple[str, str], dict[str, str]] = {}

    for stem in all_stems:
        txt = pick(pairs, stem)
        if not txt:
            continue
        segs, sels, flgs = _parse_stem_segments(stem, txt, ev_map, asset_map)
        all_segs.extend(segs)
        for lbl, slist in sels.items():
            all_selects[(stem, lbl)] = slist
        for lbl, fdict in flgs.items():
            all_flags[(stem, lbl)] = fdict

    # Assign node IDs and metadata
    key_to_nid: dict[tuple[str, str], str] = {}
    nodes: dict[str, dict[str, Any]] = {}

    # Track day changes per chapter to emit clean L1 headings
    last_chap_day: dict[str, str] = {}
    day_counter: dict[str, int] = {}

    for idx, seg in enumerate(all_segs, 1):
        stem = seg["stem"]
        lbl = seg["label"]
        nid = f"rl_{idx:03d}"
        key_to_nid[(stem, lbl)] = nid

        meta = cell_meta.get((stem, lbl), {})
        ckind = meta.get("kind", "normal")
        lref = meta.get("labelref", "-1")
        date = meta.get("date", "")

        ntype = "scene"
        if (stem, lbl) == ("scenario07_last", "ＥＤ表示完了"):
            ntype = "end_true"
        elif stem in EXTRA:
            ntype = "end_good"
        elif ckind == "end":
            if re.fullmatch(r"K\d+", lref):
                ntype = "end_good"
            else:
                ntype = "end_bad"

        # L1 heading titles for chapter/day starts (compatible with _extract_event_heading)
        title = lbl
        if idx == 1:
            title = f"序章　{lbl}"
        elif stem in EXTRA:
            ex_idx = EXTRA.index(stem) + 1
            title = f"第{ex_idx}话　外伝・{lbl}"
        elif date and last_chap_day.get(stem) != date:
            last_chap_day[stem] = date
            day_counter[stem] = day_counter.get(stem, 0) + 1
            d_idx = day_counter[stem]
            title = f"第{d_idx}日　{date}　{lbl}"

        recs = _sanitize_records(seg["raw_recs"])
        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Build edges
    edges: list[dict[str, Any]] = []
    seen_edge_keys: set[tuple[str, str, str]] = set()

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
        ekey = (src, dst, choice_text or condition or edge_type)
        if ekey in seen_edge_keys:
            return
        seen_edge_keys.add(ekey)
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

    # 1. Tutorial DAG (scenario01_start: rl_001..rl_010 -> ふりだし)
    tut_labels = [
        "最初期オートセーブ", "このゲームは", "大きい機能", "小さい機能",
        "基本機能説明の途中", "シェアについて", "ＯＮにした", "ＯＦＦにした",
        "ネタバレについて", "チュートリアルラスト",
    ]
    t_nid = lambda l: key_to_nid[("scenario01_start", l)]
    add_edge(t_nid("最初期オートセーブ"), t_nid("このゲームは"), edge_type="choice", choice_text="１．このゲームは？")
    add_edge(t_nid("最初期オートセーブ"), t_nid("大きい機能"), edge_type="choice", choice_text="２．独特な機能は？")
    add_edge(t_nid("最初期オートセーブ"), t_nid("小さい機能"), edge_type="choice", choice_text="３．その他の機能は？")
    add_edge(t_nid("最初期オートセーブ"), t_nid("シェアについて"), edge_type="choice", choice_text="４．動画やシェアについて")
    add_edge(t_nid("最初期オートセーブ"), t_nid("チュートリアルラスト"), edge_type="choice", choice_text="５．もう大丈夫（本編へＧＯ！）")
    add_edge(t_nid("このゲームは"), t_nid("チュートリアルラスト"))
    add_edge(t_nid("大きい機能"), t_nid("チュートリアルラスト"))
    add_edge(t_nid("小さい機能"), t_nid("基本機能説明の途中"))
    add_edge(t_nid("基本機能説明の途中"), t_nid("チュートリアルラスト"))
    add_edge(t_nid("シェアについて"), t_nid("ＯＮにした"), edge_type="choice", choice_text="お知らせ機能『ＯＮ』")
    add_edge(t_nid("シェアについて"), t_nid("ＯＦＦにした"), edge_type="choice", choice_text="お知らせ機能『ＯＦＦ』")
    add_edge(t_nid("ＯＮにした"), t_nid("ネタバレについて"))
    add_edge(t_nid("ＯＦＦにした"), t_nid("ネタバレについて"))
    add_edge(t_nid("ネタバレについて"), t_nid("チュートリアルラスト"))
    add_edge(t_nid("チュートリアルラスト"), t_nid("ふりだし"))

    # 2. Grid edges from C00_01..C07_01
    grid_out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for src_k, dst_k, _ in grid_edges:
        if src_k in key_to_nid and dst_k in key_to_nid:
            grid_out.setdefault(src_k, []).append(dst_k)

    # Also handle scenario07_last: 来襲 -> ＥＤ表示完了
    if ("scenario07_last", "来襲") in key_to_nid and ("scenario07_last", "ＥＤ表示完了") in key_to_nid:
        grid_out.setdefault(("scenario07_last", "来襲"), []).append(("scenario07_last", "ＥＤ表示完了"))

    for src_k, dst_list in grid_out.items():
        src_nid = key_to_nid[src_k]
        sels = all_selects.get(src_k, [])
        if len(dst_list) > 1 and sels:
            sel = sels[-1]
            opts = sel["opts"]
            targets = sel["targets"]
            # Map option i -> dst_k
            matched_dsts: set[tuple[str, str]] = set()
            for oi, opt in enumerate(opts):
                tgt_k = targets.get(oi)
                if tgt_k not in key_to_nid:
                    # Fallback: match by positional order if targets empty (e.g. inline Jump in Ｑ．彼女の目的は)
                    if oi < len(dst_list):
                        tgt_k = dst_list[oi]
                    else:
                        tgt_k = dst_list[0]
                if tgt_k not in dst_list and tgt_k not in key_to_nid:
                    tgt_k = dst_list[0]
                matched_dsts.add(tgt_k)
                dst_nid = key_to_nid[tgt_k]
                eff = dict(all_flags.get(tgt_k, {}))
                dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                add_edge(
                    src_nid,
                    dst_nid,
                    edge_type="choice",
                    choice_text=opt["text"],
                    condition=opt["cond"],
                    effects=eff,
                    is_dead_end=dead,
                )
            # Ensure every grid dst_k is covered
            for dk in dst_list:
                if dk not in matched_dsts:
                    dst_nid = key_to_nid[dk]
                    eff = dict(all_flags.get(dk, {}))
                    dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                    add_edge(
                        src_nid,
                        dst_nid,
                        edge_type="choice",
                        choice_text=f"前往「{dk[1]}」",
                        effects=eff,
                        is_dead_end=dead,
                    )
        else:
            for dk in dst_list:
                dst_nid = key_to_nid[dk]
                eff = dict(all_flags.get(dk, {}))
                # If source itself has FlagCON (e.g. Ｑ．加護の対象１), attach to outgoing edge
                if src_k in all_flags and not all_flags[src_k].keys() <= eff.keys():
                    eff = {**all_flags[src_k], **eff}
                dead = 1 if nodes[dst_nid]["node_type"] == "end_bad" else 0
                if len(dst_list) > 1:
                    add_edge(src_nid, dst_nid, edge_type="choice", choice_text=dk[1], effects=eff, is_dead_end=dead)
                else:
                    add_edge(src_nid, dst_nid, edge_type="normal", effects=eff, is_dead_end=dead)

    # Check if any scenario02_victim "Ｑ．彼女の目的は" had 4 options going to 霞んだ異郷 and 5th to 涙と酒
    # Verify: in scenario02_victim, #SelectLimited didn't have #JumpC (it used inline #Jump), so positional fallback
    # above mapped 0->霞んだ異郷, 1..4->霞んだ異郷, missing 涙と酒! Fix explicitly from script:
    q_mokuteki = key_to_nid[("scenario02_victim", "Ｑ．彼女の目的は")]
    namida_nid = key_to_nid[("scenario07_last", "涙と酒")]
    kasumi_nid = key_to_nid[("scenario02_victim", "霞んだ異郷")]
    # Rebuild edges from q_mokuteki accurately
    edges = [e for e in edges if e["src_node"] != q_mokuteki]
    q_opts = all_selects[("scenario02_victim", "Ｑ．彼女の目的は")][0]["opts"]
    for oi, opt in enumerate(q_opts):
        dst_nid = namida_nid if oi == len(q_opts) - 1 else kasumi_nid
        edges.append({
            "src_node": q_mokuteki,
            "dst_node": dst_nid,
            "order_idx": len(edges),
            "edge_type": "choice",
            "choice_text": opt["text"],
            "condition": opt["cond"],
            "effects": {},
            "is_dead_end": 0,
        })

    for i, e in enumerate(edges):
        e["order_idx"] = i

    entry_node = t_nid("最初期オートセーブ")
    furidashi_nid = t_nid("ふりだし")
    extra_nids = [key_to_nid[(s, seg["label"])] for s in EXTRA for seg in all_segs if seg["stem"] == s]

    parts = [
        {"id": "part_01", "title": "序章　チュートリアル", "entry": entry_node, "stop_nodes": [furidashi_nid]},
        {"id": "part_02", "title": "第一輪廻　犠牲者・千枝実編", "entry": furidashi_nid, "stop_nodes": [key_to_nid[("scenario04_immigrate", "惨劇前夜に戻った")]]},
        {"id": "part_03", "title": "第二輪廻　移民・理佳子編", "entry": key_to_nid[("scenario04_immigrate", "惨劇前夜に戻った")], "stop_nodes": [key_to_nid[("scenario06_haru", "欠けるな")]]},
        {"id": "part_04", "title": "第三輪廻　春編", "entry": key_to_nid[("scenario06_haru", "欠けるな")], "stop_nodes": [key_to_nid[("scenario07_last", "魔窟脱出")]]},
        {"id": "part_05", "title": "第四輪廻　真相編（最終章）", "entry": key_to_nid[("scenario07_last", "魔窟脱出")], "stop_nodes": []},
        {"id": "part_06", "title": "外伝（暴露モード・番外篇）", "entry": extra_nids[0], "extra_entries": extra_nids[1:], "standalone": True, "stop_nodes": []},
    ]

    walkthrough_routes = [
        {
            "id": "route_loop1_chiemi",
            "part_title": "第一部　第一・二輪廻（チュートリアル・犠牲者〜千枝実編）",
            "divider_title": "■ 第一・二輪廻　犠牲者〜千枝実編",
            "entry": entry_node,
            "target_ends": [key_to_nid[("scenario03_chiemi", "瘴気")]],
        },
        {
            "id": "route_loop2_rikako",
            "part_title": "第二部　第三輪廻（移民〜理佳子編）",
            "divider_title": "■ 第三輪廻　移民〜理佳子編",
            "entry": furidashi_nid,
            "clear_effects": {"KEY04": "=1"},
            "target_ends": [key_to_nid[("scenario05_rikako", "結末")]],
        },
        {
            "id": "route_loop3_haru",
            "part_title": "第三部　第四輪廻（春編）",
            "divider_title": "■ 第四輪廻　春編",
            "entry": furidashi_nid,
            "clear_effects": {"KEY04": "=1", "KEY16": "=1"},
            "target_ends": [key_to_nid[("scenario06_haru", "最終警告")]],
        },
        {
            "id": "route_loop4_true",
            "part_title": "第四部　第五輪廻・真相編（True End）",
            "divider_title": "■ 第五輪廻　真相編（True End）",
            "entry": furidashi_nid,
            "clear_effects": {
                "KEY01": "=1", "KEY02": "=1", "KEY03": "=1", "KEY04": "=1",
                "KEY08": "=1", "KEY09": "=1", "KEY16": "=1", "KEY19": "=1", "KEY20": "=1",
            },
            "target_ends": [key_to_nid[("scenario07_last", "ＥＤ表示完了")]],
        },
        {
            "id": "route_extra",
            "part_title": "第五部　外伝（暴露モード・番外篇五編）",
            "divider_title": "■ 外伝　番外篇五編",
            "entry": extra_nids[0],
            "extra_entries": extra_nids[1:],
            "standalone": True,
        },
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
        "engine": "unity-textasset",
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": db_assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 030-Raging Loop StoryGraph into SQLite")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.src, args.manifest)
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
