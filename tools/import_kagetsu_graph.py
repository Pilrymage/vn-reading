#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the full Kagetsu Tohya (《歌月十夜》) nscript.dat control-flow graph into StoryGraphDB.

Parses all `*f*` routing blocks and their paired `*s*` dialogue/narration scenes,
plus the Twilight prologue/epilogue (`*twilight_op*`, `*twilight_ep`), Dream Ten Nights
(`*yume01`..`*yume10` + `selgosub` child scenes `*s544`..`*s546`), Yoiyumetsuki
(`*yoiyumetsuki`), Summer Remnants (`*summer_*`), Teach Me Ciel-sensei
(`*ciel_teacher_1`..`5` + `*s548`..`*s556`), and Kohaku's Quizzes (`*quiz1`..`*quiz3`),
and stores the complete directed multigraph for `book_id="060-Kagetsu Tohya"`
into `data/story_graphs.sqlite`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nscripter as NS  # noqa: E402
import nscripter_route as R  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

DEFAULT_SCRIPT_PATH = Path(r"F:\Galgame\_extract\060-Kagetsu Tohya\月姬 歌月十夜\nscript.dat")
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / "060-Kagetsu Tohya"
BOOK_ID = "060-Kagetsu Tohya"
BOOK_TITLE = "歌月十夜（完全攻略版）"

_CG_MARKER_RE = re.compile(r"^<<KAGETSU_CG:([A-Za-z0-9_.-]+)>>$")
_BG_MARKER_RE = re.compile(r"^<<KAGETSU_BG:([A-Za-z0-9_.-]+)>>$")

CG_PREFIX_NAMES: dict[str, str] = {
    "cel": "希尔",
    "ren": "莲",
    "yume": "歌月十夜",
    "cmo": "回忆插画",
}
CG_KIND_NAMES: dict[str, str] = {
    "e": "剧情插画",
    "h": "特别剧情",
}

BAD_END_NODES: frozenset[str] = frozenset({
    "f506",
    "f508",
    "f510",
    "f100",
    "f120",
    "f255",
    "f137",
    "f200",
    "f232__dead",
})

MANUAL_SCENE_TITLES: dict[str, str] = {
    "s1": "第一日・初醒的清晨",
    "s2": "宅邸・清晨行动选择",
    "s3": "上学・清晨行动选择",
    "s243": "文化祭・下午・校内徘徊",
    "s520": "序章・黄昏的交叉口",
    "s521": "序章・转过身去的早晨",
    "s522": "尾声前奏・冲出货车前",
    "s523": "尾声・黄昏草月",
}

STANDALONE_TITLES: dict[str, str] = {
    "yume01": "第一夜：加油！知得留老师",
    "yume02": "第二夜：宵待闲话",
    "yume03": "第三夜：朱红之月",
    "yume04": "第四夜：红色鬼神",
    "yume05": "第五夜：七子SOS！",
    "yume06": "第六夜：妹切草",
    "yume07": "第七夜：死神之花",
    "yume08": "第八夜：翡翠酱、反转冲动！",
    "yume09": "第九夜：远野家的文字游戏",
    "yume10": "第十夜：黎明",
    "yoiyumetsuki": "宵梦月",
    "summer_ark": "夏之名残・爱尔奎特",
    "summer_ciel": "夏之名残・希耶尔",
    "summer_akiha": "夏之名残・秋叶",
    "summer_hisui": "夏之名残・翡翠",
    "summer_kohaku": "夏之名残・琥珀",
    "ciel_teacher_1": "知得留老师教室・其一",
    "ciel_teacher_2": "知得留老师教室・其二",
    "ciel_teacher_3": "知得留老师教室・其三",
    "ciel_teacher_4": "知得留老师教室・其四",
    "ciel_teacher_5": "知得留老师教室・其五",
    "s544": "第七夜分支：找琥珀",
    "s545": "第七夜分支：找翡翠",
    "s546": "第七夜分支：两人一同",
    "s548": "课程分支：骨灰级讲座（其一）",
    "s549": "课程分支：菜鸟讲座（其一）",
    "s550": "课程分支：骨灰级讲座（其二）",
    "s551": "课程分支：菜鸟讲座（其二）",
    "s552": "课程分支：骨灰级讲座（其三）",
    "s553": "课程分支：菜鸟讲座（其三）",
    "s554": "课程分支：没有结束的原因",
    "s555": "课程分支：最后的圣域提示",
    "s556": "课程分支：隐藏秘密揭晓",
    "quiz1": "琥珀的问答（一）：夏祭",
    "quiz2": "琥珀的问答（二）：月姬本篇",
    "quiz3": "琥珀的问答（三）：一般教养",
}

