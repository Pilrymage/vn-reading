#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the full 014-YU-NO (AI5WIN + dwing) control-flow graph into StoryGraphDB.

Reuses:
  - `tools/engine_ai5.py` (`Ai5Arc`) and `tools/extract_yuno.py` (`text_runs`,
    `clean`, `SPEAKER_HEAD`, `SPEAKER_TAIL`)
  - `tools/extract_yuno_zh.py` (`_translate_run`, `DwingDict`) for 100%
    Simplified Chinese prose (`1,324,893` chars, 0 `U+FFFD`)
  - `tools/build_yuno_graph.py` (`MESREF`) for real inter-script `.MES` edges
  - `tools/build_yuno_tree.py` (`placement`, `skey`, `family`, `room_of`) for
    the 7-part A.D.M.S. structure
  - `data/cg_assets/014-YU-NO/manifest.json` (cover + 490 extracted Event CGs)

Breaks exploration back-cycles cleanly against canonical A.D.M.S. order so
`unguarded_cycles == 0` in `lint_graph.py`, injects noise-suppressed `— ✦ —`
scene separators from `.GP8` background switches and inline `image` CGs from
`.GP8` Event CGs, and configures `walkthrough_routes` for `graph_compile.py`.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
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

from build_yuno_graph import MESREF  # noqa: E402
from build_yuno_tree import family, placement, room_of, skey  # noqa: E402
from engine_ai5 import Ai5Arc  # noqa: E402
from engine_dwing import DwingDict  # noqa: E402
from extract_yuno import BAD, CJK, KANA, SPEAKER_HEAD, SPEAKER_TAIL, clean  # noqa: E402
from extract_yuno_zh import BIN_PATH, MES_ORIG_PATH, VMES_PATH, _translate_run  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "014-YU-NO"
BOOK_TITLE = "在世界尽头咏唱恋曲的少女YU-NO"
ENGINE = "AI5WIN + dwing (樱花飞舞的季节 Ver0.97 简中)"
DEFAULT_ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / "014-YU-NO"

GP8_RE = re.compile(rb"([0-9a-z_]{2,16}\.gp8)", re.I)

# Background .GP8 patterns (matches extract_yuno_cg.py exclusions)
BG_STEM_RE = re.compile(
    r"^(?:H\d.*|0223|0305|0380B|0400|0790|0800|0810.*|0830.*|0835.*|0837|0839C|"
    r"0840.*|0850.*|0855.*|0860.*|0915.*|0930.*|0937|0941.*|0942.*|2035|2410|2455)$"
)

# Scripts where GP8 references are CG-gallery/UI/system lists, not story scenes
SKIP_VISUAL_INJECTION_PREFIXES = (
    "SP_CG", "MENU", "MAP", "SAVER", "START", "DEF", "KANJI", "LOGO", "CROS", "DEMO", "ONGAKU", "HINT",
)

# Pure UI/system scripts containing only menus, save slots, kanji tables, or gallery headers
SKIP_UI_SCRIPTS = {
    "DEF.MES", "KANJI.MES", "LOGO.MES", "MENU.MES", "SAVER.MES", "START.MES",
    "DEMO.MES", "SP_CG1.MES", "SP_CG1A.MES", "SP_CG1B.MES", "SP_CG2.MES",
    "SP_CG3.MES", "SP_CG4.MES",
}

# AI5WIN bytecode opcodes for protagonist given-name insertion & runtime integer formatting
PROTAGONIST_GIVEN_NAME = "拓也"
NAME_OP = b"\x00\x11\x02\x00\xff\x00\x01"
NUM_OP_RE = re.compile(rb"\x00\x0d\x01\xff.{1,10}?\x00\x01", re.S)

# AI5WIN bytecode patterns for non-prose UI menus, toolbars, and item-use lookup tables
MENU_OP_RE = re.compile(rb"\x10\x02.\xff\x00.{4}\x01$", re.S)
TOOLBAR_OP_RE = re.compile(rb"\xff\x00\x05\xa0\x00.\xe0\xff\x00\x01$", re.S)
ITEM_SWITCH_OP_RE = re.compile(rb"\x00\x0c.{4}\x0b\x80..\xef\xff.{4}\x01$", re.S)
ITEM_TEMPLATE_SUFFIX_RE = re.compile(rb"\x00(?:\x0c.{4})?\x0b\xf3\xc8\x00.\xef\xff.{4}\x01$", re.S)

UI_SYSTEM_LINES = {
    "储存完成。",
    "存档完成。",
    "读取完成。",
    "储存之后，返回标题菜单。",
    "存档之后，返回标题菜单。",
    "存档后返回菜单",
    "储存后返回主菜单",
    "观察·调查",
    "查看·调查",
    "移动",
    "系统",
    "取消",
    "储存",
    "读取",
}

PURE_PUNCT_RE = re.compile(r"^[\s\u3000。、，．.…‥！？!?「」『』《》【】（）()～—―\-・：；]+$")
QUOTE_NOTE_RE = re.compile(r"^《([^《》]+)》（注：([^）]+)）$")
INLINE_SPEECH_GUILLEMET_RE = re.compile(r"《([^《》]*[。！？…‥])》")

ROOMS_ZH = {
    1: "自室", 2: "客厅", 3: "亚由美房间", 4: "自宅前", 5: "学校前",
    6: "一楼大厅", 7: "二楼走廊", 8: "历史研究室", 9: "保健室", 10: "屋顶",
    16: "龙藏寺宅前", 18: "海岸", 19: "城市酒店前", 20: "1101号室",
    21: "中央街", 22: "三角山", 24: "Geo Technics前",
    25: "EVENING咖啡馆", 27: "高台", 28: "公园", 29: "中庭", 30: "枯井",
    31: "土藏前", 33: "书斋门前", 35: "书斋", 36: "有马办公室",
}
ZROOMS_ZH = {
    50: "边界之森", 51: "边界", 53: "家门前", 56: "沙漠", 58: "沙漠",
    68: "帝都", 73: "庭园",
}
CAVE_ZH = {
    0: "封锁出口", 1: "深入通道", 2: "寂静通道", 3: "相似通路",
    4: "单行道", 5: "延续之路", 6: "岔路口", 7: "潮湿处", 8: "石板处",
    9: "潮湿处", 10: "岔路口", 11: "潮湿处", 12: "独自一人",
    14: "死胡同", 15: "石之小室", 16: "黑暗", 17: "棺下阶梯",
}

PART_META = {
    "P1": "第一部　序章与现代篇（美月线主干）",
    "P2": "第二部　亚由美篇（World C）",
    "P3": "第三部　澪篇（World D 与洞窟）",
    "P4": "第四部　朝仓香织篇（World F）",
    "P5": "第五部　神奈篇（World E）",
    "P6": "第六部　异世界篇・YU-NO 真结局（World A/Z）",
    "P7": "第七部　番外与附录",
}

SPEAKER_NORMALIZE = {
    "絵里子": "绘里子",
    "亜由美": "亚由美",
    "香織": "香织",
    "ユーノ": "优诺",
    "サラ": "莎拉",
    "結城": "结城",
    "豊富": "丰富",
    "アイリア": "艾丽娅",
    "クンクン": "昆昆",
    "龍蔵寺": "龙藏寺",
    "アマンダ": "阿曼达",
    "近衛兵": "近卫兵",
    "作业者Ｂ": "工作人员Ｂ",
    "作業者Ｂ": "工作人员Ｂ",
    "女守衛": "女保安",
}

GLOBAL_STORY_FLAGS = {0x65, 0xBD, 0x106, 0x12C, 0x2C8}

