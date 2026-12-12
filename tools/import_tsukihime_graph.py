#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the full Tsukihime (月姬 v1.6) 0.txt control-flow graph into StoryGraphDB.

Parses all `*f*` routing blocks (with paired `*skip*` blocks and fallthroughs)
and their referenced `*s*` dialogue/narration scenes, preserves parallel edges
and readable Chinese variable conditions/effects, eliminates exact-duplicate
variant blocks (`f23`/`f24`, `f58`/`f59`, `f537`/`f538`), splits pre-scene
conditional gates (`*__gate`), and stores the complete directed multigraph for
`book_id="059-Tsukihime"` into `data/story_graphs.sqlite`.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nsa  # noqa: E402
import engine_nscripter as NS  # noqa: E402
import nscripter_route as R  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

DEFAULT_SCRIPT_PATH = Path(r"F:\Galgame\_extract\059-Tsukihime\月姬 v1.6\0.txt")
DEFAULT_NSA_PATH = DEFAULT_SCRIPT_PATH.parent / "arc.nsa"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / "059-Tsukihime"
BOOK_ID = "059-Tsukihime"
BOOK_TITLE = "月姬（完全树状图版）"
COVER_ENTRY = r"image\title\title1.jpg"
GALLERY_CMO_FILES: frozenset[str] = frozenset({
    "cmo_01.jpg",
    "cmo_02.jpg",
    "cmo_03.jpg",
    "cmo_04a.jpg",
    "cmo_06b.jpg",
})
CG_PREFIX_NAMES: dict[str, str] = {
    "ark": "爱尔奎特",
    "arc": "爱尔奎特",
    "cel": "希尔",
    "aki": "秋叶",
    "his": "翡翠",
    "koha": "琥珀",
    "stk": "弓塚五月",
    "roa": "罗亚",
    "nero": "尼禄·卡奥斯",
    "hal": "远野四季",
    "ao": "苍崎青子",
    "cmo": "回忆插画",
}
CG_KIND_NAMES: dict[str, str] = {
    "e": "剧情插画",
    "f": "终章插画",
    "h": "特别剧情",
}
_CG_MARKER_RE = re.compile(r"^<<TSUKIHIME_CG:([A-Za-z0-9_.-]+)>>$")
_BG_MARKER_RE = re.compile(r"^<<TSUKIHIME_BG:([A-Za-z0-9_.-]+)>>$")

# Authoritative endings in 0.txt
TRUE_ENDS: dict[str, str] = {
    "f52a": "爱尔奎特线 True End「月姬」",
    "f310": "希尔线 True End「黎明之前」",
    "f385": "秋叶线 True End「月下」",
    "f412": "翡翠线 True End「真·翡翠结局」",
    "f429": "琥珀线 True End「阳光灿烂的日子」",
}
GOOD_ENDS: dict[str, str] = {
    "f53a": "爱尔奎特线 Good End「白昼之月」",
    "f308": "希尔线 Good End「阳光之下」",
    "f384": "秋叶线 Good End「遥远的记忆」",
    "f413": "翡翠线 Good End「梦之延续」",
}

VAR_NAMES: dict[str, str] = {
    "ark_regard": "爱尔奎特好感",
    "ciel_regard": "希尔好感",
    "akiha_regard": "秋叶好感",
    "hisui_regard": "翡翠好感",
    "kohaku_regard": "琥珀好感",
    "cleared": "已通关路线数",
    "clear_ark": "已通关爱尔奎特线",
    "clear_ciel": "已通关希尔线",
    "clear_akiha": "已通关秋叶线",
    "clear_hisui": "已通关翡翠线",
    "clear_kohaku": "已通关琥珀线",
    "ark_normalcleared": "已通关爱尔奎特 True End",
    "flg1": "希尔线茶道部事件标记(%flg1)",
    "flg2": "第四夜协助希尔/赴约标记(%flg2)",
    "flg3": "第三夜外出搜寻标记(%flg3)",
    "flg4": "第五夜协助希尔标记(%flg4)",
    "flg5": "第五夜决意标记(%flg5)",
    "flg6": "第一日放学事件标记(%flg6)",
    "flg7": "爱尔奎特线事件标记(%flg7)",
    "flg8": "爱尔奎特线回宅邸标记(%flg8)",
    "flg9": "第七夜外出标记(%flg9)",
    "flgA": "爱尔奎特线吸血抑制标记(%flgA)",
    "flgB": "爱尔奎特线屋顶决战标记(%flgB)",
    "flgC": "希尔线关键标记C(%flgC)",
    "flgD": "第五日学姐接触标记(%flgD)",
    "flgE": "希尔路线进入标记(%flgE)",
    "flgH": "秋叶线未参加欢迎会标记(%flgH)",
    "flgI": "希尔线关键标记I(%flgI)",
    "flgJ": "希尔线终盘标记(%flgJ)",
    "flgK": "第五夜远月死亡标记(%flgK)",
    "flgL": "秋叶线昼间标记(%flgL)",
    "flgM": "第一日秋叶教室线标记(%flgM)",
    "flgN": "秋叶线夜谈标记(%flgN)",
    "flgO": "秋叶线红赤朱抑制标记(%flgO)",
    "flgP": "远月秋叶路线倾倒标记(%flgP)",
    "flgR": "琥珀线关键标记(%flgR)",
    "flgS": "秋叶线调查标记(%flgS)",
}

