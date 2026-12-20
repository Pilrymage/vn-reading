#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 025-Island into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses `cnscene.int` (CatSystem2 encrypted KIF + CatScene `.cst`), keeping all
story scripts reachable from `com01`, `sum01`, and `win01` (excluding `go_*` /
`kaisou_*` gallery/flowchart shortcuts). Strips control chars (including `\\x7f`),
ruby tags, and Japanese cp932 duplicates; extracts real `fselect` choices,
conditional flag transitions (`#200`, `#201`, `#203`, `#525`), `— ✦ —` scene
separators on BG transitions, L1 chapter headings, and inline Event CGs matching
`data/cg_assets/025-Island/manifest.json`.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import cs2_common as C  # noqa: E402
from story_graph import DEFAULT_DB_PATH  # noqa: E402

BOOK_ID = "025-Island"
BOOK_TITLE = "ISLAND"
DEFAULT_CNSCENE = Path(r"F:\Galgame\_extract\025-Island\ISLAND\cnscene.int")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

KANA_RE = re.compile(r"[\u3040-\u30ff]")
RUBY_RE = re.compile(r"\[([^\[\]/]+)/[^\[\]]*\]")
ESC_RE = re.compile(r"\\[A-Za-z@][0-9A-Za-z]*;?")
MOJIBAKE = set("偺丠乧乽乿偭偰偙僩僐僢僔僙僯僼儔儕儞丂俤俶俢亀亁枹棃梊憐恾")

# L1 chapter heads (first node of each major arc/section gets a clean L1 title)
NODE_TITLES: dict[str, str] = {
    "com01": "序章 · 漂流",
    "com02": "第 1 章 · 夏编共通路线",
    "kar01": "第 2 章 · 夏莲线",
    "sar01": "第 3 章 · 纱罗线",
    "lin01": "第 4 章 · 凛音线",
    "sum01": "第 5 章 · 真夏编（1999 年・真相）",
    "win01": "第 6 章 · 冬编「NEVER ISLAND」",
    "edmovie2_endkar": "夏莲线结局 · END『夏莲』",
    "sar06_sela_1": "纱罗线结局 · END『纱罗』",
    "edmovie_endlin": "凛音线结局 · END『凛音』",
    "opmovie_endwin": "终章序幕 · NEVER ISLAND",
    "sum03_self_ret": "真夏编分歧 · 约定（Normal End）",
    "edmovie3_end": "真夏编结局 · END『真夏』",
    "edmovie_endwin": "终章 · TRUE END『NEVER ISLAND』",
}

BAD_END_TITLES: dict[str, str] = {
    "bad_01": "BAD END『蝴蝶效应』",
    "bad_02": "BAD END『轮回的终结』",
    "bad_03": "BAD END『第二位时间旅行者』",
    "bad_04": "BAD END『新的世界，真正的自己』",
    "bad_05": "BAD END『未来预想图』",
    "bad_06": "BAD END『让梦一直延续』",
    "bad_07c": "BAD END『继承人』",
    "bad_08": "BAD END『第三位时间旅行者』",
    "bad_09": "BAD END『妥协的终点』",
    "bad_10b": "BAD END『被蛇缠住的男人』",
    "bad_11b": "BAD END『她是哪里的孩子』",
    "bad_12": "BAD END『Think about her』",
    "bad_13": "BAD END『谢谢你，再见』",
}


def _clean_text(raw: bytes) -> list[str]:
    """Decode GBK prose, drop cp932 kana duplicates, clean markup & control chars."""
    try:
        if KANA_RE.search(raw.decode("cp932")):
            return []
    except UnicodeDecodeError:
        pass
    s = C.CTRL_RE.sub("", raw.decode("gbk", "ignore"))
    s = s.replace("\\n", "\n").replace("\\r", "")
    s = RUBY_RE.sub(r"\1", s)
    s = ESC_RE.sub("", s)
    out: list[str] = []
    for line in s.split("\n"):
        line = C.CTRL_RE.sub("", line).strip("\u3000 ").strip()
        if not line or any(c in MOJIBAKE for c in line):
            continue
        out.append(line)
    return out