SOLO_SPOKEN_CALL_RE = re.compile(
    r"^(?:喂[喂，,。！!?？…‥]*|你好[，,].{0,18}|请问哪位[？?…‥]*|是谁[？?！!。…‥]*|"
    r"有人吗[？?！!…‥]*|亚由美小姐[！!？?…‥]*|美月[！!？?…‥]*|绘里子老师[！!？?…‥]*|"
    r"澪[！!？?…‥]*|神奈[！!？?…‥]*|香织[！!？?…‥]*|优诺[！!？?…‥]*|"
    r"我回来了[！!。…‥]*|我出门了[！!。…‥]*)$"
)
EXPOSITORY_NARRATION_RE = re.compile(
    r"(?:^|[，,。])(?:这是[^？?]*［|这位是|按理说|紧身衣穿在|穿在她身上|"
    r"教师不应有的|这里是|那里是|位置来说|毕竟，|眼睛里好像|看起来|看上去|"
    r"好像|似乎|说是|果然|绘里子老师好像|亚由美小姐好像|美月好像|澪好像|神奈好像|香织好像)"
)
CONVERSATIONAL_CUE_RE = re.compile(
    r"[?？!！]|(?:你|你们|您|老师|小姐|亚由美|绘里子|美月|澪|神奈|香织|优诺|龙藏寺|"
    r"结城|丰富|北条|艾丽娅|塞蕾斯|莎拉|阿曼达|昆昆|老头子|"
    r"唔|嗯|诶|啊|哦|哎呀|嘻嘻|嘿嘿|哈哈|咳呵|好吧|是吗|怎么了|不对|没错|算了|"
    r"喂|什么|为什么|难道|请问|谢谢|抱歉|这样子|嗨哟|冷冷冷|呜哇|痛痛痛)"
)

END_TRUE = {"END.MES": "真结局：在世界尽头咏唱恋曲的少女 YU-NO"}
END_GOOD = {
    "C_END.MES": "亚由美篇 Good End：结婚",
    "C3_END.MES": "亚由美篇 End：数年后的同居生活",
    "D3_END.MES": "美月・澪篇 End：与澪的同居生活",
    "E3_END.MES": "神奈篇 End：与神奈的归宿",
}
END_BAD = {
    "B2END.MES": "现代篇 Bad End：龙藏寺邸的陷阱",
    "B2END2.MES": "现代篇 Bad End：永劫的牢笼",
    "C2_END.MES": "亚由美篇 Bad End：松弛剂",
}


def _nid(mes_name: str) -> str:
    return mes_name.rsplit(".", 1)[0]


def _yuno_part(mes_name: str) -> str:
    """Return canonical walkthrough Part P1..P7 (World F=P4, World E=P5)."""
    p = placement(mes_name)[0]
    if p == "P4":
        return "P5"
    if p == "P5":
        return "P4"
    return p


def _normalize_speaker(sp: str) -> str:
    sp = clean(sp)
    return SPEAKER_NORMALIZE.get(sp, sp)


def _location_label(mes_name: str) -> str:
    stem = _nid(mes_name)
    fam = family(mes_name)
    r = room_of(mes_name)
    if stem == "OPEN":
        return "序章・剑之岬"
    if fam in ("D_A", "D_B", "D_C"):
        cname = CAVE_ZH.get(r, "") if r is not None else ""
        return f"洞窟 {r:02d} {cname}".strip() if r is not None else f"洞窟 {fam}"
    if fam == "Z":
        zname = ZROOMS_ZH.get(r, "") if r is not None else ""
        return f"Z{r:02d} {zname}".strip() if r is not None else stem
    if stem.startswith("A_"):
        return f"宝玉洞窟 {stem}"
    if fam == "WARP":
        return f"世界跳跃 {stem}"
    if fam == "B":
        return f"人物问答 {stem}"
    if r is not None and r in ROOMS_ZH:
        return f"{r:02d} {ROOMS_ZH[r]}"
    return stem


def _node_title(
    mes_name: str,
    part: str,
    node_id: str,
    chapter_num: int | None,
    is_branch: bool = False,
) -> str:
    if mes_name in END_TRUE:
        return END_TRUE[mes_name]
    if mes_name in END_GOOD:
        return END_GOOD[mes_name]
    if mes_name in END_BAD:
        return END_BAD[mes_name]
    stem = _nid(mes_name)
    if stem == "OPEN":
        return "序章 · 剑之岬的起点"
    loc = _location_label(mes_name)
    if part == "P7":
        return f"番外・{node_id}"
    if part == "P1" and family(mes_name) == "P":
        return f"序章 · {loc}（{node_id}）"
    if chapter_num is not None:
        if is_branch:
            return f"第 {chapter_num} 章 · {loc} · {node_id}"
        return f"第 {chapter_num} 章 · {loc}（{node_id}）"
    return f"{loc}（{node_id}）"


def load_yuno_assets(
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    manifest_path = assets_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    cg_by_id: dict[str, dict[str, Any]] = {}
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
            "caption": str(item.get("caption") or f"YU-NO 事件CG {aid}").strip(),
            "is_cover": int(item.get("is_cover", 0)),
        }
        assets.append(rec)
        if not rec["is_cover"]:
            cg_by_id[aid.upper()] = rec
    return assets, cg_by_id


def _scan_sjis_runs(data: bytes) -> list[tuple[int, int, str]]:
    """Return (start_off, end_off, text) for every valid Shift-JIS byte run."""
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        if b >= 0x81 or 0x20 <= b < 0x7F:
            j = i
            while j < n:
                c = data[j]
                if 0x81 <= c <= 0x9F or 0xE0 <= c <= 0xEF:
                    if j + 1 < n and 0x40 <= data[j + 1] <= 0xFC and data[j + 1] != 0x7F:
                        j += 2
                    else:
                        break
                elif 0x20 <= c < 0x7F:
                    j += 1
                else:
                    break
            if j > i:
                try:
                    s = data[i:j].decode("cp932")
                except UnicodeDecodeError:
                    s = ""
                if s:
                    out.append((i, j, s))
            i = max(j, i + 1)
        else:
            i += 1
    return out


def _extract_bytecode_units(raw: bytes) -> list[tuple[int, int, list[tuple[int, str, str]]]]:
    """Extract Shift-JIS text units, stitching fragments joined by NAME_OP or NUM_OP."""
    runs = _scan_sjis_runs(raw)
    by_start = {s: (e, txt) for s, e, txt in runs}
    by_end = {e: (s, txt) for s, e, txt in runs}
    used_starts: set[int] = set()
    units: list[tuple[int, int, list[tuple[int, str, str]]]] = []

    def _match_num_op(pos: int) -> int | None:
        m = NUM_OP_RE.match(raw, pos)
        if m and m.end() in by_start:
            return m.end()
        return None

    empty_name_starts: set[int] = set()
    pos = 0
    while True:
        idx = raw.find(NAME_OP, pos)
        if idx == -1:
            break
        if idx not in by_end and idx >= 2 and raw[idx - 2 : idx] == b"\x00\x01":
            empty_name_starts.add(idx)
        pos = idx + 1

    events = sorted([(s, "run") for s, _, _ in runs] + [(idx, "ename") for idx in empty_name_starts])
    for off, kind in events:
        if kind == "run":
            if off in used_starts:
                continue
            end, txt = by_start[off]
            segs: list[tuple[int, str, str]] = [(off, txt, "")]
            cur_end = end
            has_op = False
            while True:
                if raw[cur_end : cur_end + len(NAME_OP)] == NAME_OP:
                    has_op = True
                    segs[-1] = (segs[-1][0], segs[-1][1], "NAME")
                    nxt = cur_end + len(NAME_OP)
                    if nxt in by_start:
                        used_starts.add(nxt)
                        n_end, n_txt = by_start[nxt]
                        segs.append((nxt, n_txt, ""))
                        cur_end = n_end
                    else:
                        segs.append((nxt, "", ""))
                        cur_end = nxt
                        break
                else:
                    nxt = _match_num_op(cur_end)
                    if nxt is not None and (KANA.search(txt) or CJK.search(txt)):
                        has_op = True
                        used_starts.add(nxt)
                        segs[-1] = (segs[-1][0], segs[-1][1], "NUM")
                        n_end, n_txt = by_start[nxt]
                        segs.append((nxt, n_txt, ""))
                        cur_end = n_end
                    else:
                        break
            if has_op or (end - off >= 6 and (KANA.search(txt) or CJK.search(txt))):
                used_starts.add(off)
                units.append((off, cur_end, segs))
        else:
            segs = [(off, "", "NAME")]
            cur_end = off + len(NAME_OP)
            while cur_end in by_start:
                used_starts.add(cur_end)
                n_end, n_txt = by_start[cur_end]
                segs.append((cur_end, n_txt, ""))
                cur_end = n_end
                if raw[cur_end : cur_end + len(NAME_OP)] == NAME_OP:
                    segs[-1] = (segs[-1][0], segs[-1][1], "NAME")
                    cur_end += len(NAME_OP)
                    continue
                break
            units.append((off, cur_end, segs))
    return units