OP_MAP: dict[str, str] = {
    "==": "=",
    "!=": "≠",
    ">=": "≥",
    "<=": "≤",
    ">": ">",
    "<": "<",
}


def _fmt_var(var: str) -> str:
    return VAR_NAMES.get(var, f"%{var}")


def _translate_single_clause(clause: str) -> str:
    m = re.match(r"^%([A-Za-z0-9_]+)\s*(==|!=|>=|<=|>|<)\s*(%?[A-Za-z0-9_]+)$", clause.strip())
    if not m:
        return clause.strip()
    lhs, op, rhs = m.group(1), m.group(2), m.group(3)
    lhs_zh = _fmt_var(lhs)
    rhs_zh = _fmt_var(rhs[1:]) if rhs.startswith("%") else rhs
    if rhs == "0" and op == "!=" and lhs.startswith("clear"):
        return lhs_zh
    if rhs == "0" and op == "==" and lhs.startswith("clear"):
        return f"未达成「{lhs_zh}」"
    if rhs == "0" and op == "!=" and lhs == "ark_normalcleared":
        return lhs_zh
    return f"{lhs_zh} {OP_MAP.get(op, op)} {rhs_zh}"


def translate_condition(expr: str) -> str:
    """Convert an NScripter `if` expression into readable Chinese."""
    parts = [p.strip() for p in re.split(r"&&", expr.strip()) if p.strip()]
    if not parts:
        return expr.strip()
    return "若" + " 且 ".join(_translate_single_clause(p) for p in parts)


def translate_effect_line(line: str) -> tuple[str, str] | None:
    """Parse `inc`/`dec`/`add`/`sub`/`mov` into (key, readable_change)."""
    ls = line.strip()
    m = re.match(r"^(inc|dec)\s+%([A-Za-z0-9_]+)$", ls)
    if m:
        op, var = m.group(1), m.group(2)
        if re.match(r"^1\d{3}$", var):
            return None
        return _fmt_var(var), ("+1" if op == "inc" else "-1")
    m = re.match(r"^(add|sub|mov)\s+%([A-Za-z0-9_]+)\s*,\s*(-?\d+)$", ls)
    if m:
        op, var, val = m.group(1), m.group(2), m.group(3)
        if re.match(r"^1\d{3}$", var):
            return None
        if op == "add":
            return _fmt_var(var), f"+{val}"
        if op == "sub":
            return _fmt_var(var), f"-{val}"
        return _fmt_var(var), f"={val}"
    return None


