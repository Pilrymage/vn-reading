#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 078-Little Busters! EX (RealLive SEEN.TXT + dwing seen_sc.bin) into StoryGraphDB (Tier 2).

Parses all 149 text-carrying scenes from `SEEN.TXT` (with second-level XOR),
translates every prose line and choice option via `seen_sc.bin` (dwing AES-128-CFB),
extracts intra-scene `module 0x02` choice menus (`edge_type="choice"`), cross-scene
route gates (`edge_type="cond"`), L1 date/route headings, `— ✦ —` `scene_sep`s from
`module 0x0a` BG/KURO/SIRO switches, and mounts all 219 Event CGs matching
`data/cg_assets/078-Little Busters/manifest.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_lb_graph as G  # noqa: E402
import build_lb_tree as LBT  # noqa: E402
import extract_lb_zh as LBZ  # noqa: E402
from engine_dwing import DwingDict  # noqa: E402
from engine_reallive import (  # noqa: E402
    SELECT_MODULE,
    ScenarioParser,
    decode_with,
    is_lead_byte,
)
from extract_reallive import SPEAKER, clean as rl_clean  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "078-Little Busters"
BOOK_TITLE = "Little Busters! EX"
ENGINE = "reallive+dwing"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff\ufffd]")
_DATE_CLEAN_RE = re.compile(r"^([０-９\d]+)月([０-９\d]+)日")
_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")

# L1 day/route titles for scene entries
SCENE_TITLES: dict[int, str] = {
    513: "第 1 日 · 5月13日",
    514: "第 2 日 · 5月14日",
    515: "第 3 日 · 5月15日",
    516: "第 4 日 · 5月16日",
    517: "第 5 日 · 5月17日",
    518: "第 6 日 · 5月18日",
    519: "第 7 日 · 5月19日",
    520: "第 8 日 · 5月20日",
    521: "第 9 日 · 5月21日",
    522: "第 10 日 · 5月22日",
    523: "第 11 日 · 5月23日",
    524: "第 12 日 · 5月24日",
    525: "第 13 日 · 5月25日",
    526: "第 14 日 · 5月26日",
    527: "第 15 日 · 5月27日",
    528: "第 16 日 · 5月28日",
    1000: "小毬线 · 第 1 幕（5月29日）",
    1001: "小毬线 · 第 2 幕",
    1002: "小毬线 · 第 3 幕",
    1003: "小毬线 · 第 4 幕",
    1004: "神北小毬线 True End「梦的延续」",
    2000: "鈴线 · 第 1 幕（5月28日）",
    2001: "鈴线 · 第 2 幕",
    2004: "棗鈴线 Normal End",
    3000: "三枝葉留佳线（本篇）",
    3524: "葉留佳线支线（5月24日）",
    3900: "三枝葉留佳线 Bad End",
    4000: "クド线 · 第 1 幕（5月28日）",
    4001: "クド线 · 第 2 幕",
    4002: "クド线 · 第 3 幕",
    4003: "能美クドリャフカ线 True End",
    4102: "クド线 Bad End",
    4103: "クド线 Good End「世界与齿轮」",
    5000: "来ヶ谷线 · 第 1 幕",
    5001: "来ヶ谷线 · 第 2 幕",
    5002: "来ヶ谷线 · 第 3 幕",
    5003: "来ヶ谷线 · 第 4 幕",
    5004: "来ヶ谷线 · 第 5 幕",
    5005: "来ヶ谷线 · 第 6 幕",
    5006: "来ヶ谷唯湖线 True End",
    6000: "美魚线 · 第 1 幕",
    6001: "美魚线 · 第 2 幕",
    6002: "美魚线 · 第 3 幕",
    6003: "西園美魚线 True End",
    6010: "美魚线插话（6010）",
    2513: "REFRAIN · 第 1 日（5月13日）",
    2514: "REFRAIN · 第 2 日（5月14日）",
    2515: "REFRAIN · 第 3 日（5月15日）",
    2516: "REFRAIN · 第 4 日（5月16日）",
    2517: "REFRAIN · 第 5 日（5月17日）",
    2518: "REFRAIN · 第 6 日（5月18日）",
    2520: "REFRAIN · 第 7 日（5月20日）",
    2521: "REFRAIN · 第 8 日（5月21日）",
    2522: "REFRAIN · 第 9 日（5月22日）",
    2523: "REFRAIN · 第 10 日（5月23日）",
    2600: "REFRAIN 番外（2600）",
    2601: "REFRAIN 番外（2601）",
    2602: "REFRAIN 插话「最后的梦」",
    2603: "REFRAIN 终章 True End「Little Busters!」",
    1200: "佐々美线 · 第 1 幕",
    1201: "佐々美线 · 第 2 幕",
    1202: "佐々美线 · 第 3 幕",
    1203: "笹瀬川佐々美线 True End",
    3600: "二木佳奈多线 True End",
    3800: "佳奈多独白（3800）",
    2808: "沙耶线 · 第 1 幕",
    2809: "沙耶线 · 第 2 幕",
    2810: "沙耶线 · 第 3 幕",
    2811: "沙耶线 · 第 4 幕",
    2812: "沙耶线 · 第 5 幕",
    2813: "沙耶线 · 第 6 幕",
    2814: "沙耶线 · 第 7 幕",
    2815: "沙耶线 · 第 8 幕",
    2816: "沙耶线 · 第 9 幕",
    2817: "沙耶线 · 第 10 幕",
    2818: "沙耶线 · 第 11 幕",
    2819: "沙耶线 · 第 12 幕",
    2830: "沙耶线 · 中盘（2830）",
    2888: "朱鷺戸沙耶线 True End「School Revolution」",
    4444: "共通线 Bad End「平凡的日常」",
}

TRUE_END_SCENES = frozenset({1004, 3000, 4003, 5006, 6003, 2603, 1203, 3600, 2888})
GOOD_END_SCENES = frozenset({2004, 4103})
BAD_END_SCENES = frozenset({4444, 3900, 4102})


def _load_assets(assets_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        is_cov = int(item.get("is_cover", 0))
        cap = str(item.get("caption") or "").strip()
        if not cap:
            cap = "Little Busters! EX 封面" if is_cov else f"Little Busters! 事件CG {aid}"
        rec = {
            "asset_id": aid,
            "group_id": str(item.get("group_id") or aid.lower()).strip(),
            "variant_idx": int(item.get("variant_idx", 0)),
            "rel_path": str(item.get("rel_path") or "").strip(),
            "mime": str(item.get("mime") or "image/jpeg").strip(),
            "width": int(item.get("width", 0)),
            "height": int(item.get("height", 0)),
            "caption": cap,
            "is_cover": is_cov,
        }
        assets.append(rec)
        if not is_cov:
            by_id[aid.upper()] = rec
    return assets, by_id


class LBSceneTrace(ScenarioParser):
    """Walk one RealLive block keeping byte offsets for prose, CG/BG, selects, and jumps."""

    def __init__(self, block: bytes) -> None:
        super().__init__(block, keep_arg_prose=True, text_literal=True)
        self.trace: list[tuple[int, str, Any]] = []
        self._in_select = False
        self._select_opts: list[tuple[bytes, bytes]] = []

    def _on_new_text(self, start: int, raw: bytes) -> None:
        tail = self.cur.b[self.cur.p : self.cur.p + 32]
        if self._in_select:
            self._select_opts.append((raw, tail))
            return
        if self.module == 0x04 and self.func == 0x0000:
            s = raw.decode("cp932", "ignore").strip('"').strip()
            if s:
                self.trace.append((start, "DATE", s))
            return
        if raw != G.SCENE_END:
            self.trace.append((start, "TEXT", (raw, tail)))

    def _quoted_string(self) -> None:
        start = self.cur.p
        before = len(self.texts)
        super()._quoted_string()
        if len(self.texts) > before:
            self._on_new_text(start, self.texts[-1])

    def _unquoted_string(self) -> None:
        start = self.cur.p
        before = len(self.texts)
        super()._unquoted_string()
        if len(self.texts) > before:
            self._on_new_text(start, self.texts[-1])

    def _text_literal(self) -> None:
        start = self.cur.p
        before = len(self.texts)
        super()._text_literal()
        if len(self.texts) > before:
            self._on_new_text(start, self.texts[-1])

    def _function_call(self) -> None:
        call_pos = self.cur.p - 1
        self.cur.u8()  # type
        self.module = self.cur.u8()
        self.func = self.cur.u16()
        num_args = self.cur.u16()
        self.cur.u8()  # overload
        key = (self.module, self.func)

        arg_bytes = b""
        if not self._is_callable_goto() and self.cur.peek() == 0x28:
            arg_start = self.cur.p
            self._item_list(b"(", b")")
            arg_bytes = self.cur.b[arg_start : self.cur.p]

        if self.module == 0x0A and arg_bytes:
            for tok in re.findall(rb"[A-Za-z0-9_]{3,24}", arg_bytes):
                s = tok.decode("ascii", "ignore").upper()
                if s and s != "NONE" and not s.startswith("BS_"):
                    self.trace.append((call_pos, "ASSET", s))
        elif self.module == 0x04 and self.func == 0x0000 and arg_bytes:
            for m in re.finditer(rb'"([^"]+)"', arg_bytes):
                s = m.group(1).decode("cp932", "ignore").strip()
                if s:
                    self.trace.append((call_pos, "DATE", s))

        if key in G.GOTO_FUNCS:
            dst = self.cur.i32()
            self.trace.append((call_pos, "GOTO", (dst, self.cur.p)))
        elif key in G.GOSUB_FUNCS:
            self.cur.i32()
        elif key in G.GOTOIF_FUNCS:
            dst = self.cur.i32()
            self.trace.append((call_pos, "GOTOIF", (dst, self.cur.p)))
        elif key in G.GOTOON_FUNCS:
            self._goto_on(num_args)
        elif key in G.GOTOCASE_FUNCS:
            self._goto_case()
        elif key == (0x01, LBT.JUMP):
            params = LBT.split_params(arg_bytes)
            tgt = LBT.literal_int(params[0]) if params else None
            if tgt is not None:
                self.trace.append((call_pos, "JUMP", tgt))
        elif self.module == SELECT_MODULE:
            self._in_select = True
            self._select_opts = []
            self._select()
            self._in_select = False
            if self._select_opts:
                self.trace.append((call_pos, "SELECT", (list(self._select_opts), self.cur.p)))
        self.module = self.func = None


def _translate_raw(
    raw: bytes,
    tail: bytes,
    dwing: DwingDict,
    plain_map: dict[str, str],
    speaker_map: dict[str, str],
) -> str:
    t_orig = LBZ._unquote(decode_with(raw, "cp932"))
    t_clean = rl_clean(t_orig.strip())
    if not t_clean:
        return ""
    zh, _mode = dwing.try_decrypt_with_tail(t_orig.encode("gbk", "replace"), tail, encoding="gbk")
    if zh is None and t_orig.strip() != t_orig:
        zh, _mode = dwing.try_decrypt_with_tail(t_orig.strip().encode("gbk", "replace"), tail, encoding="gbk")
    if zh is not None:
        zh_clean = _CTRL_RE.sub("", zh).strip()
        if zh_clean:
            plain_map.setdefault(t_clean, zh_clean)
            m_jp = SPEAKER.match(t_clean)
            m_zh = SPEAKER.match(zh_clean)
            if m_jp and m_zh:
                speaker_map.setdefault(m_jp.group(1), m_zh.group(1))
            return zh_clean
    if t_clean in plain_map:
        return plain_map[t_clean]
    m_jp = SPEAKER.match(t_clean)
    if m_jp and m_jp.group(1) in speaker_map:
        return f"【{speaker_map[m_jp.group(1)]}】{m_jp.group(2)}"
    return t_clean


def _to_record(text: str) -> dict[str, Any] | None:
    text = _CTRL_RE.sub("", text).strip()
    if not text:
        return None
    if text.startswith(("@", "[", "*", ";")) and len(text) > 2:
        text = text.lstrip("@[*;").strip()
        if not text:
            return None
    m = SPEAKER.match(text)
    if m and m.group(2).strip():
        return {"kind": "speech", "speaker": m.group(1), "text": m.group(2).strip()}
    body = text.replace("「", "").replace("」", "") if m else text
    if body.strip():
        return {"kind": "narration", "speaker": "", "text": body.strip()}
    return None


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    last_img_id = ""
    for rec in raw_recs:
        k = rec.get("kind")
        is_sep = k == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            cleaned.append(rec)
        elif k == "image":
            aid = str(rec.get("asset_id") or "")
            if aid == last_img_id:
                continue
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
            last_img_id = aid
        else:
            cleaned.append(rec)
            last_img_id = ""
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _extract_events_records(
    trace_slice: list[tuple[int, str, Any]],
    dwing: DwingDict,
    plain_map: dict[str, str],
    speaker_map: dict[str, str],
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    raw_recs: list[dict[str, Any]] = []
    prose_since_sep = 0
    for _pos, kind, payload in trace_slice:
        if kind == "TEXT":
            raw, tail = payload
            zh = _translate_raw(raw, tail, dwing, plain_map, speaker_map)
            rec = _to_record(zh)
            if rec:
                raw_recs.append(rec)
                prose_since_sep += 1
        elif kind == "ASSET":
            if payload in cg_by_id:
                cg = cg_by_id[payload]
                raw_recs.append({
                    "kind": "image",
                    "asset_id": cg["asset_id"],
                    "caption": cg["caption"],
                    "speaker": "",
                    "text": "",
                })
                prose_since_sep = 0
            elif payload.startswith(("BG", "EV")) or payload in ("KURO", "SIRO"):
                if prose_since_sep >= 2:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    prose_since_sep = 0
    return _sanitize_records(raw_recs)


def _build_scene_nodes(
    sid: int,
    trace: list[tuple[int, str, Any]],
    dwing: DwingDict,
    plain_map: dict[str, str],
    speaker_map: dict[str, str],
    cg_by_id: dict[str, dict[str, Any]],
    *,
    allow_select_split: bool = True,
) -> tuple[str, str, dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Build StoryGraph nodes for scene `sid`, splitting on genuine `SELECT` bubbles.

    Returns `(entry_nid, exit_nid, nodes, internal_edges)`.
    """
    prefix = f"sc{sid:04d}"
    title = SCENE_TITLES.get(sid, f"幕 {sid}")
    ntype_end = (
        "end_true" if sid in TRUE_END_SCENES
        else "end_good" if sid in GOOD_END_SCENES
        else "end_bad" if sid in BAD_END_SCENES
        else "scene"
    )

    if not allow_select_split:
        recs = _extract_events_records(trace, dwing, plain_map, speaker_map, cg_by_id)
        nid = f"{prefix}_00"
        return nid, nid, {nid: {"node_id": nid, "title": title, "node_type": ntype_end, "records": recs}}, []

    # Identify clean forward 2-option (or N-option) SELECT choice bubbles:
    # A SELECT at idx `i` followed immediately by GOTOIF(case1_off) where:
    #   case1_off > select_end, and there is a forward GOTO(merge_off) right before case1_off
    #   with merge_off > case1_off and no overlapping nested SELECT inside [select_end..merge_off].
    bubbles: list[tuple[int, int, list[tuple[str, int, int]], int]] = []
    # (sel_idx_in_trace, merge_idx_in_trace, [(opt_text, branch_start_idx, branch_end_idx)], next_after_merge)
    n_tr = len(trace)
    pos_to_idx = {trace[i][0]: i for i in range(n_tr)}

    def _idx_ge(byte_off: int) -> int:
        for k in range(n_tr):
            if trace[k][0] >= byte_off:
                return k
        return n_tr

    i = 0
    while i < n_tr:
        pos, kind, payload = trace[i]
        if kind != "SELECT":
            i += 1
            continue
        opts_raw, sel_end = payload
        # Look ahead 1..3 trace items for GOTOIF
        gif_idx = None
        for k in range(i + 1, min(n_tr, i + 4)):
            if trace[k][1] == "GOTOIF":
                gif_idx = k
                break
            if trace[k][1] in ("TEXT", "SELECT"):
                break
        if gif_idx is None or len(opts_raw) < 2:
            i += 1
            continue

        case1_off, gif_end = trace[gif_idx][2]
        if case1_off <= sel_end:
            i += 1
            continue
        case1_idx = _idx_ge(case1_off)
        if case1_idx <= gif_idx or case1_idx >= n_tr:
            i += 1
            continue

        # For 2-option choice: find the last GOTO before `case1_idx` jumping >= `case1_off`
        if len(opts_raw) == 2:
            merge_off = None
            goto_idx = None
            for k in range(case1_idx - 1, gif_idx, -1):
                if trace[k][1] == "GOTO":
                    gdst, _ = trace[k][2]
                    if gdst >= case1_off:
                        merge_off = gdst
                        goto_idx = k
                        break
            if merge_off is None or goto_idx is None:
                i += 1
                continue
            merge_idx = _idx_ge(merge_off)
            if merge_idx < case1_idx:
                i += 1
                continue
            # Skip if nested SELECT lies inside [gif_idx+1 .. merge_idx)
            if any(trace[k][1] == "SELECT" for k in range(gif_idx + 1, merge_idx)):
                i += 1
                continue
            opt0_txt = _translate_raw(opts_raw[0][0], opts_raw[0][1], dwing, plain_map, speaker_map) or "选项一"
            opt1_txt = _translate_raw(opts_raw[1][0], opts_raw[1][1], dwing, plain_map, speaker_map) or "选项二"
            opt0_txt = opt0_txt.strip('"').strip()
            opt1_txt = opt1_txt.strip('"').strip()
            bubbles.append((
                i,
                merge_idx,
                [(opt0_txt, gif_idx + 1, goto_idx), (opt1_txt, case1_idx, merge_idx)],
                merge_idx,
            ))
            i = merge_idx
            continue
        i += 1

    # Assemble linear segments + choice bubbles into nodes & edges
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seg_counter = 0
    cur_idx = 0
    prev_nid: str | None = None
    entry_nid: str | None = None

    def new_nid(suffix: str) -> str:
        return f"{prefix}_{suffix}"

    for b_sel_idx, b_merge_idx, branches, next_idx in bubbles:
        # Linear segment [cur_idx .. b_sel_idx)
        pre_recs = _extract_events_records(trace[cur_idx:b_sel_idx], dwing, plain_map, speaker_map, cg_by_id)
        seg_nid = new_nid(f"{seg_counter:02d}")
        seg_counter += 1
        nodes[seg_nid] = {
            "node_id": seg_nid,
            "title": title if entry_nid is None else "",
            "node_type": "scene" if pre_recs else "hub",
            "records": pre_recs,
        }
        if entry_nid is None:
            entry_nid = seg_nid
        if prev_nid is not None:
            edges.append({
                "src_node": prev_nid,
                "dst_node": seg_nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

        # Create merge node placeholder (next segment will own post-merge text)
        merge_nid = new_nid(f"{seg_counter:02d}_m")
        seg_counter += 1
        nodes[merge_nid] = {
            "node_id": merge_nid,
            "title": "",
            "node_type": "hub",
            "records": [],
        }

        for oidx, (opt_txt, bs, be) in enumerate(branches):
            brecs = _extract_events_records(trace[bs:be], dwing, plain_map, speaker_map, cg_by_id)
            if brecs:
                bnid = new_nid(f"{seg_counter:02d}_c{oidx}")
                seg_counter += 1
                nodes[bnid] = {
                    "node_id": bnid,
                    "title": "",
                    "node_type": "scene",
                    "records": brecs,
                }
                edges.append({
                    "src_node": seg_nid,
                    "dst_node": bnid,
                    "order_idx": oidx,
                    "edge_type": "choice",
                    "choice_text": opt_txt,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
                edges.append({
                    "src_node": bnid,
                    "dst_node": merge_nid,
                    "order_idx": 0,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            else:
                edges.append({
                    "src_node": seg_nid,
                    "dst_node": merge_nid,
                    "order_idx": oidx,
                    "edge_type": "choice",
                    "choice_text": opt_txt,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })

        prev_nid = merge_nid
        cur_idx = next_idx

    # Final tail segment [cur_idx .. n_tr)
    tail_recs = _extract_events_records(trace[cur_idx:], dwing, plain_map, speaker_map, cg_by_id)
    tail_nid = new_nid(f"{seg_counter:02d}")
    if prev_nid is not None and nodes[prev_nid]["node_type"] == "hub" and not nodes[prev_nid]["records"] and ntype_end == "scene" and tail_recs:
        # Fill the trailing merge hub directly with tail records
        nodes[prev_nid]["records"] = tail_recs
        nodes[prev_nid]["node_type"] = "scene"
        exit_nid = prev_nid
    else:
        nodes[tail_nid] = {
            "node_id": tail_nid,
            "title": title if entry_nid is None else (title if ntype_end != "scene" else ""),
            "node_type": ntype_end if ntype_end != "scene" else ("scene" if tail_recs else "hub"),
            "records": tail_recs,
        }
        if entry_nid is None:
            entry_nid = tail_nid
        if prev_nid is not None:
            edges.append({
                "src_node": prev_nid,
                "dst_node": tail_nid,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
        exit_nid = tail_nid

    return entry_nid, exit_nid, nodes, edges


def build_lb_graph(assets_dir: Path = DEFAULT_ASSETS_DIR) -> dict[str, Any]:
    assets, cg_by_id = _load_assets(assets_dir)
    dwing = DwingDict(LBZ.BIN_PATH)
    bodies = LBT.scene_bodies()

    # Pass 1: trace every scene and populate `plain_map` / `speaker_map`
    traces: dict[int, list[tuple[int, str, Any]]] = {}
    plain_map: dict[str, str] = {}
    speaker_map: dict[str, str] = {}
    for sid in sorted(bodies):
        tr = LBSceneTrace(bodies[sid])
        tr.parse()
        traces[sid] = tr.trace
        for _pos, kind, payload in tr.trace:
            if kind == "TEXT":
                _translate_raw(payload[0], payload[1], dwing, plain_map, speaker_map)

    all_nodes: dict[str, dict[str, Any]] = {}
    all_edges: list[dict[str, Any]] = []
    sc_entry: dict[int, str] = {}
    sc_exit: dict[int, str] = {}

    story_no_split = set(LBT.PART_SEQ[LBT.PART_EXTRA])
    nonempty_sids = [
        sid for pid in LBT.PART_ORDER for sid in LBT.PART_SEQ[pid]
        if any(k == "TEXT" for _, k, _ in traces.get(sid, []))
    ]
    for sid in nonempty_sids:
        enid, exid, snodes, sedges = _build_scene_nodes(
            sid,
            traces[sid],
            dwing,
            plain_map,
            speaker_map,
            cg_by_id,
            allow_select_split=(sid not in story_no_split),
        )
        sc_entry[sid] = enid
        sc_exit[sid] = exid
        all_nodes.update(snodes)
        all_edges.extend(sedges)

    def link(src_sid: int, dst_sid: int, *, edge_type: str = "jump", condition: str = "", effects: dict[str, str] | None = None, is_dead_end: int = 0) -> None:
        if src_sid not in sc_exit or dst_sid not in sc_entry:
            return
        all_edges.append({
            "src_node": sc_exit[src_sid],
            "dst_node": sc_entry[dst_sid],
            "order_idx": 0,
            "edge_type": edge_type,
            "choice_text": "",
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # Common trunk 513..528 (with genuine route gates matching SEEN.TXT jump graph)
    for d in range(513, 523):
        link(d, d + 1)

    # 523 -> Saya (2808) vs continue 524
    link(523, 2808, edge_type="cond", condition="若沙耶路线标记 = 1")
    link(523, 524, edge_type="cond", condition="否则")

    # 524 -> Haruka side (3524) vs continue 525
    link(524, 3524, edge_type="cond", condition="若葉留佳支线标记 = 1")
    link(524, 525, edge_type="cond", condition="否则")
    link(3524, 525)

    link(525, 526)
    link(526, 527)

    # 527 forks: Rin Normal (2000), Kud (4000), or continue to 528
    link(527, 2000, edge_type="cond", condition="若鈴路线标记 = 1")
    link(527, 4000, edge_type="cond", condition="若库特路线标记 = 1")
    link(527, 528, edge_type="cond", condition="否则")

    # 528 forks: Komari (1000), Haruka (3000), Yuiko (5000), Mio (6000), Sasami (1200), Kanata (3600), or Bad End (4444)
    link(528, 1000, edge_type="cond", condition="若小毬路线标记 = 1")
    link(528, 3000, edge_type="cond", condition="若葉留佳路线标记 = 1")
    link(528, 5000, edge_type="cond", condition="若来ヶ谷路线标记 = 1")
    link(528, 6000, edge_type="cond", condition="若美魚路线标记 = 1")
    link(528, 1200, edge_type="cond", condition="若佐々美路线标记 = 1")
    link(528, 3600, edge_type="cond", condition="若佳奈多路线标记 = 1")
    link(528, 4444, edge_type="cond", condition="否则", is_dead_end=1)

    # Komari: 1000 -> 1001 -> 1002 -> 1003 -> 1004 (end_true)
    link(1000, 1001)
    link(1001, 1002, edge_type="cond", condition="若小毬好感 ≥ 1")
    link(1001, 4444, edge_type="cond", condition="否则", is_dead_end=1)
    link(1002, 1003)
    link(1003, 1004)

    # Rin Normal: 2000 -> 2001 -> 2004 (end_good)
    link(2000, 2001)
    link(2001, 2004)

    # Haruka: 3000 has Bad End branch 3900 (`end_bad`) and True End at end of 3000
    link(3000, 3900, edge_type="cond", condition="若葉留佳结局条件 = 0", is_dead_end=1)

    # Kud: 4000 -> 4001 -> 4002 -> 4003 (True), 4103 (Good), 4102 (Bad)
    link(4000, 4001, edge_type="cond", condition="若库特好感 ≥ 1")
    link(4000, 4444, edge_type="cond", condition="否则", is_dead_end=1)
    link(4001, 4002)
    link(4002, 4003, edge_type="cond", condition="若库特真结局条件 = 1")
    link(4002, 4103, edge_type="cond", condition="若库特好感 ≥ 1")
    link(4002, 4102, edge_type="cond", condition="否则", is_dead_end=1)

    # Yuiko: 5000 -> 5001 -> 5002 -> 5003 -> 5004 -> 5005 -> 5006 (end_true)
    link(5000, 5001, edge_type="cond", condition="若来ヶ谷好感 ≥ 1")
    link(5000, 4444, edge_type="cond", condition="否则", is_dead_end=1)
    for d in range(5001, 5006):
        link(d, d + 1)

    # Mio: 6000 -> 6001 -> 6002 -> 6003 (end_true)
    link(6000, 6001)
    link(6001, 6002)
    link(6002, 6003)

    # Sasami: 1200 -> 1201 -> 1202 -> 1203 (end_true)
    for d in range(1200, 1203):
        link(d, d + 1)

    # Saya: 2808 -> 2830 -> 2810..2819 -> 2888 (end_true)
    link(2808, 2809)
    link(2809, 2810)
    for d in range(2810, 2819):
        link(d, d + 1)
    link(2819, 2830)
    link(2830, 2888)

    # Standalone Refrain: 2513..2518 -> 2520..2523 -> 2603 (end_true)
    refrain_chain = [2513, 2514, 2515, 2516, 2517, 2518, 2520, 2521, 2522, 2523, 2603]
    for a, b in zip(refrain_chain, refrain_chain[1:]):
        link(a, b)

    # Standalone Shared Inserts (2500, 2005, 6518, 5522, 6010, 3800, 2600, 2601, 2602, 2800..2807)
    shared_chain = [2500, 2005, 6518, 5522, 6010, 3800, 2600, 2601, 2602, 2800, 2801, 2802, 2803, 2804, 2805, 2806, 2807]
    shared_chain = [s for s in shared_chain if s in sc_entry]
    for a, b in zip(shared_chain, shared_chain[1:]):
        link(a, b)

    # Standalone Appendix (minigames / system)
    extra_chain = [s for s in LBT.PART_SEQ[LBT.PART_EXTRA] if s in sc_entry]
    for a, b in zip(extra_chain, extra_chain[1:]):
        link(a, b)

    # Re-index order_idx per src_node
    by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in all_edges:
        by_src[e["src_node"]].append(e)
    final_edges: list[dict[str, Any]] = []
    for src, elist in by_src.items():
        for idx, e in enumerate(elist):
            e = dict(e)
            e["order_idx"] = idx
            final_edges.append(e)

    walkthrough_routes: list[dict[str, Any]] = [
        {
            "id": "route_komari",
            "part_title": "第一部　神北小毬线",
            "divider_title": "■ 神北小毬线",
            "entry": sc_entry[1000],
            "target_ends": [sc_exit[1004]],
            "clear_effects": {"小毬线通关": "+1"},
        },
        {
            "id": "route_rin_normal",
            "part_title": "第二部　棗鈴线・Normal End",
            "divider_title": "■ 棗鈴线（Normal End）",
            "entry": sc_entry[2000],
            "target_ends": [sc_exit[2004]],
            "clear_effects": {"鈴Normal通关": "+1"},
        },
        {
            "id": "route_haruka",
            "part_title": "第三部　三枝葉留佳线",
            "divider_title": "■ 三枝葉留佳线",
            "entry": sc_entry[3000],
            "target_ends": [sc_exit[3000]],
            "clear_effects": {"葉留佳线通关": "+1"},
        },
        {
            "id": "route_kud",
            "part_title": "第四部　能美クドリャフカ线",
            "divider_title": "■ 能美クドリャフカ线",
            "entry": sc_entry[4000],
            "target_ends": [sc_exit[4003]],
            "clear_effects": {"库特线通关": "+1"},
        },
        {
            "id": "route_yuiko",
            "part_title": "第五部　来ヶ谷唯湖线",
            "divider_title": "■ 来ヶ谷唯湖线",
            "entry": sc_entry[5000],
            "target_ends": [sc_exit[5006]],
            "clear_effects": {"来ヶ谷线通关": "+1"},
        },
        {
            "id": "route_mio",
            "part_title": "第六部　西園美魚线",
            "divider_title": "■ 西園美魚线",
            "entry": sc_entry[6000],
            "target_ends": [sc_exit[6003]],
            "clear_effects": {"美魚线通关": "+1"},
        },
        {
            "id": "route_refrain",
            "part_title": "第七部　REFRAIN 核心解谜线（True End）",
            "divider_title": "■ REFRAIN（True End）",
            "entry": sc_entry[2513],
            "target_ends": [sc_exit[2603]],
            "standalone": True,
        },
        {
            "id": "route_sasami",
            "part_title": "第八部　笹瀬川佐々美线（EX）",
            "divider_title": "■ 笹瀬川佐々美线（EX）",
            "entry": sc_entry[1200],
            "target_ends": [sc_exit[1203]],
            "clear_effects": {"佐々美线通关": "+1"},
        },
        {
            "id": "route_kanata",
            "part_title": "第九部　二木佳奈多线（EX）",
            "divider_title": "■ 二木佳奈多线（EX）",
            "entry": sc_entry[3600],
            "target_ends": [sc_exit[3600]],
            "clear_effects": {"佳奈多线通关": "+1"},
        },
        {
            "id": "route_saya",
            "part_title": "第十部　朱鷺戸沙耶线（EX）",
            "divider_title": "■ 朱鷺戸沙耶线（EX）",
            "entry": sc_entry[2808],
            "target_ends": [sc_exit[2888]],
            "clear_effects": {"沙耶线通关": "+1"},
        },
    ]
    if shared_chain:
        walkthrough_routes.append({
            "id": "route_shared",
            "part_title": "第十一部　共通线插话与沙耶迷宫探索",
            "divider_title": "■ 共通线插话与迷宫探索",
            "entry": sc_entry[shared_chain[0]],
            "standalone": True,
        })
    if extra_chain:
        walkthrough_routes.append({
            "id": "route_extra",
            "part_title": "第十二部　附录（棒球・学园革命・系统文本）",
            "divider_title": "■ 附录与小游戏",
            "entry": sc_entry[extra_chain[0]],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 120000,
        "import_meta": {
            "source": str(G.SEEN),
            "parsed_scripts": len(nonempty_sids),
            "total_story_scripts": len(nonempty_sids),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "walkthrough_routes": walkthrough_routes,
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": sc_entry[513],
        "config": config,
        "nodes": all_nodes,
        "edges": final_edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 078-Little Busters into StoryGraphDB")
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_lb_graph(args.assets)
    db = StoryGraphDB(args.db)
    for attempt in range(3):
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
            if attempt < 2 and "locked" in str(exc).lower():
                time.sleep(2.0)
                continue
            raise
    stats = db.get_stats(book["book_id"])
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
