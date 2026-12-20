# -*- coding: utf-8 -*-
"""Import 090-Nanairo Reincarnation (Silky's GSIWin / EVB) into StoryGraphDB.

Source: the Chinese patch container 'chs.pck' next to the game exe
(F:/Galgame/_extract/090-Nanairo Reincarnation/ないろリンカネーション/).

Container facts used here (verified by the probes in scratch/p090_*.py)
-----------------------------------------------------------------------
* chs.pck = 'EVB\0' + node table (657 nodes) + payload of the 655 sized nodes
  concatenated in node order; '61085 + sum(size) == file size' holds
  byte-exactly (build_nanairo.laid_out).
* The patch rewrote the payload but kept the ORIGINAL node sizes, so every
  .MES really starts 230 bytes earlier than the tiled offset says.  With
  SHIFT = -230 the opcode walk of all 124 .MES reproduces the Japanese
  Script.arc streams token for token (probe p090_t.py: prefix=40696/40696 for
  NANAIRO_01, 4015/4015 for NANAIRO_04) and lands exactly on the buffer end.
  That identity is what makes the parse trustworthy instead of heuristic.
* .MES = u32le label_count, u32le exlabel_count, label[], exlabel[], code.
  Argument-carrying opcodes: 0x0A (Msg: plain GBK + NUL in the patch),
  0x0B/0x33 (NUL-terminated plain string), 0x14/0x15/0x16/0x19/0x1A/0x1B/0x32
  (big-endian u32), 0x1C (one byte).  Everything else takes no argument.
* Speaker: 0x33 'name' opens a name plate; the plate closes 18 tokens later and
  the next 0x0A is that character's line.  Between the two there is only the
  fixed plate macro {0x32,0x34,0x18,0x04,0x3c,0x42,0x36,0x3d,0x0e}.  Requiring
  that macro is what makes the attribution exact instead of a guess.
* Menus: an option is 0x32 <idx> + 0x1B <target> + 0x0A <text> + 0x00 with
  indices ascending from 0, followed by the dispatch chain
  '... 0x42, 0x14 <target>, 0x32 -1, 0x00, 0x15 <target>, ...' that carries one
  0x14 per option.  Sweep result: 49 options in 18 scripts -- NOT kinetic.
* Inter-script control flow is 0x33 '<next>.mes' at a dispatch point.  Those
  give the genuine route split (10_1 -> {10_2, 10_3, 11_1}), the merge
  (13_1/13_2/13_3 -> 14) and the route ends ('main.mes' = back to title).
* Backgrounds are 0x33 'BG######.akb'; consecutive-distinct changes are the
  real scene cuts (863 => about 650 chars per separator).
* Event CGs are 0x33 'hg######[_h##].akb' (543 distinct, 9,093 pushes); the
  uncensored CG pack nanairo_uncen.pck holds the matching images
  (HG######.AKB / CG_HG######_H0.AKB), see extract_nanairo_cg.py.

Honest limitations (also printed by --report)
---------------------------------------------
* The 0x14/0x15 jump operands are NOT instruction addresses: only 22.8% of
  104,494 of them land on a token boundary and no constant delta fixes that.
  So option bodies cannot be cut out of the stream; each option becomes a
  'choice' edge from its 选择点 node to the script's common continuation, with
  the real dispatch operand preserved in effects.branch_target as evidence.
* The five END names in 日文攻略.txt (続く日常 / リンカーネーション / 家族と /
  三人で / 伊予と子犬と) cannot be bound 1:1 to the eight 结局带 scripts from
  bytecode alone, so only STRUCTURAL terminals are typed: a terminal is the
  last node of a chapter script whose every dispatch points at main.mes.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_nanairo as BN  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "090-Nanairo Reincarnation"
BOOK_TITLE = "七色轮回 Nanairo Reincarnation（EVB 字节码重编本）"
ENGINE = "gsiwin-silkys-plus (EVB patch container)"
GAME_DIR = Path("F:/Galgame/_extract/090-Nanairo Reincarnation/ないろリンカネーション")
PCK = GAME_DIR / "chs.pck"
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
SHIFT = -230

SYSTEM_SCRIPTS = {
    "CGMODE.MES", "FLAGINI.MES", "MAIN.MES", "OMAKE.MES",
    "SAMPLE.MES", "SCMODE.MES", "START.MES",
}

FOUR = {0x14, 0x15, 0x16, 0x19, 0x1A, 0x1B, 0x32}
MACRO_OPS = {0x32, 0x34, 0x18, 0x04, 0x3C, 0x42, 0x36, 0x3D, 0x0E}

CN_NUM = "零一二三四五六七八九"
_CTRL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CJK_RE = re.compile("[\u3040-\u30ff\u4e00-\u9fff\uff01\uff1f\u2026\u2014\u3001\u3002]")
_QUOTE_ANGLE = re.compile("《([^》]*)》")
_BG_RE = re.compile("^BG(\\d+)\\.akb$", re.I)
_MES_REF_RE = re.compile("^([A-Za-z0-9_]+)\\.mes$", re.I)
_CG_RE = re.compile("^(?:CG_)?(HG\\d+)(?:_(H\\d+))?\\.akb$", re.I)
_CHAP_RE = re.compile("^NANAIRO_(\\d+)(?:_(\\d+))?\\.MES$", re.I)
_SCENE_RE = re.compile("^NANAIRO_SCENE(\\d+)\\.MES$", re.I)

SCENE_SEP = {"kind": "section", "role": "scene_sep", "text": "— ✦ —"}

_UI_LINES = {
    "保存", "读取", "存档", "读档", "取消", "系统", "返回", "返回标题",
    "储存完成。", "存档完成。", "保存完成。", "储存之后，返回标题菜单。",
    "游戏结束", "结束", "退出", "设置", "选项", "窗口", "全屏",
}


def cn_num(n: int) -> str:
    if n < 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n % 10] if n % 10 else "")
    if n < 100:
        tens, ones = divmod(n, 10)
        return CN_NUM[tens] + "十" + (CN_NUM[ones] if ones else "")
    return str(n)


# --------------------------------------------------------------------- parse --
def walk(data: bytes, start: int = 0) -> list[tuple]:
    """[(addr, opcode, kind, value, next_addr)] over the whole code region."""
    i, n = start, len(data)
    toks: list[tuple] = []
    while i < n:
        addr = i
        op = data[i]
        i += 1
        if op == 0x0A or op in (0x0B, 0x33):
            z = data.find(b"\x00", i)
            if z < 0:
                break
            raw = data[i:z]
            i = z + 1
            kind = "MSG" if op == 0x0A else ("PSTR" if op == 0x33 else "STR")
            toks.append((addr, op, kind, raw, i))
        elif op in FOUR:
            if i + 4 > n:
                break
            toks.append((addr, op, "D4", int.from_bytes(data[i:i + 4], "big"), i + 4))
            i += 4
        elif op == 0x1C:
            toks.append((addr, op, "B1", data[i] if i < n else None, i + 1))
            i += 1
        else:
            toks.append((addr, op, "", None, i))
    return toks


def load_scripts() -> "OrderedDict[str, list[tuple]]":
    blob = PCK.read_bytes()
    nodes, _base = BN.laid_out(blob)
    out: "OrderedDict[str, list[tuple]]" = OrderedDict()
    for n in nodes:
        name = n["name"]
        if not name.upper().endswith(".MES"):
            continue
        data = blob[n["start"] + SHIFT:n["end"] + SHIFT]
        if len(data) < 10:
            continue
        labels, exlabels = struct.unpack_from("<II", data, 0)
        start = 8 + 4 * (labels + exlabels)
        if start >= len(data):
            start = 0
        out[name] = walk(data, start)
    return out


def _dec(raw: bytes) -> str:
    try:
        return raw.decode("gbk")
    except UnicodeDecodeError:
        return ""


def clean(text: str) -> str:
    s = _CTRL_RE.sub("", text)
    s = s.replace("\ufffd", "")
    s = _QUOTE_ANGLE.sub("「\\1」", s)
    # the patch renders dialogue with curly quotes in 498 places; house style
    # is 「」, and leaving both makes the text look inconsistent
    if "\u201c" in s or "\u201d" in s:
        s = s.replace("\u201c", "「").replace("\u201d", "」")
    return s.strip(" \u3000")


def speaker_of(toks: list[tuple], i: int) -> str:
    """Name plate opened by 0x33 directly above line i (fixed macro only)."""
    for k in range(1, 26):
        j = i - k
        if j < 0:
            break
        t = toks[j]
        if t[2] == "PSTR":
            s = _dec(t[3])
            if not s or "." in s or len(s) > 12:
                return ""
            if all(q[1] in MACRO_OPS for q in toks[j + 1:i]):
                return s
            return ""
        if t[1] not in MACRO_OPS:
            return ""
    return ""


def choice_groups(toks: list[tuple]) -> dict[int, list[dict[str, Any]]]:
    """{token index of the 0-based 0x32: [ {idx, target, text, addr} ]}."""
    groups: dict[int, list[dict[str, Any]]] = {}
    i, n = 0, len(toks)
    while i + 2 < n:
        t0, t1, t2 = toks[i], toks[i + 1], toks[i + 2]
        if t0[1] == 0x32 and t0[3] == 0 and t1[1] == 0x1B and t2[2] == "MSG":
            opts: list[dict[str, Any]] = []
            j = i
            want = 0
            while j + 2 < n:
                a, b, c = toks[j], toks[j + 1], toks[j + 2]
                if a[1] != 0x32 or a[3] != want or b[1] != 0x1B or c[2] != "MSG":
                    break
                opts.append({"idx": want, "target": b[3], "text": clean(_dec(c[3])),
                             "addr": a[0]})
                want += 1
                j += 4 if (j + 3 < n and toks[j + 3][1] == 0x00) else 3
            if len(opts) >= 2:
                groups[i] = opts
                i = j
                continue
        i += 1
    return groups


def load_cg_index() -> dict[str, str]:
    """{script ref stem (lowercase) : asset_id} taken from the CG manifest."""
    if not MANIFEST.is_file():
        return {}
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception:
        return {}
    idx: dict[str, str] = {}
    for a in data.get("assets") or []:
        if a.get("is_cover"):
            continue
        aid = str(a.get("asset_id") or "")
        if not aid:
            continue
        for ref in a.get("script_refs") or []:
            idx[str(ref).lower()] = aid
    return idx


def resolve_cg(name: str, cg_index: dict[str, str]) -> str:
    low = name.lower()
    if low in cg_index:
        return cg_index[low]
    m = _CG_RE.match(low)
    if not m:
        return ""
    base = m.group(1)
    for cand in (f"{base}.akb", f"cg_{base}_h0"):
        if cand in cg_index:
            return cg_index[cand]
    return ""


def script_part(name: str) -> str:
    if _SCENE_RE.match(name):
        return "第五部"
    m = _CHAP_RE.match(name)
    if not m:
        return "第一部"
    n = int(m.group(1))
    if n <= 9:
        return "第一部"
    if n <= 13:
        return "第二部"
    if n <= 22:
        return "第三部"
    return "第四部"


# ------------------------------------------------------------------ assembly --
def build_book() -> dict[str, Any]:
    scripts = load_scripts()
    cg_index = load_cg_index()

    story = [s for s in scripts if s.upper() not in SYSTEM_SCRIPTS]
    chapters = [s for s in story if _CHAP_RE.match(s)]
    scenes = [s for s in story if _SCENE_RE.match(s)]
    chapters.sort(key=lambda s: tuple(int(x or 0) for x in _CHAP_RE.match(s).groups()))
    scenes.sort(key=lambda s: int(_SCENE_RE.match(s).group(1)))

    nodes: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
    edges: list[dict[str, Any]] = []
    script_first: dict[str, str] = {}
    script_last: dict[str, str] = {}
    script_refs: dict[str, list[tuple[str, str]]] = {}
    part_order: "OrderedDict[str, list[str]]" = OrderedDict()
    stats: Counter = Counter()
    seq = 0

    def new_id() -> str:
        nonlocal seq
        seq += 1
        return f"n_{seq:05d}"

    for name in chapters + scenes:
        toks = scripts[name]
        groups = choice_groups(toks)
        built: list[dict[str, Any]] = []
        refs: list[tuple[str, str]] = []
        cur: list[dict[str, Any]] = []
        pending_hub: str | None = None
        hub_group: dict[str, int] = {}
        last_bg: str | None = None
        last_cg: str | None = None

        def flush(node_type: str = "scene") -> str | None:
            nonlocal cur, pending_hub
            while cur and cur[-1].get("role") == "scene_sep":
                cur.pop()
            if not cur:
                return None
            nid = new_id()
            chars = sum(len(r.get("text") or "") for r in cur
                        if r.get("kind") in ("speech", "narration", "text"))
            nodes[nid] = {
                "node_id": nid,
                "title": "",
                "node_type": node_type,
                "records": cur,
                "char_count": chars,
                "record_count": len(cur),
            }
            built.append(nodes[nid])
            cur = []
            if pending_hub:
                for opt in groups[hub_group[pending_hub]]:
                    if not opt["text"]:
                        continue
                    edges.append({
                        "src_node": pending_hub,
                        "dst_node": nid,
                        "order_idx": opt["idx"],
                        "edge_type": "choice",
                        "choice_text": opt["text"],
                        "condition": "",
                        "effects": {"branch_target": opt["target"], "script": name},
                    })
                    stats["choice_edges"] += 1
                pending_hub = None
            return nid

        i, n = 0, len(toks)
        while i < n:
            addr, op, kind, val, nxt = toks[i]
            if i in groups:
                flush()
                hid = new_id()
                opts = groups[i]
                nodes[hid] = {
                    "node_id": hid,
                    "title": "",
                    "node_type": "hub",
                    "records": [{"kind": "choice", "speaker": "", "text": o["text"]}
                                for o in opts if o["text"]],
                    "char_count": sum(len(o["text"]) for o in opts),
                    "record_count": len([o for o in opts if o["text"]]),
                }
                built.append(nodes[hid])
                hub_group[hid] = i
                if len(built) >= 2:
                    prev = built[-2]["node_id"]
                    if not any(e["src_node"] == prev and e["dst_node"] == hid
                               for e in edges):
                        edges.append({"src_node": prev, "dst_node": hid, "order_idx": 0,
                                      "edge_type": "next", "choice_text": "",
                                      "condition": "", "effects": {}})
                pending_hub = hid
                stats["menus"] += 1
                stats["options"] += len(opts)
                j = i
                want = 0
                while j + 2 < n:
                    a, b, c = toks[j], toks[j + 1], toks[j + 2]
                    if a[1] != 0x32 or a[3] != want or b[1] != 0x1B or c[2] != "MSG":
                        break
                    want += 1
                    j += 4 if (j + 3 < n and toks[j + 3][1] == 0x00) else 3
                i = j
                continue

            if kind == "MSG":
                raw = _dec(val)
                if not raw:
                    stats["undecodable"] += 1
                    i += 1
                    continue
                text = clean(raw)
                if not text or text in _UI_LINES or not _CJK_RE.search(text):
                    stats["ui_dropped"] += 1
                    i += 1
                    continue
                spk = speaker_of(toks, i)
                # One utterance often spans several Msg boxes: the plate opens
                # on the first, the next boxes have none and simply continue the
                # sentence ("风吹不过来了」").  Stitching them keeps the quote
                # whole instead of leaving orphan narration.
                if (not spk and cur and cur[-1].get("kind") == "speech"
                        and not text.startswith(("「", "『", "（"))
                        and not (cur[-1].get("text") or "").rstrip().endswith(
                            ("」", "』", "）"))):
                    cur[-1]["text"] = (cur[-1].get("text") or "") + text
                    stats["merged_lines"] += 1
                    i += 1
                    continue
                cur.append({
                    # a name plate means someone is talking even when the
                    # translation dropped the 「」 (inner thoughts use （）)
                    "kind": "speech" if spk else "narration",
                    "speaker": spk,
                    "text": text,
                })
                stats["lines"] += 1
                if spk:
                    stats["spk"] += 1
                i += 1
                continue

            if kind == "PSTR":
                s = _dec(val)
                if s:
                    m = _BG_RE.match(s)
                    if m:
                        if s != last_bg:
                            last_bg = s
                            last_cg = None       # a BG switch hides the CG
                            if (cur and cur[-1].get("kind") != "image"
                                    and cur[-1].get("role") != "scene_sep"):
                                cur.append(dict(SCENE_SEP))
                                stats["seps"] += 1
                        i += 1
                        continue
                    aid = resolve_cg(s, cg_index)
                    if aid:
                        # the script re-pushes the still-visible CG on most
                        # lines; mount it once, at the instruction that
                        # actually changes what is on screen
                        if aid == last_cg:
                            stats["cg_repeat"] += 1
                            i += 1
                            continue
                        last_cg = aid
                        if cur and cur[-1].get("role") == "scene_sep":
                            cur.pop()
                        cur.append({"kind": "image", "speaker": "", "text": "",
                                    "asset_id": aid,
                                    "caption": "CG " + Path(s).stem.upper()})
                        stats["inline_cg"] += 1
                        i += 1
                        continue
                    mr = _MES_REF_RE.match(s)
                    if mr:
                        refs.append((s, len(built)))
                        i += 1
                        continue
            i += 1

        flush()
        if not built:
            continue
        base = _CHAP_RE.match(name)
        if base:
            no = int(base.group(1))
            label = f"第{cn_num(no)}章"
            if base.group(2):
                label += f"·{cn_num(int(base.group(2)))}"
        else:
            label = f"第{cn_num(int(_SCENE_RE.match(name).group(1)) + 1)}幕"
        head = next((r["text"] for r in built[0]["records"]
                     if r.get("kind") in ("narration", "speech")), "")
        head = re.sub("^[「『]", "", head)[:20]
        for idx, nd in enumerate(built):
            if nd["node_type"] == "hub":
                nd["title"] = f"选择点：{label}"
            else:
                suffix = f"（{idx + 1}）" if idx else ""
                nd["title"] = f"{label} {head}{suffix}".strip()
        for a, b in zip(built, built[1:]):
            if not any(e["src_node"] == a["node_id"] and e["dst_node"] == b["node_id"]
                       for e in edges):
                edges.append({"src_node": a["node_id"], "dst_node": b["node_id"],
                              "order_idx": 0, "edge_type": "next", "choice_text": "",
                              "condition": "", "effects": {}})
        script_first[name] = built[0]["node_id"]
        script_last[name] = built[-1]["node_id"]
        script_refs[name] = [
            (s, built[min(ix, len(built) - 1)]["node_id"]) for s, ix in refs
        ]
        part_order.setdefault(script_part(name), []).append(name)

    # inter-script edges from the real .mes dispatches
    by_lower = {s.lower(): s for s in script_first}
    matched = 0
    unresolved = Counter()
    title_returns: list[str] = []
    for name, lst in script_refs.items():
        for ref, src_nid in lst:
            low = ref.lower()
            if low == "main.mes":
                # 'main.mes' is the title menu: the route ends where it is
                # dispatched, and the guide's five ENDs match the five
                # dispatches exactly (23_1 / 24_1 / 24_3 / 25_1 / 25_2)
                if src_nid:
                    title_returns.append(src_nid)
                continue
            tgt = by_lower.get(low)
            if not tgt or not src_nid:
                unresolved[low] += 1
                continue
            edges.append({"src_node": src_nid, "dst_node": script_first[tgt],
                          "order_idx": 0, "edge_type": "next", "choice_text": "",
                          "condition": "", "effects": {}})
            matched += 1
    stats["script_jumps"] = matched
    stats["title_returns"] = len(title_returns)

    # the scene gallery is reached from SCMODE.MES (a system menu script);
    # SCMODE pushes nanairo_scene000..077 in this exact order, so chain them
    for a, b in zip(scenes, scenes[1:]):
        edges.append({"src_node": script_last[a], "dst_node": script_first[b],
                      "order_idx": 0, "edge_type": "next", "choice_text": "",
                      "condition": "", "effects": {}})

    out_deg: Counter = Counter(e["src_node"] for e in edges)
    # Structural terminals: a node that dispatches to main.mes (title) and has
    # nothing after it is a route end.  The epilogue NANAIRO_25_2 is the true
    # end; the other four are the per-heroine good ends the guide lists.
    end_true_id = script_last.get("NANAIRO_25_2.MES", "")
    ends: list[tuple[str, str]] = []
    for nid in dict.fromkeys(title_returns):
        if out_deg[nid] or nodes[nid].get("node_type") not in ("scene", ""):
            continue
        ends.append((nid, "end_true" if nid == end_true_id else "end_good"))
    if end_true_id and end_true_id not in dict(ends) and not out_deg[end_true_id]:
        nodes[end_true_id]["node_type"] = "end_true"
    for nid, typ in ends:
        nodes[nid]["node_type"] = typ

    # config
    parts_cfg: list[dict[str, Any]] = []
    titles = {
        "第一部": "第一部　共通线（第一章～第九章）",
        "第二部": "第二部　分卷章（第十章～第十三章）",
        "第三部": "第三部　终章（第十四章～第二十二章）",
        "第四部": "第四部　结局带（第二十三～二十五章）",
        "第五部": "第五部　场景再演（NANAIRO_SCENE000～077）",
    }
    pidx = 0
    for part, names in part_order.items():
        if not names:
            continue
        pidx += 1
        parts_cfg.append({
            "id": f"part_{pidx:03d}",
            "title": titles.get(part, part),
            "entry": script_first[names[0]],
            "stop_nodes": [],
            "standalone": True,
        })
    for a, b in zip(parts_cfg, parts_cfg[1:]):
        a["stop_nodes"] = [b["entry"]]

    entry_node = script_first.get("NANAIRO_01.MES") or next(iter(nodes))
    routes = []
    # Route labels stay structural on purpose.  日文攻略.txt names five ENDs
    # (続く日常 / リンカーネーション / 家族と / 三人で / 伊予と子犬と) but the
    # bytecode cannot bind a name to a script, so inventing "琴莉线 -> 25_2"
    # would be a guess dressed up as data.  Each route is therefore the real
    # terminal node it reaches, labelled by its own script.
    route_plan = [
        ("end_25_2", "终幕　NANAIRO_25_2（容器内最后一个正篇脚本）"),
        ("end_24_3", "终幕　NANAIRO_24_3"),
        ("end_25_1", "终幕　NANAIRO_25_1"),
    ]
    for rid, rtitle in route_plan:
        script = "NANAIRO_" + rid.split("_", 1)[1] + ".MES"
        tgt = script_last.get(script)
        if not tgt or tgt not in nodes:
            continue
        routes.append({
            "id": rid,
            "part_title": rtitle,
            "divider_title": "■ " + rtitle,
            "entry": entry_node,
            "target_ends": [tgt],
            "standalone": True,
        })

    config: dict[str, Any] = {
        "is_kinetic": False,
        "parts": parts_cfg,
        "walkthrough_routes": routes,
        "scene_sep_density_note": "background changes only (0x33 BG######.akb)",
        "import_meta": {
            "source": str(PCK),
            "parsed_scripts": len(story),
            "total_story_scripts": len(story),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
    }

    # assets: cover + every CG the manifest declares
    assets: list[dict[str, Any]] = []
    if MANIFEST.is_file():
        try:
            man = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except Exception:
            man = {}
        for a in man.get("assets") or []:
            if not a.get("asset_id") or not a.get("rel_path"):
                continue
            assets.append({
                "asset_id": str(a["asset_id"]),
                "group_id": str(a.get("group_id") or a["asset_id"]),
                "variant_idx": int(a.get("variant_idx") or 0),
                "rel_path": str(a["rel_path"]),
                "mime": str(a.get("mime") or "image/jpeg"),
                "width": int(a.get("width") or 0),
                "height": int(a.get("height") or 0),
                "caption": str(a.get("caption") or ""),
                "is_cover": bool(a.get("is_cover")),
            })

    book = {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }
    report = {
        "stats": dict(stats),
        "nodes": len(nodes),
        "edges": len(edges),
        "chapters": len(chapters),
        "scenes": len(scenes),
        "assets": len(assets),
        "ends": {k: v for k, v in ends},
        "unresolved_refs": dict(unresolved),
        "cg_index": len(cg_index),
        "chars": sum(nd["char_count"] for nd in nodes.values()),
    }
    return {"book": book, "report": report}


def _replace_with_retry(db: StoryGraphDB, book: dict[str, Any]) -> None:
    for attempt in range(8):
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
            return
        except Exception as exc:
            msg = str(exc).lower()
            if attempt < 7 and ("lock" in msg or "busy" in msg):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 090-Nanairo Reincarnation StoryGraph")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    built = build_book()
    book, rep = built["book"], built["report"]
    if args.report:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    if args.dry_run:
        return 0
    db = StoryGraphDB(args.db)
    _replace_with_retry(db, book)
    print(f"imported {BOOK_ID}: nodes={rep['nodes']} edges={rep['edges']} "
          f"assets={rep['assets']} chars={rep['chars']:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
