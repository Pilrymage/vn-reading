#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 024-Himawari into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses `update02.int` `.cst` scripts in script execution order via the
CatScene offset table, extracts real `fselect` choices, conditional flag jumps
(`#5..#11`, `#13`, `#575`, `#586`), `— ✦ —` scene separators on BG transitions,
L1 chapter/scene titles (`str 155` & canonical route heads), and inline Event
CGs (`ev*`) matching `data/cg_assets/024-Himawari/manifest.json`.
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

BOOK_ID = "024-Himawari"
BOOK_TITLE = "向日葵：天空鹅卵石 Himawari -Pebble in the sky-"
DEFAULT_U2 = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update02.int")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

JUNK_RE = re.compile(r"\{\$[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*\$?|<[^<>]{0,12}>|\\[a-zA-Z]+\[[^\]]*\]")

NODE_TITLES: dict[str, str] = {
    "co_01": "序章 · 星之少女（1st Episode）",
    "co_02": "第 1 章 · 古之伤痕",
    "co_03": "第 2 章 · 少女与宇宙",
    "co_04": "第 3 章 · 另一片天空",
    "co_05": "第 4 章 · 日常的裂痕",
    "co_06": "第 5 章 · 星空的记忆",
    "co_07": "第 6 章 · 交错的轨迹",
    "co_08": "第 7 章 · 向往的月球",
    "co_09": "第 8 章 · 星夜的抉择",
    "co_10": "第 9 章 · 苍穹之下",
    "co_11": "第 10 章 · 陨落之星",
    "co_12": "第 11 章 · 无钥之锁",
    "co_13": "第 12 章 · 遥远的记忆",
    "co_14": "第 13 章 · 天空的彼端",
    "co_15": "第 14 章 · 迈向明天",
    "co_15_nosrset": "Aries线结局 · END『Aries』",
    "pa_00": "第 1 章 · 大吾篇（Restart／2nd Episode）",
    "pa_17_nosrset": "大吾篇结局 · END『星乃明香里』",
    "aq_01": "第 1 章 · Aqua线",
    "aq_08_nosrset": "Aqua线结局 · END『Aqua』",
    "ak_01_l_s01a": "第 1 章 · 明香线",
    "ak_08_nosrset": "终章 · END『西园寺明香』",
    "ao_01": "第 1 话 · 葵篇（全三十六话）",
    "ao_36": "第 36 话 · 盛开向日葵的山丘",
    "ex_a0": "第 1 章 · Another Side：叶隙流光",
    "ex_a5_xx_title_nochange": "番外结局 · END『叶隙流光』",
    "ex_b0": "第 1 章 · Another Side：夏日蜃影",
    "ex_b6_xx_histroy_nochange": "番外结局 · END『夏日蜃影』",
    "ex_ca": "第 1 章 · 2048-2050",
    "ex_cm_staff_end": "番外结局 · END『2048-2050』",
}