def _extract_day_tag(s_body: str) -> str:
    m = re.search(r'mov\s+\$phasetitle_b,"[^"]*?\\([^"\\]+)\.jpg"', s_body)
    if not m:
        return ""
    stem = m.group(1).lower()
    if stem == "pro":
        return "序章"
    if stem == "epi":
        return "终章"
    dm = re.match(r"^day_0*(\d+)$", stem)
    if dm:
        return f"第{dm.group(1)}日"
    return ""


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^([a-z]+_[efh]\d+|cmo_\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _make_cg_caption(stem: str) -> str:
    low = stem.lower()
    if low == "title1":
        return "月姬 封面"
    m_cmo = re.match(r"^cmo_(\d+)", low)
    if m_cmo:
        return f"回忆插画 {m_cmo.group(1)}"
    m_ev = re.match(r"^([a-z]+)_([efh])(\d+)", low)
    if m_ev:
        char_name = CG_PREFIX_NAMES.get(m_ev.group(1), "事件插画")
        kind_name = CG_KIND_NAMES.get(m_ev.group(2), "插画")
        return f"{char_name}·{kind_name} {m_ev.group(3)}"
    m_num = re.match(r"^([a-z]+)_(\d+)", low)
    if m_num:
        char_name = CG_PREFIX_NAMES.get(m_num.group(1), "事件插画")
        return f"{char_name}·剧情插画 {m_num.group(2)}"
    prefix = low.split("_", 1)[0]
    return CG_PREFIX_NAMES.get(prefix, "事件插画")


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _extract_jpeg_asset(
    nsa: engine_nsa.StandardNsa,
    entry: engine_nsa.NsaEntry,
    dst_path: Path,
    max_width: int = 1280,
) -> tuple[int, int]:
    """Extract one NSA image entry as RGB JPEG, skipping re-encode if already present."""
    if dst_path.is_file() and dst_path.stat().st_size > 0:
        with Image.open(dst_path) as im:
            return im.size

    raw = nsa.read_entry(entry)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw)) as im:
        if im.mode != "RGB":
            im = im.convert("RGB")
        if im.width > max_width:
            new_h = max(1, round(im.height * (max_width / im.width)))
            resample = getattr(Image, "Resampling", Image).LANCZOS
            im = im.resize((max_width, new_h), resample)
        im.save(dst_path, format="JPEG", quality=82, optimize=True)
        return im.size


def extract_tsukihime_assets(
    nsa_path: Path = DEFAULT_NSA_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Extract cover, all Event CGs, and gallery `cmo_*` images from `arc.nsa`."""
    if not nsa_path.is_file():
        return [], {}

    nsa = engine_nsa.StandardNsa(nsa_path)
    selected: list[tuple[engine_nsa.NsaEntry, bool]] = []

    cover_entry = nsa.get_entry(COVER_ENTRY)
    if cover_entry is not None:
        selected.append((cover_entry, True))

    event_entries = sorted(
        (
            e for e in nsa.list_entries("image\\event\\")
            if e.name.lower().endswith(".jpg")
        ),
        key=lambda e: Path(e.name.replace("\\", "/")).stem.lower(),
    )
    for e in event_entries:
        selected.append((e, False))

    cmo_entries = sorted(
        (
            e for e in nsa.list_entries("image\\bg\\")
            if Path(e.name.replace("\\", "/")).name.lower() in GALLERY_CMO_FILES
        ),
        key=lambda e: Path(e.name.replace("\\", "/")).stem.lower(),
    )
    for e in cmo_entries:
        selected.append((e, False))

    # Group non-cover entries to assign variant_idx sorted by filename
    grouped: dict[str, list[tuple[str, engine_nsa.NsaEntry, str, str, int, int]]] = defaultdict(list)
    cover_record: dict[str, Any] | None = None

    for entry, is_cover in selected:
        fname = Path(entry.name.replace("\\", "/")).name.lower()
        stem = Path(fname).stem.lower()
        dst_path = assets_dir / fname
        w, h = _extract_jpeg_asset(nsa, entry, dst_path)
        rel_path = _to_rel_path(dst_path)
        if is_cover:
            cover_record = {
                "asset_id": stem,
                "group_id": "cover",
                "variant_idx": 0,
                "rel_path": rel_path,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": _make_cg_caption(stem),
                "is_cover": 1,
            }
        else:
            gid = _cg_group_id(stem)
            grouped[gid].append((fname, entry, stem, rel_path, w, h))

    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    if cover_record is not None:
        assets.append(cover_record)

    for gid in sorted(grouped):
        items = sorted(grouped[gid], key=lambda x: x[0])
        for v_idx, (_fname, _entry, stem, rel_path, w, h) in enumerate(items):
            rec = {
                "asset_id": stem,
                "group_id": gid,
                "variant_idx": v_idx,
                "rel_path": rel_path,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": _make_cg_caption(stem),
                "is_cover": 0,
            }
            assets.append(rec)
            by_id[stem] = rec

    return assets, by_id


def _inject_cg_markers(s_body: str, assets_by_id: dict[str, dict[str, Any]]) -> str:
    """Replace target `bg "image\\event\\..."` and gallery `cmo_*` commands with markers."""
    if not assets_by_id:
        return s_body
    out_lines: list[str] = []
    for line in s_body.splitlines():
        m = re.match(r'^\s*bg\s+"([^"]+)"', line, re.I)
        if m:
            norm = m.group(1).replace("/", "\\").lstrip("\\").lower()
            fname = norm.rsplit("\\", 1)[-1]
            stem = Path(fname).stem.lower()
            is_target = (
                norm.startswith("image\\event\\")
                or (norm.startswith("image\\bg\\") and fname in GALLERY_CMO_FILES)
            )
            if is_target and stem in assets_by_id:
                out_lines.append(f"<<TSUKIHIME_CG:{stem}>>")
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _inject_bg_markers(s_body: str) -> str:
    """Replace location/time `bg "image\\bg\\bg_*.jpg"` commands with markers.

    Dramatic flash/effect backgrounds (`ima_*`, `image\\word\\...`) are left
    untouched so they are ignored and do not overwrite `prev_bg`.
    """
    out_lines: list[str] = []
    for line in s_body.splitlines():
        m = re.match(r'^\s*bg\s+"([^"]+)"', line, re.I)
        if m:
            norm = m.group(1).replace("/", "\\").lstrip("\\").lower()
            fname = norm.rsplit("\\", 1)[-1]
            if norm.startswith("image\\bg\\") and fname.startswith("bg_"):
                out_lines.append(f"<<TSUKIHIME_BG:{fname}>>")
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _clean_scene_records(
    s_body: str,
    assets_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Parse scene text using engine_nscripter rules, converting CG & scene-sep markers."""
    preprocessed = _inject_bg_markers(_inject_cg_markers(s_body, assets_by_id or {}))
    raw_recs = NS.parse_script(preprocessed)
    out: list[dict[str, Any]] = []
    prev_bg: str | None = None
    prose_since_sep = 0
    pending_sep = False
    for r in raw_recs:
        txt = (r.get("text") or "").strip()
        if not txt:
            continue
        if "\ufffd" in txt:
            continue
        m_bg = _BG_MARKER_RE.match(txt)
        if m_bg:
            bg_name = m_bg.group(1)
            if prev_bg is not None:
                if bg_name != prev_bg and prose_since_sep >= 2:
                    pending_sep = True
            elif prose_since_sep >= 3:
                pending_sep = True
            prev_bg = bg_name
            continue
        m_cg = _CG_MARKER_RE.match(txt)
        if m_cg and assets_by_id:
            asset = assets_by_id.get(m_cg.group(1))
            if asset is not None:
                # Avoid emitting scene_sep immediately adjacent to an Event CG
                pending_sep = False
                prose_since_sep = 0
                out.append({
                    "kind": "image",
                    "asset_id": asset["asset_id"],
                    "group_id": asset["group_id"],
                    "src": asset["rel_path"],
                    "caption": "",
                })
                continue
        kind = r.get("kind") or "text"
        if kind == "pagebreak":
            continue
        if pending_sep:
            if out and out[-1].get("kind") != "image" and not (
                out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep"
            ):
                out.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "text": "— ✦ —",
                })
            pending_sep = False
            prose_since_sep = 0
        out.append({
            "kind": kind,
            "speaker": (r.get("speaker") or "").strip(),
            "text": txt,
        })
        prose_since_sep += 1
    return out