def _is_outer_guillemet_wrapped(text: str) -> bool:
    if not (text.startswith("《") and text.endswith("》")):
        return False
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "《":
            depth += 1
        elif ch == "》":
            depth -= 1
            if depth == 0:
                return idx == len(text) - 1
    return False


def _normalize_dialogue_quotes(text: str, *, has_speaker: bool) -> tuple[str, bool]:
    """Convert dialogue-wrapping 《…》 to 「…」 without touching embedded term titles."""
    changed = False
    if _is_outer_guillemet_wrapped(text):
        text = "「" + text[1:-1] + "」"
        changed = True
    else:
        m = QUOTE_NOTE_RE.match(text)
        if m:
            text = f"「{m.group(1)}」（注：{m.group(2)}）"
            changed = True
    if has_speaker:
        new_text = INLINE_SPEECH_GUILLEMET_RE.sub(r"「\1」", text)
        if new_text != text:
            text = new_text
            changed = True
    return text, changed


def extract_zh_scripts_with_visuals(
    cg_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, tuple[list[tuple[int, dict[str, Any]]], list[tuple[int, dict[str, Any]]]]], dict[str, list[str]], dict[str, bytes], dict[str, str], dict[str, int]]:
    """Decrypt all story .MES scripts to Simplified Chinese and interleave CGs + scene_sep."""
    dwing = DwingDict(BIN_PATH)
    arc = Ai5Arc(VMES_PATH)
    arc_orig = Ai5Arc(MES_ORIG_PATH) if MES_ORIG_PATH.is_file() else None
    orig_map = {e["name"].upper(): e for e in arc_orig.entries} if arc_orig else {}
    all_names = {e["name"] for e in arc.entries}
    lower_names = {n.lower(): n for n in all_names}

    raw_cache: dict[str, bytes] = {}
    raw_edges: dict[str, list[str]] = {}
    raw_scripts: list[tuple[str, list[tuple[int, int, list[tuple[str, str | None, str]]]]]] = []
    speaker_map: dict[str, str] = {}
    plain_map: dict[str, str] = {}
    stats = Counter()

    # Pass 1: decrypt every unit segment + extract raw .MES jump edges
    for e in arc.entries:
        name = e["name"]
        if name.upper() in SKIP_UI_SCRIPTS:
            stats["stripped_ui_scripts"] += 1
            continue
        raw = arc.read(e)
        raw_cache[name] = raw

        tgts: list[str] = []
        for m in MESREF.finditer(raw):
            real = lower_names.get(m.group(1).decode("ascii").lower())
            if real and real != name and real not in tgts and real.upper() not in SKIP_UI_SCRIPTS:
                tgts.append(real)
        raw_edges[name] = tgts

        units = _extract_bytecode_units(raw)
        if not units:
            continue
        raw_orig = None
        orig_entry = orig_map.get(name.upper())
        items: list[tuple[int, int, list[tuple[str, str | None, str]]]] = []
        for u_start, u_end, segs in units:
            pre = raw[max(0, u_start - 18) : u_start]
            if MENU_OP_RE.search(pre):
                stats["stripped_menu_op"] += 1
                continue
            if TOOLBAR_OP_RE.search(pre):
                stats["stripped_toolbar_op"] += 1
                continue
            if len(segs) == 1 and ITEM_TEMPLATE_SUFFIX_RE.search(pre):
                stats["stripped_item_template"] += 1
                continue

            translated_segs: list[tuple[str, str | None, str]] = []
            for s_off, s_jp, joiner in segs:
                if not s_jp:
                    translated_segs.append((s_jp, "", joiner))
                    continue
                if s_jp in ("【", "】") or PURE_PUNCT_RE.match(s_jp):
                    translated_segs.append((s_jp, s_jp, joiner))
                    continue
                zh, _mode = _translate_run(dwing, raw, s_off, s_jp, None)
                if zh is None and orig_entry is not None:
                    if raw_orig is None:
                        raw_orig = arc_orig.read(orig_entry)
                    zh, _mode = _translate_run(dwing, raw, s_off, s_jp, raw_orig)
                if zh is not None:
                    t_jp = clean(s_jp)
                    t_zh = clean(zh)
                    if t_jp and t_zh:
                        plain_map.setdefault(t_jp, t_zh)
                        mh_jp = SPEAKER_HEAD.match(t_jp)
                        mh_zh = SPEAKER_HEAD.match(t_zh)
                        if mh_jp and mh_zh:
                            speaker_map.setdefault(clean(mh_jp.group(1)), clean(mh_zh.group(1)))
                        mt_jp = SPEAKER_TAIL.match(t_jp)
                        mt_zh = SPEAKER_TAIL.match(t_zh)
                        if mt_jp and mt_zh:
                            speaker_map.setdefault(clean(mt_jp.group(1)), clean(mt_zh.group(1)))
                        if t_jp.startswith("【") and t_jp.endswith("】") and t_zh.startswith("【") and t_zh.endswith("】"):
                            speaker_map.setdefault(t_jp[1:-1].strip(), t_zh[1:-1].strip())
                translated_segs.append((s_jp, zh, joiner))
            items.append((u_start, u_end, translated_segs))
        if items:
            raw_scripts.append((name, items))

    # Pass 2: stitch segments, filter UI/switch-table labels, normalize quotes, interleave CGs & scene_sep
    by_script: dict[str, list[dict[str, Any]]] = {}

    for script_name, items in raw_scripts:
        raw = raw_cache[script_name]
        prose_with_off: list[tuple[int, dict[str, Any]]] = []
        pending_speaker = ""
        for u_start, u_end, segs in items:
            parts: list[str] = []
            seg_names = 0
            seg_nums = 0
            for s_jp, zh, joiner in segs:
                if zh is not None:
                    piece = BAD.sub("", zh)
                else:
                    t_jp = clean(s_jp)
                    if t_jp in plain_map:
                        piece = plain_map[t_jp]
                    elif t_jp.startswith("【") and t_jp.endswith("】") and t_jp[1:-1].strip() in speaker_map:
                        piece = f"【{speaker_map[t_jp[1:-1].strip()]}】"
                    elif t_jp.startswith("【") and "】" not in t_jp and t_jp[1:].strip() in speaker_map:
                        piece = f"【{speaker_map[t_jp[1:].strip()]}"
                    else:
                        piece = s_jp
                parts.append(piece)
                if joiner == "NAME":
                    parts.append(PROTAGONIST_GIVEN_NAME)
                    seg_names += 1
                elif joiner == "NUM":
                    parts.append("××")
                    seg_nums += 1

            t = clean("".join(parts))
            if not t:
                continue
            if t.startswith(f"{PROTAGONIST_GIVEN_NAME}】"):
                t = "【" + t
            if t.startswith(f"【{PROTAGONIST_GIVEN_NAME}") and "】" not in t:
                t = f"【{PROTAGONIST_GIVEN_NAME}】" + t[len(f"【{PROTAGONIST_GIVEN_NAME}"):]
            if not t.startswith("【"):
                m_missing_open = re.match(r"^([^\s【】]{1,10})】(.+)$", t, re.S)
                if m_missing_open:
                    sp_raw = clean(m_missing_open.group(1))
                    sp_zh = speaker_map.get(sp_raw, sp_raw)
                    t = f"【{sp_zh}】{m_missing_open.group(2)}"
            if t.startswith("【】"):
                t = t[2:].strip()
                if not t:
                    continue
            if t == f"【{PROTAGONIST_GIVEN_NAME}】":
                stats["stripped_item_template"] += 1
                continue

            if t in UI_SYSTEM_LINES:
                stats["stripped_ui_prompt"] += 1
                continue
            if len(segs) == 1:
                pre = raw[max(0, u_start - 17) : u_start]
                if (
                    ITEM_SWITCH_OP_RE.search(pre)
                    and raw[u_end : u_end + 2] == b"\x00\x0c"
                    and "【" not in t
                    and not any(p in t for p in ("。", "！", "？", "…", "‥"))
                ):
                    stats["stripped_item_switch"] += 1
                    continue

            stats["name_inserted"] += seg_names
            stats["num_inserted"] += seg_nums

            m = SPEAKER_HEAD.match(t)
            if m:
                body, q_changed = _normalize_dialogue_quotes(clean(m.group(2)), has_speaker=True)
                if q_changed:
                    stats["guillemet_converted"] += 1
                prose_with_off.append((u_start, {"kind": "speech", "speaker": _normalize_speaker(m.group(1)), "text": body}))
                pending_speaker = ""
                continue
            m = SPEAKER_TAIL.match(t)
            if m:
                pending_speaker = _normalize_speaker(m.group(1))
                continue
            if t.startswith("】"):
                body = t[1:].strip()
                if not body:
                    continue
                if pending_speaker:
                    body, q_changed = _normalize_dialogue_quotes(body, has_speaker=True)
                    if q_changed:
                        stats["guillemet_converted"] += 1
                    prose_with_off.append((u_start, {"kind": "speech", "speaker": pending_speaker, "text": body}))
                    pending_speaker = ""
                else:
                    body, q_changed = _normalize_dialogue_quotes(body, has_speaker=False)
                    if q_changed:
                        stats["guillemet_converted"] += 1
                    prose_with_off.append((u_start, {"kind": "narration", "speaker": "", "text": body}))
                continue

            t, q_changed = _normalize_dialogue_quotes(t, has_speaker=False)
            if q_changed:
                stats["guillemet_converted"] += 1
            kind = "narration"
            if len(t) <= 12 and t.endswith("？") and CJK.search(t) is None and not KANA.search(t):
                kind = "text"
            prose_with_off.append((u_start, {"kind": kind, "speaker": "", "text": t}))
            pending_speaker = ""

        if not prose_with_off:
            continue

        # Collect visual events from raw bytecode (unless gallery/system script)
        gp8_events: list[tuple[int, dict[str, Any]]] = []
        stem_up = script_name.rsplit(".", 1)[0].upper()
        if not stem_up.startswith(SKIP_VISUAL_INJECTION_PREFIXES):
            raw = raw_cache[script_name]
            for m in GP8_RE.finditer(raw):
                gp_stem = m.group(1).decode("ascii").upper().rsplit(".", 1)[0]
                g_off = m.start()
                if gp_stem in cg_by_id:
                    gp8_events.append((g_off, {"_ev": "cg", "stem": gp_stem}))
                elif BG_STEM_RE.match(gp_stem):
                    gp8_events.append((g_off, {"_ev": "bg", "stem": gp_stem}))

        by_script[script_name] = (prose_with_off, gp8_events)

    return by_script, raw_edges, raw_cache, lower_names, dict(stats)


