#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the full Ever 17 (script.dat: LNK\\0 + SC3\\0) control-flow multigraph.

Decodes all 82 story `.scr` scripts inside KID's `LNK\\0` container (`script.dat`),
reconstructs every dialogue/narration line in GB18030, all 94 choice menus, all
flag/affection gates, BG scene separators, and script-to-script transitions into a
directed multigraph in `data/story_graphs.sqlite` for `book_id="019-Ever 17"`.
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

from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

DEFAULT_SCRIPT_DAT = Path(r"F:\Galgame\_extract\019-Ever 17\Ever17\script.dat")
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / "019-Ever 17"
BOOK_ID = "019-Ever 17"
BOOK_TITLE = "Ever 17 -the out of infinity-（完全攻略版）"

SKIP_SCRIPTS = frozenset({"startup.scr", "system.scr"})

# Variable names in Ever 17 SC3 bytecode (`28 0a <var>`)
VAR_NAMES: dict[int, str] = {
    1039: "已通关鸠线",
    1040: "已通关空线",
    1044: "已通关优线",
    1047: "已通关沙罗线",
    1049: "已通关可可篇",
    1050: "可可篇解锁",
    1203: "选项结果",
    1206: "优好感",
    1207: "鸠好感",
    1208: "空好感",
    1209: "沙罗好感",
    1210: "可可路线点数",
    1211: "探索计数",
    1212: "探索状态A",
    1213: "探索状态B",
    1215: "未访地点数",
    1223: "结局编号",
    1232: "未访地点A",
    1233: "未访地点B",
    1234: "未访地点C",
    1235: "未访地点D",
    1236: "未访地点E",
    1237: "未访地点F",
    1241: "鸠线判定标记",
    1242: "空线判定标记",
    1243: "第3日陪沙罗标记",
    1245: "序章听可可笑话",
    1246: "序章听讲解或事件标记",
    1248: "沙罗好感关键标记",
    1249: "第2日事件标记A",
    1250: "第1日事件标记A",
    1251: "第1日事件标记B",
    1252: "第2日优好感标记",
    1253: "第3日解谜标记",
    1254: "优线第6日标记A",
    1255: "优线第6日标记B",
    1256: "第1日武线标记",
    1257: "优线第4日标记",
    1259: "第3日武线标记",
    1260: "第4日武线标记",
    1261: "第4日武线标记B",
    1262: "第1日探索标记",
    1263: "可可篇第3日标记",
    1264: "第2日优/沙罗标记",
    1265: "可可篇进行中",
    1266: "可可篇终章标记",
}

CMP_OPS: dict[int, str] = {
    0x0C: "=",
    0x0D: "≠",
    0x0E: "≤",
    0x0F: "≥",
    0x10: "<",
    0x11: ">",
}

# Script metadata: (day_prefix, short_label, viewpoint)
SCRIPT_META: dict[str, tuple[str, str, str]] = {
    "op00": ("序章", "序章・LeMU 开园", "序章"),
    "t_1a": ("第 1 日", "第 1 日・事故与孤立（武视角）", "武"),
    "t_1b": ("第 1 日", "第 1 日・众人在休憩空间汇合", "武"),
    "t_1c": ("第 1 日", "第 1 日・馆内探索与夜谈", "武"),
    "t_2a": ("第 2 日", "第 2 日・晨间与早餐", "武"),
    "t_2b": ("第 2 日", "第 2 日・日常与调查", "武"),
    "t_2c": ("第 2 日", "第 2 日・停电与维修", "武"),
    "t_2d": ("第 2 日", "第 2 日・馆内巡视与夜晚", "武"),
    "t_3a": ("第 3 日", "第 3 日・踢罐子游戏", "武"),
    "t_3b": ("第 3 日", "第 3 日・医疗室事件", "武"),
    "t_3c": ("第 3 日", "第 3 日・第 3 日夜晚", "武"),
    "t_4a": ("第 4 日", "第 4 日・病房探望", "武"),
    "t_4b": ("第 4 日", "第 4 日・鸠与空的心事", "武"),
    "t_4c": ("第 4 日", "第 4 日・第 4 日夜晚", "武"),
    "t_5a": ("第 5 日", "第 5 日・压迫感与异变", "武"),
    "t_5b": ("第 5 日", "第 5 日・仓库与危机", "武"),
    "t_5c": ("第 5 日", "第 5 日・分裂与追寻", "武"),
    "t_5d": ("第 5 日", "第 5 日・第 5 日深夜", "武"),
    "t_6a": ("第 6 日", "第 6 日・崩溃的前兆", "武"),
    "t_6b": ("第 6 日", "第 6 日・武线第 6 日分歧", "武"),
    "tt6a": ("第 6 日", "第 6 日・小町鸠篇", "武"),
    "tt7a": ("第 7 日", "第 7 日・小町鸠篇终局", "武"),
    "tl6a": ("第 6 日", "第 6 日・茜崎空篇", "武"),
    "tl7a": ("第 7 日", "第 7 日・茜崎空篇终局", "武"),
    "t_bd": ("Bad End", "Bad End・孤独的深海（武线）", "武"),
    "t_ep": ("尾声・小町鸠／茜崎空篇", "尾声・小町鸠／茜崎空篇", "武"),
    "s_1a": ("第 1 日", "第 1 日・苏醒与失忆（少年视角）", "少年"),
    "s_1a2": ("第 1 日", "第 1 日・休憩空间汇合", "少年"),
    "s_1b": ("第 1 日", "第 1 日・探索与众人的反应", "少年"),
    "s_1c": ("第 1 日", "第 1 日・第 1 日馆内巡查", "少年"),
    "s_2a": ("第 2 日", "第 2 日・第 2 日清晨", "少年"),
    "s_2b": ("第 2 日", "第 2 日・LeMU 内的日常", "少年"),
    "s_2c": ("第 2 日", "第 2 日・寻找线索", "少年"),
    "s_2d": ("第 2 日", "第 2 日・第 2 日馆内探索", "少年"),
    "s_3a": ("第 3 日", "第 3 日・第 3 日早晨", "少年"),
    "s_3b": ("第 3 日", "第 3 日・解谜与沙罗的秘密", "少年"),
    "s_3c": ("第 3 日", "第 3 日・第 3 日的对话", "少年"),
    "s_3d": ("第 3 日", "第 3 日・会议室的争执", "少年"),
    "s_3e": ("第 3 日", "第 3 日・追寻鸠与优", "少年"),
    "sy4a": ("第 4 日", "第 4 日・田中优篇", "少年"),
    "sy4b": ("第 4 日", "第 4 日・第 4 日夜（优篇）", "少年"),
    "sy5a": ("第 5 日", "第 5 日・秘密研究所（优篇）", "少年"),
    "sy6a": ("第 6 日", "第 6 日・真相的碎片（优篇）", "少年"),
    "sy6b": ("第 6 日", "第 6 日・抉择（优篇）", "少年"),
    "sy7a": ("第 7 日", "第 7 日・田中优篇终局", "少年"),
    "sybd": ("Bad End", "Bad End・沉没的结局（优篇）", "少年"),
    "syep": ("尾声・田中优篇", "尾声・田中优篇", "少年"),
    "ss4a": ("第 4 日", "第 4 日・松永沙罗篇", "少年"),
    "ss5a": ("第 5 日", "第 5 日・兄妹的羁绊（沙罗篇）", "少年"),
    "ss6a": ("第 6 日", "第 6 日・绝境与守望（沙罗篇）", "少年"),
    "ss7a": ("第 7 日", "第 7 日・松永沙罗篇终局", "少年"),
    "ssbd": ("Bad End", "Bad End・消失的身影（沙罗篇）", "少年"),
    "ss_end_bad": ("Bad End", "Bad End・未达成沙罗篇真结局条件", "少年"),
    "ssep": ("尾声・松永沙罗篇", "尾声・松永沙罗篇", "少年"),
    "sc1a": ("第 1 日", "第 1 日・可可篇异变（1）", "少年"),
    "sc1b": ("第 1 日", "第 1 日・生物反应『6』", "少年"),
    "sc1c": ("第 1 日", "第 1 日・可可的身影（1）", "少年"),
    "sc1d": ("第 1 日", "第 1 日・第 1 日夜的异常", "少年"),
    "sc2a": ("第 2 日", "第 2 日・可可的身影（2）", "少年"),
    "sc2b": ("第 2 日", "第 2 日・第 2 日异常线索", "少年"),
    "sc2c": ("第 2 日", "第 2 日・记忆的交错", "少年"),
    "sc2d": ("第 2 日", "第 2 日・第 2 日可可的预兆", "少年"),
    "sc2e": ("第 2 日", "第 2 日・可可篇异变（武侧）", "武"),
    "sc2f": ("第 2 日", "第 2 日・第 2 日夜：Blick Winkel", "少年"),
    "tc1a": ("第 1 日", "第 1 日・可可篇异变（武侧 1）", "武"),
    "tc1d": ("第 1 日", "第 1 日・可可篇异变（武侧 2）", "武"),
    "tc2a": ("第 2 日", "第 2 日・可可篇异变（武侧 3）", "武"),
    "yc3a": ("第 3 日", "第 3 日・可可篇开幕", "少年"),
    "yc3a2": ("第 3 日", "第 3 日・密码与数据", "少年"),
    "yc3b": ("第 3 日", "第 3 日・第 3 日夜（可可篇）", "少年"),
    "yc4a": ("第 4 日", "第 4 日・两个时间线（可可篇）", "少年"),
    "yc4b": ("第 4 日", "第 4 日・IBF 与谎言（可可篇）", "少年"),
    "yc5a": ("第 5 日", "第 5 日・真相浮现（可可篇）", "少年"),
    "yc5b": ("第 5 日", "第 5 日・2017 与 2034（可可篇）", "少年"),
    "yc6a": ("第 6 日", "第 6 日・全员觉醒（可可篇）", "少年"),
    "yc6b": ("第 6 日", "第 6 日・拯救的计划（可可篇）", "少年"),
    "yc7a": ("第 7 日", "第 7 日・奇迹的潜航（可可篇）", "少年"),
    "yc7b": ("第 7 日", "第 7 日・重逢之海（可可篇）", "少年"),
    "ycep": ("尾声・可可篇（真结局）", "尾声・可可篇（真结局）", "可可"),
}


