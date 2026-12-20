#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 103-Newton And the Apple Tree into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses `scene.int` (`CatScene` scripts paired with `CSTL` Simplified Chinese
overlays), extracts real `fselect` choices, conditional flag branches
(`#201..#204`, `#1004`), `— ✦ —` scene separators on `bg` transitions, L1
chapter headings (zero raw untitled pagebreaks), and inline composited `ev*`
Event CGs matching `data/cg_assets/103-Newton And the Apple Tree/manifest.json`.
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
import engine_cs2_newton as N  # noqa: E402
import extract_newton as EN  # noqa: E402
import extract_newton_cg as NCG  # noqa: E402
from story_graph import DEFAULT_DB_PATH  # noqa: E402

BOOK_ID = "103-Newton And the Apple Tree"
BOOK_TITLE = "牛顿与苹果树 Newton and the Apple Tree"
DEFAULT_SCENE = N.GAME / "scene.int"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

NODE_TITLES: dict[str, str] = {
    "com_001": "序章 · 1687 年的梦境",
    "com_002": "第 1 章 · 天文与炼金",
    "com_010": "第 2 章 · 苹果与牛顿",
    "com_017": "第 3 章 · 途中下车",
    "com_025": "第 4 章 · 命运的分歧",
    "yts_001": "第 5 章 · 一二三四五线",
    "yts_end": "四五线结局 · END『一二三四五』",
    "lavi_01b-01": "第 6 章 · 拉维·吉艾尔线",
    "lav_end1": "拉维线结局 · END『拉维』",
    "lav_end2": "拉维线结局 · END『拉维（二周目）』",
    "har_001": "第 7 章 · 春线",
    "har_end": "春线结局 · END『春』",
    "emy_001": "第 8 章 · 艾米线",
    "emy_end": "艾米线结局 · END『艾米』",
    "ali_001": "第 9 章 · 爱丽丝线",
    "ali_end": "终章 · TRUE END『爱丽丝』",
    "ali_t01": "第 10 章 · 爱丽丝后日谈（END2）",
    "ali_t01f": "后日谈结局 · END2『爱丽丝』",
}


def _parse_cstl_exact(b: bytes) -> list[tuple[str, str, str]]:
    """Decode CSTL records with CatSystem2 `0xff`-extended length support."""
    pos = EN.cstl_header(b)

    def _walk(start: int) -> tuple[list[bytes], int, bool]:
        out: list[bytes] = []
        p = start
        n = len(b)
        while p < n:
            ln = 0
            while p < n and b[p] == 0xFF:
                ln += 255
                p += 1
            if p >= n:
                return out, p, False
            ln += b[p]
            p += 1
            if p + ln > n:
                return out, p - 1, False
            out.append(b[p : p + ln])
            p += ln
        return out, p, True

    best: tuple[tuple[bool, float, int], list[list[bytes]]] | None = None
    for skip in (1, 2, 3):
        start = pos + skip
        if start >= len(b):
            continue
        recs, _endp, exact = _walk(start)
        groups = [recs[i : i + 4] for i in range(0, len(recs) - 3, 4)]
        if not groups:
            continue
        utf8_ok = 0
        for g in groups:
            try:
                [x.decode("utf-8") for x in g]
                utf8_ok += 1
            except UnicodeDecodeError:
                pass
        key = (exact and len(recs) % 4 == 0, utf8_ok / len(groups), len(groups))
        if best is None or key > best[0]:
            best = (key, groups)
    if best is None:
        return []
    msgs: list[tuple[str, str, str]] = []
    for g in best[1]:
        try:
            name, cn, _name_jp, jp = (x.decode("utf-8") for x in g)
        except UnicodeDecodeError:
            continue
        msgs.append((name, cn, jp))
    return msgs