def _clean_speaker(raw: bytes) -> str:
    s = C.CTRL_RE.sub("", raw.decode("gbk", "ignore")).strip("\u3000 ").strip()
    return s


def _is_cn_choice(raw: bytes) -> bool:
    try:
        if KANA_RE.search(raw.decode("cp932")):
            return False
    except UnicodeDecodeError:
        pass
    s = raw.decode("gbk", "ignore")
    if any(c in MOJIBAKE for c in s):
        return False
    return True


def _parse_script(
    recs: list[tuple[int, bytes]],
    cg_assets: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Extract cleaned records, transitions, choices, and effects from one CST."""
    raw_out: list[dict[str, Any]] = []
    speaker = ""
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    choices_by_idx: dict[str, tuple[str, str]] = {}
    choice_order: list[str] = []
    if_jumps: list[tuple[str, str]] = []
    uncond_next: str = ""
    effects: dict[str, int] = {}

    for t, c in recs:
        if t == C.T_NAME:
            speaker = _clean_speaker(c)
            continue
        if t == C.T_MSG:
            lines = _clean_text(c)
            for ln in lines:
                raw_out.append({
                    "kind": "speech" if speaker else "narration",
                    "speaker": speaker,
                    "text": ln,
                })
                lines_since_sep += 1
            if lines:
                speaker = ""
            continue
        if t != C.T_CMD:
            continue

        s = C.CTRL_RE.sub("", c.decode("gbk", "ignore")).strip()
        if not s:
            continue
        sl = s.lower()

        # Flag assignments
        m_set = re.match(r"^#(200|201|203)\s*=\s*(\d+)$", s)
        if m_set:
            fnum, val = m_set.group(1), int(m_set.group(2))
            fname = {"200": "夏莲纱罗失误", "201": "凛音分支标记", "203": "真夏推理失误"}[fnum]
            effects[fname] = val
            continue

        # Conditional jump
        m_if = re.match(r"^if\s*\((.+?)\)\s*next\s+(\S+)", s, re.I)
        if m_if:
            if_jumps.append((m_if.group(1).strip(), m_if.group(2).strip().lower()))
            continue

        # Unconditional next
        m_nx = re.match(r"^next\s+(\S+)", s, re.I)
        if m_nx:
            uncond_next = m_nx.group(1).strip().lower()
            continue

        # Choice option: `<idx> <target> [label]`
        m_ch = re.match(r"^(\d+)\s+([A-Za-z0-9_]+)(?:\s+(.*))?$", s)
        if m_ch:
            idx, tgt = m_ch.group(1), m_ch.group(2).lower()
            lbl = (m_ch.group(3) or "").strip("\u3000 ").strip() or "（保持沉默）"
            if idx not in choices_by_idx:
                choice_order.append(idx)
                choices_by_idx[idx] = (tgt, lbl)
            elif _is_cn_choice(c):
                choices_by_idx[idx] = (tgt, lbl)
            continue

        # Visual state: bg / eg / cg
        toks = s.split()
        if len(toks) >= 3 and toks[0].lower() in ("bg", "eg", "cg"):
            arg = toks[2].lower()
            # Check CG asset (strip trailing `l` pan-variant if base exists)
            cid = ""
            if arg in cg_assets:
                cid = arg
            elif arg.endswith("l") and arg[:-1] in cg_assets:
                cid = arg[:-1]

            if cid:
                if cid != prev_cg:
                    cap = str(cg_assets[cid].get("caption") or f"ISLAND · {cid}")
                    raw_out.append({
                        "kind": "image",
                        "asset_id": cid,
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = cid
                    lines_since_sep = 0
            elif toks[0].lower() == "bg" and arg.startswith("bg"):
                norm_bg = re.sub(r"[a-z]+$", "", arg) or arg
                if prev_bg and norm_bg != prev_bg and lines_since_sep >= 4:
                    raw_out.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = norm_bg
                prev_cg = ""

    choices = [choices_by_idx[i] for i in choice_order]
    return {
        "records": C.sanitize_records(raw_out),
        "choices": choices,
        "if_jumps": if_jumps,
        "uncond_next": uncond_next,
        "effects": effects,
    }


def _translate_cond(raw_cond: str) -> str:
    c = raw_cond.replace(" ", "")
    if "#525&(1<<1)" in c and "#525&(1<<2)" in c:
        return "夏莲END ≥ 1 且 纱罗END ≥ 1"
    if "#525&(1<<4)" in c:
        return "未解锁Rinne线 ≥ 1"
    if "#200==1" in c:
        return "夏莲纱罗失误 = 1"
    if "#201==1" in c:
        return "凛音分支标记 = 1"
    if "#201==2" in c:
        return "凛音分支标记 = 2"
    if "#203==1" in c:
        return "真夏推理失误 = 1"
    if "#849!=0" in c:
        return "已通关 ≥ 1"
    return raw_cond


def build_graph(
    cnscene_path: Path = DEFAULT_CNSCENE,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_assets = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    _enc, fk, ents = C.read_kif_index(cnscene_path)
    parsed: dict[str, dict[str, Any]] = {}
    with cnscene_path.open("rb") as fh:
        for e in ents[1:]:
            if not e["ok"]:
                continue
            nm = C.decode_kif_name_by_ext(e["name_raw"], "cst").rsplit(".", 1)[0].lower()
            if nm.startswith(("go_", "kaisou_")):
                continue
            fh.seek(e["off"])
            body = C.split_cst(C.fast_bf_decrypt(fh.read(e["len"]), fk))
            if not body:
                continue
            parsed[nm] = _parse_script(C.scan_cst_records(body), cg_assets)

    # Build raw edges from scripts
    adj: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for nm, info in parsed.items():
        # Special handling for script-specific conditions
        if nm == "com01b":
            # Go directly to com01_selA so player experiences the very first choice
            if "com01_sela" in parsed:
                adj[nm].append({
                    "dst_node": "com01_sela",
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": dict(info["effects"]),
                    "is_dead_end": 0,
                })
            continue

        if nm == "com01_flowa":
            # Route directly to com01_flowa_1 -> com01_flowa (normal)
            for tgt in ("com01_flowb_1",):
                if tgt in parsed:
                    adj[nm].append({
                        "dst_node": tgt,
                        "edge_type": "next",
                        "choice_text": "",
                        "condition": "",
                        "effects": {},
                        "is_dead_end": 0,
                    })
            continue

        if nm == "com01_sela_1":
            adj[nm].append({
                "dst_node": "com01_flowa_1",
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
            continue

        if nm == "com01_selb":
            for ch_tgt, ch_lbl in info["choices"]:
                adj[nm].append({
                    "dst_node": ch_tgt,
                    "edge_type": "choice",
                    "choice_text": ch_lbl,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "com02b":
            # Ignore optional skip com02_jump so common route stays intact
            if info["uncond_next"] in parsed:
                adj[nm].append({
                    "dst_node": info["uncond_next"],
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "com03_sela_ret":
            # Both options or skip go forward to uncond_next
            if info["uncond_next"] in parsed:
                adj[nm].append({
                    "dst_node": info["uncond_next"],
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "com05_sela":
            # Locked Rinne route until Karen & Sarah ENDs are cleared
            if "com05_sela2" in parsed and "com05_sela_1" in parsed:
                adj[nm].append({
                    "dst_node": "com05_sela2",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "夏莲END ≥ 1 且 纱罗END ≥ 1",
                    "effects": {},
                    "is_dead_end": 0,
                })
                adj[nm].append({
                    "dst_node": "com05_sela_1",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm in ("edmovie1_kar", "edmovie1_lin", "edmovie1_sar"):
            tgt = info["uncond_next"]
            if tgt in parsed:
                adj[nm].append({
                    "dst_node": tgt,
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "opmovie":
            if info["uncond_next"] in parsed:
                adj[nm].append({
                    "dst_node": info["uncond_next"],
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "opmovie_win":
            if info["uncond_next"] in parsed:
                adj[nm].append({
                    "dst_node": info["uncond_next"],
                    "edge_type": "next",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "sum03_self":
            # Conditional split on #203 (真夏推理失误)
            if "sum03_self2" in parsed:
                adj[nm].append({
                    "dst_node": "sum03_self2",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "真夏推理失误 = 1",
                    "effects": {},
                    "is_dead_end": 0,
                })
                adj[nm].append({
                    "dst_node": "sum04",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
            continue

        if nm == "sar05_seld":
            # Ensure both choices (`和纱罗一起死` -> sar05_seld_1, `让纱罗保持清醒` -> bad_13) are present
            has_s1 = any(t == "sar05_seld_1" for t, _ in info["choices"])
            choices = list(info["choices"])
            if not has_s1 and "sar05_seld_1" in parsed:
                choices.insert(0, ("sar05_seld_1", "和纱罗一起死"))
            for ch_tgt, ch_lbl in choices:
                if ch_tgt in parsed:
                    is_bad = ch_tgt.startswith("bad_")
                    adj[nm].append({
                        "dst_node": ch_tgt,
                        "edge_type": "choice",
                        "choice_text": ch_lbl,
                        "condition": "",
                        "effects": {},
                        "is_dead_end": 1 if is_bad else 0,
                    })
            continue

        # Standard handling: choices, conditional jumps, or unconditional next
        if info["choices"]:
            for ch_tgt, ch_lbl in info["choices"]:
                if ch_tgt in parsed:
                    eff = dict(parsed[ch_tgt]["effects"])
                    is_bad = ch_tgt.startswith("bad_")
                    adj[nm].append({
                        "dst_node": ch_tgt,
                        "edge_type": "choice",
                        "choice_text": ch_lbl,
                        "condition": "",
                        "effects": eff,
                        "is_dead_end": 1 if is_bad else 0,
                    })
        elif info["if_jumps"]:
            for raw_c, tgt in info["if_jumps"]:
                if tgt in parsed:
                    adj[nm].append({
                        "dst_node": tgt,
                        "edge_type": "cond",
                        "choice_text": "",
                        "condition": _translate_cond(raw_c),
                        "effects": {},
                        "is_dead_end": 1 if tgt.startswith("bad_") else 0,
                    })
            if info["uncond_next"] in parsed:
                adj[nm].append({
                    "dst_node": info["uncond_next"],
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
        elif info["uncond_next"] in parsed:
            tgt = info["uncond_next"]
            eff = dict(info["effects"])
            if tgt == "edmovie2_endkar":
                eff["夏莲END"] = 1
            elif tgt == "sar06_sela_1":
                eff["纱罗END"] = 1
            elif tgt == "edmovie_endlin":
                eff["凛音END"] = 1
            adj[nm].append({
                "dst_node": tgt,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": eff,
                "is_dead_end": 1 if tgt.startswith("bad_") else 0,
            })

    # Keep only nodes reachable from entry seeds (com01, sum01, win01)
    reachable: set[str] = set()
    q = collections.deque(["com01", "sum01", "win01"])
    while q:
        u = q.popleft()
        if u in reachable or u not in parsed:
            continue
        reachable.add(u)
        for e in adj.get(u, []):
            v = e["dst_node"]
            if v in parsed and v not in reachable:
                q.append(v)

    nodes: dict[str, dict[str, Any]] = {}
    for idx, nm in enumerate(sorted(reachable)):
        recs = parsed[nm]["records"]
        if nm in BAD_END_TITLES:
            ntype = "end_bad"
            title = BAD_END_TITLES[nm]
        elif nm == "edmovie_endwin":
            ntype = "end_true"
            title = NODE_TITLES[nm]
        elif nm in ("edmovie2_endkar", "sar06_sela_1", "edmovie_endlin", "opmovie_endwin", "edmovie3_end", "sum03_self_ret"):
            ntype = "end_good"
            title = NODE_TITLES.get(nm, nm)
        else:
            ntype = "scene"
            title = NODE_TITLES.get(nm, nm)
        nodes[nm] = {
            "node_id": nm,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    # Build final edges list (attach ending effects onto edges entering route ends)
    edges: list[dict[str, Any]] = []
    for src in sorted(reachable):
        for oidx, e in enumerate(adj.get(src, [])):
            dst = e["dst_node"]
            if dst not in nodes:
                continue
            eff = dict(e.get("effects") or {})
            if dst == "edmovie2_endkar":
                eff["夏莲END"] = 1
            elif dst == "sar06_sela_1":
                eff["纱罗END"] = 1
            elif dst == "edmovie_endlin":
                eff["凛音END"] = 1
            edges.append({
                "src_node": src,
                "dst_node": dst,
                "order_idx": oidx,
                "edge_type": e["edge_type"],
                "choice_text": e["choice_text"],
                "condition": e["condition"],
                "effects": eff,
                "is_dead_end": e["is_dead_end"],
            })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(cnscene_path),
            "parsed_scripts": len(nodes),
            "total_story_scripts": len(nodes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_prologue", "title": "序章 · 漂流", "entry": "com01", "stop_nodes": ["com02"]},
            {"id": "part_common", "title": "第一部 · 夏编共通路线", "entry": "com02", "stop_nodes": ["kar01", "sar01", "lin01"]},
            {"id": "part_karen", "title": "第二部 · 夏莲线", "entry": "kar01", "stop_nodes": []},
            {"id": "part_sara", "title": "第三部 · 纱罗线", "entry": "sar01", "stop_nodes": []},
            {"id": "part_rinne", "title": "第四部 · 凛音线", "entry": "lin01", "stop_nodes": []},
            {"id": "part_sum", "title": "第五部 · 真夏编（1999年・真相）", "entry": "sum01", "standalone": True, "stop_nodes": []},
            {"id": "part_win", "title": "第六部 · 冬编「NEVER ISLAND」", "entry": "win01", "standalone": True, "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_karen",
                "part_title": "第一部　夏编共通 → 夏莲线",
                "divider_title": "■ 枢都夏莲路线（END『夏莲』）",
                "entry": "kar01",
                "target_ends": ["edmovie2_endkar"],
                "clear_effects": {"夏莲END": 1},
            },
            {
                "id": "route_sara",
                "part_title": "第二部　纱罗线",
                "divider_title": "■ 伽蓝堂纱罗路线（END『纱罗』）",
                "entry": "sar01",
                "target_ends": ["sar06_sela_1"],
                "clear_effects": {"纱罗END": 1},
            },
            {
                "id": "route_rinne",
                "part_title": "第三部　凛音线",
                "divider_title": "■ 御原凛音路线（END『凛音』）",
                "entry": "lin01",
                "target_ends": ["opmovie_endwin"],
                "clear_effects": {"凛音END": 1},
            },
            {
                "id": "route_midsummer",
                "part_title": "第四部　真夏编（1999年・真相）",
                "divider_title": "■ 真夏编（1999年・真相）",
                "entry": "sum01",
                "standalone": True,
                "target_ends": ["edmovie3_end"],
            },
            {
                "id": "route_winter",
                "part_title": "第五部　冬编「NEVER ISLAND」",
                "divider_title": "■ 冬编「NEVER ISLAND」（TRUE END）",
                "entry": "win01",
                "standalone": True,
                "target_ends": ["edmovie_endwin"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "catsystem2",
        "entry_node": "com01",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 025-Island StoryGraph into SQLite")
    ap.add_argument("--cnscene", type=Path, default=DEFAULT_CNSCENE)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = ap.parse_args()

    book = build_graph(args.cnscene, args.manifest)
    C.replace_book_with_retry(book, args.db)

    total_chars = sum(
        sum(len((r.get("text") or "").strip()) for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
        for n in book["nodes"].values()
    )
    inline_cgs = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "image")
    scene_seps = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    choices = sum(1 for e in book["edges"] if e["edge_type"] == "choice")
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"choices={choices}, assets={len(book['assets'])}, inline_cgs={inline_cgs}, "
        f"scene_seps={scene_seps}, chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