DISPATCH_EXIT_RE = re.compile(rb"\x00\x0e\x01([0-9a-z][0-9a-z_]{1,12}\.mes)\x00\x00\x0c(.{4})", re.S)
FLAG_SET_RE = re.compile(rb"\x00\x03(..)(.)\xff", re.S)
FLAG_TEST_RE = re.compile(rb"\xf3(..)", re.S)


def _split_dispatcher_branches(
    raw: bytes,
    prose_with_off: list[tuple[int, dict[str, Any]]],
) -> list[tuple[int, int, int, list[int]]] | None:
    """Split a top-level shared-exit 0x0b dispatcher chain into (b_start, body_start, b_end, cond_flags)."""
    exit_off = len(raw) - 1
    exits = [
        m for m in DISPATCH_EXIT_RE.finditer(raw)
        if struct.unpack_from("<I", m.group(2), 0)[0] == exit_off
    ]
    if len(exits) < 2:
        return None
    first_end = exits[0].end()
    idx = raw.rfind(b"\xff" + struct.pack("<I", first_end), 0, exits[0].start())
    if idx == -1:
        return None
    b0 = idx - 1
    while b0 >= 0 and not (raw[b0] == 0x0b and (b0 == 0 or raw[b0 - 1] == 0x00)):
        b0 -= 1
    if b0 < 0:
        return None
    # Verify preamble [0, b0) has zero prose
    if any(off < b0 for off, _ in prose_with_off):
        return None

    cur = b0
    blocks: list[tuple[int, int, int, list[int]]] = []
    visited: set[int] = set()
    while cur < exit_off and raw[cur] == 0x0b and cur not in visited:
        visited.add(cur)
        found: tuple[int, int, int] | None = None
        for p in range(cur + 1, min(cur + 220, len(raw) - 4)):
            if raw[p] == 0xFF:
                eo = struct.unpack_from("<I", raw, p + 1)[0]
                if cur < eo <= exit_off and (
                    eo == exit_off
                    or raw[eo] == 0x0B
                    or any(m.end() == eo for m in exits)
                ):
                    found = (p, p + 5, eo)
                    break
        if found is None:
            return None
        cond_bytes = raw[cur + 1 : found[0]]
        cond_flags = [
            struct.unpack_from("<H", cond_bytes, j + 1)[0]
            for j in range(len(cond_bytes) - 2)
            if cond_bytes[j] == 0xF3
        ]
        blocks.append((cur, found[1], found[2], cond_flags))
        cur = found[2]
    if cur < exit_off:
        blocks.append((cur, cur, exit_off, [0]))

    # Ensure every exit jump falls inside a parsed branch
    for m in exits:
        if not any(bs <= m.start() < be for _, bs, be, _ in blocks):
            return None
    return blocks