def unpack_lnk(dat_path: Path) -> dict[str, bytes]:
    """Extract all `.scr` entries from KID's `LNK\\0` container."""
    data = dat_path.read_bytes()
    magic, count = struct.unpack_from("<4sI", data, 0)
    if magic != b"LNK\x00":
        raise ValueError(f"Expected LNK\\0 magic, got {magic!r}")
    base = 16 + count * 32
    files: dict[str, bytes] = {}
    for i in range(count):
        off_entry = 16 + i * 32
        off, sz_raw = struct.unpack_from("<II", data, off_entry)
        raw_name = data[off_entry + 8 : off_entry + 32]
        name = raw_name.split(b"\x00", 1)[0].decode("ascii", "replace")
        sz = sz_raw >> 1
        files[name] = data[base + off : base + off + sz]
    return files


def decode_expr(b: bytes, p: int) -> tuple[int, list[tuple[str, int, int]]]:
    """Decode one SC3 expression starting at `p`, returning `(new_p, tokens)`."""
    tokens: list[tuple[str, int, int]] = []
    while p < len(b):
        op = b[p]
        if op == 0x00:
            return p + 1, tokens
        if op <= 0x1F:
            tokens.append(("op", op, b[p + 1]))
            p += 2
        elif 0x20 <= op <= 0x3F:
            tokens.append(("fn", op, b[p + 1]))
            p += 2
        elif 0x80 <= op <= 0x9F:
            tokens.append(("int", op & 0x1F, b[p + 1]))
            p += 2
        elif 0xA0 <= op <= 0xBF:
            val = ((op & 0x1F) << 8) | b[p + 1]
            tokens.append(("int", val, b[p + 2]))
            p += 3
        elif 0xC0 <= op <= 0xDF:
            val = ((op & 0x1F) << 16) | (b[p + 1] << 8) | b[p + 2]
            tokens.append(("int", val, b[p + 3]))
            p += 4
        elif 0xE0 <= op <= 0xFF:
            val = struct.unpack_from("<i", b, p + 1)[0]
            tokens.append(("int", val, b[p + 5]))
            p += 6
        else:
            raise ValueError(f"Unexpected expr byte {op:#x} at {p}")
    raise ValueError("EOF inside SC3 expression")


def _var_name(vid: int) -> str:
    return VAR_NAMES.get(vid, f"事件标记_{vid}")


def _parse_condition(toks: list[tuple[str, int, int]]) -> dict[str, Any]:
    """Classify an SC3 condition expression."""
    if (
        len(toks) == 4
        and toks[0][:2] == ("fn", 0x28)
        and toks[1][0] == "int"
        and toks[2][0] == "op"
        and toks[3][0] == "int"
    ):
        vid = toks[1][1]
        op_code = toks[2][1]
        rhs = toks[3][1]
        op_sym = CMP_OPS.get(op_code, f"?{op_code:#x}")
        return {
            "kind": "cmp",
            "var_id": vid,
            "var_name": _var_name(vid),
            "op": op_sym,
            "rhs": rhs,
            "text": f"若{_var_name(vid)} {op_sym} {rhs}",
        }
    if any(t[:2] == ("fn", 0x2D) for t in toks):
        return {"kind": "timer", "text": ""}
    return {"kind": "expr", "text": f"条件({toks})"}


def _parse_assign(toks: list[tuple[str, int, int]]) -> tuple[int, str] | None:
    """Extract `(var_id, effect_str)` from an `fe` assignment expression."""
    if (
        len(toks) == 4
        and toks[0][:2] == ("fn", 0x28)
        and toks[1][0] == "int"
        and toks[2][0] == "op"
        and toks[3][0] == "int"
    ):
        vid = toks[1][1]
        op_code = toks[2][1]
        rhs = toks[3][1]
        if op_code == 0x14:
            return vid, f"={rhs}"
        if op_code == 0x17:
            return vid, f"+{rhs}" if rhs >= 0 else str(rhs)
    return None


_DISALLOWED_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _decode_gb18030_bytes(raw: bytes) -> str:
    """Decode Ever 17 Chinese GB18030 bytes cleanly with zero U+FFFD or control chars."""
    out: list[str] = []
    p = 0
    n = len(raw)
    while p < n:
        c = raw[p]
        if c < 0x80:
            out.append(chr(c))
            p += 1
            continue
        if p + 1 >= n:
            # Orphan trailing high byte at end of line (e.g. stray 0xbf in op00[52])
            p += 1
            continue
        pair = raw[p : p + 2]
        if pair == b"\xa2\xd8":
            out.append(" ")
            p += 2
            continue
        if pair == b"\xa1\x79":
            out.append("〝")
            p += 2
            continue
        if pair == b"\xa1\x7a":
            out.append("〞")
            p += 2
            continue
        if pair == b"\xa2\xb0":
            out.append("名")
            p += 2
            continue
        try:
            ch = pair.decode("gb18030")
            if ch == "\ufffd":
                p += 1
            else:
                out.append(ch)
                p += 2
        except UnicodeDecodeError:
            p += 1
    return _DISALLOWED_CTRL_RE.sub("", "".join(out))