def _make_scene_title(
    nid: str,
    records: list[dict[str, Any]],
    day_tag: str = "",
    is_ciel_lecture: bool = False,
) -> str:
    if nid in TRUE_ENDS:
        return TRUE_ENDS[nid]
    if nid in GOOD_ENDS:
        return GOOD_ENDS[nid]
    snippet = ""
    for r in records:
        if r.get("kind") == "image":
            continue
        t = re.sub(r"^[—…\s「『]+", "", r.get("text", "")).strip()
        while (t.endswith("」") and t.count("」") > t.count("「")) or (
            t.endswith("』") and t.count("』") > t.count("『")
        ):
            t = t[:-1].strip()
        if len(t) >= 4:
            if len(t) > 22:
                cut = t[:22].rstrip()
                while (cut.endswith("」") and cut.count("」") > cut.count("「")) or (
                    cut.endswith("』") and cut.count("』") > cut.count("『")
                ):
                    cut = cut[:-1].rstrip()
                snippet = cut + "…"
            else:
                snippet = t
            break
    if is_ciel_lecture:
        return f"知得留老师讲堂：{snippet}" if snippet else "知得留老师讲堂"
    prefix = f"{day_tag}·" if day_tag else ""
    if snippet:
        return f"{prefix}{snippet}"
    return f"{prefix}场景"


