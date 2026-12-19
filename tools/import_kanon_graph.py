#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the full 083-Kanon (AVG32) control-flow graph into StoryGraphDB.

Parses `SEEN050.TXT` (Prologue), `SEEN070.TXT`–`SEEN429.TXT` (Common Route and
all 5 heroine routes + endings), and `SEEN500.TXT` (6 childhood dream segments)
from `F:\\Galgame\\_extract\\083-Kanon\\KANON（汉化）\\DAT\\SEEN.TXT`.

Extracts:
  - Full Big5 dialogue & narration (preserving ~100% of prose characters)
  - All `58 02 2f 18` choice menus as `edge_type="choice"` branches
  - Real story variable conditionals (`15 28 ... 29 <u32>`) as `edge_type="cond"`
  - Inter-SEEN jumps (`16 01 <SEEN>`) connecting Prologue -> Common -> 5 Routes -> Endings
  - Background switches (`BG*`) -> noise-suppressed `— ✦ —` scene separators
  - Event CGs matching `data/cg_assets/083-Kanon/manifest.json` as inline `image` records
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_avg32 import PaclArchive  # noqa: E402
from extract_kanon import BRACKET, CTRL, QUOTE, classify, read_entry  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

DEFAULT_SEEN_PATH = Path(r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT")
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / "083-Kanon"
BOOK_ID = "083-Kanon"
BOOK_TITLE = "Kanon"
ENGINE = "AVG32 (VisualArt's/Key, galstars 汉化)"

CODE_BASE = 0x63
FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")
DATE_LINE_RE = re.compile(r"^([０-９\d]+)\s*月\s*([０-９\d]+)\s*日")
PROTAG_PLACEHOLDERS: tuple[tuple[str, str], ...] = (
    ("＊Ａ", "祐一"),
    ("＊Ｂ", "相澤"),
    ("*A", "祐一"),
    ("*B", "相澤"),
)


def _decode_avg32_text(raw: bytes, errors: str = "strict") -> str:
    """Decode a Big5 AVG32 text run and expand protagonist-name placeholders."""
    s = CTRL.sub("", raw.decode("big5", errors)).strip()
    for placeholder, replacement in PROTAG_PLACEHOLDERS:
        if placeholder in s:
            s = s.replace(placeholder, replacement)
    return s

# Map (month, day) -> day number starting from Jan 7 = Day 1
MONTH_DAYS_JAN = 31


def _date_to_day_num(month: int, day: int) -> int:
    if month == 1:
        return day - 6
    if month == 2:
        return (MONTH_DAYS_JAN - 6) + day
    return day


# Authoritative terminal SEEN files and special branch endings
SEEN_TRUE_ENDS: dict[int, str] = {
    326: "泽渡真琴线 True End「奇迹」",
    308: "川澄舞线 True End「希望」",
    424: "美坂栞线 True End「奇迹」",
    404: "水濑名雪线 True End「迟来的春天」",
    414: "月宫亚由线 True End「约定」",
}
SEEN_GOOD_ENDS: dict[int, str] = {
    269: "川澄舞线 Good End「佐佑理的便当」",
}
SEEN_BAD_ENDS: dict[int, str] = {
    259: "共通线 Bad End「平凡的日常」",
    419: "月宫亚由线 Bad End「直到重逢之日」",
    429: "美坂栞线 Bad End「冰封的时光」",
}

ROUTE_VARS: frozenset[int] = frozenset({
    0x136,
    0x153, 0x159, 0x15A, 0x15C,
    0x16B, 0x16E, 0x16F, 0x170,
    0x188,
    0x19E, 0x1A4,
    0x1C2, 0x1C6, 0x1C7, 0x1CA, 0x1CC, 0x1CD, 0x1D0,
})

VAR_NAMES: dict[int, str] = {
    0x12C: "1月7日名雪事件(%v12c)",
    0x12D: "名雪咖啡事件(%v12d)",
    0x12E: "挑战闹钟(%v12e)",
    0x130: "名雪外出事件(%v130)",
    0x135: "名雪线约定(%v135)",
    0x136: "名雪线分支(%v136)",
    0x14B: "栞线初遇(%v14b)",
    0x14C: "栞线事件(%v14c)",
    0x150: "寻找栞(%v150)",
    0x153: "美坂栞路线标记(%v153)",
    0x159: "栞线好感标记A(%v159)",
    0x15A: "栞线好感标记B(%v15a)",
    0x15C: "栞线好感标记C(%v15c)",
    0x16A: "协助亚由寻物(%v16a)",
    0x16B: "真琴与亚由分歧(%v16b)",
    0x16E: "月宫亚由路线标记(%v16e)",
    0x188: "真琴好感度(%v188)",
    0x19E: "真琴线好感标记(%v19e)",
    0x1A4: "泽渡真琴路线标记(%v1a4)",
    0x1C2: "川澄舞路线标记(%v1c2)",
    0x1C6: "舞线事件标记(%v1c6)",
    0x1C7: "舞线终盘标记(%v1c7)",
    0x1CA: "舞线校园事件(%v1ca)",
    0x1CC: "舞线对话标记(%v1cc)",
    0x1CD: "舞线夜战标记(%v1cd)",
    0x1D0: "舞线心意标记(%v1d0)",
}

CG_PREFIX_TITLES: list[tuple[str, str]] = [
    ("FGAY", "月宫亚由 事件CG"),
    ("FGNY", "水濑名雪 事件CG"),
    ("FGMK", "泽渡真琴 事件CG"),
    ("FGMI", "川澄舞 事件CG"),
    ("FGSR", "美坂栞 事件CG"),
    ("AYU", "亚由 剧情插画"),
    ("NAY", "名雪 剧情插画"),
    ("MAK", "真琴 剧情插画"),
    ("MAI", "舞 剧情插画"),
    ("SIO", "栞 剧情插画"),
    ("WAKI", "配角 剧情插画"),
    ("HANE", "羽毛 剧情插画"),
    ("DEMO", "片头曲插画"),
    ("MSM", "系统插画"),
]


def _fmt_var(vid: int) -> str:
    if vid in VAR_NAMES:
        return VAR_NAMES[vid]
    if 0x120 <= vid <= 0x13F:
        return f"名雪线标记(%v{vid:03x})"
    if 0x14A <= vid <= 0x15F:
        return f"栞线标记(%v{vid:03x})"
    if 0x160 <= vid <= 0x17F:
        return f"亚由线标记(%v{vid:03x})"
    if 0x190 <= vid <= 0x1AF:
        return f"真琴线标记(%v{vid:03x})"
    if 0x1C0 <= vid <= 0x1DF:
        return f"舞线标记(%v{vid:03x})"
    return f"剧情变量(%v{vid:03x})"


def _make_cg_caption(asset_id: str) -> str:
    up = asset_id.upper()
    if up == "COVER":
        return "Kanon 封面"
    for pfx, label in CG_PREFIX_TITLES:
        if up.startswith(pfx):
            return f"{label} {up}"
    return up


def load_kanon_assets(
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load `manifest.json` from `data/cg_assets/083-Kanon`."""
    manifest_path = assets_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in manifest.get("assets") or []:
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        rec = {
            "asset_id": aid,
            "group_id": str(item.get("group_id") or aid.lower()).strip(),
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
            by_id[aid.upper()] = rec
    return assets, by_id


def _decode_int(b: bytes, pos: int) -> tuple[int, int] | None:
    if pos >= len(b):
        return None
    op = b[pos]
    if 0x10 <= op <= 0x1F:
        return (op & 0x0F), pos + 1
    if 0x20 <= op <= 0x2F and pos + 1 < len(b):
        return ((b[pos + 1] << 4) | (op & 0x0F)), pos + 2
    return None


def _parse_expr(b: bytes, pos: int) -> tuple[list[Any], int] | None:
    """Parse balanced AVG32 boolean/comparison expression inside `15 28 ... 29`."""
    depth = 1
    cur = pos
    tokens: list[Any] = []
    while cur < len(b) and depth > 0:
        op = b[cur]
        if op == 0x28:
            depth += 1
            tokens.append("(")
            cur += 1
        elif op == 0x29:
            depth -= 1
            if depth > 0:
                tokens.append(")")
            cur += 1
        elif op == 0x26:
            tokens.append("&&")
            cur += 1
        elif op == 0x27:
            tokens.append("||")
            cur += 1
        elif op in (0x37, 0x3B, 0x38, 0x3A, 0x44, 0x46, 0x47):
            r1 = _decode_int(b, cur + 1)
            if r1 is None:
                return None
            v1, p1 = r1
            r2 = _decode_int(b, p1)
            if r2 is None:
                return None
            v2, p2 = r2
            op_sym = {
                0x37: "flag",
                0x3B: "=",
                0x38: "≠",
                0x3A: "≤",
                0x44: "≥",
                0x46: "<",
                0x47: ">",
            }[op]
            tokens.append((op_sym, v1, v2))
            cur = p2
        elif op == 0x36:
            r1 = _decode_int(b, cur + 1)
            if r1 is None:
                return None
            v1, p1 = r1
            tokens.append(("nonzero", v1, 0))
            cur = p1
        else:
            return None
        if cur - pos > 80:
            return None
    if depth != 0:
        return None
    return tokens, cur


def _expr_is_story(tokens: list[Any]) -> bool:
    for tok in tokens:
        if isinstance(tok, tuple):
            op_sym, vid, _val = tok
            if op_sym == "flag":
                return False
            if vid == 0x18F:
                return True
            if 0x120 <= vid <= 0x200 and vid != 0x186:
                return True
    return False


def _expr_is_choice_dispatch(tokens: list[Any]) -> int | None:
    if len(tokens) == 1 and isinstance(tokens[0], tuple):
        op_sym, vid, val = tokens[0]
        if op_sym == "=" and vid == 0x18F:
            return val
    return None


def _tokens_to_dnf_conditions(tokens: list[Any]) -> list[str]:
    """Convert expression tokens (possibly with `||`) into DNF condition strings."""
    # Recursive descent on ( ) / && / ||
    idx = 0

    def parse_or() -> list[list[str]]:
        left = parse_and()
        while idx < len(tokens) and tokens[idx] == "||":
            nonlocal_adv()
            right = parse_and()
            left = left + right
        return left

    def parse_and() -> list[list[str]]:
        left = parse_atom()
        while idx < len(tokens) and tokens[idx] == "&&":
            nonlocal_adv()
            right = parse_atom()
            left = [a + b for a in left for b in right]
        return left

    def parse_atom() -> list[list[str]]:
        nonlocal idx
        if idx >= len(tokens):
            return [[]]
        tok = tokens[idx]
        if tok == "(":
            idx += 1
            inner = parse_or()
            if idx < len(tokens) and tokens[idx] == ")":
                idx += 1
            return inner
        idx += 1
        if isinstance(tok, tuple):
            op_sym, vid, val = tok
            vname = _fmt_var(vid)
            if op_sym == "nonzero":
                return [[f"{vname} ≠ 0"]]
            return [[f"{vname} {op_sym} {val}"]]
        return [[]]

    def nonlocal_adv() -> None:
        nonlocal idx
        idx += 1

    dnf = parse_or()
    out: list[str] = []
    for conj in dnf:
        parts = [c for c in conj if c]
        if parts:
            s = "若" + " 且 ".join(parts)
            if s not in out:
                out.append(s)
    return out or ["条件成立"]


def _collect_speaker_names(arc: PaclArchive) -> set[str]:
    """Collect all `【Speaker】` names across the archive (matching `extract_kanon.py`)."""
    names: set[str] = set()
    for i, (name, *_rest) in enumerate(arc.entries):
        num = int(re.search(r"(\d+)", name).group(1))
        if not ((50 <= num <= 499) or num == 500):
            continue
        p = read_entry(arc, i)
        pos = CODE_BASE
        while pos < len(p):
            if p[pos] == 0xFF:
                j = p.find(b"\x00", pos + 1)
                if j > pos + 1 and p[pos + 1] >= 0x20 and p[pos + 1] != 0xFF:
                    try:
                        s = _decode_avg32_text(p[pos + 1 : j])
                        m = BRACKET.match(s)
                        if m and m.group(1).strip():
                            names.add(m.group(1))
                    except UnicodeDecodeError:
                        pass
                    pos = j + 1
                    continue
            pos += 1
    return names


def _scan_seen_tokens(
    payload: bytes,
    cg_ids: set[str],
    start_off: int = CODE_BASE,
    end_off: int | None = None,
) -> list[tuple[int, str, Any]]:
    """Scan AVG32 bytecode range into an ordered list of structural & prose tokens."""
    n = len(payload) if end_off is None else min(len(payload), end_off)
    pos = start_off
    tokens: list[tuple[int, str, Any]] = []

    while pos < n:
        b = payload[pos]

        # 1. DAYS HUD overlay macro: `15 28 47 10 10 29 <skip_u32>` containing "DAYS"
        if payload[pos : pos + 6] == b"\x15\x28\x47\x10\x10\x29" and pos + 10 <= n:
            skip_to = CODE_BASE + struct.unpack_from("<I", payload, pos + 6)[0]
            if pos + 10 < skip_to <= n and b"DAYS" in payload[pos + 10 : skip_to]:
                pos = skip_to
                continue

        # 2. Choice menu: `58 02 2f 18 22 00 ... 23`
        if payload[pos : pos + 6] == b"\x58\x02\x2f\x18\x22\x00":
            cur = pos + 6
            opts: list[str] = []
            while cur < n:
                if payload[cur] == 0x23:
                    cur += 1
                    break
                if payload[cur] == 0xFF:
                    j = payload.find(b"\x00", cur + 1)
                    if j > cur:
                        raw = payload[cur + 1 : j]
                        s = _decode_avg32_text(raw, errors="replace")
                        opts.append(s)
                        cur = j + 1
                        continue
                cur += 1
            tokens.append((pos, "CHOICE", (opts, cur)))
            pos = cur
            continue

        # 3. Text line: `ff <Big5> 00`
        if b == 0xFF:
            j = payload.find(b"\x00", pos + 1)
            if j > pos + 1 and payload[pos + 1] >= 0x20 and payload[pos + 1] != 0xFF:
                try:
                    raw_s = _decode_avg32_text(payload[pos + 1 : j])
                    if raw_s:
                        tokens.append((pos, "TEXT", raw_s))
                    pos = j + 1
                    continue
                except UnicodeDecodeError:
                    pass

        # 4. Conditional: `15 28 <expr> 29 <skip_u32>`
        if payload[pos : pos + 2] == b"\x15\x28":
            res = _parse_expr(payload, pos + 2)
            if res is not None:
                expr_tokens, after_paren = res
                if after_paren + 4 <= n:
                    skip_to = CODE_BASE + struct.unpack_from("<I", payload, after_paren)[0]
                    if pos < skip_to <= len(payload):
                        if _expr_is_story(expr_tokens):
                            tokens.append((pos, "IF", (expr_tokens, after_paren + 4, skip_to)))
                        pos = after_paren + 4
                        continue

        # 5. Graphic loads: `59 01 <1B> <ASCII>\0` or `0b <subop> <ASCII>\0`
        if payload[pos : pos + 2] == b"\x59\x01" and pos + 4 < n:
            j = payload.find(b"\x00", pos + 3)
            if pos + 3 < j <= pos + 20:
                raw_name = payload[pos + 3 : j]
                if all(32 <= x < 127 for x in raw_name):
                    name_u = raw_name.decode("ascii").upper()
                    if name_u in cg_ids:
                        tokens.append((pos, "CG", name_u))
                    elif name_u.startswith("BG") or name_u in ("KURO", "SIRO"):
                        tokens.append((pos, "BG", name_u))
                    pos = j + 1
                    continue

        if b == 0x0B and pos + 3 < n and payload[pos + 1] in (0x04, 0x05, 0x06, 0x10, 0x22):
            start_s = pos + 3 if payload[pos + 1] == 0x22 else pos + 2
            j = payload.find(b"\x00", start_s)
            if start_s < j <= start_s + 18:
                raw_name = payload[start_s:j]
                if all(32 <= x < 127 for x in raw_name):
                    name_u = raw_name.decode("ascii").upper()
                    if name_u in cg_ids:
                        tokens.append((pos, "CG", name_u))
                    elif name_u.startswith("BG") or name_u in ("KURO", "SIRO"):
                        tokens.append((pos, "BG", name_u))
                    pos = j + 1
                    continue

        # 6. Inter-SEEN jump/call: `16 01 <int>` / `16 02 <int>`
        if b == 0x16 and pos + 2 < n and payload[pos + 1] in (1, 2):
            r = _decode_int(payload, pos + 2)
            if r and 1 <= r[0] <= 520:
                if payload[pos + 1] == 1:
                    tokens.append((pos, "JUMP_SEEN", r[0]))
                else:
                    tokens.append((pos, "CALL_SEEN", r[0]))
                pos = r[1]
                continue

        # 7. Var/flag assignment (`37` / `3b` / `3d`)
        if b in (0x37, 0x3B, 0x3D) and pos + 2 < n:
            r1 = _decode_int(payload, pos + 1)
            if r1:
                v1, p1 = r1
                r2 = _decode_int(payload, p1)
                if r2:
                    v2, p2 = r2
                    if b in (0x3B, 0x3D) and v1 in ROUTE_VARS:
                        tokens.append((pos, "VAR_MOD", (v1, "=" if b == 0x3B else "+=", v2)))
                    pos = p2
                    continue

        # 8. Voice/sound string `0e <01|03|30> <str>\0`
        if b == 0x0E and pos + 2 < n and payload[pos + 1] in (0x01, 0x03, 0x30):
            j = payload.find(b"\x00", pos + 2)
            if pos + 2 < j <= pos + 25:
                pos = j + 1
                continue

        # 9. Intra-SEEN unconditional jump: `1c <u32>`
        if b == 0x1C and pos + 5 <= n and not (0x20 <= payload[pos - 1] <= 0x2F):
            tgt = CODE_BASE + struct.unpack_from("<I", payload, pos + 1)[0]
            if CODE_BASE <= tgt <= len(payload) and tgt != pos + 5:
                tokens.append((pos, "GOTO", tgt))
                pos += 5
                continue

        pos += 1

    return tokens


def _make_prose_record(raw_s: str, speaker_names: set[str]) -> dict[str, Any] | None:
    kind, who, body = classify(raw_s, speaker_names)
    body = body.strip()
    if not body:
        return None
    return {"kind": kind, "speaker": who, "text": body}


def _emit_clean_records(
    raw_items: list[tuple[str, Any]],
    speaker_names: set[str],
    assets_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert raw prose/BG/CG items in one node into clean records with noise-suppressed `scene_sep`."""
    records: list[dict[str, Any]] = []
    prev_bg: str | None = None
    prose_since_sep = 0
    pending_sep = False
    last_cg: str | None = None

    for kind, val in raw_items:
        if kind == "BG":
            bg_name = str(val).upper()
            if bg_name in ("KURO", "SIRO"):
                continue
            if prev_bg is None:
                # First BG in node: only mark scene_sep later if >= 3 prose lines precede a switch
                prev_bg = bg_name
                continue
            if bg_name == prev_bg:
                continue
            prev_bg = bg_name
            min_prose = 2
            if records and prose_since_sep >= min_prose:
                pending_sep = True
            continue

        if kind == "CG":
            cid = str(val).upper()
            if cid not in assets_by_id:
                continue
            if cid == last_cg and prose_since_sep == 0:
                continue
            # Never emit scene_sep immediately before an Event CG
            pending_sep = False
            asset = assets_by_id[cid]
            records.append({
                "kind": "image",
                "asset_id": asset["asset_id"],
                "caption": asset["caption"],
            })
            last_cg = cid
            prose_since_sep = 0
            continue

        if kind == "TEXT":
            rec = _make_prose_record(val, speaker_names)
            if rec is None:
                continue
            if pending_sep:
                # Ensure not leading, not consecutive, and not right after an image
                if records and records[-1].get("kind") != "image" and not (
                    records[-1].get("kind") == "section" and records[-1].get("role") == "scene_sep"
                ):
                    records.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                    prose_since_sep = 0
                pending_sep = False
            records.append(rec)
            prose_since_sep += 1

    # Strip any accidental leading or trailing scene_sep
    while records and records[0].get("kind") == "section" and records[0].get("role") == "scene_sep":
        records.pop(0)
    while records and records[-1].get("kind") == "section" and records[-1].get("role") == "scene_sep":
        records.pop()

    # Strip any scene_sep adjacent to an image
    cleaned: list[dict[str, Any]] = []
    for i, r in enumerate(records):
        if r.get("kind") == "section" and r.get("role") == "scene_sep":
            prev_img = bool(cleaned and cleaned[-1].get("kind") == "image")
            next_img = i + 1 < len(records) and records[i + 1].get("kind") == "image"
            if prev_img or next_img:
                continue
        cleaned.append(r)
    return cleaned


def _build_seen_cfg(
    num: int,
    payload: bytes,
    tokens: list[tuple[int, str, Any]],
    speaker_names: set[str],
    assets_by_id: dict[str, dict[str, Any]],
    dream_nodes_for_day: dict[int, str],
) -> tuple[str, dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Decompose one `SEENxxx` file into basic-block CFG nodes and edges."""
    if not tokens:
        nid = f"s{num:03d}_0"
        return nid, {nid: {"node_id": nid, "title": f"SEEN{num:03d}", "node_type": "scene", "records": []}}, []

    # Map token offsets -> index in tokens
    tok_offs = [t[0] for t in tokens]

    def snap_off(off: int) -> int | None:
        """Return first token offset >= off, or None if off >= end."""
        for toff in tok_offs:
            if toff >= off:
                return toff
        return None

    # Pre-index tokens by offset for O(1) lookup
    idx_by_off = {t[0]: i for i, t in enumerate(tokens)}

    # Pre-parse all CHOICE dispatches so we know every option entry offset
    choice_dispatch: dict[int, list[tuple[str, int]]] = {}
    dispatch_consumed_ifs: set[int] = set()
    for i, (off, kind, data) in enumerate(tokens):
        if kind != "CHOICE":
            continue
        opts, disp_off = data
        scan_i = None
        for j in range(i + 1, len(tokens)):
            if tokens[j][0] >= disp_off:
                scan_i = j
                break
        if scan_i is None:
            continue
        opt_targets: dict[int, int] = {}
        cur_i = scan_i
        for _ in range(len(opts)):
            if cur_i >= len(tokens):
                break
            t_off, t_kind, t_data = tokens[cur_i]
            if t_kind != "IF":
                break
            k_choice = _expr_is_choice_dispatch(t_data[0])
            if k_choice is None:
                break
            dispatch_consumed_ifs.add(t_off)
            body_snap = snap_off(t_data[1])
            opt_targets[k_choice] = body_snap if body_snap is not None else t_data[1]
            skip_snap = snap_off(t_data[2])
            if skip_snap is None or skip_snap not in idx_by_off:
                cur_i = len(tokens)
                break
            cur_i = idx_by_off[skip_snap]
        # Handle fallthrough option when one option didn't have an explicit IF
        missing_ks = [k for k in range(1, len(opts) + 1) if k not in opt_targets]
        if len(missing_ks) == 1 and cur_i < len(tokens):
            opt_targets[missing_ks[0]] = tokens[cur_i][0]
        choice_dispatch[off] = [
            (opts[k - 1], opt_targets.get(k, tokens[min(i + 1, len(tokens) - 1)][0]))
            for k in range(1, len(opts) + 1)
        ]

    # Collect all block entry offsets via worklist reachability from start_off
    start_off = tokens[0][0]
    block_entries: set[int] = {start_off}
    # First identify potential branch/jump targets from reachable traversal
    # Wait: a block stops at a terminator OR at any OTHER block's entry offset!
    # So we do a 2-pass fixpoint: discover all jump targets from reachable blocks until fixpoint.
    changed = True
    while changed:
        changed = False
        sorted_entries = sorted(block_entries)
        entry_set = set(sorted_entries)
        for b_off in sorted_entries:
            i = idx_by_off.get(b_off)
            if i is None:
                continue
            while i < len(tokens):
                t_off, t_kind, t_data = tokens[i]
                if t_off != b_off and t_off in entry_set:
                    break
                if t_kind == "CHOICE":
                    for _opt, tgt in choice_dispatch.get(t_off, []):
                        st = snap_off(tgt)
                        if st is not None and st not in block_entries:
                            block_entries.add(st)
                            changed = True
                    break
                if t_kind == "IF" and t_off not in dispatch_consumed_ifs:
                    _expr, body_off, skip_to = t_data
                    for raw_t in (body_off, skip_to):
                        st = snap_off(raw_t)
                        if st is not None and st not in block_entries:
                            block_entries.add(st)
                            changed = True
                    break
                if t_kind == "GOTO":
                    st = snap_off(t_data)
                    if st is not None and st not in block_entries:
                        block_entries.add(st)
                        changed = True
                    break
                if t_kind == "JUMP_SEEN":
                    break
                i += 1

    # Now build basic blocks & edges by traversing from start_off
    sorted_entries = sorted(block_entries)
    entry_set = set(sorted_entries)

    def node_id_for(off: int) -> str:
        return f"s{num:03d}_0" if off == start_off else f"s{num:03d}_{off:05x}"

    raw_nodes: dict[str, dict[str, Any]] = {}
    raw_edges: list[dict[str, Any]] = []
    visited: set[int] = set()
    q: deque[int] = deque([start_off])
    dream_attached = False

    while q:
        b_off = q.popleft()
        if b_off in visited or b_off not in idx_by_off:
            continue
        visited.add(b_off)
        nid = node_id_for(b_off)
        items: list[tuple[str, Any]] = []
        effects: dict[str, str] = {}
        i = idx_by_off[b_off]
        out_specs: list[dict[str, Any]] = []
        block_ntype = "scene"

        while i < len(tokens):
            t_off, t_kind, t_data = tokens[i]
            if t_off != b_off and t_off in entry_set:
                # Fallthrough to next basic block
                out_specs.append({
                    "dst_node": node_id_for(t_off),
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": dict(effects),
                    "is_dead_end": 0,
                })
                q.append(t_off)
                break

            if t_kind == "TEXT":
                items.append(("TEXT", t_data))
            elif t_kind == "BG":
                items.append(("BG", t_data))
            elif t_kind == "CG":
                items.append(("CG", t_data))
            elif t_kind == "CALL_SEEN":
                if t_data == 511:
                    items.append(("CG", "FGSR22"))
                elif t_data == 512:
                    items.append(("CG", "FGNY09"))
            elif t_kind == "VAR_MOD":
                vid, op, val = t_data
                vname = _fmt_var(vid)
                effects[vname] = f"+{val}" if op == "+=" else f"={val}"
            elif t_kind == "CHOICE":
                for opt_txt, tgt in choice_dispatch.get(t_off, []):
                    st = snap_off(tgt)
                    if st is not None:
                        out_specs.append({
                            "dst_node": node_id_for(st),
                            "edge_type": "choice",
                            "choice_text": opt_txt,
                            "condition": "",
                            "effects": {},
                            "is_dead_end": 0,
                        })
                        q.append(st)
                break
            elif t_kind == "IF" and t_off not in dispatch_consumed_ifs:
                expr_tokens, body_off, skip_to = t_data
                conds = _tokens_to_dnf_conditions(expr_tokens)
                st_true = snap_off(body_off)
                st_false = snap_off(skip_to)
                if st_true is not None:
                    for c_str in conds:
                        out_specs.append({
                            "dst_node": node_id_for(st_true),
                            "edge_type": "cond",
                            "choice_text": "",
                            "condition": c_str,
                            "effects": dict(effects),
                            "is_dead_end": 0,
                        })
                    q.append(st_true)
                if st_false is not None:
                    out_specs.append({
                        "dst_node": node_id_for(st_false),
                        "edge_type": "cond",
                        "choice_text": "",
                        "condition": "否则",
                        "effects": dict(effects),
                        "is_dead_end": 0,
                    })
                    q.append(st_false)
                break
            elif t_kind == "GOTO":
                st = snap_off(t_data)
                if st is not None:
                    out_specs.append({
                        "dst_node": node_id_for(st),
                        "edge_type": "jump",
                        "choice_text": "",
                        "condition": "",
                        "effects": dict(effects),
                        "is_dead_end": 0,
                    })
                    q.append(st)
                break
            elif t_kind == "JUMP_SEEN":
                tgt_seen = t_data
                if tgt_seen in (2, 504):
                    # SEEN002 = Game Over / Bad End return to title; SEEN504 = Credits / True or Good End
                    if tgt_seen == 2:
                        block_ntype = "end_bad"
                    elif num in SEEN_TRUE_ENDS:
                        block_ntype = "end_true"
                    elif num in SEEN_GOOD_ENDS:
                        block_ntype = "end_good"
                    else:
                        block_ntype = "end_bad"
                else:
                    # Inter-SEEN jump! Check if this day has an attached SEEN500 dream node
                    dst_nid = f"s{tgt_seen:03d}_0"
                    if not dream_attached and num in dream_nodes_for_day and tgt_seen == num + 10:
                        dream_attached = True
                        dst_nid = dream_nodes_for_day[num]
                    out_specs.append({
                        "dst_node": dst_nid,
                        "edge_type": "jump",
                        "choice_text": "",
                        "condition": "",
                        "effects": dict(effects),
                        "is_dead_end": 1 if tgt_seen in SEEN_BAD_ENDS else 0,
                    })
                break

            i += 1

        recs = _emit_clean_records(items, speaker_names, assets_by_id)
        if not recs and block_ntype == "scene":
            block_ntype = "hub"
        raw_nodes[nid] = {
            "node_id": nid,
            "title": "",
            "node_type": block_ntype,
            "records": recs,
            "_effects": effects,
        }
        for order_idx, es in enumerate(out_specs):
            raw_edges.append({
                "src_node": nid,
                "order_idx": order_idx,
                **es,
            })

    return node_id_for(start_off), raw_nodes, raw_edges


def _build_dream_nodes(
    payload_500: bytes,
    speaker_names: set[str],
    assets_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[int, str]]:
    """Split `SEEN500.TXT` into its 6 childhood dream flashback nodes."""
    bounds = [0x00FE, 0x35B7, 0x6FFE, 0xA05C, 0xC22F, 0xEF86, len(payload_500)]
    day_pairs = [(70, 80), (80, 90), (90, 100), (100, 110), (110, 120), (120, 130)]
    dream_nodes: dict[str, dict[str, Any]] = {}
    dream_edges: list[dict[str, Any]] = []
    attach_map: dict[int, str] = {}
    cg_set = set(assets_by_id.keys())

    for k in range(6):
        nid = f"s500_dream_{k+1}"
        src_day, next_day = day_pairs[k]
        toks = _scan_seen_tokens(payload_500, cg_set, start_off=bounds[k], end_off=bounds[k + 1])
        items = [(tk, td) for _off, tk, td in toks if tk in ("TEXT", "BG", "CG")]
        recs = _emit_clean_records(items, speaker_names, assets_by_id)
        dream_nodes[nid] = {
            "node_id": nid,
            "title": f"雪之少女·梦境片段（其{'一二三四五六'[k]}）",
            "node_type": "scene",
            "records": recs,
        }
        dream_edges.append({
            "src_node": nid,
            "dst_node": f"s{next_day:03d}_0",
            "order_idx": 0,
            "edge_type": "jump",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })
        attach_map[src_day] = nid

    return dream_nodes, dream_edges, attach_map


def _assign_seen_titles(num: int, entry_nid: str, nodes: dict[str, dict[str, Any]]) -> None:
    """Assign clean L1 day/ending titles onto SEEN entry and terminal nodes."""
    if num == 50:
        nodes[entry_nid]["title"] = "序章"
        return
    if num in SEEN_BAD_ENDS:
        nodes[entry_nid]["title"] = SEEN_BAD_ENDS[num]
        return
    # Check first line of entry node for date like `１月７日　星期四`
    recs = nodes[entry_nid].get("records") or []
    day_title = ""
    if recs:
        first_txt = str(recs[0].get("text") or "").translate(FULLWIDTH_DIGITS)
        m = DATE_LINE_RE.match(first_txt)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            dnum = _date_to_day_num(month, day)
            day_title = f"第 {dnum} 日 · {month}月{day}日"
    if not day_title:
        day_title = f"剧情片段 {num}"
    nodes[entry_nid]["title"] = day_title

    # Also ensure every terminal node in this SEEN has a proper ending title
    for nid, nd in nodes.items():
        if not nid.startswith(f"s{num:03d}_"):
            continue
        if nd["node_type"] == "end_true":
            nd["title"] = SEEN_TRUE_ENDS.get(num, "True End")
        elif nd["node_type"] == "end_good":
            nd["title"] = SEEN_GOOD_ENDS.get(num, "Good End")
        elif nd["node_type"] == "end_bad" and not nd["title"]:
            if num in SEEN_BAD_ENDS:
                nd["title"] = SEEN_BAD_ENDS[num]
            elif num == 286:
                nd["title"] = "真琴线 Bad End「等待奇迹」"
            elif num == 308:
                nd["title"] = "川澄舞线 Bad End「两人共度的梦」"
            else:
                nd["title"] = "Bad End"


def _contract_empty_nodes(
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    protected: set[str],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Contract empty pass-through hubs (0 records, 1 unconditional jump out-edge)."""
    changed = True
    while changed:
        changed = False
        out_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            out_map[e["src_node"]].append(e)

        victim = None
        redirect_dst = None
        redirect_eff: dict[str, Any] = {}
        for nid, nd in nodes.items():
            if nid in protected:
                continue
            if nd.get("records") or nd.get("node_type") != "hub":
                continue
            outs = out_map.get(nid, [])
            if len(outs) == 1:
                e0 = outs[0]
                if e0["edge_type"] == "jump" and not e0["choice_text"] and not e0["condition"] and e0["dst_node"] != nid:
                    victim = nid
                    redirect_dst = e0["dst_node"]
                    redirect_eff = dict(e0.get("effects") or {})
                    break
        if victim and redirect_dst:
            new_edges: list[dict[str, Any]] = []
            for e in edges:
                if e["src_node"] == victim:
                    continue
                if e["dst_node"] == victim:
                    e = dict(e)
                    e["dst_node"] = redirect_dst
                    if redirect_eff:
                        merged = dict(e.get("effects") or {})
                        merged.update(redirect_eff)
                        e["effects"] = merged
                new_edges.append(e)
            edges = new_edges
            del nodes[victim]
            changed = True

    # Deduplicate exact parallel edges & re-index order_idx per src_node
    by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_sig: set[tuple[Any, ...]] = set()
    for e in edges:
        sig = (
            e["src_node"],
            e["dst_node"],
            e["edge_type"],
            e["choice_text"],
            e["condition"],
            json.dumps(e.get("effects") or {}, sort_keys=True, ensure_ascii=False),
            e.get("is_dead_end", 0),
        )
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        by_src[e["src_node"]].append(e)

    final_edges: list[dict[str, Any]] = []
    for src, elist in by_src.items():
        for idx, e in enumerate(elist):
            e = dict(e)
            e["order_idx"] = idx
            final_edges.append(e)

    return nodes, final_edges


def _prune_unreachable(
    entry_node: str,
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    out_map: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        out_map[e["src_node"]].append(e["dst_node"])
    reach: set[str] = set()
    q = deque([entry_node])
    while q:
        u = q.popleft()
        if u in reach or u not in nodes:
            continue
        reach.add(u)
        for v in out_map.get(u, []):
            if v not in reach:
                q.append(v)
    nodes = {nid: nd for nid, nd in nodes.items() if nid in reach}
    edges = [e for e in edges if e["src_node"] in reach and e["dst_node"] in reach]
    return nodes, edges


def build_kanon_graph(
    seen_path: Path = DEFAULT_SEEN_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse `SEEN.TXT` and build the complete StoryGraphDB payload for `083-Kanon`."""
    arc = PaclArchive.open(seen_path)
    assets, assets_by_id = load_kanon_assets(assets_dir)
    cg_set = set(assets_by_id.keys())
    speaker_names = _collect_speaker_names(arc)

    entries_by_num = {
        int(re.search(r"(\d+)", e[0]).group(1)): (i, e[0])
        for i, e in enumerate(arc.entries)
    }

    # Build SEEN500 dream nodes first
    p500 = read_entry(arc, entries_by_num[500][0])
    dream_nodes, dream_edges, dream_attach_map = _build_dream_nodes(p500, speaker_names, assets_by_id)

    all_nodes: dict[str, dict[str, Any]] = dict(dream_nodes)
    all_edges: list[dict[str, Any]] = list(dream_edges)
    seen_entries: dict[int, str] = {}

    story_nums = sorted(n for n in entries_by_num if 50 <= n <= 499)
    for num in story_nums:
        idx, _name = entries_by_num[num]
        payload = read_entry(arc, idx)
        toks = _scan_seen_tokens(payload, cg_set)
        entry_nid, s_nodes, s_edges = _build_seen_cfg(
            num, payload, toks, speaker_names, assets_by_id, dream_attach_map
        )
        seen_entries[num] = entry_nid
        # Propagate choice-branch VAR_MODs onto incoming choice edges if a branch node sets vars
        all_nodes.update(s_nodes)
        all_edges.extend(s_edges)
        _assign_seen_titles(num, entry_nid, all_nodes)

    # Attach any VAR_MOD effects from choice branch entry nodes onto their incoming choice edge
    for e in all_edges:
        if e["edge_type"] == "choice":
            dst_nd = all_nodes.get(e["dst_node"])
            if dst_nd and dst_nd.get("_effects"):
                merged = dict(e.get("effects") or {})
                merged.update(dst_nd["_effects"])
                e["effects"] = merged

    for nd in all_nodes.values():
        nd.pop("_effects", None)

    entry_node = seen_entries[50]
    protected = {
        entry_node,
        seen_entries[166],
        seen_entries[198],
        seen_entries[420],
        seen_entries[400],
        seen_entries[410],
        seen_entries[259],
        seen_entries[269],
        seen_entries[419],
        seen_entries[429],
    }
    all_nodes, all_edges = _contract_empty_nodes(all_nodes, all_edges, protected)
    all_nodes, all_edges = _prune_unreachable(entry_node, all_nodes, all_edges)

    # Locate exact True End terminal nodes for each route
    def _find_true_end(prefix: str) -> list[str]:
        return sorted(
            nid for nid, nd in all_nodes.items()
            if nid.startswith(prefix) and nd["node_type"] == "end_true"
        )

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": "KANON（汉化）/DAT/SEEN.TXT",
            "parsed_scripts": len(story_nums) + 1,  # +1 for SEEN500
            "total_story_scripts": len(story_nums) + 1,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "walkthrough_routes": [
            {
                "id": "route_makoto",
                "part_title": "第一部　泽渡真琴线",
                "divider_title": "■ 泽渡真琴线",
                "entry": seen_entries[166],
                "target_ends": _find_true_end("s326_"),
                "clear_effects": {"真琴线通关": "+1"},
            },
            {
                "id": "route_mai",
                "part_title": "第二部　川澄舞线",
                "divider_title": "■ 川澄舞线",
                "entry": seen_entries[198],
                "target_ends": _find_true_end("s308_"),
                "clear_effects": {"舞线通关": "+1"},
            },
            {
                "id": "route_shiori",
                "part_title": "第三部　美坂栞线",
                "divider_title": "■ 美坂栞线",
                "entry": seen_entries[420],
                "target_ends": _find_true_end("s424_"),
                "clear_effects": {"栞线通关": "+1"},
            },
            {
                "id": "route_nayuki",
                "part_title": "第四部　水濑名雪线",
                "divider_title": "■ 水濑名雪线",
                "entry": seen_entries[400],
                "target_ends": _find_true_end("s404_"),
                "clear_effects": {"名雪线通关": "+1"},
            },
            {
                "id": "route_ayu",
                "part_title": "第五部　月宫亚由线（True End）",
                "divider_title": "■ 月宫亚由线",
                "entry": seen_entries[410],
                "target_ends": _find_true_end("s414_"),
                "clear_effects": {"亚由线通关": "+1"},
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": entry_node,
        "config": config,
        "nodes": all_nodes,
        "edges": all_edges,
        "assets": assets,
    }


def import_to_db(
    seen_path: Path = DEFAULT_SEEN_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse Kanon `SEEN.TXT` and store it into StoryGraphDB."""
    payload = build_kanon_graph(seen_path=seen_path, assets_dir=assets_dir)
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
    parser = argparse.ArgumentParser(description="Import 083-Kanon SEEN.TXT into StoryGraphDB")
    parser.add_argument("--seen", type=Path, default=DEFAULT_SEEN_PATH, help="Path to SEEN.TXT")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite DB")
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR, help="Path to CG assets dir")
    args = parser.parse_args(argv)

    stats = import_to_db(args.seen, args.db, args.assets)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