VAR_NAMES: dict[str, str] = {
    "ark_point": "爱尔奎特好感",
    "ciel_point": "希尔好感",
    "akiha_point": "秋叶好感",
    "hisui_point": "翡翠好感",
    "akira_point": "小晶好感",
    "ren_point": "莲好感",
    "kaibyo_point": "怪猫线索点",
    "kagi_point": "核心钥匙点",
    "gojitsudan_point": "后日谈点数",
    "nanako_point": "七子点数",
    "kissa_point": "蛋糕茶馆点数",
    "kashiisyo_point": "服装出租屋点数",
    "eigakan_point": "电影馆点数",
    "syashin_point": "照片线索点",
    "bunka_info_point": "文化祭情报点",
    "onemu_point": "犯困点数",
    "answer_point": "问答得分",
    "flg1": "街道少女初遇标记(%flg1)",
    "flg2": "猫猫结局完成标记(%flg2)",
    "flg3": "夜晚散步调查标记(%flg3)",
    "flg4": "夜之探索标记(%flg4)",
    "flg5": "阶段5开启标记(%flg5)",
    "flg6": "幽闭噩梦经历标记(%flg6)",
    "flg7": "七夜击退标记(%flg7)",
    "flg8": "核心路线通关标记(%flg8)",
    "flgA": "爱尔奎特侧事件标记(%flgA)",
    "flgB": "魔术师之梦Ⅰ已读(%flgB)",
    "flgC": "学校夜晚线索标记(%flgC)",
    "flgD": "魔术师之梦Ⅱ已读(%flgD)",
    "flgE": "希尔线索标记(%flgE)",
    "flgF": "夜之森林线索标记(%flgF)",
    "flgG": "假日外出线索标记(%flgG)",
    "flgH": "放学后巷线索标记(%flgH)",
    "flgI": "放学街区线索标记(%flgI)",
    "flgK": "白日梦线索标记(%flgK)",
    "flgL": "黄昏街道线索标记(%flgL)",
    "flgM": "第二周目开启标记(%flgM)",
    "flgN": "放学后线索标记(%flgN)",
    "flgO": "文化祭解锁标记(%flgO)",
    "flgP": "时南医院线索标记(%flgP)",
    "flgQ": "体育祭解锁标记(%flgQ)",
    "flgZ": "猫猫结局前置标记(%flgZ)",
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
    return f"{lhs_zh} {OP_MAP.get(op, op)} {rhs_zh}"


def translate_condition(expr: str) -> str:
    """Convert an NScripter `if` expression into readable Chinese."""
    parts = [p.strip() for p in re.split(r"&&", expr.strip()) if p.strip()]
    if not parts:
        return expr.strip()
    return "若" + " 且 ".join(_translate_single_clause(p) for p in parts)


def _is_ignored_var(var: str) -> bool:
    return bool(
        re.match(r"^1\d{3}$", var)
        or var.startswith(("pointflg", "guest_image", "yume", "fin_", "twilight_"))
        or var in ("sceneskip", "yesno", "ecgworks")
    )


def translate_effect_line(line: str) -> tuple[str, str] | None:
    """Parse `inc`/`dec`/`add`/`sub`/`mov` (and `notif ... inc ...:inc ...`) into (key, change)."""
    ls = line.strip()
    # Handle `notif %pointflgX>=1 inc %var:inc %pointflgX` or `add %var,N:inc %pointflgX`
    m_notif = re.match(r"^notif\s+\S+\s+(.+)$", ls)
    if m_notif:
        for sub in m_notif.group(1).split(":"):
            res = translate_effect_line(sub.strip())
            if res is not None:
                return res
        return None

    m = re.match(r"^(inc|dec)\s+%([A-Za-z0-9_]+)$", ls)
    if m:
        op, var = m.group(1), m.group(2)
        if _is_ignored_var(var):
            return None
        return _fmt_var(var), ("+1" if op == "inc" else "-1")

    m = re.match(r"^(add|sub|mov)\s+%([A-Za-z0-9_]+)\s*,\s*(-?\d+)$", ls)
    if m:
        op, var, val = m.group(1), m.group(2), m.group(3)
        if _is_ignored_var(var):
            return None
        if op == "add":
            return _fmt_var(var), f"+{val}"
        if op == "sub":
            return _fmt_var(var), f"-{val}"
        return _fmt_var(var), f"={val}"
    return None


def _make_cg_caption(stem: str) -> str:
    low = stem.lower()
    if low == "cover":
        return "歌月十夜 封面"
    m_cmo = re.match(r"^cmo_(\d+[a-z]?)$", low)
    if m_cmo:
        return f"回忆插画 {m_cmo.group(1)}"
    m_ev = re.match(r"^([a-z]+)_([efh])(\d+[a-z]?)$", low)
    if m_ev:
        char_name = CG_PREFIX_NAMES.get(m_ev.group(1), "事件插画")
        kind_name = CG_KIND_NAMES.get(m_ev.group(2), "插画")
        return f"{char_name}·{kind_name} {m_ev.group(3)}"
    prefix = low.split("_", 1)[0]
    return CG_PREFIX_NAMES.get(prefix, stem)


def load_kagetsu_assets(
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load `manifest.json` from `data/cg_assets/060-Kagetsu Tohya`."""
    manifest_path = assets_dir / "manifest.json"
    if not manifest_path.is_file():
        return [], {}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip().lower()
        if not aid:
            continue
        rec = {
            "asset_id": aid,
            "group_id": str(item.get("group_id") or aid).strip(),
            "variant_idx": int(item.get("variant_idx", 0)),
            "rel_path": str(item.get("rel_path") or "").strip(),
            "mime": str(item.get("mime") or "image/jpeg").strip(),
            "width": int(item.get("width", 0)),
            "height": int(item.get("height", 0)),
            "caption": _make_cg_caption(aid),
            "is_cover": int(item.get("is_cover", 0)),
        }
        assets.append(rec)
        if not rec["is_cover"]:
            by_id[aid] = rec
    return assets, by_id


def _strip_comment(line: str) -> str:
    """Strip NScripter `;...` comments while respecting quoted strings."""
    s = line.strip()
    if not s or s.startswith(";"):
        return ""
    in_quotes = False
    for i, ch in enumerate(s):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ";" and not in_quotes:
            return s[:i].strip()
    return s


def _extract_kagetsu_scene_title(sk: str, s_body: str) -> str:
    """Extract clean Chinese scene title from Kagetsu skip prompt or fallback."""
    if sk in MANUAL_SCENE_TITLES:
        return MANUAL_SCENE_TITLES[sk]
    pat_bracket = re.compile(r"[「『【]([^」』】]+)[」』】]")
    for line in s_body.splitlines()[:14]:
        ls = line.strip()
        if not ls or ls.startswith(";"):
            continue
        if any(w in ls for w in ("显示", "场景", "事件")):
            m = pat_bracket.search(ls)
            if m:
                cleaned = re.sub(r"\s+", " ", m.group(1)).strip(" 　")
                if cleaned:
                    return cleaned
    return ""


def _strip_skip_header(s_body: str) -> str:
    """Drop NScripter `if %sceneskip==1 ... selnum %yesno ... return` boilerplate."""
    lines = s_body.splitlines()
    has_selnum = any("selnum %yesno" in l for l in lines[:18])
    if has_selnum:
        for idx, l in enumerate(lines[:20]):
            if l.strip() == "return":
                return "\n".join(lines[idx + 1 :])
    # Also strip standalone `if %sceneskip==1` guard line (e.g. s523)
    out = [l for i, l in enumerate(lines) if not (i < 5 and "%sceneskip==1" in l)]
    return "\n".join(out)


def _inject_cg_markers(s_body: str, assets_by_id: dict[str, dict[str, Any]]) -> str:
    """Replace `bg` commands referencing manifest CGs with `<<KAGETSU_CG:stem>>`."""
    if not assets_by_id:
        return s_body
    out_lines: list[str] = []
    for line in s_body.splitlines():
        clean = _strip_comment(line)
        m = re.match(r'^bg\s+"([^"]+)"', clean, re.I)
        if m:
            norm = m.group(1).replace("/", "\\").lstrip("\\").lower()
            fname = norm.rsplit("\\", 1)[-1]
            stem = Path(fname).stem.lower()
            is_target = norm.startswith(("image\\event\\", "image\\bg\\"))
            if is_target and stem in assets_by_id:
                out_lines.append(f"<<KAGETSU_CG:{stem}>>")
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
        clean = _strip_comment(line)
        m = re.match(r'^bg\s+"([^"]+)"', clean, re.I)
        if m:
            norm = m.group(1).replace("/", "\\").lstrip("\\").lower()
            fname = norm.rsplit("\\", 1)[-1]
            if norm.startswith("image\\bg\\") and fname.startswith("bg_"):
                out_lines.append(f"<<KAGETSU_BG:{fname}>>")
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _clean_scene_records(
    s_body: str,
    assets_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Parse scene text using engine_nscripter rules, converting CG & scene-sep markers."""
    stripped = _strip_skip_header(s_body)
    preprocessed = _inject_bg_markers(_inject_cg_markers(stripped, assets_by_id or {}))
    raw_recs = NS.parse_script(preprocessed)
    out: list[dict[str, Any]] = []
    prev_bg: str | None = None
    prose_since_sep = 0
    pending_sep = False
    for r in raw_recs:
        txt = (r.get("text") or "").strip()
        if not txt or "\ufffd" in txt:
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
    extracted_title: str = "",
) -> str:
    if extracted_title:
        return extracted_title
    for r in records:
        if r.get("kind") in ("image", "section"):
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
                return cut + "…"
            return t
    return f"场景（{nid}）"


def _parse_f_block_control_flow(fk: str, f_body: str) -> dict[str, Any]:
    """Parse one `*f*` block (with `;` comments stripped) into scene slot + outgoing edges."""
    clean_lines = [_strip_comment(line) for line in f_body.splitlines()]
    clean_lines = [ls for ls in clean_lines if ls]

    scene_slot: str | None = None
    gs_idx: int | None = None
    for idx, ls in enumerate(clean_lines):
        m = re.match(r"^gosub\s+\*(s\d+[a-z]*)$", ls)
        if m:
            scene_slot = m.group(1)
            gs_idx = idx
            break

    # Special case: *f250 has `if %flg6>0 skip 9` before a 7-option select and a 6-option select
    if fk == "f250":
        return {
            "node_id": fk,
            "scene_slot": scene_slot,
            "out_edges": [
                {"dst_node": "f251", "edge_type": "choice", "choice_text": "１、肯定是爱尔奎特。", "condition": "", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f251", "edge_type": "choice", "choice_text": "２、可能是Ｃｉｅｌ学姐。", "condition": "", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f251", "edge_type": "choice", "choice_text": "３、大概是秋叶吧。", "condition": "", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f251", "edge_type": "choice", "choice_text": "４、也许是翡翠。", "condition": "", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f251", "edge_type": "choice", "choice_text": "５、说不定是琥珀。", "condition": "", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f256", "edge_type": "choice", "choice_text": "６、……大概是我的幻觉吧。", "condition": "若幽闭噩梦经历标记(%flg6) = 0", "effects": {}, "is_dead_end": 0},
                {"dst_node": "f258", "edge_type": "choice", "choice_text": "７、会不会是翡翠和琥珀姐妹。", "condition": "", "effects": {}, "is_dead_end": 0},
            ],
            "effects": {},
            "has_endofplay": False,
        }

    # Special case: *f179 uses `goto $nextflow` (first-time street Len encounter)
    if fk == "f179":
        return {
            "node_id": fk,
            "scene_slot": scene_slot,
            "out_edges": [
                {
                    "dst_node": "f158",
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": {"街道少女初遇标记(%flg1)": "+1"},
                    "is_dead_end": 0,
                }
            ],
            "effects": {"街道少女初遇标记(%flg1)": "+1"},
            "has_endofplay": False,
        }

    # Special case: *f135 calls `gosub *quiz` and branches on %answer_point>=10
    if fk == "f135":
        return {
            "node_id": fk,
            "scene_slot": scene_slot,
            "out_edges": [
                {
                    "dst_node": "f136",
                    "edge_type": "cond",
                    "choice_text": "",
                    "condition": "若问答得分 ≥ 10（全问正解）",
                    "effects": {},
                    "is_dead_end": 0,
                },
                {
                    "dst_node": "f137",
                    "edge_type": "bad_end",
                    "choice_text": "",
                    "condition": "否则（问答未全对）",
                    "effects": {},
                    "is_dead_end": 1,
                },
            ],
            "effects": {},
            "has_endofplay": False,
        }

    # Walk all executable lines (after gosub if present, else entire block)
    start_idx = (gs_idx + 1) if gs_idx is not None else 0
    effects: dict[str, str] = {}
    out_edges: list[dict[str, Any]] = []
    in_select = False
    select_buf: list[str] = []
    has_endofplay = False

    def flush_select() -> None:
        nonlocal in_select, select_buf
        if not select_buf:
            return
        stmt = " ".join(select_buf)
        for m in re.finditer(r'"([^"]+)"\s*,\s*\*([A-Za-z0-9_]+)', stmt):
            label = NS.strip_inline(m.group(1)).strip("\u3000 ")
            dst = m.group(2).strip()
            is_dead = 1 if dst in BAD_END_NODES else 0
            out_edges.append({
                "dst_node": dst,
                "edge_type": "bad_end" if is_dead else "choice",
                "choice_text": label,
                "condition": "",
                "effects": dict(effects),
                "is_dead_end": is_dead,
            })
        in_select = False
        select_buf = []

    for ls in clean_lines[start_idx:]:
        if in_select:
            select_buf.append(ls)
            if not ls.endswith(","):
                flush_select()
            continue

        if ls in ("!sd", "br") or re.match(r"^mov\s+\$nextflow\s*,", ls):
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
                has_endofplay = True
            else:
                is_dead = 1 if dst in BAD_END_NODES else 0
                out_edges.append({
                    "dst_node": dst,
                    "edge_type": "bad_end" if is_dead else "cond",
                    "choice_text": "",
                    "condition": translate_condition(cond_expr),
                    "effects": dict(effects),
                    "is_dead_end": is_dead,
                })
            continue

        m_goto = re.match(r"^goto\s+\*([A-Za-z0-9_]+)\s*$", ls)
        if m_goto:
            dst = m_goto.group(1).strip()
            if dst == "endofplay":
                has_endofplay = True
                if fk == "f232":
                    out_edges.append({
                        "dst_node": "f232__dead",
                        "edge_type": "bad_end",
                        "choice_text": "",
                        "condition": "否则（未获得任何祭典店铺点数）",
                        "effects": dict(effects),
                        "is_dead_end": 1,
                    })
            else:
                is_dead = 1 if dst in BAD_END_NODES else 0
                cond = "否则" if any(e["edge_type"] in ("cond", "bad_end") for e in out_edges) else ""
                out_edges.append({
                    "dst_node": dst,
                    "edge_type": "bad_end" if is_dead else "jump",
                    "choice_text": "",
                    "condition": cond,
                    "effects": dict(effects),
                    "is_dead_end": is_dead,
                })
            break

    if in_select:
        flush_select()

    return {
        "node_id": fk,
        "scene_slot": scene_slot,
        "out_edges": out_edges,
        "effects": effects,
        "has_endofplay": has_endofplay,
    }


def _build_quiz_records(
    qn: int,
    slot_dict: dict[str, str],
    assets_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Combine `quiz{qn}` intro + `quiz{qn}_1`..`quiz{qn}_10` into clean sequential records."""
    recs: list[dict[str, Any]] = []
    intro_body = slot_dict.get(f"quiz{qn}", "")
    recs.extend(_clean_scene_records(intro_body, assets_by_id))

    for i in range(1, 11):
        q_lbl = f"quiz{qn}_{i}"
        q_body = slot_dict.get(q_lbl, "")
        if not q_body:
            continue
        recs.append({
            "kind": "section",
            "role": "branch_item",
            "text": f"【第 {i} 题】",
        })
        q_recs = _clean_scene_records(q_body, assets_by_id)
        # Annotate the correct choice based on `*quiz{qn}_{i}true`
        true_labels: set[str] = set()
        for m in re.finditer(rf'"([^"]+)"\s*,\s*\*quiz{qn}_{i}true\b', q_body):
            true_labels.add(NS.strip_inline(m.group(1)).strip("\u3000 "))
        for r in q_recs:
            if r.get("kind") == "choice" and r.get("text") in true_labels:
                r = dict(r)
                r["text"] = f"{r['text']}（正解）"
            recs.append(r)
    return recs


def build_kagetsu_graph(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse Kagetsu Tohya `nscript.dat` and return StoryGraphDB payload."""
    assets, assets_by_id = load_kagetsu_assets(assets_dir)
    raw = script_path.read_bytes()
    text = NS.decode_nsc(raw)
    slots = R.split_slots(text)
    slot_dict = dict(slots)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    # 1. Parse all *f* blocks
    f_labels = [k for k, _ in slots if re.match(r"^f\d+[a-z]*$", k)]
    terminal_effects: dict[str, dict[str, str]] = {}
    for fk in f_labels:
        blk = _parse_f_block_control_flow(fk, slot_dict[fk])
        if blk["effects"] and not blk["out_edges"]:
            terminal_effects[fk] = dict(blk["effects"])
        sk = blk["scene_slot"]
        recs: list[dict[str, Any]] = []
        ext_title = ""
        if sk and sk in slot_dict:
            s_body = slot_dict[sk]
            ext_title = _extract_kagetsu_scene_title(sk, s_body)
            recs = _clean_scene_records(s_body, assets_by_id)

        if fk == "f179" and recs:
            recs.append({
                "kind": "section",
                "role": "fork_note",
                "text": "（注：首次在街上遇见少女时触发此段；若从其他休日分支触发，则各自返回原路线后续）",
            })

        if fk in BAD_END_NODES:
            ntype = "end_bad"
        elif not recs:
            ntype = "hub"
        else:
            ntype = "scene"

        title = _make_scene_title(fk, recs, extracted_title=ext_title)
        if not recs:
            if fk == "f500":
                title = "每日循环入口判定"
            elif fk == "f21":
                title = "早晨上课路线判定"
            elif fk == "f67":
                title = "放学后黄昏归途判定"
            elif fk == "f232":
                title = "文化祭帮忙店铺判定"
            elif fk == "f154":
                title = "休日外出地点选择判定"
            else:
                title = f"剧情分支判定（{fk}）"

        nodes[fk] = {
            "node_id": fk,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }
        for order_idx, e in enumerate(blk["out_edges"]):
            edges.append({
                "src_node": fk,
                "dst_node": e["dst_node"],
                "order_idx": order_idx,
                "edge_type": e["edge_type"],
                "choice_text": e["choice_text"],
                "condition": e["condition"],
                "effects": e["effects"],
                "is_dead_end": e["is_dead_end"],
            })

    # Synthetic dead-end child for f232 fallback ("你怎么来这里了。出错了。")
    nodes["f232__dead"] = {
        "node_id": "f232__dead",
        "title": "文化祭帮忙异常分支",
        "node_type": "end_bad",
        "records": [
            {"kind": "text", "speaker": "", "text": "你怎么来这里了。"},
            {"kind": "text", "speaker": "", "text": "出错了。"},
        ],
    }

    # 2. Parse Twilight OP/EP (`twilight_op`, `twilight_op_2`, `twilight_op_3`, `twilight_ep`)
    twilight_defs = [
        ("twilight_op", "s520", "scene"),
        ("twilight_op_2", "s521", "scene"),
        ("twilight_op_3", "s522", "scene"),
        ("twilight_ep", "s523", "end_true"),
    ]
    for nid, sk, ntype in twilight_defs:
        s_body = slot_dict.get(sk, "")
        ext_title = _extract_kagetsu_scene_title(sk, s_body)
        recs = _clean_scene_records(s_body, assets_by_id)
        nodes[nid] = {
            "node_id": nid,
            "title": ext_title or nid,
            "node_type": ntype,
            "records": recs,
        }

    edges.extend([
        {
            "src_node": "twilight_op",
            "dst_node": "twilight_op_2",
            "order_idx": 0,
            "edge_type": "choice",
            "choice_text": "１、转向爱尔奎特。",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        },
        {
            "src_node": "twilight_op",
            "dst_node": "twilight_op_3",
            "order_idx": 1,
            "edge_type": "choice",
            "choice_text": "２、冲出重型货车前面。",
            "condition": "若核心路线通关标记(%flg8) ≥ 1",
            "effects": {},
            "is_dead_end": 0,
        },
        {
            "src_node": "twilight_op_2",
            "dst_node": "f500",
            "order_idx": 0,
            "edge_type": "jump",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        },
        {
            "src_node": "twilight_op_3",
            "dst_node": "twilight_ep",
            "order_idx": 0,
            "edge_type": "jump",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        },
    ])

    # 3. Parse Standalone Anthologies:
    # 3a. Dream Ten Nights (`yume01`..`yume10` + `s544`..`s546`)
    for i in range(1, 11):
        yk = f"yume{i:02d}"
        y_body = slot_dict.get(yk, "")
        m_gs = re.search(r"gosub\s+\*(s\d+)", y_body)
        sk = m_gs.group(1) if m_gs else ""
        recs = _clean_scene_records(slot_dict.get(sk, ""), assets_by_id) if sk else []
        nodes[yk] = {
            "node_id": yk,
            "title": STANDALONE_TITLES[yk],
            "node_type": "scene",
            "records": recs,
        }
    for sk in ("s544", "s545", "s546"):
        nodes[sk] = {
            "node_id": sk,
            "title": STANDALONE_TITLES[sk],
            "node_type": "scene",
            "records": _clean_scene_records(slot_dict.get(sk, ""), assets_by_id),
        }

    for i in range(1, 10):
        cur_y = f"yume{i:02d}"
        nxt_y = f"yume{i + 1:02d}"
        if cur_y == "yume07":
            y7_choices = [
                ("１、找琥珀。", "s544"),
                ("２、找翡翠。", "s545"),
                ("３、两人一同。", "s546"),
            ]
            for idx, (ctext, c_sk) in enumerate(y7_choices):
                edges.append({
                    "src_node": "yume07",
                    "dst_node": c_sk,
                    "order_idx": idx,
                    "edge_type": "choice",
                    "choice_text": ctext,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
                edges.append({
                    "src_node": c_sk,
                    "dst_node": "yume08",
                    "order_idx": 0,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
        else:
            edges.append({
                "src_node": cur_y,
                "dst_node": nxt_y,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # 3b. Yoiyumetsuki + Summer Remnants (`yoiyumetsuki` -> `summer_*`)
    part7_seq = [
        ("yoiyumetsuki", "s543"),
        ("summer_ark", "s538"),
        ("summer_ciel", "s539"),
        ("summer_akiha", "s540"),
        ("summer_hisui", "s541"),
        ("summer_kohaku", "s542"),
    ]
    for nid, sk in part7_seq:
        nodes[nid] = {
            "node_id": nid,
            "title": STANDALONE_TITLES[nid],
            "node_type": "scene",
            "records": _clean_scene_records(slot_dict.get(sk, ""), assets_by_id),
        }
    for i in range(len(part7_seq) - 1):
        edges.append({
            "src_node": part7_seq[i][0],
            "dst_node": part7_seq[i + 1][0],
            "order_idx": 0,
            "edge_type": "jump",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    # 3c. Teach Me Ciel-sensei (`ciel_teacher_1`..`5` + `s548`..`s556`) -> Kohaku's Quizzes (`quiz1`..`3`)
    ct_defs = [
        ("ciel_teacher_1", "s524", [("１、骨灰级", "s548"), ("２、菜鸟", "s549")], "ciel_teacher_2"),
        ("ciel_teacher_2", "s525", [("１、骨灰级", "s550"), ("２、菜鸟", "s551")], "ciel_teacher_3"),
        ("ciel_teacher_3", "s526", [("１、骨灰级", "s552"), ("２、菜鸟", "s553")], "ciel_teacher_4"),
        (
            "ciel_teacher_4",
            "s527",
            [
                ("１、……即使这样，即使是这种场合也没有结束？", "s554"),
                ("２、……啊啊啊、这游戏已经这样了还没结束？", "s555"),
            ],
            "ciel_teacher_5",
        ),
        (
            "ciel_teacher_5",
            "s547",
            [
                ("１、绝对不说。", "quiz1"),
                ("２、告诉你吧。", "s556"),
            ],
            "quiz1",
        ),
    ]
    for ct_id, main_sk, opts, nxt_id in ct_defs:
        nodes[ct_id] = {
            "node_id": ct_id,
            "title": STANDALONE_TITLES[ct_id],
            "node_type": "scene",
            "records": _clean_scene_records(slot_dict.get(main_sk, ""), assets_by_id),
        }
        for o_idx, (o_lbl, o_dst) in enumerate(opts):
            if o_dst.startswith("s") and o_dst not in nodes:
                nodes[o_dst] = {
                    "node_id": o_dst,
                    "title": STANDALONE_TITLES[o_dst],
                    "node_type": "scene",
                    "records": _clean_scene_records(slot_dict.get(o_dst, ""), assets_by_id),
                }
                edges.append({
                    "src_node": o_dst,
                    "dst_node": nxt_id,
                    "order_idx": 0,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            edges.append({
                "src_node": ct_id,
                "dst_node": o_dst,
                "order_idx": o_idx,
                "edge_type": "choice",
                "choice_text": o_lbl,
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    for qn in (1, 2, 3):
        qid = f"quiz{qn}"
        nodes[qid] = {
            "node_id": qid,
            "title": STANDALONE_TITLES[qid],
            "node_type": "scene",
            "records": _build_quiz_records(qn, slot_dict, assets_by_id),
        }
        if qn < 3:
            edges.append({
                "src_node": qid,
                "dst_node": f"quiz{qn + 1}",
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # Drop edges pointing to non-existent nodes (if any)
    edges = [e for e in edges if e["src_node"] in nodes and e["dst_node"] in nodes]

    # Propagate effects from terminal `goto *endofplay` blocks onto their incoming edges
    if terminal_effects:
        for e in edges:
            t_eff = terminal_effects.get(e["dst_node"])
            if t_eff:
                merged = dict(e.get("effects") or {})
                for k, v in t_eff.items():
                    merged.setdefault(k, v)
                e["effects"] = merged

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "parts": [
            {"id": "part1_school", "title": "第一部　本篇・学校篇", "entry": "twilight_op", "stop_nodes": ["f223", "f86", "f194", "f403", "f404", "f405", "f519", "twilight_op_3"]},
            {"id": "part2_festival", "title": "第二部　本篇・学园祭篇", "entry": "f223"},
            {"id": "part3_mansion", "title": "第三部　本篇・屋敷篇", "entry": "f86", "stop_nodes": ["f154"]},
            {"id": "part4_afterschool", "title": "第四部　本篇・放课后与休日篇", "entry": "f194", "extra_entries": ["f154"]},
            {"id": "part5_truth", "title": "第五部　本篇・真相与尾声", "entry": "f403", "extra_entries": ["f404", "f405", "f519", "twilight_op_3"]},
            {"id": "part6_yume", "title": "第六部　梦十夜", "entry": "yume01", "standalone": True},
            {"id": "part7_summer", "title": "第七部　宵梦月与夏之名残", "entry": "yoiyumetsuki", "standalone": True},
            {"id": "part8_extra", "title": "第八部　番外・知得留老师与问答", "entry": "ciel_teacher_1", "standalone": True},
        ],
        "walkthrough_routes": [
            {
                "id": "main_loop",
                "part_title": "本篇",
                "entry": "twilight_op",
                "loop_mode": True,
                "loop_hub": "f500",
            },
            {
                "id": "route_yume",
                "part_title": "梦十夜",
                "divider_title": "■ 梦十夜",
                "entry": "yume01",
                "standalone": True,
            },
            {
                "id": "route_summer",
                "part_title": "宵梦月与夏之名残",
                "divider_title": "■ 宵梦月与夏之名残",
                "entry": "yoiyumetsuki",
                "standalone": True,
            },
            {
                "id": "route_extra",
                "part_title": "番外・知得留老师与问答",
                "divider_title": "■ 知得留老师与问答",
                "entry": "ciel_teacher_1",
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nscripter",
        "entry_node": "twilight_op",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def import_to_db(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse Kagetsu Tohya `nscript.dat` and store it into StoryGraphDB."""
    payload = build_kagetsu_graph(script_path, assets_dir=assets_dir)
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
    parser = argparse.ArgumentParser(description="Import Kagetsu Tohya nscript.dat into StoryGraphDB")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_PATH, help="Path to nscript.dat")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite DB")
    args = parser.parse_args(argv)

    stats = import_to_db(args.script, args.db)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