def _parse_block_control_flow(
    fk: str,
    f_body: str,
    skip_body: str,
    next_f_slot: str | None,
) -> dict[str, Any]:
    """Parse one `*f*` block (and optional paired `*skip*`) into scene + edges."""
    lines = f_body.splitlines()
    scene_slot: str | None = None
    gs_idx: int | None = None
    for idx, line in enumerate(lines):
        m = re.match(r"^\s*gosub\s+\*(s[A-Za-z0-9_]+)\s*$", line)
        if m:
            scene_slot = m.group(1)
            gs_idx = idx
            break

    pre_gotos: list[tuple[str, str]] = []
    if gs_idx is not None:
        for line in lines[:gs_idx]:
            ls = line.strip()
            if not ls or ls.startswith(";") or "sceneskip" in ls:
                continue
            m = re.match(r"^if\s+(.+?)\s+goto\s+\*([A-Za-z0-9_]+)\s*$", ls)
            if m:
                pre_gotos.append((m.group(1).strip(), m.group(2).strip()))

    # Collect executable tail lines after gosub *s... (or entire f_body if hub) + skip_body after return
    tail_lines: list[str] = []
    start_idx = (gs_idx + 1) if gs_idx is not None else 0
    for line in lines[start_idx:]:
        ls = line.strip()
        if not ls or ls.startswith(";"):
            continue
        if ls in (
            "!sd",
            "gosub *regard_update",
            "br",
            "该场景曾显示过。",
            "跳过吗？",
            "该场景显示过，",
            "跳过？",
            "是否接受「知得留老师的授课」？",
        ):
            continue
        if re.match(r"^(skip\s+\d+|mov\s+%1\d+,1|if\s+%sceneskip==1|selgosub\b)", ls):
            continue
        if re.match(r'^"[　\s]*[１２12]、(?:跳过|不跳过)"', ls):
            continue
        tail_lines.append(ls)

    if skip_body:
        past_return = False
        for line in skip_body.splitlines():
            ls = line.strip()
            if not ls or ls.startswith(";"):
                continue
            if not past_return:
                if ls == "return":
                    past_return = True
                continue
            if ls in ("br", "是否接受「知得留老师的授课」？"):
                continue
            tail_lines.append(ls)

    # Walk tail_lines to extract variable effects, conditional gotos, select options, unconditional gotos
    effects: dict[str, str] = {}
    out_edges: list[dict[str, Any]] = []
    in_select = False
    select_buf: list[str] = []
    has_uncond_exit = False
    is_terminal_endofplay = False
    is_ciel_prompt = "知得留老师的授课" in (f_body + "\n" + skip_body)

    def flush_select() -> None:
        nonlocal in_select, select_buf, has_uncond_exit
        if not select_buf:
            return
        stmt = " ".join(select_buf)
        for m in re.finditer(r'"([^"]+)"\s*,\s*\*([A-Za-z0-9_]+)', stmt):
            label = NS.strip_inline(m.group(1)).strip("\u3000 ")
            dst = m.group(2).strip()
            if dst == "endofplay":
                is_terminal_endofplay_local = True  # noqa: F841
                continue
            is_dead = is_ciel_prompt and bool(re.match(r"^f5\d+$", dst))
            out_edges.append({
                "dst_node": dst,
                "edge_type": "bad_end" if is_dead else "choice",
                "choice_text": f"是否接受「知得留老师的授课」？ → {label}" if is_ciel_prompt else label,
                "condition": "",
                "effects": dict(effects),
                "is_dead_end": 1 if is_dead else 0,
            })
        has_uncond_exit = True
        in_select = False
        select_buf = []

    for ls in tail_lines:
        if in_select:
            select_buf.append(ls)
            if not ls.endswith(","):
                flush_select()
            continue

        eff = translate_effect_line(ls)
        if eff is not None:
            effects[eff[0]] = eff[1]
            continue

        if ls.startswith("select"):
            in_select = True
            select_buf = [ls]
            if not ls.endswith(","):
                flush_select()
            continue

        m_if = re.match(r"^if\s+(.+?)\s+goto\s+\*([A-Za-z0-9_]+)\s*$", ls)
        if m_if:
            cond_expr, dst = m_if.group(1).strip(), m_if.group(2).strip()
            if dst == "endofplay":
                is_terminal_endofplay = True
            else:
                out_edges.append({
                    "dst_node": dst,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": translate_condition(cond_expr),
                    "effects": dict(effects),
                    "is_dead_end": 0,
                })
            continue

        m_goto = re.match(r"^goto\s+\*([A-Za-z0-9_]+)\s*$", ls)
        if m_goto:
            dst = m_goto.group(1).strip()
            has_uncond_exit = True
            if dst == "endofplay":
                is_terminal_endofplay = True
            else:
                out_edges.append({
                    "dst_node": dst,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "否则" if any(e["edge_type"] == "cond" for e in out_edges) else "",
                    "effects": dict(effects),
                    "is_dead_end": 0,
                })
            break

        if ls in ("end", "reset"):
            has_uncond_exit = True
            is_terminal_endofplay = True
            break

    if in_select:
        flush_select()

    # Handle NScripter fallthrough when no unconditional goto/select/end terminated the block
    if not has_uncond_exit and not is_terminal_endofplay and next_f_slot:
        # Check if all conditional combinations are already exhaustive (like f261/f262)
        cond_edges = [e for e in out_edges if e["edge_type"] == "cond"]
        if len(cond_edges) < 4:
            out_edges.append({
                "dst_node": next_f_slot,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "否则" if cond_edges else "",
                "effects": dict(effects),
                "is_dead_end": 0,
            })

    return {
        "node_id": fk,
        "scene_slot": scene_slot,
        "pre_gotos": pre_gotos,
        "out_edges": out_edges,
        "effects": effects,
        "is_ciel_prompt": is_ciel_prompt,
        "is_terminal_endofplay": is_terminal_endofplay,
    }