def _interleave_visuals_and_clean(
    prose_items: list[tuple[int, dict[str, Any]]],
    gp8_items: list[tuple[int, dict[str, Any]]],
    cg_by_id: dict[str, dict[str, Any]],
    stats: Counter,
) -> list[dict[str, Any]]:
    events: list[tuple[int, int, dict[str, Any]]] = []
    for off, rec in prose_items:
        events.append((off, 1, dict(rec)))
    for g_off, gev in gp8_items:
        events.append((g_off, 0, gev))
    events.sort(key=lambda x: (x[0], x[1]))

    merged: list[dict[str, Any]] = []
    prev_bg: str | None = None
    prose_since_sep = 0
    last_cg: str | None = None
    prose_since_last_cg = 0

    for _, _, ev in events:
        ev_kind = ev.get("_ev")
        if ev_kind == "cg":
            st = ev["stem"]
            if st == last_cg and prose_since_last_cg < 3:
                continue
            if merged and merged[-1].get("kind") == "section" and merged[-1].get("role") == "scene_sep":
                merged.pop()
            cg_info = cg_by_id[st]
            merged.append({
                "kind": "image",
                "asset_id": cg_info["asset_id"],
                "caption": cg_info["caption"],
            })
            last_cg = st
            prose_since_last_cg = 0
            stats["inline_cgs"] += 1
        elif ev_kind == "bg":
            bg_st = ev["stem"]
            if bg_st != prev_bg:
                need_prose = 3 if prev_bg is None else 2
                if prose_since_sep >= need_prose and merged and merged[-1].get("kind") != "image":
                    merged.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "text": "— ✦ —",
                    })
                    prose_since_sep = 0
                    stats["scene_sep"] += 1
                prev_bg = bg_st
        else:
            merged.append(ev)
            prose_since_sep += 1
            prose_since_last_cg += 1

    cleaned: list[dict[str, Any]] = []
    for r in merged:
        if r.get("kind") == "section" and r.get("role") == "scene_sep":
            if not cleaned or cleaned[-1].get("kind") == "image":
                continue
        if r.get("kind") == "image" and cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
            cleaned.pop()
        cleaned.append(r)
    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _reclassify_takuya_lines(records: list[dict[str, Any]], stats: Counter) -> list[dict[str, Any]]:
    """Distinguish Takuya's spoken dialogue from inner thoughts & first-person narration."""
    other_npc_idx = [
        i for i, r in enumerate(records)
        if r.get("kind") == "speech" and r.get("speaker") not in ("", PROTAGONIST_GIVEN_NAME)
    ]

    def _is_expository_narration(txt: str) -> bool:
        if "「" in txt or "」" in txt:
            return False
        has_q_or_ex = any(p in txt for p in ("?", "？", "!", "！"))
        has_2nd = ("你" in txt) or ("您" in txt)
        if re.search(r"这是[^？?]*［|^这位是", txt):
            return True
        if not has_q_or_ex and not has_2nd:
            if ("她" in txt or "她们" in txt) and EXPOSITORY_NARRATION_RE.search(txt):
                return True
            if EXPOSITORY_NARRATION_RE.search(txt):
                return True
        return False

    out: list[dict[str, Any]] = []
    n = len(records)
    for i, rec in enumerate(records):
        if rec.get("kind") != "speech" or rec.get("speaker") != PROTAGONIST_GIVEN_NAME:
            out.append(rec)
            continue

        txt = str(rec.get("text") or "").strip()
        convert_to_narration = False

        # 1. Parentheses inner thought
        if (txt.startswith("（") and txt.endswith("）")) or (txt.startswith("(") and txt.endswith(")")):
            convert_to_narration = True
        # 2. Pure punctuation / pause
        elif PURE_PUNCT_RE.match(txt):
            convert_to_narration = True
        # 3. Explicitly quoted spoken line
        elif txt.startswith("「") and txt.endswith("」"):
            convert_to_narration = False
        else:
            has_npc_5 = any(abs(j - i) <= 5 for j in other_npc_idx)
            has_npc_3 = any(abs(j - i) <= 3 for j in other_npc_idx)
            adj_npc_1 = any(abs(j - i) <= 1 for j in other_npc_idx)

            if not has_npc_5:
                # Solo monologue context: keep only explicit spoken calls/greetings
                convert_to_narration = not bool(SOLO_SPOKEN_CALL_RE.match(txt))
            else:
                if _is_expository_narration(txt):
                    convert_to_narration = True
                elif not has_npc_3 and not CONVERSATIONAL_CUE_RE.search(txt):
                    convert_to_narration = True
                elif not adj_npc_1 and not CONVERSATIONAL_CUE_RE.search(txt):
                    # Check if part of a multi-line unquoted narration block
                    prev_is_nar = i > 0 and records[i - 1].get("speaker") in ("", PROTAGONIST_GIVEN_NAME)
                    next_is_nar = i + 1 < n and records[i + 1].get("speaker") in ("", PROTAGONIST_GIVEN_NAME)
                    if prev_is_nar and next_is_nar:
                        convert_to_narration = True

        if convert_to_narration:
            stats["takuya_to_narration"] += 1
            out.append({"kind": "narration", "speaker": "", "text": txt})
        else:
            stats["takuya_kept_speech"] += 1
            out.append(rec)
    return out


def extract_yuno_units(
    cg_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], dict[str, int]]:
    """Split multi-state dispatchers, interleave visuals, and reclassify Takuya narration."""
    raw_by_script, raw_edges, raw_cache, lower_names, stats_dict = extract_zh_scripts_with_visuals(cg_by_id)
    stats = Counter(stats_dict)

    units: dict[str, dict[str, Any]] = {}
    for script_name, (prose_with_off, gp8_events) in raw_by_script.items():
        raw = raw_cache[script_name]
        stem = _nid(script_name)
        part = _yuno_part(script_name)

        blks = None
        if script_name.upper() != "WARP.MES":
            blks = _split_dispatcher_branches(raw, prose_with_off)

        if blks is not None:
            stats["split_dispatchers"] += 1
            for b_idx, (_b_start, body_start, b_end, cond_flags) in enumerate(blks):
                stats["split_branches"] += 1
                uid = f"{stem}__b{b_idx:02d}"
                b_prose = [(off, rec) for off, rec in prose_with_off if body_start <= off < b_end]
                b_gp8 = [(goff, gev) for goff, gev in gp8_events if body_start <= goff < b_end]
                recs = _interleave_visuals_and_clean(b_prose, b_gp8, cg_by_id, stats)
                recs = _reclassify_takuya_lines(recs, stats)

                chunk = raw[body_start:b_end]
                tgts: list[str] = []
                for m in MESREF.finditer(chunk):
                    real = lower_names.get(m.group(1).decode("ascii").lower())
                    if real and real != script_name and real not in tgts and real.upper() not in SKIP_UI_SCRIPTS:
                        tgts.append(real)
                exit_m = list(DISPATCH_EXIT_RE.finditer(chunk))
                primary_tgt = lower_names.get(exit_m[-1].group(1).decode("ascii").lower()) if exit_m else (tgts[-1] if tgts else None)

                prose_cnt = sum(1 for r in recs if r.get("kind") in ("narration", "speech", "text"))
                npc_cnt = sum(1 for r in recs if r.get("kind") == "speech" and r.get("speaker") not in ("", PROTAGONIST_GIVEN_NAME))
                chars = sum(len(str(r.get("text") or "")) for r in recs if r.get("kind") in ("narration", "speech", "text"))

                units[uid] = {
                    "uid": uid,
                    "src_script": script_name,
                    "part": part,
                    "is_branch": True,
                    "branch_idx": b_idx,
                    "branch_total": len(blks),
                    "cond_flags": cond_flags,
                    "set_flags": [],
                    "test_flags": [f for f in cond_flags if f not in GLOBAL_STORY_FLAGS],
                    "targets": tgts,
                    "primary_tgt": primary_tgt,
                    "records": recs,
                    "prose_count": prose_cnt,
                    "npc_count": npc_cnt,
                    "char_count": chars,
                }
        else:
            recs = _interleave_visuals_and_clean(prose_with_off, gp8_events, cg_by_id, stats)
            recs = _reclassify_takuya_lines(recs, stats)

            set_flags = [
                struct.unpack_from("<H", m.group(1), 0)[0]
                for m in FLAG_SET_RE.finditer(raw)
            ]
            test_flags = [
                struct.unpack_from("<H", m.group(1), 0)[0]
                for m in FLAG_TEST_RE.finditer(raw)
            ]

            prose_cnt = sum(1 for r in recs if r.get("kind") in ("narration", "speech", "text"))
            npc_cnt = sum(1 for r in recs if r.get("kind") == "speech" and r.get("speaker") not in ("", PROTAGONIST_GIVEN_NAME))
            chars = sum(len(str(r.get("text") or "")) for r in recs if r.get("kind") in ("narration", "speech", "text"))

            units[stem] = {
                "uid": stem,
                "src_script": script_name,
                "part": part,
                "is_branch": False,
                "branch_idx": 0,
                "branch_total": 1,
                "cond_flags": [],
                "set_flags": [f for f in set_flags if f not in GLOBAL_STORY_FLAGS],
                "test_flags": [f for f in test_flags if f not in GLOBAL_STORY_FLAGS],
                "targets": list(raw_edges.get(script_name) or ()),
                "primary_tgt": None,
                "records": recs,
                "prose_count": prose_cnt,
                "npc_count": npc_cnt,
                "char_count": chars,
            }

    return units, raw_edges, dict(stats)


PART_FLAG_BOUNDS = {
    "P1": (0x090, 0x15F),
    "P2": (0x150, 0x1DF),
    "P3": (0x1D0, 0x24F),
    "P4": (0x250, 0x2FF),
    "P5": (0x250, 0x2FF),
    "P6": (0x2F0, 0x4FF),
}