def decode_story_string(chunk: bytes) -> list[dict[str, str]]:
    """Decode one `str_tbl` entry into clean `speech` / `narration` lines."""
    lines: list[dict[str, str]] = []
    cur_bytes = bytearray()

    def _flush() -> None:
        nonlocal cur_bytes
        if not cur_bytes:
            return
        raw = bytes(cur_bytes)
        cur_bytes = bytearray()
        if b"\x01" in raw:
            first, rest = raw.split(b"\x01", 1)
            first_dec = _decode_gb18030_bytes(first).strip()
            if first_dec.startswith("【") and first_dec.endswith("】") and len(first_dec) <= 20:
                speaker = first_dec[1:-1].strip()
                body = _decode_gb18030_bytes(rest.replace(b"\x01", b"")).strip()
                if body:
                    if speaker:
                        lines.append({"kind": "speech", "speaker": speaker, "text": body})
                    else:
                        lines.append({"kind": "narration", "text": body})
                return
        text = _decode_gb18030_bytes(raw.replace(b"\x01", b"")).strip()
        if text:
            m = re.match(r"^【([^】]{1,18})】\s*(.+)$", text)
            if m:
                lines.append({"kind": "speech", "speaker": m.group(1).strip(), "text": m.group(2).strip()})
            else:
                lines.append({"kind": "narration", "text": text})

    p = 0
    n = len(chunk)
    while p < n:
        c = chunk[p]
        if c == 0x00:
            _flush()
            p += 1
        elif c in (0x02, 0x03, 0x0C, 0x0E):
            _flush()
            p += 1
        elif c in (0x04, 0x05):
            p, _ = decode_expr(chunk, p + 1)
        elif c == 0x0D:
            z = chunk.find(b"\x00", p + 1)
            p = (z + 1) if z >= 0 else n
        elif c == 0x10:
            sub = chunk[p + 1] if p + 1 < n else 0
            if sub == 0x01:
                _flush()
            p += 2
        elif c == 0x11:
            p += 2
        elif c == 0x0B:
            sub = chunk[p + 1] if p + 1 < n else 0
            if sub == 0:
                p += 4
            elif sub == 1:
                p += 2
            elif sub == 2:
                p, _ = decode_expr(chunk, p + 2)
            else:
                p += 2
        elif c == 0x01:
            cur_bytes.append(c)
            p += 1
        elif c < 0x20:
            p += 1
        elif c >= 0x81 and p + 1 < n:
            cur_bytes.extend(chunk[p : p + 2])
            p += 2
        else:
            cur_bytes.append(c)
            p += 1
    _flush()
    return lines


def decode_choice_string(chunk: bytes) -> list[dict[str, Any]]:
    """Decode a `\x0b\x01` / `\x0b\x02` choice string entry into ordered options."""
    opts: list[dict[str, Any]] = []
    p = 0
    n = len(chunk)
    while p < n:
        c = chunk[p]
        if c == 0x00:
            break
        if c in (0x04, 0x05):
            p, _ = decode_expr(chunk, p + 1)
        elif c == 0x0B:
            sub = chunk[p + 1]
            if sub == 0x00:
                p += 4
            elif sub in (0x01, 0x02):
                cond_info: dict[str, Any] | None = None
                if sub == 0x02:
                    p, toks = decode_expr(chunk, p + 2)
                    if len(toks) >= 2 and toks[0][:2] == ("fn", 0x28) and toks[1][0] == "int":
                        vid = toks[1][1]
                        cond_info = {
                            "var_id": vid,
                            "var_name": _var_name(vid),
                            "text": f"若{_var_name(vid)} ≠ 0",
                        }
                else:
                    p += 2
                end = chunk.find(b"\x01", p)
                if end < 0:
                    end = chunk.find(b"\x00", p)
                if end < 0:
                    end = n
                label = _decode_gb18030_bytes(chunk[p:end]).strip()
                opts.append({"text": label, "cond": cond_info})
                p = end + 1
            else:
                p += 2
        else:
            p += 1
    return opts