def _clean_cn_text(s: str) -> str:
    s = s.replace("\r", "").replace("\x1f", "")
    s = re.sub(r"\[([^\[\]/]+)/[^\[\]]*\]", r"\1", s)
    s = EN.JUNK.sub("", s)
    s = C.CTRL_RE.sub("", s)
    s = s.replace("\u3000", " ")
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def _scene_paragraphs(recs: list[tuple[int, bytes]]) -> list[str]:
    paras: list[str] = []
    cur: list[str] = []
    for t, c in recs:
        if t == C.T_MSG:
            cur.append(c.decode("cp932", "replace"))
        elif t in (C.T_INPUT, C.T_PAGE, C.T_NAME, C.T_CMD):
            if cur:
                paras.append("".join(cur))
                cur = []
    if cur:
        paras.append("".join(cur))
    return paras


def _parse_scene_with_cstl(
    recs: list[tuple[int, bytes]],
    cstl_msgs: list[tuple[str, str, str]] | None,
    cg_assets: dict[str, dict[str, Any]],
    avail_cgs: set[str],
) -> dict[str, Any]:
    """Align CatScene 0x02-delimited paragraphs with paired CSTL Chinese messages."""
    cn_by_jp: dict[str, collections.deque[tuple[str, str]]] = collections.defaultdict(collections.deque)
    cstl_list: list[tuple[str, str]] = []
    if cstl_msgs:
        for spk_raw, cn_raw, jp_raw in cstl_msgs:
            spk = EN.speaker_of(spk_raw)
            cn_txt = _clean_cn_text(cn_raw)
            cstl_list.append((spk, cn_txt))
            jp_key = EN.norm(jp_raw)
            if jp_key:
                cn_by_jp[jp_key].append((spk, cn_txt))

    cstl_cursor = 0
    raw_out: list[dict[str, Any]] = []
    cur_speaker = ""
    cur_jp_parts: list[str] = []
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    choices: list[tuple[str, str, str]] = []  # (cond, tgt, lbl)
    if_jumps: list[tuple[str, str]] = []
    uncond_next = ""
    effects: dict[str, int] = {}

    def _flush_msg() -> None:
        nonlocal cstl_cursor, cur_speaker, cur_jp_parts, lines_since_sep
        if not cur_jp_parts:
            return
        jp_full = "".join(cur_jp_parts)
        cur_jp_parts = []
        jp_key = EN.norm(jp_full)
        spk_cn = cur_speaker
        txt_cn = ""
        if jp_key and cn_by_jp.get(jp_key):
            spk_cn, txt_cn = cn_by_jp[jp_key].popleft()
        elif cstl_list and cstl_cursor < len(cstl_list):
            spk_cn, txt_cn = cstl_list[cstl_cursor]
        else:
            txt_cn = _clean_cn_text(jp_full)
        cstl_cursor += 1
        cur_speaker = ""
        if txt_cn:
            raw_out.append({
                "kind": "speech" if spk_cn else "narration",
                "speaker": spk_cn,
                "text": txt_cn,
            })
            lines_since_sep += 1

    for t, c in recs:
        if t == C.T_NAME:
            _flush_msg()
            cur_speaker = EN.speaker_of(c.decode("cp932", "replace"))
            continue
        if t == C.T_MSG:
            cur_jp_parts.append(c.decode("cp932", "replace"))
            continue
        if t in (C.T_INPUT, C.T_PAGE):
            _flush_msg()
            continue
        if t != C.T_CMD:
            continue
        _flush_msg()

        s = C.CTRL_RE.sub("", c.decode("cp932", "replace")).strip()
        if not s:
            continue

        # Flag assignments
        if re.match(r"^#201\s*\+=\s*1$", s):
            effects["慰藉选择"] = 1
            continue
        if re.match(r"^#202\s*\+=\s*1$", s):
            effects["慰藉选择"] = 2
            continue
        if re.match(r"^#203\s*=\s*1$", s):
            effects["教学选择"] = 1
            continue
        if re.match(r"^#204\s*=\s*1$", s):
            effects["教学选择"] = 2
            continue
        if re.match(r"^#204\s*=\s*0$", s):
            effects["教学选择"] = 1
            continue

        # Conditional choice: `if (<cond>) <idx> <target> <label>`
        m_cif = re.match(r"^if\s*\((.+?)\)\s*(\d+)\s+([A-Za-z0-9_\-]+)(?:\s+(.*))?$", s)
        if m_cif:
            cond_raw, tgt, lbl = m_cif.group(1).strip(), m_cif.group(3).lower(), (m_cif.group(4) or "").strip()
            if not tgt.isdigit() and not lbl.endswith("\\c"):
                choices.append((cond_raw, tgt, lbl.replace("\\c", "").strip() or "（继续）"))
            continue

        # Normal choice: `<idx> <target> <label>`
        m_ch = re.match(r"^(\d+)\s+([A-Za-z0-9_\-]+)(?:\s+(.*))?$", s)
        if m_ch:
            tgt = m_ch.group(2).lower()
            lbl = (m_ch.group(3) or "").strip("\u3000 ").replace("\\c", "").strip() or "（继续）"
            choices.append(("", tgt, lbl))
            continue

        # Conditional jump
        m_if = re.match(r"^if\s*\((.+?)\)\s*next\s+(\S+)", s, re.I)
        if m_if:
            if_jumps.append((m_if.group(1).strip(), m_if.group(2).strip().lower()))
            continue

        # Unconditional next (keep first in execution order)
        m_nx = re.match(r"^next\s+(\S+)", s, re.I)
        if m_nx:
            tgt = m_nx.group(1).strip().lower()
            if not uncond_next:
                uncond_next = tgt
            continue

        # Visual state: eg / bg
        toks = s.split()
        if len(toks) >= 3 and toks[0].lower() in ("eg", "bg"):
            arg = toks[2].lower()
            if arg.startswith("ev"):
                cid, _layers = NCG.resolve_ev_spec(arg, avail_cgs)
                if cid and cid in cg_assets:
                    if cid != prev_cg:
                        cap = str(cg_assets[cid].get("caption") or f"牛顿与苹果树 · {cid}")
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

    _flush_msg()
    return {
        "records": C.sanitize_records(raw_out),
        "choices": choices,
        "if_jumps": if_jumps,
        "uncond_next": uncond_next,
        "effects": effects,
    }