def build_tsukihime_graph(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    nsa_path: Path | None = None,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse 0.txt and return (nodes_dict, edges_list, assets, config_dict) ready for StoryGraphDB."""
    resolved_nsa = nsa_path if nsa_path is not None else script_path.parent / "arc.nsa"
    assets, assets_by_id = extract_tsukihime_assets(resolved_nsa, assets_dir)

    raw = script_path.read_bytes()
    text = NS.decode_nsc(raw)
    slots = R.split_slots(text)
    slot_dict = dict(slots)

    # Identify all f* blocks and their paired skip* blocks
    f_indices: list[tuple[int, str]] = [
        (i, k) for i, (k, _) in enumerate(slots) if k.startswith("f")
    ]
    next_f_map: dict[str, str | None] = {}
    for idx, (_, fk) in enumerate(f_indices):
        next_f_map[fk] = f_indices[idx + 1][1] if idx + 1 < len(f_indices) else None

    parsed_blocks: dict[str, dict[str, Any]] = {}
    for i, fk in f_indices:
        has_skip = i + 1 < len(slots) and slots[i + 1][0] == "skip" + fk[1:]
        skip_body = slots[i + 1][1] if has_skip else ""
        parsed_blocks[fk] = _parse_block_control_flow(
            fk, slots[i][1], skip_body, next_f_map[fk]
        )

    # Known exact-duplicate scene merges so shared prose isn't printed twice:
    # 1. f23 vs f24 (s23 == s24, only lunch option order changes when akiha_regard == 1)
    # 2. f58 vs f59 (s58 == s59, s60 == s62, s61 == s63; f59 only adds option 3 f64 when ciel_regard >= 3)
    # 3. f538 -> f537 (s537 == s538, identical Ciel-sensei lecture)
    redirect_map: dict[str, str] = {
        "f62": "f60",
        "f63": "f61",
        "f538": "f537",
    }

    # Merge f24 into f23
    if "f23" in parsed_blocks and "f24" in parsed_blocks:
        b23 = parsed_blocks["f23"]
        b24 = parsed_blocks["f24"]
        b23["pre_gotos"] = []
        for e in b23["out_edges"]:
            e["condition"] = "若秋叶好感 = 0"
        for e in b24["out_edges"]:
            ne = dict(e)
            ne["condition"] = "若秋叶好感 = 1"
            b23["out_edges"].append(ne)
        parsed_blocks.pop("f24")
        redirect_map["f24"] = "f23"

    # Merge f59 into f58
    if "f58" in parsed_blocks and "f59" in parsed_blocks:
        b58 = parsed_blocks["f58"]
        b59 = parsed_blocks["f59"]
        opt3 = [e for e in b59["out_edges"] if e["dst_node"] == "f64"]
        for e in opt3:
            ne = dict(e)
            ne["condition"] = "若希尔好感 ≥ 3（隐藏选项）"
            b58["out_edges"].append(ne)
        parsed_blocks.pop("f59")
        redirect_map["f59"] = "f58"
        if "f57" in parsed_blocks:
            parsed_blocks["f57"]["out_edges"] = [
                {
                    "dst_node": "f58",
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                }
            ]

    # Drop exact duplicate target nodes that were redirected away
    for old_nid in ("f62", "f63", "f538"):
        parsed_blocks.pop(old_nid, None)

    # Apply redirect_map to all edges and pre_gotos
    for blk in parsed_blocks.values():
        blk["pre_gotos"] = [
            (cond, redirect_map.get(dst, dst)) for cond, dst in blk["pre_gotos"]
        ]
        for e in blk["out_edges"]:
            e["dst_node"] = redirect_map.get(e["dst_node"], e["dst_node"])

    # Build nodes and split pre-gosub conditional gates into `{nid}__gate` hub nodes
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    gate_redirects: dict[str, str] = {}

    for fk, blk in parsed_blocks.items():
        scene_slot = blk["scene_slot"]
        recs: list[dict[str, Any]] = []
        day_tag = ""
        if scene_slot and scene_slot in slot_dict:
            s_body = slot_dict[scene_slot]
            day_tag = _extract_day_tag(s_body)
            recs = _clean_scene_records(s_body, assets_by_id)

        is_ciel_lecture = bool(re.match(r"^f5(?:1[1-9]|[234]\d)$", fk))
        if fk in TRUE_ENDS:
            ntype = "end_true"
        elif fk in GOOD_ENDS:
            ntype = "end_good"
        elif is_ciel_lecture or fk == "f510":
            ntype = "end_bad"
        elif not recs:
            ntype = "hub"
        else:
            ntype = "scene"

        title = _make_scene_title(fk, recs, day_tag=day_tag, is_ciel_lecture=is_ciel_lecture)
        if not recs and fk not in TRUE_ENDS and fk not in GOOD_ENDS:
            if fk == "f46b":
                title = "远月（里侧）路线分歧判定"
            elif fk == "f117":
                title = "第五夜梦境人物选择（全路线解锁）"
            elif fk == "f242half":
                title = "弓塚五月告白抉择"
            elif fk == "f411":
                title = "翡翠线结局呼唤名字抉择"
            elif fk.endswith("half") or fk.startswith("f338"):
                title = "事件分支判定"
            else:
                title = "剧情判定点"

        nodes[fk] = {
            "node_id": fk,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

        if blk["pre_gotos"] and recs:
            gate_id = f"{fk}__gate"
            gate_redirects[fk] = gate_id
            gate_title = (
                "近月路线判定（爱尔奎特线 / 希尔线）"
                if fk == "f135"
                else "前置条件分支"
            )
            nodes[gate_id] = {
                "node_id": gate_id,
                "title": gate_title,
                "node_type": "hub",
                "records": [],
            }
            for order_idx, (cond_expr, dst) in enumerate(blk["pre_gotos"]):
                edges.append({
                    "src_node": gate_id,
                    "dst_node": dst,
                    "order_idx": order_idx,
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": translate_condition(cond_expr),
                    "effects": {},
                    "is_dead_end": 0,
                })
            edges.append({
                "src_node": gate_id,
                "dst_node": fk,
                "order_idx": len(blk["pre_gotos"]),
                "edge_type": "cond",
                "choice_text": "",
                "condition": "否则",
                "effects": {},
                "is_dead_end": 0,
            })

    # Emit edges for all parsed blocks, routing incoming edges through gate_redirects if applicable
    for fk, blk in parsed_blocks.items():
        for order_idx, e in enumerate(blk["out_edges"]):
            dst = e["dst_node"]
            if dst in gate_redirects:
                dst = gate_redirects[dst]
            if dst not in nodes:
                continue
            edges.append({
                "src_node": fk,
                "dst_node": dst,
                "order_idx": order_idx,
                "edge_type": e["edge_type"],
                "choice_text": e["choice_text"],
                "condition": e["condition"],
                "effects": e["effects"],
                "is_dead_end": e["is_dead_end"],
            })

    # Also redirect gate-internal cond targets if any gate target itself has a gate
    for e in edges:
        if e["src_node"].endswith("__gate") and e["dst_node"] in gate_redirects and e["dst_node"] != e["src_node"].removesuffix("__gate"):
            e["dst_node"] = gate_redirects[e["dst_node"]]

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "parts": [
            {
                "id": "part1_common",
                "title": "第一部　全线共通段（第一日）",
                "entry": "f20",
                "stop_nodes": ["f47a", "f46b"],
            },
            {
                "id": "part2_near_common",
                "title": "第二部　近月（表侧）共通段",
                "entry": "f47a",
                "stop_nodes": ["f135", "f244"],
            },
            {
                "id": "part2_arcueid",
                "title": "近月：爱尔奎特线",
                "entry": "f135",
            },
            {
                "id": "part2_ciel",
                "title": "近月：希尔线",
                "entry": "f244",
            },
            {
                "id": "part3_far_common",
                "title": "第三部　远月（里侧）共通段",
                "entry": "f46b",
                "stop_nodes": ["f322", "f323", "f324", "f326", "f327", "f328", "f386"],
            },
            {
                "id": "part3_akiha",
                "title": "远月：秋叶线",
                "entry": "f322",
            },
            {
                "id": "part3_hisui",
                "title": "远月：翡翠线",
                "entry": "f323",
            },
            {
                "id": "part3_kohaku",
                "title": "远月：琥珀线",
                "entry": "f324",
            },
        ],
        "divergences": [
            {
                "node_id": "f46",
                "branches": [
                    {"dst_node": "f47a", "part_id": "part2_near_common"},
                    {"dst_node": "f46b", "part_id": "part3_far_common"},
                ],
            },
            {
                "node_id": "f135__gate",
                "branches": [
                    {"dst_node": "f135", "part_id": "part2_arcueid"},
                    {"dst_node": "f244", "part_id": "part2_ciel"},
                ],
            },
            {
                "node_id": "f321",
                "branches": [
                    {"dst_node": "f322", "part_id": "part3_akiha"},
                    {"dst_node": "f323", "part_id": "part3_hisui"},
                    {"dst_node": "f324", "part_id": "part3_kohaku"},
                ],
            },
        ],
        "long_forks": [
            {
                "src_node": "f104",
                "chapter_title": "【选项分歧点：近月第四、五日长分流（爱尔奎特侧 / 希尔侧）】",
                "merge_title": "近月共通线合流：第五夜抉择",
                "branch_titles": {
                    "f105": "爱尔奎特侧（未协助希尔，%flg2 = 0）",
                    "f106": "希尔侧（曾协助希尔或赴约，%flg2 ≥ 1）",
                },
                "backlinks": {
                    "f105": ["part2_arcueid"],
                    "f106": ["part2_ciel"],
                },
            }
        ],
        "walkthrough_routes": [
            {
                "id": "route_arcueid",
                "part_title": "第一部　爱尔奎特线",
                "divider_title": "■ 爱尔奎特线",
                "entry": "f135",
                "target_ends": ["f52a"],
                "clear_effects": {
                    "已通关爱尔奎特线": "+1",
                    "已通关爱尔奎特 True End": "+1",
                    "已通关路线数": "+1",
                },
            },
            {
                "id": "route_ciel",
                "part_title": "第二部　希耶尔线",
                "divider_title": "■ 希耶尔线",
                "entry": "f244",
                "target_ends": ["f310"],
                "clear_effects": {
                    "已通关希尔线": "+1",
                    "已通关路线数": "+1",
                },
            },
            {
                "id": "route_akiha",
                "part_title": "第三部　秋叶线",
                "divider_title": "■ 秋叶线",
                "entry": "f322",
                "target_ends": ["f385"],
                "clear_effects": {
                    "已通关秋叶线": "+1",
                    "已通关路线数": "+1",
                },
            },
            {
                "id": "route_hisui",
                "part_title": "第四部　翡翠线",
                "divider_title": "■ 翡翠线",
                "entry": "f323",
                "target_ends": ["f412"],
                "clear_effects": {
                    "已通关翡翠线": "+1",
                    "已通关路线数": "+1",
                },
            },
            {
                "id": "route_kohaku",
                "part_title": "第五部　琥珀线",
                "divider_title": "■ 琥珀线",
                "entry": "f324",
                "target_ends": ["f429"],
                "clear_effects": {
                    "已通关琥珀线": "+1",
                    "已通关路线数": "+1",
                },
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nscripter",
        "entry_node": "f20",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def import_to_db(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    nsa_path: Path | None = None,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse 0.txt and store it into StoryGraphDB, returning database stats."""
    payload = build_tsukihime_graph(script_path, nsa_path=nsa_path, assets_dir=assets_dir)
    db = StoryGraphDB(db_path)
    db.replace_book(
        book_id=payload["book_id"],
        title=payload["title"],
        engine=payload["engine"],
        entry_node=payload["entry_node"],
        config=payload["config"],
        nodes=payload["nodes"],
        edges=payload["edges"],
        assets=payload["assets"],
    )
    return db.get_stats(payload["book_id"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import Tsukihime 0.txt into StoryGraphDB")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_PATH, help="Path to 0.txt")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite DB")
    args = parser.parse_args(argv)

    stats = import_to_db(args.script, args.db)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