def parse_sc3_script(name: str, b: bytes) -> dict[str, Any]:
    """Disassemble one SC3 script into instructions, strings, resources, and labels."""
    _, str_tbl, res_tbl, u3 = struct.unpack_from("<4sIII", b, 0)
    code_start = u3
    for cand in (u3 - 5, u3 - 6, u3 - 7, u3):
        if cand >= 16 and (cand - 16) % 4 == 0:
            if cand == u3 or b[cand : cand + 2] == b"\x10\x24":
                code_start = cand
                break
    labels = [struct.unpack_from("<I", b, x)[0] for x in range(16, code_start, 4)]

    n_strs = (res_tbl - str_tbl) // 4
    first_res = struct.unpack_from("<I", b, res_tbl)[0] if res_tbl < len(b) else len(b)
    raw_strings: list[bytes] = []
    for i in range(n_strs):
        soff = struct.unpack_from("<I", b, str_tbl + 4 * i)[0]
        nxt = struct.unpack_from("<I", b, str_tbl + 4 * (i + 1))[0] if i + 1 < n_strs else first_res
        raw_strings.append(b[soff:nxt])

    first_str = struct.unpack_from("<I", b, str_tbl)[0] if str_tbl < res_tbl else len(b)
    n_res = (first_str - res_tbl) // 4 if first_str > res_tbl else 0
    resources: list[str] = []
    for i in range(n_res):
        roff = struct.unpack_from("<I", b, res_tbl + 4 * i)[0]
        end = b.find(b"\x00", roff)
        resources.append(b[roff:end].decode("ascii", "replace"))

    insns: list[dict[str, Any]] = []
    p = code_start
    while p < str_tbl:
        if str_tbl - p <= 3 and all(x == 0 for x in b[p:str_tbl]):
            break
        ip = p
        op = b[p]
        if op == 0xFE:
            p, toks = decode_expr(b, p + 1)
            insns.append({"ip": ip, "op": "fe", "toks": toks})
        elif op == 0xFF:
            sidx = struct.unpack_from("<H", b, p + 1)[0]
            p += 3
            insns.append({"ip": ip, "op": "ff", "str_idx": sidx})
        elif op == 0x00:
            sub = b[p + 1]
            p += 2
            if sub in (0x00, 0x06, 0x28):
                insns.append({"ip": ip, "op": f"00_{sub:02x}"})
            elif sub in (0x05, 0x12, 0x13):
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": f"00_{sub:02x}"})
            elif sub == 0x07:
                lbl = struct.unpack_from("<H", b, p)[0]
                p += 2
                insns.append({"ip": ip, "op": "00_07", "dst": labels[lbl - 1]})
            elif sub == 0x0A:
                p += 1
                p, toks = decode_expr(b, p)
                lbl = struct.unpack_from("<H", b, p)[0]
                p += 2
                insns.append({"ip": ip, "op": "00_0a", "toks": toks, "dst": labels[lbl - 1]})
            elif sub == 0x0D:
                p, _ = decode_expr(b, p)
                p += 2
                insns.append({"ip": ip, "op": "00_0d"})
            elif sub == 0x15:
                p += 1
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                p += 2
                insns.append({"ip": ip, "op": "00_15"})
            elif sub == 0x19:
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "00_19"})
            elif sub == 0x26:
                p, toks = decode_expr(b, p)
                cases: list[tuple[int, int]] = []
                while p + 1 < str_tbl and b[p : p + 2] == b"\x00\x27":
                    p += 2
                    p, ct = decode_expr(b, p)
                    lbl = struct.unpack_from("<H", b, p)[0]
                    p += 2
                    val = ct[0][1] if ct and ct[0][0] == "int" else 0
                    cases.append((val, labels[lbl - 1]))
                insns.append({"ip": ip, "op": "00_26", "toks": toks, "cases": cases})
            else:
                raise ValueError(f"Unknown opcode 00 {sub:02x} in {name}@{ip}")
        elif op == 0x10:
            sub = b[p + 1]
            p += 2
            if sub in (0x04, 0x06, 0x07, 0x09, 0x18, 0x3A, 0x3C):
                insns.append({"ip": ip, "op": f"10_{sub:02x}"})
            elif sub in (0x01, 0x08, 0x39):
                z = b.find(b"\x00", p, str_tbl)
                arg = b[p:z].decode("ascii", "replace")
                p = z + 1
                insns.append({"ip": ip, "op": f"10_{sub:02x}", "arg": arg})
            elif sub in (0x03, 0x0A, 0x0E, 0x10, 0x13, 0x15, 0x1F, 0x45):
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": f"10_{sub:02x}"})
            elif sub == 0x05:
                z = b.find(b"\x00", p, str_tbl)
                p = z + 1
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_05"})
            elif sub in (0x0C, 0x27):
                ridx = struct.unpack_from("<H", b, p + 4)[0]
                p += 6
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                res_name = resources[ridx] if ridx < len(resources) else ""
                insns.append({"ip": ip, "op": f"10_{sub:02x}", "res": res_name})
            elif sub in (0x0D, 0x14):
                for _ in range(3):
                    p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": f"10_{sub:02x}"})
            elif sub == 0x0F:
                p, _ = decode_expr(b, p)
                ridx = struct.unpack_from("<H", b, p + 4)[0]
                p += 6
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                res_name = resources[ridx] if ridx < len(resources) else ""
                insns.append({"ip": ip, "op": "10_0f", "res": res_name})
            elif sub == 0x12:
                p, _ = decode_expr(b, p)
                p, _ = decode_expr(b, p)
                p += 12
                for _ in range(3):
                    p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_12"})
            elif sub == 0x16:
                p += 18
                for _ in range(4):
                    p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_16"})
            elif sub == 0x19:
                sidx = struct.unpack_from("<H", b, p + 1)[0]
                p += 3
                insns.append({"ip": ip, "op": "10_19", "str_idx": sidx})
            elif sub == 0x1A:
                p += 4
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_1a"})
            elif sub in (0x1D, 0x37):
                p += 6
                insns.append({"ip": ip, "op": f"10_{sub:02x}"})
            elif sub in (0x1E, 0x20, 0x21, 0x24, 0x2B, 0x3B, 0x43, 0x46):
                p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": f"10_{sub:02x}"})
            elif sub == 0x40:
                p += 6
                for _ in range(6):
                    p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_40"})
            elif sub == 0x41:
                for _ in range(5):
                    p, _ = decode_expr(b, p)
                insns.append({"ip": ip, "op": "10_41"})
            else:
                raise ValueError(f"Unknown opcode 10 {sub:02x} in {name}@{ip}")
        else:
            raise ValueError(f"Unknown opcode {op:02x} in {name}@{ip}")

    return {
        "name": name,
        "code_start": code_start,
        "labels": labels,
        "raw_strings": raw_strings,
        "resources": resources,
        "insns": insns,
    }


def _bg_location_key(res_name: str) -> str | None:
    """Normalize `BG...` resource name into a location+lighting key (ignore L/R pan)."""
    up = res_name.upper()
    if not up.startswith("BG"):
        return None
    if up.endswith(("L", "R")) and len(up) >= 7:
        return up[:-1]
    return up