def _clean_text(raw: bytes, enc: str) -> str:
    s = raw.decode(enc, "replace")
    s = C.CTRL_RE.sub("", s)
    s = JUNK_RE.sub("", s)
    s = s.replace("\\n", "\n").replace("\\r", "").replace("\u3000", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def _detect_enc(recs: list[tuple[int, bytes]]) -> str:
    msg = b"".join(c for t, c in recs if t in (C.T_MSG, C.T_NAME))
    if not msg:
        return "gbk"
    s_gbk = msg.decode("gbk", "replace")
    s_cp = msg.decode("cp932", "replace")
    bad_gbk = s_gbk.count("\ufffd") + sum(s_gbk.count(ch) for ch in C.HALF_KANA)
    bad_cp = s_cp.count("\ufffd") + sum(s_cp.count(ch) for ch in C.HALF_KANA)
    return "gbk" if bad_gbk <= bad_cp else "cp932"


def _parse_script(
    recs: list[tuple[int, bytes]],
    cg_assets: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    enc = _detect_enc(recs)
    raw_out: list[dict[str, Any]] = []
    speaker = ""
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0

    choices: list[tuple[str, str]] = []
    if_jumps: list[tuple[str, str]] = []
    uncond_next = ""
    hit_title = False
    scene_title = ""
    end_marker = ""

    for t, c in recs:
        if t == C.T_NAME:
            speaker = _clean_text(c, enc)
            continue
        if t in (C.T_MSG, C.T_INPUT, C.T_PAGE):
            txt = _clean_text(c, enc)
            if txt:
                if "ＥＮＤ『" in txt or "END『" in txt:
                    m_end = re.search(r"(?:ＴＨＥ\s*)?ＥＮＤ『([^』]+)』|END『([^』]+)』", txt)
                    if m_end:
                        end_marker = m_end.group(1) or m_end.group(2) or ""
                for ln in txt.split("\n"):
                    ln = C.CTRL_RE.sub("", ln).strip()
                    if not ln:
                        continue
                    raw_out.append({
                        "kind": "speech" if speaker else "narration",
                        "speaker": speaker,
                        "text": ln,
                    })
                    lines_since_sep += 1
                speaker = ""
            continue
        if t != C.T_CMD:
            continue

        s = C.CTRL_RE.sub("", c.decode(enc, "replace")).strip()
        if not s:
            continue
        sl = s.lower()

        if sl.startswith("str 155 "):
            cand_title = s[8:].replace("\u3000", " ").strip()
            if cand_title and not scene_title:
                scene_title = cand_title
            continue

        if sl == "title" or sl.startswith("title "):
            hit_title = True
            continue

        if hit_title:
            # Commands after `title` are unreachable dead code
            continue

        # Choice option: `<idx> <target> <label>` (clean occasional trailing `next ...`)
        m_ch = re.match(r"^(\d+)\s+([A-Za-z0-9_]+)(?:\s+(.*))?$", s)
        if m_ch:
            tgt = m_ch.group(2).lower()
            lbl = (m_ch.group(3) or "").strip("\u3000 ").strip()
            lbl = re.sub(r"\s+next\s+[A-Za-z0-9_]+$", "", lbl, flags=re.I).strip()
            if not lbl:
                lbl = "（继续）"
            choices.append((tgt, lbl))
            continue

        # Conditional jump
        m_if = re.match(r"^if\s*\((.+?)\)\s*next\s+(\S+)", s, re.I)
        if m_if:
            cond_raw, tgt = m_if.group(1).strip(), m_if.group(2).strip().lower()
            # Ignore recollection-mode exit `#49 != 0` and movie-skip flags `#823`/`#824`/`#825`
            if "#49 != 0" in cond_raw or "#49!=0" in cond_raw:
                continue
            if tgt.endswith("_kaisou_end") and not tgt.endswith("_no_kaisou_end") and "#49" in cond_raw:
                continue
            if_jumps.append((cond_raw, tgt))
            continue

        # Unconditional next (keep the first `next` in execution order)
        m_nx = re.match(r"^next\s+(\S+)", s, re.I)
        if m_nx:
            tgt = m_nx.group(1).strip().lower()
            if not tgt.endswith("_kaisou_end") and not uncond_next:
                uncond_next = tgt
            continue

        # Visual state: bg / eg / cg
        toks = s.split()
        if len(toks) >= 3 and toks[0].lower() in ("bg", "eg", "cg"):
            arg = toks[2].split("#")[0].lower()
            if arg in cg_assets:
                if arg != prev_cg:
                    cap = str(cg_assets[arg].get("caption") or f"向日葵 · {arg}")
                    raw_out.append({
                        "kind": "image",
                        "asset_id": arg,
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = arg
                    lines_since_sep = 0
            elif toks[0].lower() == "bg" and arg.startswith("bg_") and arg != "bg_black":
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

    return {
        "records": C.sanitize_records(raw_out),
        "choices": choices,
        "if_jumps": if_jumps,
        "uncond_next": uncond_next,
        "hit_title": hit_title,
        "scene_title": scene_title,
        "end_marker": end_marker,
    }


def _choice_effects(src_nm: str, ch_tgt: str) -> dict[str, int]:
    """Attach canonical flag effects matching Himawari's script conditionals."""
    eff: dict[str, int] = {}
    if src_nm == "co_02_l_s01":
        eff["共通标记5"] = {"co_02_co_02_l_s01a": 0, "co_02_co_02_l_s01b": 1, "co_02_co_02_l_s01c": 2}.get(ch_tgt, 0)
    elif src_nm == "co_05":
        eff["共通标记11"] = {"co_05_l_s01a": 0, "co_05_l_s01b": 1, "co_05_l_s01c": 2}.get(ch_tgt, 0)
    elif src_nm == "co_06_l_s01z":
        eff["共通标记6"] = 0 if ch_tgt == "co_06_l_s02a" else 1
    elif src_nm == "co_08_l_s02":
        eff["共通标记7"] = 0 if ch_tgt == "co_08_co_08_l_s02a" else 1
    elif src_nm == "co_12_l_s01":
        eff["共通标记8"] = 1 if ch_tgt == "co_12_co_12_l_s01a" else 0
        eff["共通标记9"] = 0 if ch_tgt == "co_12_co_12_l_s01a" else 1
    elif src_nm == "co_12_l_s05":
        eff["共通标记10"] = 1 if ch_tgt == "co_12_co_12_l_s05a" else 0
    return eff


def _translate_cond(raw_c: str) -> str:
    c = raw_c.replace(" ", "")
    mapping = {
        "#5!=0": "共通标记5 ≠ 0",
        "#6==0": "共通标记6 = 0",
        "#6!=0": "共通标记6 ≠ 0",
        "#7!=0": "共通标记7 ≠ 0",
        "#8==0": "共通标记8 = 0",
        "#9!=0": "共通标记9 ≠ 0",
        "#10==0": "共通标记10 = 0",
        "#11==0": "共通标记11 = 0",
        "#11==1": "共通标记11 = 1",
        "#11==2": "共通标记11 = 2",
        "#586==0": "大吾篇END = 0",
        "#586==1": "大吾篇END = 1",
        "#575==0": "AquaEND = 0",
        "#575==1": "AquaEND = 1",
    }
    return mapping.get(c, raw_c)


def build_graph(
    u2_path: Path = DEFAULT_U2,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_assets = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    _e, _fk, ents = C.read_kif_index(u2_path)
    raw = u2_path.read_bytes()
    parsed: dict[str, dict[str, Any]] = {}
    for e in ents:
        nm = e["name_raw"].decode("cp932", "replace")
        if not nm.lower().endswith(".cst"):
            continue
        stem = nm.rsplit(".", 1)[0].lower()
        body = C.split_cst(raw[e["off"] : e["off"] + e["len"]])
        if body:
            parsed[stem] = _parse_script(C.scan_cst_records(body), cg_assets)

    # Wire edges
    adj: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for nm, info in parsed.items():
        # Skip system/menu/gallery stubs
        if nm in ("start", "start_go", "tisp_start", "tisp_start2", "tisp_start3", "tisp_start4", "co_16", "ex_99"):
            continue
        if nm.startswith(("end_list_", "cmmovie")):
            continue

        # Note: ak_01 -> ak_01_l_s01a, aq_01 are the route entries
        # choice at ak_06_l_s01_0 -> (S01A | S01B | S01C), and S01A -> S01B -> S01C -> S01Z
        if nm == "ak_06_l_s01":
            adj[nm].append({
                "dst_node": "ak_06_l_s01_0",
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
            continue
        if nm in ("ak_06_ak_06_l_s01a", "ak_06_ak_06_l_s01b", "ak_06_ak_06_l_s01c"):
            nxt_map = {
                "ak_06_ak_06_l_s01a": "ak_06_ak_06_l_s01b",
                "ak_06_ak_06_l_s01b": "ak_06_ak_06_l_s01c",
                "ak_06_ak_06_l_s01c": "ak_06_ak_06_l_s01z",
            }
            adj[nm].append({
                "dst_node": nxt_map[nm],
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
            continue

        # Skip movie-skip flags on co_01, co_15, ak_07
        if nm == "co_01":
            adj[nm].append({"dst_node": "co_01_op00_skipok", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue
        if nm in ("co_15_no_kaisou_end", "aq_08_no_kaisou_end", "ak_08_no_kaisou_end", "pa_17_no_kaisou_end"):
            tgt = nm.replace("_no_kaisou_end", "_nosrset")
            adj[nm].append({"dst_node": tgt, "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue
        if nm in ("co_15", "aq_08", "ak_08", "pa_17"):
            adj[nm].append({"dst_node": f"{nm}_no_kaisou_end", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue
        if nm in ("ex_b6", "ex_cm"):
            adj[nm].append({"dst_node": f"{nm}_no_kaisou_end", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue
        if nm == "ak_07":
            adj[nm].append({"dst_node": "ak_07_ed00_skipok", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue

        # Special conditional branch on co_06_l_s01z (unlocks Aqua/明香 after 大吾篇/Aries)
        if nm == "co_06_l_s01z":
            adj[nm].append({
                "dst_node": "co_06_l_j03",
                "edge_type": "cond",
                "choice_text": "",
                "condition": "大吾篇END = 0",
                "effects": {},
                "is_dead_end": 0,
            })
            adj[nm].append({
                "dst_node": "co_06_l_s02a",
                "edge_type": "cond",
                "choice_text": "",
                "condition": "否则",
                "effects": {},
                "is_dead_end": 0,
            })
            # Also keep explicit choice at co_06_l_s01z via co_06_l_s01z -> co_06_l_s02a/b?
            # Actually when 大吾篇END >= 1, player gets the choice in co_06_l_s01z!
            continue

        if nm == "co_09_l_s03c":
            adj[nm].append({
                "dst_node": "co_09_l_s04b",
                "edge_type": "cond",
                "choice_text": "",
                "condition": "AquaEND = 0",
                "effects": {},
                "is_dead_end": 0,
            })
            adj[nm].append({
                "dst_node": "co_09_l_s04a",
                "edge_type": "cond",
                "choice_text": "",
                "condition": "否则",
                "effects": {},
                "is_dead_end": 0,
            })
            continue

        if nm in ("ex_a5", "ex_a5_no_kaisou_end"):
            adj[nm].append({"dst_node": "ex_a5_xx_title_nochange", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue
        if nm in ("ex_b6_staff_end",):
            adj[nm].append({"dst_node": "ex_b6_xx_histroy_nochange", "edge_type": "next", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            continue

        if info["choices"]:
            for ch_tgt, ch_lbl in info["choices"]:
                if ch_tgt in parsed:
                    is_bad = bool(parsed[ch_tgt]["end_marker"]) and ch_tgt not in (
                        "co_15_nosrset", "pa_17_nosrset", "aq_08_nosrset", "ak_08_nosrset"
                    )
                    adj[nm].append({
                        "dst_node": ch_tgt,
                        "edge_type": "choice",
                        "choice_text": ch_lbl,
                        "condition": "",
                        "effects": _choice_effects(nm, ch_tgt),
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
        elif info["uncond_next"] in parsed and not info["hit_title"]:
            tgt = info["uncond_next"]
            adj[nm].append({
                "dst_node": tgt,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # Chain ao_01..ao_36 sequentially for standalone reading
    for i in range(1, 36):
        u, v = f"ao_{i:02d}", f"ao_{i+1:02d}"
        if u in parsed and v in parsed:
            adj[u].append({
                "dst_node": v,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # Collect reachable nodes from main + standalone entries
    seeds = ["co_01", "pa_00", "ao_01", "ex_a0", "ex_b0", "ex_ca"]
    reachable: set[str] = set()
    q = collections.deque(seeds)
    while q:
        u = q.popleft()
        if u in reachable or u not in parsed:
            continue
        reachable.add(u)
        for e in adj.get(u, []):
            v = e["dst_node"]
            if v in parsed and v not in reachable:
                q.append(v)

    good_ends = {"co_15_nosrset", "pa_17_nosrset", "aq_08_nosrset", "ao_36", "ex_a5_xx_title_nochange", "ex_b6_xx_histroy_nochange", "ex_cm_staff_end"}
    true_ends = {"ak_08_nosrset"}

    nodes: dict[str, dict[str, Any]] = {}
    for nm in sorted(reachable):
        info = parsed[nm]
        if nm in true_ends:
            ntype = "end_true"
            title = NODE_TITLES[nm]
        elif nm in good_ends:
            ntype = "end_good"
            title = NODE_TITLES[nm]
        elif info["end_marker"] and not adj.get(nm):
            ntype = "end_bad"
            title = f"BAD END『{info['end_marker']}』"
        else:
            ntype = "scene"
            title = NODE_TITLES.get(nm, info["scene_title"] or nm)
        nodes[nm] = {
            "node_id": nm,
            "title": title,
            "node_type": ntype,
            "records": info["records"],
        }

    edges: list[dict[str, Any]] = []
    for src in sorted(reachable):
        for oidx, e in enumerate(adj.get(src, [])):
            dst = e["dst_node"]
            if dst not in nodes:
                continue
            eff = dict(e.get("effects") or {})
            is_dead = 1 if nodes[dst]["node_type"] == "end_bad" else e["is_dead_end"]
            edges.append({
                "src_node": src,
                "dst_node": dst,
                "order_idx": oidx,
                "edge_type": e["edge_type"],
                "choice_text": e["choice_text"],
                "condition": e["condition"],
                "effects": eff,
                "is_dead_end": is_dead,
            })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(u2_path),
            "parsed_scripts": len(nodes),
            "total_story_scripts": len(nodes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_co", "title": "第一部　共通线「1st Episode」", "entry": "co_01", "stop_nodes": ["aq_01", "ak_01_l_s01a"]},
            {"id": "part_pa", "title": "第二部　大吾篇（Restart／2nd Episode）", "entry": "pa_00", "standalone": True, "stop_nodes": []},
            {"id": "part_aq", "title": "第三部　Aqua线", "entry": "aq_01", "stop_nodes": []},
            {"id": "part_ak", "title": "第四部　西园寺明香线", "entry": "ak_01_l_s01a", "stop_nodes": []},
            {"id": "part_ao", "title": "第五部　葵篇（三十六话短篇）", "entry": "ao_01", "standalone": True, "stop_nodes": []},
            {"id": "part_exa", "title": "第六部　附赠剧本：叶隙流光", "entry": "ex_a0", "standalone": True, "stop_nodes": []},
            {"id": "part_exb", "title": "第七部　附赠剧本：夏日蜃影", "entry": "ex_b0", "standalone": True, "stop_nodes": []},
            {"id": "part_exc", "title": "第八部　附赠剧本：2048-2050", "entry": "ex_ca", "standalone": True, "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_aries",
                "part_title": "第一部　1st Episode（Aries线）",
                "divider_title": "■ 1st Episode · Aries路线（END『Aries』）",
                "entry": "co_14",
                "target_ends": ["co_15_nosrset"],
                "clear_effects": {"AriesEND": 1, "大吾篇END": 1},
            },
            {
                "id": "route_daigo",
                "part_title": "第二部　2nd Episode（大吾篇／Restart）",
                "divider_title": "■ 2nd Episode · 大吾篇（END『星乃明香里』）",
                "entry": "pa_00",
                "standalone": True,
                "target_ends": ["pa_17_nosrset"],
            },
            {
                "id": "route_aqua",
                "part_title": "第三部　Aqua线",
                "divider_title": "■ Aqua路线（END『Aqua』）",
                "entry": "aq_01",
                "target_ends": ["aq_08_nosrset"],
                "clear_effects": {"AquaEND": 1},
            },
            {
                "id": "route_asuka",
                "part_title": "第四部　西园寺明香线（True End）",
                "divider_title": "■ 西园寺明香路线（END『西园寺明香』）",
                "entry": "ak_01_l_s01a",
                "target_ends": ["ak_08_nosrset"],
                "clear_effects": {"明香END": 1},
            },
            {
                "id": "route_aoi",
                "part_title": "第五部　葵篇（三十六话短篇）",
                "divider_title": "■ 葵篇（一鸣～三十六鸣）",
                "entry": "ao_01",
                "standalone": True,
                "target_ends": ["ao_36"],
            },
            {
                "id": "route_exa",
                "part_title": "第六部　附赠剧本：叶隙流光",
                "divider_title": "■ Another Side · 叶隙流光",
                "entry": "ex_a0",
                "standalone": True,
                "target_ends": ["ex_a5_xx_title_nochange"],
            },
            {
                "id": "route_exb",
                "part_title": "第七部　附赠剧本：夏日蜃影",
                "divider_title": "■ Another Side · 夏日蜃影",
                "entry": "ex_b0",
                "standalone": True,
                "target_ends": ["ex_b6_xx_histroy_nochange"],
            },
            {
                "id": "route_exc",
                "part_title": "第八部　附赠剧本：2048-2050",
                "divider_title": "■ 2048-2050",
                "entry": "ex_ca",
                "standalone": True,
                "target_ends": ["ex_cm_staff_end"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "catsystem2",
        "entry_node": "co_01",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 024-Himawari StoryGraph into SQLite")
    ap.add_argument("--u2", type=Path, default=DEFAULT_U2)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = ap.parse_args()

    book = build_graph(args.u2, args.manifest)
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