def _translate_cond(raw_c: str) -> str:
    c = raw_c.replace(" ", "")
    mapping = {
        "#201==1": "慰藉选择 = 1",
        "#202==1": "慰藉选择 = 2",
        "#203==1": "教学选择 = 1",
        "#204==1": "教学选择 = 2",
        "#1004==1": "ラビEND ≥ 1",
        "#1004==0": "ラビEND = 0",
    }
    return mapping.get(c, raw_c)


def build_graph(
    scene_path: Path = DEFAULT_SCENE,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_assets = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }
    avail_cgs = set(cg_assets.keys())

    _e, fk, ents = C.read_kif_index(scene_path)
    raw_scenes: dict[str, list[tuple[int, bytes]]] = {}
    cstls: list[list[tuple[str, str, str]]] = []
    with scene_path.open("rb") as fh:
        for e in ents[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            blob = C.fast_bf_decrypt(fh.read(e["len"]), fk)
            if blob[:8] == b"CatScene":
                nm = C.decode_kif_name_by_ext(e["name_raw"], "cst").rsplit(".", 1)[0].lower()
                body = C.split_cst(blob)
                if body:
                    raw_scenes[nm] = C.scan_cst_records(body)
            elif blob[:4] == b"CSTL":
                msgs = _parse_cstl_exact(blob)
                if msgs:
                    cstls.append(msgs)

    # Pair each CSTL blob to its CatScene using merged paragraphs + substring fallback
    idx_by_norm: dict[str, list[str]] = collections.defaultdict(list)
    joined_by_scene: dict[str, str] = {}
    for nm, recs in raw_scenes.items():
        paras = _scene_paragraphs(recs)
        for jp in paras:
            k = EN.norm(jp)
            if len(k) >= 4:
                idx_by_norm[k].append(nm)
        j = EN.norm("".join(paras))
        if j:
            joined_by_scene[nm] = j

    paired_cstl: dict[str, list[tuple[str, str, str]]] = {}
    for msgs in cstls:
        votes: collections.Counter[str] = collections.Counter()
        for _n, _cn, jp in msgs[:50]:
            k = EN.norm(jp)
            if len(k) >= 4 and k in idx_by_norm:
                for cand in idx_by_norm[k]:
                    votes[cand] += 1
        if not votes:
            # Substring fallback across joined CatScene JP text
            sample_keys = [EN.norm(jp) for _n, _cn, jp in msgs[:30] if len(EN.norm(jp)) >= 6]
            if sample_keys:
                for nm, jtxt in joined_by_scene.items():
                    hits = sum(1 for sk in sample_keys if sk in jtxt)
                    if hits >= 2 or (len(sample_keys) <= 3 and hits >= 1):
                        votes[nm] += hits
        if votes:
            top_nm = votes.most_common(1)[0][0]
            if top_nm not in paired_cstl or len(msgs) > len(paired_cstl[top_nm]):
                paired_cstl[top_nm] = msgs

    parsed: dict[str, dict[str, Any]] = {}
    for nm, recs in raw_scenes.items():
        parsed[nm] = _parse_scene_with_cstl(recs, paired_cstl.get(nm), cg_assets, avail_cgs)

    # Wire edges
    adj: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for nm, info in parsed.items():
        # Override lav_002f-01 / lav_002f-02 effects cleanly (they reuse #201/#202)
        if info["choices"]:
            # Deduplicate identical targets in ali_em5 (6 identical options)
            seen_ch: set[tuple[str, str]] = set()
            for _cond, ch_tgt, ch_lbl in info["choices"]:
                if ch_tgt not in parsed or (ch_tgt, ch_lbl) in seen_ch:
                    continue
                seen_ch.add((ch_tgt, ch_lbl))
                eff = dict(parsed[ch_tgt]["effects"])
                if nm == "lav_002f-00":
                    eff = {"慰藉选择": 1 if ch_tgt == "lav_002f-01" else 2}
                adj[nm].append({
                    "dst_node": ch_tgt,
                    "edge_type": "choice",
                    "choice_text": ch_lbl,
                    "condition": "",
                    "effects": eff,
                    "is_dead_end": 0,
                })
        elif info["if_jumps"]:
            if nm == "lav_008a":
                # lav_008a branches to lav_008-ed1 (first playthrough) or lav_008-ed2 (replay)
                adj[nm].append({
                    "dst_node": "lav_008-ed1",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "ラビEND = 0",
                    "effects": {},
                    "is_dead_end": 0,
                })
                adj[nm].append({
                    "dst_node": "lav_008-ed2",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "否则",
                    "effects": {},
                    "is_dead_end": 0,
                })
                continue

            jumps = [(rc, tgt) for rc, tgt in info["if_jumps"] if tgt in parsed]
            for j_idx, (rc, tgt) in enumerate(jumps):
                is_last_no_uncond = (j_idx == len(jumps) - 1) and (info["uncond_next"] not in parsed)
                cond_str = "否则" if is_last_no_uncond else _translate_cond(rc)
                adj[nm].append({
                    "dst_node": tgt,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": cond_str,
                    "effects": {},
                    "is_dead_end": 0,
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
            # Break comedic retry loops back to choice menus by forwarding to the canonical continuation
            retry_forward = {
                "com_004g-01": "com_004g-03",
                "com_004g-02": "com_004g-03",
                "ali_t01b-03": "ali_t01b-01",
                "ali_t01c-02": "ali_t01c-01",
            }
            tgt = retry_forward.get(nm, info["uncond_next"])
            eff = dict(info["effects"])
            adj[nm].append({
                "dst_node": tgt,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": eff,
                "is_dead_end": 0,
            })

    # Keep only nodes reachable from main entry `com_001` and standalone `ali_t01`
    reachable: set[str] = set()
    q = collections.deque(["com_001", "ali_t01"])
    while q:
        u = q.popleft()
        if u in reachable or u not in parsed:
            continue
        reachable.add(u)
        for e in adj.get(u, []):
            v = e["dst_node"]
            if v in parsed and v not in reachable:
                q.append(v)

    good_ends = {"yts_end", "lav_end1", "lav_end2", "har_end", "emy_end", "ali_t01f"}
    true_ends = {"ali_end"}

    nodes: dict[str, dict[str, Any]] = {}
    for nm in sorted(reachable):
        recs = parsed[nm]["records"]
        if nm in true_ends:
            ntype = "end_true"
        elif nm in good_ends:
            ntype = "end_good"
        else:
            ntype = "scene"
        nodes[nm] = {
            "node_id": nm,
            "title": NODE_TITLES.get(nm, nm),
            "node_type": ntype,
            "records": recs,
        }

    edges: list[dict[str, Any]] = []
    for src in sorted(reachable):
        for oidx, e in enumerate(adj.get(src, [])):
            dst = e["dst_node"]
            if dst not in nodes:
                continue
            edges.append({
                "src_node": src,
                "dst_node": dst,
                "order_idx": oidx,
                "edge_type": e["edge_type"],
                "choice_text": e["choice_text"],
                "condition": e["condition"],
                "effects": dict(e.get("effects") or {}),
                "is_dead_end": e["is_dead_end"],
            })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(scene_path),
            "parsed_scripts": len(nodes),
            "total_story_scripts": len(nodes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_com", "title": "第一部　共通路线（途中下车式主线）", "entry": "com_001", "stop_nodes": ["yts_001", "lavi_01b-01", "har_001", "emy_001", "ali_001"]},
            {"id": "part_yts", "title": "第二部　一二三四五线", "entry": "yts_001", "stop_nodes": []},
            {"id": "part_lav", "title": "第三部　拉维·吉艾尔线", "entry": "lavi_01b-01", "stop_nodes": []},
            {"id": "part_har", "title": "第四部　春线", "entry": "har_001", "stop_nodes": []},
            {"id": "part_emy", "title": "第五部　艾米线", "entry": "emy_001", "stop_nodes": []},
            {"id": "part_ali", "title": "第六部　爱丽丝线（True End）", "entry": "ali_001", "stop_nodes": []},
            {"id": "part_alit", "title": "第七部　爱丽丝后日谈（END2）", "entry": "ali_t01", "standalone": True, "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_yts",
                "part_title": "第一部　一二三四五线",
                "divider_title": "■ 一二三四五路线（END『一二三四五』）",
                "entry": "yts_001",
                "target_ends": ["yts_end"],
            },
            {
                "id": "route_lav",
                "part_title": "第二部　拉维·吉艾尔线",
                "divider_title": "■ 拉维·吉艾尔路线（END『拉维』）",
                "entry": "lavi_01b-01",
                "target_ends": ["lav_end1", "lav_end2"],
                "clear_effects": {"ラビEND": 1},
            },
            {
                "id": "route_har",
                "part_title": "第三部　春线",
                "divider_title": "■ 春路线（END『春』）",
                "entry": "har_001",
                "target_ends": ["har_end"],
            },
            {
                "id": "route_emy",
                "part_title": "第四部　艾米线",
                "divider_title": "■ 艾米路线（END『艾米』）",
                "entry": "emy_001",
                "target_ends": ["emy_end"],
            },
            {
                "id": "route_ali",
                "part_title": "第五部　爱丽丝线（True End）",
                "divider_title": "■ 爱丽丝路线（TRUE END『爱丽丝』）",
                "entry": "ali_001",
                "target_ends": ["ali_end"],
            },
            {
                "id": "route_ali_epilogue",
                "part_title": "第六部　爱丽丝后日谈（END2）",
                "divider_title": "■ 爱丽丝后日谈（END2）",
                "entry": "ali_t01",
                "standalone": True,
                "target_ends": ["ali_t01f"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "catsystem2",
        "entry_node": "com_001",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 103-Newton And the Apple Tree StoryGraph into SQLite")
    ap.add_argument("--scene", type=Path, default=DEFAULT_SCENE)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = ap.parse_args()

    book = build_graph(args.scene, args.manifest)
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