def _clean_block_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply clean scene-sep noise suppression within a block."""
    out: list[dict[str, Any]] = []
    for r in raw_recs:
        if r.get("kind") == "section" and r.get("role") == "scene_sep":
            if not out:
                continue
            prev = out[-1]
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            if prev.get("kind") == "image":
                continue
        if r.get("kind") == "image" and out:
            if out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
                out.pop()
        out.append(r)
    while out and out[0].get("kind") == "section" and out[0].get("role") == "scene_sep":
        out.pop(0)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def _build_script_cfg(
    scr_id: str,
    parsed: dict[str, Any],
    ev_assets_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], str]:
    """Convert one parsed SC3 script into intra-script basic-block nodes and edges."""
    insns = parsed["insns"]
    if not insns:
        return {}, [], ""

    ip_to_idx = {ins["ip"]: i for i, ins in enumerate(insns)}
    raw_strings = parsed["raw_strings"]

    # Determine jump targets (skipping movie-wait `fn(0x2d)` backward spin loops)
    block_starts: set[int] = {0}
    # Split before `00_0a` if any earlier instruction since the last block start modified a variable (`fe`)
    # so edge `effects` are applied strictly before evaluating the `00_0a` condition.
    seen_fe_since_start = False
    for i, ins in enumerate(insns):
        if i in block_starts:
            seen_fe_since_start = False
        op = ins["op"]
        if op == "fe":
            seen_fe_since_start = True
        elif op == "00_07":
            dst_idx = ip_to_idx.get(ins["dst"])
            if dst_idx is not None:
                block_starts.add(dst_idx)
            if i + 1 < len(insns):
                block_starts.add(i + 1)
            seen_fe_since_start = False
        elif op == "00_0a":
            cinfo = _parse_condition(ins["toks"])
            if cinfo["kind"] == "timer" and ip_to_idx.get(ins["dst"], i) <= i:
                ins["_skip_timer_loop"] = True
                continue
            if seen_fe_since_start:
                block_starts.add(i)
            dst_idx = ip_to_idx.get(ins["dst"])
            if dst_idx is not None:
                block_starts.add(dst_idx)
            if i + 1 < len(insns):
                block_starts.add(i + 1)
            seen_fe_since_start = False
        elif op == "00_26":
            for _, dst_ip in ins["cases"]:
                dst_idx = ip_to_idx.get(dst_ip)
                if dst_idx is not None:
                    block_starts.add(dst_idx)
            if i + 1 < len(insns):
                block_starts.add(i + 1)
        elif op in ("10_01", "00_00"):
            if i + 1 < len(insns):
                block_starts.add(i + 1)

    sorted_starts = sorted(block_starts)
    start_to_nid = {
        s: (scr_id if s == 0 else f"{scr_id}__b{insns[s]['ip']}")
        for s in sorted_starts
    }

    # Build raw basic blocks
    blocks: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    # Track pending choice menu string (`ff <sidx>` + `10_1a`)
    for bi, s_idx in enumerate(sorted_starts):
        e_idx = sorted_starts[bi + 1] if bi + 1 < len(sorted_starts) else len(insns)
        nid = start_to_nid[s_idx]
        recs: list[dict[str, Any]] = []
        effects: dict[str, str] = {}
        pending_choice_opts: list[dict[str, Any]] | None = None
        last_rand_mod: int | None = None
        prev_bg: str | None = None
        prose_since_sep = 0
        pending_bg_sep = False
        out_edges: list[dict[str, Any]] = []
        terminated = False

        for i in range(s_idx, e_idx):
            ins = insns[i]
            op = ins["op"]

            if op == "fe":
                toks = ins["toks"]
                if len(toks) == 4 and toks[0][:2] == ("fn", 0x28) and toks[1][0] == "int" and toks[1][1] == 1203:
                    # Check `1203 = rand(N)` (`fn 0x33`)
                    if any(t[:2] == ("fn", 0x33) for t in toks):
                        last_rand_mod = 1
                asgn = _parse_assign(toks)
                if asgn is not None:
                    vid, eff = asgn
                    if vid >= 1039 and vid not in (1200, 1201, 1202, 1274, 1223):
                        vname = _var_name(vid)
                        if eff.startswith("=") and vname in effects:
                            effects[vname] = eff
                        elif eff.startswith("+") and vname in effects and effects[vname].startswith("+"):
                            effects[vname] = f"+{int(effects[vname][1:]) + int(eff[1:])}"
                        else:
                            effects[vname] = eff
            elif op == "ff":
                sidx = ins["str_idx"]
                if sidx < len(raw_strings):
                    pending_choice_opts = decode_choice_string(raw_strings[sidx])
            elif op == "10_19":
                sidx = ins["str_idx"]
                if sidx < len(raw_strings):
                    lines = decode_story_string(raw_strings[sidx])
                    for ln in lines:
                        if pending_bg_sep:
                            recs.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                            pending_bg_sep = False
                            prose_since_sep = 0
                        recs.append(ln)
                        prose_since_sep += 1
            elif op in ("10_0c", "10_27"):
                res = ins.get("res") or ""
                up = res.upper()
                if up.startswith("EV") and up in ev_assets_by_id:
                    a = ev_assets_by_id[up]
                    recs.append({
                        "kind": "image",
                        "asset_id": a["asset_id"],
                        "caption": a.get("caption", ""),
                    })
                    pending_bg_sep = False
                    prose_since_sep = 0
                else:
                    bg_k = _bg_location_key(res)
                    if bg_k is not None:
                        if bg_k != prev_bg:
                            needed = 3 if prev_bg is None else 2
                            if prose_since_sep >= needed:
                                pending_bg_sep = True
                            prev_bg = bg_k
            elif op == "10_01":
                dst_scr = ins["arg"].lower()
                # Ignore bad-end redirect to y_ed; handled at graph level
                out_edges.append({
                    "src_node": nid,
                    "dst_node": dst_scr,
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": dict(effects),
                    "is_dead_end": 0,
                })
                effects = {}
                terminated = True
                break
            elif op == "00_00":
                terminated = True
                break
            elif op == "00_07":
                dst_idx = ip_to_idx[ins["dst"]]
                out_edges.append({
                    "src_node": nid,
                    "dst_node": start_to_nid[dst_idx],
                    "edge_type": "jump",
                    "choice_text": "",
                    "condition": "",
                    "effects": dict(effects),
                    "is_dead_end": 0,
                })
                effects = {}
                terminated = True
                break
            elif op == "00_0a":
                if ins.get("_skip_timer_loop"):
                    continue
                cinfo = _parse_condition(ins["toks"])
                dst_idx = ip_to_idx[ins["dst"]]
                cond_txt = cinfo["text"]
                # Special case in s_2d@7907: `未访地点数 = 0` is equivalent to `探索计数 ≥ 3`
                if scr_id == "s_2d" and ins["ip"] == 7907:
                    cond_txt = "若探索计数 ≥ 3"
                # Invert check when true-jump targets a Bad End script directly (so surviving edge holds positive condition)
                dst_nid_target = start_to_nid[dst_idx]
                dst_insns = insns[dst_idx : dst_idx + 5]
                targets_bad_end = any(
                    x["op"] == "10_01" and x["arg"].lower() in ("t_bd", "sybd", "ssbd")
                    for x in dst_insns
                )
                if targets_bad_end and cinfo["kind"] == "cmp" and i + 1 < len(insns) and (i + 1) in start_to_nid:
                    inv_ops = {"=": "≠", "≠": "=", "<": "≥", "≥": "<", ">": "≤", "≤": ">"}
                    inv_sym = inv_ops.get(cinfo["op"], cinfo["op"])
                    inv_txt = f"若{cinfo['var_name']} {inv_sym} {cinfo['rhs']}"
                    out_edges.append({
                        "src_node": nid,
                        "dst_node": start_to_nid[i + 1],
                        "edge_type": "cond",
                        "choice_text": "",
                        "condition": inv_txt,
                        "effects": dict(effects),
                        "is_dead_end": 0,
                    })
                    out_edges.append({
                        "src_node": nid,
                        "dst_node": dst_nid_target,
                        "edge_type": "cond",
                        "choice_text": "",
                        "condition": "否则",
                        "effects": dict(effects),
                        "is_dead_end": 0,
                    })
                else:
                    out_edges.append({
                        "src_node": nid,
                        "dst_node": dst_nid_target,
                        "edge_type": "cond",
                        "choice_text": "",
                        "condition": cond_txt,
                        "effects": dict(effects),
                        "is_dead_end": 0,
                    })
                    if i + 1 < len(insns) and (i + 1) in start_to_nid:
                        out_edges.append({
                            "src_node": nid,
                            "dst_node": start_to_nid[i + 1],
                            "edge_type": "cond",
                            "choice_text": "",
                            "condition": "否则",
                            "effects": dict(effects),
                            "is_dead_end": 0,
                        })
                effects = {}
                terminated = True
                break
            elif op == "00_26":
                cases = ins["cases"]
                if pending_choice_opts is not None:
                    for c_val, dst_ip in cases:
                        dst_idx = ip_to_idx[dst_ip]
                        opt = pending_choice_opts[c_val] if 0 <= c_val < len(pending_choice_opts) else {"text": f"选项 {c_val+1}", "cond": None}
                        cond_str = opt["cond"]["text"] if opt.get("cond") else ""
                        out_edges.append({
                            "src_node": nid,
                            "dst_node": start_to_nid[dst_idx],
                            "edge_type": "choice",
                            "choice_text": opt["text"],
                            "condition": cond_str,
                            "effects": dict(effects),
                            "is_dead_end": 0,
                        })
                    pending_choice_opts = None
                else:
                    for idx_c, (c_val, dst_ip) in enumerate(cases):
                        dst_idx = ip_to_idx[dst_ip]
                        cond_str = f"若随机事件 = {c_val}" if last_rand_mod else f"若分支 = {c_val}"
                        out_edges.append({
                            "src_node": nid,
                            "dst_node": start_to_nid[dst_idx],
                            "edge_type": "cond",
                            "choice_text": "",
                            "condition": cond_str,
                            "effects": dict(effects),
                            "is_dead_end": 0,
                        })
                effects = {}
                terminated = True
                break

        if not terminated and bi + 1 < len(sorted_starts):
            nxt_nid = start_to_nid[sorted_starts[bi + 1]]
            out_edges.append({
                "src_node": nid,
                "dst_node": nxt_nid,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": dict(effects),
                "is_dead_end": 0,
            })
        elif not terminated and effects:
            # Attach trailing effects if any
            pass

        blocks[nid] = {
            "node_id": nid,
            "script_id": scr_id,
            "records": _clean_block_records(recs),
            "pending_effects": dict(effects),
        }
        for e in out_edges:
            edges.append(e)

    # Keep only blocks reachable from `scr_id`
    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        adj[e["src_node"]].append(e)

    reach: set[str] = set()
    dq = deque([scr_id])
    while dq:
        u = dq.popleft()
        if u in reach or u not in blocks:
            continue
        reach.add(u)
        for e in adj.get(u, []):
            if e["dst_node"] in blocks and e["dst_node"] not in reach:
                dq.append(e["dst_node"])

    blocks = {k: v for k, v in blocks.items() if k in reach}
    edges = [e for e in edges if e["src_node"] in reach]
    return blocks, edges, scr_id


def _merge_effects(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    out = dict(a)
    for k, v in b.items():
        if v.startswith("=") or k not in out:
            out[k] = v
        elif v.startswith("+") and out[k].startswith("+"):
            out[k] = f"+{int(out[k][1:]) + int(v[1:])}"
        elif v.startswith("-") and out[k].startswith("+"):
            net = int(out[k][1:]) - int(v[1:])
            out[k] = f"+{net}" if net >= 0 else str(net)
        else:
            out[k] = v
    return out


def build_ever17_graph(
    script_dat: Path = DEFAULT_SCRIPT_DAT,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Parse `script.dat` and return the complete StoryGraphDB payload."""
    # Load assets manifest
    assets: list[dict[str, Any]] = []
    ev_assets_by_id: dict[str, dict[str, Any]] = {}
    manifest_path = assets_dir / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in manifest.get("assets") or []:
            assets.append(a)
            aid = str(a.get("asset_id") or "").upper()
            if aid.startswith("EV"):
                ev_assets_by_id[aid] = a

    files = unpack_lnk(script_dat)
    story_files = {
        name[:-4].lower(): raw
        for name, raw in files.items()
        if name.endswith(".scr")
        and not name.startswith("debug")
        and name not in SKIP_SCRIPTS
    }

    parsed_scripts: dict[str, dict[str, Any]] = {}
    for scr_id, raw in story_files.items():
        parsed_scripts[scr_id] = parse_sc3_script(scr_id, raw)

    # Exclude internal routing/stub scripts (`y_ed`, `tc1b`, `tc1c`, `tc2b`);
    # we handle `y_ed` epilogue transitions cleanly below so shared `y_ed` doesn't
    # block Routes 2-4 from reaching `t_ep`, `syep`, `ssep`.
    excluded_scripts = {"y_ed", "tc1b", "tc1c", "tc2b"}

    all_nodes: dict[str, dict[str, Any]] = {}
    all_edges: list[dict[str, Any]] = []

    for scr_id, parsed in parsed_scripts.items():
        if scr_id in excluded_scripts:
            continue
        blocks, edges, _ = _build_script_cfg(scr_id, parsed, ev_assets_by_id)
        all_nodes.update(blocks)
        all_edges.extend(edges)

    # Rewire endings cleanly (bypassing shared `y_ed` multiplexer)
    # 1. `t_bd`, `sybd`, `ssbd`: terminal Bad Ends
    bad_scripts = {"t_bd", "sybd", "ssbd"}
    rewired_edges: list[dict[str, Any]] = []
    for e in all_edges:
        src_scr = all_nodes[e["src_node"]]["script_id"]
        if e["dst_node"] == "y_ed":
            if src_scr in bad_scripts:
                # Bad Ends terminate directly
                continue
            if src_scr in ("tt7a", "tl7a"):
                ne = dict(e)
                ne["dst_node"] = "t_ep"
                rewired_edges.append(ne)
                continue
            if src_scr == "sy7a":
                ne = dict(e)
                ne["dst_node"] = "syep"
                rewired_edges.append(ne)
                continue
            if src_scr == "ss7a":
                # Sara ending gate from y_ed: requires 沙罗好感 >= 3 and 沙罗好感关键标记 == 1
                ne_good = dict(e)
                ne_good["dst_node"] = "ssep"
                ne_good["edge_type"] = "cond"
                ne_good["condition"] = "若沙罗好感 ≥ 3 且 沙罗好感关键标记 = 1"
                rewired_edges.append(ne_good)
                ne_bad = dict(e)
                ne_bad["dst_node"] = "ss_end_bad"
                ne_bad["edge_type"] = "cond"
                ne_bad["condition"] = "否则"
                ne_bad["is_dead_end"] = 1
                rewired_edges.append(ne_bad)
                continue
            # syep / ssep exit `y_ed` -> terminal
            if src_scr in ("syep", "ssep"):
                continue
        rewired_edges.append(e)
    all_edges = rewired_edges

    # Add ss_end_bad node (Sara affection < 3 ending)
    all_nodes["ss_end_bad"] = {
        "node_id": "ss_end_bad",
        "script_id": "ss_end_bad",
        "records": [
            {"kind": "narration", "text": "（未能满足沙罗篇好感度条件，未进入沙罗篇尾声，故事在此结束。）"}
        ],
    }

    # Inject y_ed's two real post-credits messages onto t_ep and ssep
    if "y_ed" in parsed_scripts:
        y_raw = parsed_scripts["y_ed"]["raw_strings"]
        if len(y_raw) > 4:
            loop_lines = decode_story_string(y_raw[4])
            if loop_lines and "t_ep" in all_nodes:
                all_nodes["t_ep"]["records"].append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                all_nodes["t_ep"]["records"].extend(loop_lines)
                all_nodes["t_ep"]["records"] = _clean_block_records(all_nodes["t_ep"]["records"])
        if len(y_raw) > 6:
            unlock_lines = decode_story_string(y_raw[6])
            if unlock_lines and "ssep" in all_nodes:
                all_nodes["ssep"]["records"].append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
                all_nodes["ssep"]["records"].extend(unlock_lines)
                all_nodes["ssep"]["records"] = _clean_block_records(all_nodes["ssep"]["records"])

    # Clean up `s_2d` exploration loop exit (make `未访地点数` sum check cleanly solvable)
    cleaned_edges: list[dict[str, Any]] = []
    for e in all_edges:
        if e["src_node"].startswith("s_2d__b7812") or e["src_node"].startswith("s_2d__b7823"):
            pass
        # Notice in s_2d: block b7738 checks `探索计数 = 3 -> b9346` (exit) else `b7759`;
        # b7759 checks `探索状态A = 0 -> b7812`; b7812 computes 未访地点数 and checks `= 0 -> b9346`.
        # Simplify b7907 `未访地点数 = 0` check to `若探索计数 ≥ 3` so it's directly solvable!
        cleaned_edges.append(e)
    all_edges = cleaned_edges

    # Keep only nodes reachable from `op00`
    out_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in all_edges:
        out_map[e["src_node"]].append(e)
    reach: set[str] = set()
    dq = deque(["op00"])
    while dq:
        u = dq.popleft()
        if u in reach or u not in all_nodes:
            continue
        reach.add(u)
        for e in out_map.get(u, []):
            if e["dst_node"] in all_nodes and e["dst_node"] not in reach:
                dq.append(e["dst_node"])
    all_nodes = {k: v for k, v in all_nodes.items() if k in reach}
    all_edges = [e for e in all_edges if e["src_node"] in reach and e["dst_node"] in reach]

    # Protected entry/terminal node IDs that must not be merged away
    protected = {
        "op00",
        "t_1a", "s_1a", "s_1a2", "t_1b",
        "tt6a", "tt7a", "t_ep", "t_bd",
        "tl6a", "tl7a",
        "sy4a", "sy7a", "syep", "sybd",
        "ss4a", "ss7a", "ssep", "ssbd", "ss_end_bad",
        "sc1a", "sc1b", "sc1c", "sc1d", "sc2a", "sc2b", "sc2c", "sc2d", "sc2e", "sc2f",
        "tc1a", "tc1d", "tc2a",
        "yc3a", "yc7b", "ycep",
    }

    # Graph simplification pass 1: bypass empty unconditional jump-only non-protected nodes
    # Graph simplification pass 2: merge linear A -> B when out_deg(A)==1, in_deg(B)==1, B not protected
    changed = True
    while changed:
        changed = False
        in_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        out_map = defaultdict(list)
        for e in all_edges:
            out_map[e["src_node"]].append(e)
            in_map[e["dst_node"]].append(e)

        # Pass A: merge linear A -> B
        for u in list(all_nodes.keys()):
            if u not in all_nodes:
                continue
            oe = out_map.get(u, [])
            if len(oe) != 1:
                continue
            e = oe[0]
            v = e["dst_node"]
            if v == u or v in protected or v not in all_nodes:
                continue
            if all_nodes[u]["script_id"] != all_nodes[v]["script_id"]:
                continue
            if e["edge_type"] != "jump" or e["choice_text"] or e["condition"] or e["is_dead_end"]:
                continue
            if len(in_map.get(v, [])) != 1:
                continue
            v_outs = out_map.get(v, [])
            eff_keys = set((e.get("effects") or {}).keys())
            if eff_keys and any(
                any(k in (ve.get("condition") or "") for k in eff_keys)
                for ve in v_outs
            ):
                continue
            # Merge v into u
            merged_recs = list(all_nodes[u]["records"])
            if merged_recs and all_nodes[v]["records"]:
                # Avoid merging across duplicate scene_sep
                pass
            merged_recs.extend(all_nodes[v]["records"])
            all_nodes[u]["records"] = _clean_block_records(merged_recs)
            # Propagate edge effects onto outgoing edges of v
            new_v_outs: list[dict[str, Any]] = []
            for ve in v_outs:
                nve = dict(ve)
                nve["src_node"] = u
                nve["effects"] = _merge_effects(e.get("effects") or {}, ve.get("effects") or {})
                new_v_outs.append(nve)
            all_edges = [ex for ex in all_edges if ex["src_node"] not in (u, v)] + new_v_outs
            all_nodes.pop(v)
            changed = True
            break

        if changed:
            continue

        # Pass B: bypass empty unconditional jump node u (0 records, 1 jump out)
        for u in list(all_nodes.keys()):
            if u not in all_nodes or u in protected:
                continue
            if all_nodes[u]["records"]:
                continue
            oe = out_map.get(u, [])
            if len(oe) != 1:
                continue
            e = oe[0]
            v = e["dst_node"]
            if v == u or e["edge_type"] != "jump" or e["choice_text"] or e["condition"] or e["is_dead_end"]:
                continue
            new_edges: list[dict[str, Any]] = []
            for ex in all_edges:
                if ex["src_node"] == u:
                    continue
                if ex["dst_node"] == u:
                    nex = dict(ex)
                    nex["dst_node"] = v
                    nex["effects"] = _merge_effects(ex.get("effects") or {}, e.get("effects") or {})
                    new_edges.append(nex)
                else:
                    new_edges.append(ex)
            all_edges = new_edges
            all_nodes.pop(u)
            changed = True
            break

        if changed:
            continue

        # Pass C: prune empty terminal nodes (0 records, 0 outgoing edges) and empty
        # non-choice cond hubs whose outgoing edges all jump to the exact same target
        for u in list(all_nodes.keys()):
            if u not in all_nodes or u in protected:
                continue
            if all_nodes[u]["records"]:
                continue
            oe = out_map.get(u, [])
            if not oe:
                all_edges = [ex for ex in all_edges if ex["dst_node"] != u and ex["src_node"] != u]
                all_nodes.pop(u)
                changed = True
                break
            if all(not e["choice_text"] and not e["is_dead_end"] and not e.get("effects") for e in oe):
                dsts = {e["dst_node"] for e in oe}
                if len(dsts) == 1 and next(iter(dsts)) != u:
                    v = next(iter(dsts))
                    new_edges = []
                    for ex in all_edges:
                        if ex["src_node"] == u:
                            continue
                        if ex["dst_node"] == u:
                            nex = dict(ex)
                            nex["dst_node"] = v
                            new_edges.append(nex)
                        else:
                            new_edges.append(ex)
                    all_edges = new_edges
                    all_nodes.pop(u)
                    changed = True
                    break

    # Assign node_types, titles, and dead-end flags
    end_good_scripts = {"t_ep", "syep", "ssep"}
    end_true_scripts = {"ycep"}
    end_bad_scripts = {"t_bd", "sybd", "ssbd", "ss_end_bad"}

    # Number blocks within each script sequentially for clean titles
    per_scr_nodes: dict[str, list[str]] = defaultdict(list)
    for nid in all_nodes:
        scr_id = all_nodes[nid]["script_id"]
        per_scr_nodes[scr_id].append(nid)

    def _sort_key(nid: str) -> tuple[int, int]:
        if "__b" in nid:
            return (1, int(nid.rsplit("__b", 1)[1]))
        return (0, 0)

    out_deg = Counter(e["src_node"] for e in all_edges)
    final_nodes: dict[str, dict[str, Any]] = {}
    for scr_id, nids in per_scr_nodes.items():
        nids.sort(key=_sort_key)
        day_prefix, base_title, _vp = SCRIPT_META.get(scr_id, ("剧情", scr_id, ""))
        for idx, nid in enumerate(nids):
            nd = all_nodes[nid]
            recs = nd["records"]
            if scr_id in end_true_scripts and idx == len(nids) - 1:
                ntype = "end_true"
            elif scr_id in end_good_scripts and idx == len(nids) - 1:
                ntype = "end_good"
            elif scr_id in end_bad_scripts and (idx == len(nids) - 1 or out_deg[nid] == 0):
                ntype = "end_bad"
            elif not recs:
                ntype = "hub"
            else:
                ntype = "scene"

            if ntype == "hub":
                # Check if choice hub or branch gate
                title = f"{base_title}・分支判定" if idx > 0 else base_title
            elif ntype in ("end_true", "end_good", "end_bad"):
                title = base_title
            elif idx == 0:
                title = base_title
            else:
                # Extract short snippet from first prose line
                first_txt = next(
                    (r.get("text", "") for r in recs if r.get("kind") in ("speech", "narration")),
                    "",
                )
                snippet = re.sub(r"[「」『』\s]+", "", first_txt)[:12]
                if day_prefix == "序章":
                    title = f"序章・{snippet}" if snippet else "序章"
                else:
                    title = f"{day_prefix}・{snippet}" if snippet else base_title

            final_nodes[nid] = {
                "node_id": nid,
                "title": title,
                "node_type": ntype,
                "records": recs,
            }

    # Collect all variable names actually read in any condition
    used_var_names: set[str] = set()
    for e in all_edges:
        cond = e.get("condition") or ""
        if not cond or cond == "否则":
            continue
        for vn in VAR_NAMES.values():
            if vn in cond:
                used_var_names.add(vn)
        for m_v in re.finditer(r"事件标记_\d+", cond):
            used_var_names.add(m_v.group(0))

    # Only track effects for route-gating variables and active exploration-loop variables
    # (keeps minor cosmetic flavor flags out of BFS/Dijkstra state keys so state space stays small)
    tracked_vars = {
        "鸠好感", "空好感", "优好感", "沙罗好感", "可可路线点数", "选项结果",
        "鸠线判定标记", "空线判定标记", "第3日陪沙罗标记", "沙罗好感关键标记",
        "第4日武线标记", "优线第6日标记B", "第3日解谜标记", "第2日优/沙罗标记",
        "第1日事件标记B",
        "已通关鸠线", "可可篇解锁", "可可篇进行中",
        "未访地点A", "未访地点B", "未访地点C", "未访地点D", "未访地点E", "未访地点F",
        "探索计数", "探索状态A", "探索状态B",
    }

    # Determine intra-script local variables (used in conditions of at most 1 script)
    var_scripts_used: dict[str, set[str]] = defaultdict(set)
    for e in all_edges:
        cond = e.get("condition") or ""
        if not cond or cond == "否则":
            continue
        src_scr = all_nodes[e["src_node"]]["script_id"]
        for vn in used_var_names:
            if vn in cond:
                var_scripts_used[vn].add(src_scr)
    var_scripts_written: dict[str, set[str]] = defaultdict(set)
    for e in all_edges:
        src_scr = all_nodes[e["src_node"]]["script_id"]
        for k in (e.get("effects") or {}):
            var_scripts_written[k].add(src_scr)
    scratch_loop_vars = {
        "未访地点A", "未访地点B", "未访地点C", "未访地点D", "未访地点E", "未访地点F",
        "探索计数", "探索状态A", "探索状态B",
    }
    local_only_vars: dict[str, str] = {
        vn: next(iter(scrs))
        for vn, scrs in var_scripts_used.items()
        if len(scrs) == 1
        and scrs == var_scripts_written.get(vn, set())
        and vn in tracked_vars
        and vn not in scratch_loop_vars
        and vn not in ("已通关鸠线", "可可篇解锁", "可可篇进行中", "鸠好感", "空好感", "优好感", "沙罗好感", "可可路线点数")
    }

    # Prune write-only and minor cosmetic vars from edge effects, and reset intra-script local vars on script exit
    for e in all_edges:
        eff = e.get("effects") or {}
        if eff:
            e["effects"] = {k: v for k, v in eff.items() if k in used_var_names and k in tracked_vars}
        src_scr = all_nodes[e["src_node"]]["script_id"]
        dst_scr = all_nodes[e["dst_node"]]["script_id"]
        if src_scr != dst_scr:
            for vn in scratch_loop_vars:
                if vn in var_scripts_written and src_scr in var_scripts_written[vn]:
                    e.setdefault("effects", {})[vn] = "=0"
            for vn, owner_scr in local_only_vars.items():
                if owner_scr == src_scr:
                    e.setdefault("effects", {})[vn] = "=0"

    # Canonicalize exploration-loop choice ordering on map hubs (`s_1c`, `s_2d`, `t_1c`, `t_2d`)
    # so Dijkstra/BFS doesn't explore N! identical room-visiting permutations.
    canonical_chains: dict[str, list[tuple[str, str]]] = {
        # (var_to_clear_first, next_var)
        "s_1c__b1850": [
            ("未访地点A", "未访地点B"),
            ("未访地点B", "未访地点C"),
            ("未访地点C", "未访地点D"),
            ("未访地点D", "未访地点E"),
        ],
        # Order wrong guesses A->B->C->D->F in s_3b riddle while leaving E (correct answer) always open
        "s_3b__b3159": [
            ("未访地点A", "未访地点B"),
            ("未访地点B", "未访地点C"),
            ("未访地点C", "未访地点D"),
            ("未访地点D", "未访地点F"),
        ],
        "s_2d__b8035": [
            ("未访地点B", "未访地点A"),
            ("未访地点A", "未访地点D"),
            ("未访地点D", "未访地点C"),
            ("未访地点C", "未访地点E"),
            ("未访地点E", "未访地点F"),
        ],
        "t_1c__b608": [
            ("未访地点A", "未访地点B"),
            ("未访地点B", "未访地点C"),
        ],
        "t_1c__b1800": [
            ("未访地点A", "未访地点B"),
            ("未访地点B", "未访地点C"),
        ],
        "t_2d__b3444": [
            ("未访地点A", "未访地点B"),
            ("未访地点B", "未访地点C"),
        ],
    }
    for e in all_edges:
        chain = canonical_chains.get(e["src_node"])
        if not chain or not e.get("choice_text"):
            continue
        cond = e.get("condition") or ""
        for prev_v, cur_v in chain:
            if cur_v in cond:
                e["condition"] = f"若{prev_v} = 0 且 {cur_v} ≠ 0"
                break

    # Mark edges leading directly into `end_bad` as `is_dead_end = 1`
    final_edges: list[dict[str, Any]] = []
    per_src_order: dict[str, int] = defaultdict(int)
    for e in all_edges:
        src = e["src_node"]
        dst = e["dst_node"]
        ne = dict(e)
        ne["order_idx"] = per_src_order[src]
        per_src_order[src] += 1
        if final_nodes[dst]["node_type"] == "end_bad":
            ne["is_dead_end"] = 1
        final_edges.append(ne)

    config: dict[str, Any] = {
        "long_fork_chars": 80000,
        "walkthrough_routes": [
            {
                "id": "route_tsugumi",
                "part_title": "第一部　小町鸠篇",
                "divider_title": "■ 小町鸠篇（第 6～7 日）",
                "entry": "tt6a",
                "target_ends": ["t_ep"],
                "clear_effects": {"已通关鸠线": "+1"},
            },
            {
                "id": "route_sora",
                "part_title": "第二部　茜崎空篇",
                "divider_title": "■ 茜崎空篇（第 6～7 日）",
                "entry": "tl6a",
                "target_ends": ["t_ep"],
                "clear_effects": {"已通关空线": "+1"},
            },
            {
                "id": "route_you",
                "part_title": "第三部　田中优篇",
                "divider_title": "■ 田中优篇（第 4～7 日）",
                "entry": "sy4a",
                "target_ends": ["syep"],
                "avoid_nodes": ["t_1a"],
                "clear_effects": {"已通关优线": "+1"},
            },
            {
                "id": "route_sara",
                "part_title": "第四部　松永沙罗篇",
                "divider_title": "■ 松永沙罗篇（第 4～7 日）",
                "entry": "ss4a",
                "target_ends": ["ssep__b464"],
                "avoid_nodes": ["t_1a"],
                "clear_effects": {"已通关沙罗线": "+1", "可可篇解锁": "+1"},
            },
            {
                "id": "route_coco",
                "part_title": "第五部　可可篇（真结局）",
                "divider_title": "■ 可可篇（第 3～7 日・真结局）",
                "entry": "yc3a",
                "target_ends": ["ycep"],
                "avoid_nodes": ["t_1a", "tc1a", "tc1d", "tc2a", "sc2e"],
                "clear_effects": {"已通关可可篇": "+1"},
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "kid-lnk-sc3",
        "entry_node": "op00",
        "config": config,
        "nodes": final_nodes,
        "edges": final_edges,
        "assets": assets,
    }


def import_to_db(
    script_dat: Path = DEFAULT_SCRIPT_DAT,
    db_path: Path = DEFAULT_DB_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    """Import Ever 17 into StoryGraphDB and return DB stats."""
    payload = build_ever17_graph(script_dat, assets_dir=assets_dir)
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
    parser = argparse.ArgumentParser(description="Import Ever 17 script.dat into StoryGraphDB")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_DAT, help="Path to script.dat")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite DB")
    args = parser.parse_args(argv)

    stats = import_to_db(args.script, args.db)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