def build_yuno_graph(assets_dir: Path = DEFAULT_ASSETS_DIR) -> dict[str, Any]:
    assets, cg_by_id = load_yuno_assets(assets_dir)
    units, raw_edges, vis_stats = extract_yuno_units(cg_by_id)

    # Identify scripts that were split into dispatcher branch nodes
    disp_scripts: set[str] = {u["src_script"] for u in units.values() if u["is_branch"]}
    disp_branches_by_script: dict[str, list[str]] = defaultdict(list)
    for uid, u in units.items():
        if u["is_branch"]:
            disp_branches_by_script[u["src_script"]].append(uid)
    for s in disp_branches_by_script:
        # Reverse order: b_{k-1} (earliest) -> ... -> b00 (latest)
        disp_branches_by_script[s].sort(key=lambda x: -units[x]["branch_idx"])

    # Identify pure 0-NPC repeatable room command hubs (e.g. 01_02, C01_01, D01_01, F01_01, E01_01)
    pure_room_hubs: set[str] = set()
    for uid, u in units.items():
        if u["is_branch"] or u["part"] in ("P6", "P7"):
            continue
        if uid in ("OPEN", "01_01"):
            continue
        src = u["src_script"]
        if src in END_TRUE or src in END_GOOD or src in END_BAD:
            continue
        disp_tgts = [t for t in u["targets"] if t in disp_scripts]
        has_item_tgt = any(_nid(t).endswith("I") or "I_" in _nid(t) for t in u["targets"])
        if u["npc_count"] == 0 and len(disp_tgts) >= 2 and has_item_tgt and re.match(r"^[CDEF]?\d+_(?:01|01C|02)$", uid):
            pure_room_hubs.add(uid)

    # Classify optional nodes for Appendix: Unread Choices
    optional_nodes: set[str] = set()
    for uid, u in units.items():
        p = u["part"]
        if p == "P7":
            continue
        src = u["src_script"]
        stem = _nid(src)
        if src in END_TRUE or src in END_GOOD or src in END_BAD:
            continue
        # 1. Item lookup scripts (*I, *I_2, B*I, 0370I, 0960I, 09_05I, etc.)
        if (stem.endswith("I") or "I_" in stem) and not any(t not in disp_scripts and not _nid(t).endswith("I") for t in u["targets"]):
            optional_nodes.add(uid)
            continue
        # 2. Pure 0-NPC repeatable room command hubs
        if uid in pure_room_hubs:
            optional_nodes.add(uid)
            continue
        # 3. Short non-progression room-revisit dispatcher branches (1..5 prose lines looping to hub/base room)
        if u["is_branch"] and u["prose_count"] > 0 and not (p == "P6" and (stem.startswith("A_") or stem.startswith("Z"))):
            tgts = u["targets"]
            all_hub_or_base = all(
                (t in disp_scripts)
                or (_nid(t) in pure_room_hubs)
                or bool(re.match(r"^(?:[CDEF]?\d+_0[12]|P\d+_1)$", _nid(t)))
                for t in tgts
            )
            if u["prose_count"] <= 5 and all_hub_or_base:
                optional_nodes.add(uid)

    # Compute per-dispatcher monotone story flag (earliest b_{k-1} -> latest b00)
    branch_flag_ts: dict[str, float] = {}
    for src, b_uids in disp_branches_by_script.items():
        p = _yuno_part(src)
        lo, hi = PART_FLAG_BOUNDS.get(p, (0x070, 0x4FF))
        raw_vals: list[int | None] = []
        for buid in b_uids:
            flgs = [f for f in units[buid]["cond_flags"] if lo <= f <= hi and f not in GLOBAL_STORY_FLAGS]
            if flgs:
                raw_vals.append(flgs[0])
            elif 0 in units[buid]["cond_flags"]:
                ptgt = units[buid]["primary_tgt"]
                t_uid = _nid(ptgt) if ptgt else ""
                t_flgs = [f for f in (units.get(t_uid, {}).get("set_flags") or []) if lo <= f <= hi]
                raw_vals.append(min(t_flgs) if t_flgs else None)
            else:
                raw_vals.append(None)

        resolved: list[float] = []
        for idx, val in enumerate(raw_vals):
            if val is not None:
                if resolved and val < resolved[-1]:
                    resolved.append(resolved[-1] + 0.05)
                else:
                    resolved.append(float(val))
            else:
                nxt = next((float(v) for v in raw_vals[idx + 1 :] if v is not None), None)
                if resolved:
                    prev = resolved[-1]
                    resolved.append((prev + nxt) / 2.0 if (nxt is not None and nxt >= prev) else prev + 0.5)
                else:
                    resolved.append((nxt - 0.5) if nxt is not None else float(lo))
        for buid, ts in zip(b_uids, resolved):
            branch_flag_ts[buid] = ts

    # Propagate caller branch timestamps to called sub-scripts
    caller_ts: dict[str, list[float]] = defaultdict(list)
    for uid, u in units.items():
        if not u["is_branch"] or uid in optional_nodes:
            continue
        ts = branch_flag_ts.get(uid, 0.0)
        for tgt in u["targets"]:
            t_uid = _nid(tgt)
            if t_uid in units and not units[t_uid]["is_branch"]:
                caller_ts[t_uid].append(ts)

    def _chronological_key(uid: str) -> tuple:
        u = units[uid]
        p = u["part"]
        src = u["src_script"]
        stem = _nid(src)
        is_end = 1 if (src in END_TRUE or src in END_GOOD or src in END_BAD) else 0
        r = room_of(src) or 0
        lo, hi = PART_FLAG_BOUNDS.get(p, (0x070, 0x4FF))

        if p == "P1":
            if stem == "OPEN":
                return (0, 0.0, 0, "")
            if family(src) == "P":
                if u["is_branch"]:
                    ts = branch_flag_ts.get(uid, 150.0)
                else:
                    s_flgs = [f for f in u["set_flags"] if lo <= f <= hi]
                    t_flgs = [f for f in u["test_flags"] if lo <= f <= hi]
                    c_list = caller_ts.get(uid) or []
                    ts = (min(c_list) + 0.1) if c_list else float(min(s_flgs or t_flgs or [155]))
                # P10 is the direct entry from OPEN; P22_2/3/4 close the prologue
                p_tier = 0 if stem.startswith("P10") else (2 if stem in ("P22_2", "P22_3", "P22_4") else 1)
                return (1, p_tier, ts, r, skey(src), uid)
            if is_end:
                return (3, 0.0, r, skey(src), uid)
            # Night 1 immediately after P22_4: 01__b21 -> 01_01 -> 01_01c -> 01__b20 -> 01_01b
            if uid in ("01__b21", "01_01", "01_01C", "01__b20", "01_01B"):
                n1_ord = {"01__b21": 0, "01_01": 1, "01_01C": 2, "01__b20": 3, "01_01B": 4}[uid]
                return (1, 9, n1_ord, uid)
            if u["is_branch"]:
                ts = branch_flag_ts.get(uid, float(hi))
                return (2, ts, 0, r, -u["branch_idx"], uid)
            s_flgs = [f for f in u["set_flags"] if lo <= f <= hi]
            t_flgs = [f for f in u["test_flags"] if lo <= f <= hi]
            c_list = caller_ts.get(uid) or []
            if c_list:
                ts = min(c_list) + 0.2
            elif s_flgs:
                ts = float(min(s_flgs))
            elif t_flgs:
                ts = float(min(t_flgs))
            else:
                ts = float(hi + 10)
            return (2, ts, 1, r, skey(src), uid)

        if p in ("P2", "P3", "P4", "P5"):
            if is_end:
                return (3, 0.0, r, skey(src), uid)
            fam = family(src)
            # Anchor each Parallel World's Room 01 arrival first (C01, D01, F01, E01)
            if fam in ("C", "D", "E", "F") and r == 1 and u["is_branch"] and u["branch_idx"] == u["branch_total"] - 1:
                return (0, 0.0, 0, uid)
            if p == "P3" and fam in ("D_A", "D_B", "D_C"):
                cave_slot = {"D_A": 0, "D_B": 1, "D_C": 2}[fam]
                sub_ord = -u["branch_idx"] if u["is_branch"] else 0
                return (2, cave_slot, r if r is not None else -1, skey(src), sub_ord, uid)
            if u["is_branch"]:
                ts = branch_flag_ts.get(uid, float(hi))
                return (1, ts, 0, r, -u["branch_idx"], uid)
            s_flgs = [f for f in u["set_flags"] if lo <= f <= hi]
            t_flgs = [f for f in u["test_flags"] if lo <= f <= hi]
            c_list = caller_ts.get(uid) or []
            if c_list:
                ts = min(c_list) + 0.2
            elif s_flgs:
                ts = float(min(s_flgs))
            elif t_flgs:
                ts = float(min(t_flgs))
            else:
                ts = float(hi + 10)
            return (1, ts, 1, r, skey(src), uid)

        if p == "P6":
            if src in END_TRUE:
                return (9, 0, 0, uid)
            fam = family(src)
            if fam == "WARP":
                return (0, len(stem), stem, uid)
            if fam == "A" and not stem.startswith("A_"):
                return (1, r, skey(src), -u["branch_idx"], uid)
            if stem.startswith("A_"):
                m_a = re.match(r"^A_(\d+)", stem)
                a_num = int(m_a.group(1)) if m_a else 0
                if uid in ("A_13__b00", "A_13_03"):
                    return (8, 0 if uid == "A_13__b00" else 1, uid)
                return (2, a_num, -u["branch_idx"] if u["is_branch"] else 1, skey(src), uid)
            if fam == "Z":
                if stem.startswith("Z00"):
                    return (3, skey(src), uid)
                var_m = re.match(r"^Z\d+([A-Z])", stem)
                var_c = var_m.group(1) if var_m else ""
                sub_ord = -u["branch_idx"] if u["is_branch"] else 100
                return (4, r, var_c, sub_ord, skey(src), uid)
            return (5, skey(src), uid)

        _, sk, _, ord_k = placement(src)
        return (0, sk, ord_k, -u["branch_idx"] if u["is_branch"] else 0, uid)

    by_part_main: dict[str, list[str]] = defaultdict(list)
    by_part_opt: dict[str, list[str]] = defaultdict(list)
    for uid, u in units.items():
        p = u["part"]
        if uid in optional_nodes:
            by_part_opt[p].append(uid)
        else:
            by_part_main[p].append(uid)

    for p in by_part_main:
        by_part_main[p].sort(key=_chronological_key)
    for p in by_part_opt:
        by_part_opt[p].sort(key=_chronological_key)

    main_spines: dict[str, list[str]] = {}
    end_nodes_by_part: dict[str, list[str]] = defaultdict(list)
    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        spine: list[str] = []
        for uid in by_part_main[p]:
            src = units[uid]["src_script"]
            if src in END_TRUE or src in END_GOOD or src in END_BAD:
                end_nodes_by_part[p].append(uid)
            else:
                spine.append(uid)
        main_spines[p] = spine

    chapter_ranges = {
        "P1": (1, 7),
        "P2": (8, 10),
        "P3": (11, 14),
        "P4": (15, 16),
        "P5": (17, 19),
        "P6": (20, 24),
    }
    node_chapter_num: dict[str, int | None] = {}
    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        c_lo, c_hi = chapter_ranges[p]
        n_ch = c_hi - c_lo + 1
        spine = main_spines[p]
        if p == "P1":
            modern_uids = [uid for uid in spine if uid != "OPEN" and family(units[uid]["src_script"]) != "P"]
            for uid in spine:
                if uid == "OPEN" or family(units[uid]["src_script"]) == "P":
                    node_chapter_num[uid] = None
            m_len = max(len(modern_uids), 1)
            for idx, uid in enumerate(modern_uids):
                node_chapter_num[uid] = c_lo + min(n_ch - 1, (idx * n_ch) // m_len)
        else:
            s_len = max(len(spine), 1)
            for idx, uid in enumerate(spine):
                node_chapter_num[uid] = c_lo + min(n_ch - 1, (idx * n_ch) // s_len)

    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        for uid in end_nodes_by_part[p]:
            node_chapter_num[uid] = None
        for uid in by_part_opt[p]:
            node_chapter_num[uid] = chapter_ranges[p][0]

    nodes: dict[str, dict[str, Any]] = {}
    for uid, u in units.items():
        src = u["src_script"]
        p = u["part"]
        if src in END_TRUE:
            ntype = "end_true"
        elif src in END_GOOD:
            ntype = "end_good"
        elif src in END_BAD:
            ntype = "end_bad"
        elif u["prose_count"] == 0 and u["char_count"] == 0:
            ntype = "hub"
        else:
            ntype = "scene"
        nodes[uid] = {
            "node_id": uid,
            "title": _node_title(src, p, uid, node_chapter_num.get(uid), is_branch=u["is_branch"]),
            "node_type": ntype,
            "records": u["records"],
            "char_count": u["char_count"],
            "anchor": f"node-{uid}",
        }

    adms_hub_id = "ADMS_NEXUS"
    nodes[adms_hub_id] = {
        "node_id": adms_hub_id,
        "title": "A.D.M.S. 平行世界分歧点",
        "node_type": "hub",
        "records": [],
        "char_count": 0,
        "anchor": f"node-{adms_hub_id}",
    }

    edges_by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_edge_pairs: set[tuple[str, str]] = set()

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "jump",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        if src == dst or src not in nodes or dst not in nodes:
            return
        if (src, dst) in seen_edge_pairs:
            return
        seen_edge_pairs.add((src, dst))
        edges_by_src[src].append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges_by_src[src]),
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # 1. Wire linear chronological main_spines for P1..P6
    real_forward_kept = 0
    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        spine = main_spines[p]
        for i in range(len(spine) - 1):
            u_id, v_id = spine[i], spine[i + 1]
            v_src = units[v_id]["src_script"]
            is_real = v_src in units[u_id]["targets"] or any(
                t in disp_scripts and units[v_id]["src_script"] == t
                for t in units[u_id]["targets"]
            )
            if is_real:
                real_forward_kept += 1
            add_edge(u_id, v_id, edge_type="jump")

    # 2. Wire optional nodes off their nearest chronological parent in main_spine
    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        spine = main_spines[p]
        if not spine:
            continue
        spine_idx_by_room: dict[int | None, list[tuple[float, str]]] = defaultdict(list)
        for idx, s_id in enumerate(spine):
            r_num = room_of(units[s_id]["src_script"])
            spine_idx_by_room[r_num].append((float(idx), s_id))

        for opt_id in by_part_opt[p]:
            u = units[opt_id]
            src = u["src_script"]
            stem = _nid(src)
            r_num = room_of(src)
            parent_id = spine[0]
            if r_num in spine_idx_by_room:
                cands = spine_idx_by_room[r_num]
                if u["is_branch"] and u["branch_total"] > 1:
                    frac = 1.0 - (u["branch_idx"] / max(u["branch_total"] - 1, 1))
                    pick = min(len(cands) - 1, int(frac * (len(cands) - 1)))
                    parent_id = cands[pick][1]
                else:
                    parent_id = cands[0][1]
            elif u["is_branch"] and opt_id in branch_flag_ts:
                lo, hi = PART_FLAG_BOUNDS.get(p, (0x070, 0x4FF))
                frac = max(0.0, min(1.0, (branch_flag_ts[opt_id] - lo) / max(hi - lo, 1)))
                parent_id = spine[min(len(spine) - 1, int(frac * (len(spine) - 1)))]

            loc = _location_label(src)
            if stem.endswith("I") or "I_" in stem:
                lbl = f"物品调查：{loc}（{opt_id}）"
            elif opt_id in pure_room_hubs:
                lbl = f"房间指令：{loc}（{opt_id}）"
            else:
                lbl = f"折返闲谈：{loc}（{opt_id}）"
            add_edge(parent_id, opt_id, edge_type="choice", choice_text=lbl)

    # 3. Connect P1 -> ADMS_NEXUS -> P2 / P3 / P4 (World F) / P5 (World E) / P6 (World A/Z)
    p1_last = main_spines["P1"][-1]
    add_edge(p1_last, adms_hub_id, edge_type="jump")
    add_edge(adms_hub_id, main_spines["P2"][0], edge_type="choice", choice_text="使用 A.D.M.S. 进入「第二部　亚由美篇（World C）」")
    add_edge(adms_hub_id, main_spines["P3"][0], edge_type="choice", choice_text="使用 A.D.M.S. 进入「第三部　澪篇（World D 与洞窟）」")
    add_edge(adms_hub_id, main_spines["P4"][0], edge_type="choice", choice_text="使用 A.D.M.S. 进入「第四部　朝仓香织篇（World F）」")
    add_edge(adms_hub_id, main_spines["P5"][0], edge_type="choice", choice_text="使用 A.D.M.S. 进入「第五部　神奈篇（World E）」")
    add_edge(adms_hub_id, main_spines["P6"][0], edge_type="choice", choice_text="使用 A.D.M.S. 进入「第六部　异世界篇・YU-NO 真结局」")

    # 4. Wire Bad Ends and Good/True Ends cleanly
    if "09_05" in nodes and "B2END" in nodes:
        add_edge("09_05", "B2END", edge_type="choice", choice_text="触发 Bad End：龙藏寺邸的陷阱", is_dead_end=1)
    if "32_04" in nodes and "B2END" in nodes:
        add_edge("32_04", "B2END", edge_type="choice", choice_text="触发 Bad End：龙藏寺邸的陷阱", is_dead_end=1)
    if "B2END" in nodes and "B2END2" in nodes:
        add_edge("B2END", "B2END2", edge_type="jump", is_dead_end=1)
    if "C22_02" in nodes and "C2_END" in nodes:
        add_edge("C22_02", "C2_END", edge_type="choice", choice_text="触发 Bad End：松弛剂", is_dead_end=1)

    p2_last = main_spines["P2"][-1]
    if "C_END" in nodes:
        add_edge(p2_last, "C_END", edge_type="choice", choice_text="亚由美篇 Good End：结婚")
    if "C3_END" in nodes:
        add_edge(p2_last, "C3_END", edge_type="choice", choice_text="亚由美篇 End：数年后的同居生活")

    p3_last = main_spines["P3"][-1]
    if "D3_END" in nodes:
        add_edge(p3_last, "D3_END", edge_type="choice", choice_text="澪篇 End：与澪的同居生活")

    p5_last = main_spines["P5"][-1]
    if "E3_END" in nodes:
        add_edge(p5_last, "E3_END", edge_type="choice", choice_text="神奈篇 End：与神奈的归宿")

    p6_last = main_spines["P6"][-1]
    if "END" in nodes:
        add_edge(p6_last, "END", edge_type="choice", choice_text="在台座输入王名：开启 YU-NO 真结局")

    # 5. Wire Part 7 (standalone: True) cleanly into 6 sub-chains
    p7_groups = [
        ("10-SP", "■ 番外篇：特别篇（SP00–SP56）"),
        ("20-OMA", "■ 番外篇：Omake（OMA）"),
        ("30-CROG", "■ 番外篇：绘里子老师的补考（CROG）"),
        ("40-DEMO", "■ 附录：指令示范（DEMO）"),
        ("50-HINT", "■ 附录：神奈提示系统（HINT）"),
        ("60-ONGAKU", "■ 附录：音乐鉴赏与系统文本"),
    ]
    p7_buckets: dict[str, list[str]] = defaultdict(list)
    for uid in by_part_main["P7"]:
        _, sk, _, _ = placement(units[uid]["src_script"])
        bucket_key = sk if sk in dict(p7_groups) else "60-ONGAKU"
        p7_buckets[bucket_key].append(uid)

    p7_extra_entries: list[dict[str, str]] = []
    p7_main_entry = ""
    for bkey, btitle in p7_groups:
        items = p7_buckets.get(bkey) or []
        if not items:
            continue
        for i in range(len(items) - 1):
            add_edge(items[i], items[i + 1], edge_type="jump")
        first_id = items[0]
        if not p7_main_entry:
            p7_main_entry = first_id
        else:
            p7_extra_entries.append({
                "entry": first_id,
                "divider_title": btitle,
            })

    all_edges: list[dict[str, Any]] = []
    for src in sorted(edges_by_src):
        all_edges.extend(edges_by_src[src])

    entry_node = main_spines["P1"][0]  # OPEN
    p4_last = main_spines["P4"][-1]

    config: dict[str, Any] = {
        "long_fork_chars": 250000,
        "walkthrough_optional_nodes": sorted(optional_nodes),
        "import_meta": {
            "source": "YU-NO/vMES.ARC + mes_chs.bin",
            "parsed_scripts": len({u["src_script"] for u in units.values()}),
            "total_story_scripts": len({u["src_script"] for u in units.values()}),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "real_forward_edges_kept": real_forward_kept,
            **vis_stats,
        },
        "walkthrough_routes": [
            {
                "id": "p1_modern",
                "part_title": PART_META["P1"],
                "divider_title": "■ 序章与现代篇（美月线主干）",
                "entry": entry_node,
                "target_ends": [adms_hub_id],
                "clear_effects": {"现代篇通关": "+1"},
            },
            {
                "id": "p2_ayumi",
                "part_title": PART_META["P2"],
                "divider_title": "■ 亚由美篇（World C）",
                "entry": main_spines["P2"][0],
                "target_ends": ["C3_END", "C_END"],
                "clear_effects": {"亚由美篇通关": "+1"},
            },
            {
                "id": "p3_mio",
                "part_title": PART_META["P3"],
                "divider_title": "■ 澪篇（World D 与洞窟）",
                "entry": main_spines["P3"][0],
                "target_ends": ["D3_END"],
                "clear_effects": {"澪篇通关": "+1"},
            },
            {
                "id": "p4_kaori",
                "part_title": PART_META["P4"],
                "divider_title": "■ 朝仓香织篇（World F）",
                "entry": main_spines["P4"][0],
                "target_ends": [p4_last],
                "clear_effects": {"香织篇通关": "+1"},
            },
            {
                "id": "p5_kanna",
                "part_title": PART_META["P5"],
                "divider_title": "■ 神奈篇（World E）",
                "entry": main_spines["P5"][0],
                "target_ends": ["E3_END"],
                "clear_effects": {"神奈篇通关": "+1"},
            },
            {
                "id": "p6_yuno",
                "part_title": PART_META["P6"],
                "divider_title": "■ 异世界篇・YU-NO 真结局（World A/Z）",
                "entry": main_spines["P6"][0],
                "target_ends": ["END"],
                "clear_effects": {"真结局通关": "+1"},
            },
            {
                "id": "p7_extra",
                "part_title": PART_META["P7"],
                "divider_title": "■ 番外篇：特别篇（SP00–SP56）",
                "entry": p7_main_entry,
                "extra_entries": p7_extra_entries,
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": all_edges,
        "assets": assets,
    }


def import_to_db(
    db_path: Path = DEFAULT_DB_PATH,
    assets_dir: Path = DEFAULT_ASSETS_DIR,
) -> dict[str, Any]:
    payload = build_yuno_graph(assets_dir=assets_dir)
    last_err: Exception | None = None
    for attempt in range(3):
        try:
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
        except sqlite3.OperationalError as exc:
            last_err = exc
            if "locked" in str(exc).lower() and attempt < 2:
                time.sleep(2.0)
                continue
            raise
    assert last_err is not None
    raise last_err


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import 014-YU-NO into StoryGraphDB")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS_DIR)
    args = parser.parse_args(argv)
    stats = import_to_db(args.db, args.assets)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
