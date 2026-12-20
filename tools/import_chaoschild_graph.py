#!/usr/bin/env python3
"""Import 022-Chaos;Child StoryGraph (Tier 2) from script.mpk + bg1/bg2 + Game.exe.

Extracts clean Chinese text using:
- Game.exe (0x945300) exact 256-entry half-width 0x80 lookup table (zero NUL / control chars)
- SC3 glyph charmap repaired via alignment with data/nitro_records/022-Chaos;Child.json
  plus explicit global OCR slot fixes (0x05f6='宫', 0x05f1='宠', 0x13a4='＠', etc.)
- Real CFG branches: 39 delusion triggers, map/quiz/deduction switches (DAG-unrolled,
  zero unguarded cycles), route gates (Hinae / Kazuki / Uki / Nono / True), endings
  (Silent sky end [end_true], Over/Real/Dark/Dream/Another/Deep sky end [end_good],
  and 7 BAD ENDs [end_bad]), plus standalone TIPS appendix
- Genuine scene_sep on normalized BG transitions (never adjacent to image or node edges)
- Inline Event CGs mounted at exact bytecode positions matching manifest.json
"""

from __future__ import annotations

import json
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from engine_mpk import _expr_end, read_mpk  # noqa: E402
from extract_sc3_cc3 import load_char_map  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "022-Chaos;Child"
GAME_DIR = Path(r"F:\Galgame\_extract\022-Chaos;Child\USRDIR")
EXE_PATH = Path(r"F:\Galgame\_extract\022-Chaos;Child\Game.exe")
NITRO_PATH = ROOT / "data" / "nitro_records" / "022-Chaos;Child.json"
MANIFEST_PATH = ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

SCENE_SEP = {"kind": "section", "speaker": "", "role": "scene_sep", "text": "— ✦ —"}

# Empty / non-story stub scripts in script.mpk
SKIP_SCRIPTS = {
    "_map.scx", "_startup_win.scx", "_system.scx", "_tips.scx",
    "anime.scx", "clrflg.scx", "macrosys.scx", "macrosys2.scx",
    "main00.scx", "main90.scx", "mstart.scx", "zz.scx", "zzz.scx",
    "cc_01_08b.scx", "cc_01_13b.scx", "cc_01_17.scx", "cc_02_02b.scx",
    "cc_02_15.scx", "cc_03_06b.scx", "cc_04_02.scx", "cc_05_07.scx",
    "cc_06_03.scx", "cc_07_09.scx", "cc_09_03.scx", "cc_kh_13.scx",
}

PART_HEADERS = {
    "cc_01_01": "第 1 章　情报强者追逐事件（Digital Native）",
    "cc_02_01": "第 2 章　事件促使他们自傲（Rikishi Sticker）",
    "cc_03_01": "第 3 章　他们对祭典的言论（School Festival!）",
    "cc_04_00": "第 4 章　言论的阴影里妄想初萌（Her words）",
    "cc_05_01": "第 5 章　妄想的居民骚动着迫近（Gigalomaniax）",
    "cc_06_01": "第 6 章　抗争的是迫近着的过去（Their Resistance I）",
    "cc_07_01": "第 7 章　为弥补侵蚀而来的过去（Their Resistance II）",
    "cc_08_01": "第 8 章　不断侵蚀的错综事件（Betrayal）",
    "cc_09_01": "第 9 章　错综的想法所至之地（Duel）",
    "cc_10_01": "第 10 章　她的想法（Serika Onoe）",
    "cc_11_01": "第 11 章　他的战斗（Takuru Miyashiro）",
    "cc_ah_01": "支线一　有村雏绘线 — 那反抗真伪之眸所映之物（True world）",
    "cc_kh_01": "支线二　香月华线 — 因自过去而至的残响起舞（Pandemic Call）",
    "cc_kn_01": "支线三　来栖乃乃线 — 错综光影所迷惑的思念是（Heads Or Tails）",
    "cc_uk_01": "支线四　山添羽希线 — 无意间被任性的温柔腐蚀（Butterfly）",
    "cc_tr_01": "终章　尾上世莉架线 — 真实无妄她们的人生之路（Chaos;Child）",
}

PROLOGUE_SPLIT_HINT = "６年之后的２０１５年"

_DISALLOWED_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")


def clean_text(s: str) -> str:
    s = _DISALLOWED_CTRL_RE.sub("", s)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def load_halfwidth_table() -> tuple[int, ...]:
    exe = EXE_PATH.read_bytes()
    return struct.unpack_from("<256H", exe, 0x945300)


def tokenize_sc3_str(blk: bytes, tbl: tuple[int, ...]) -> list[tuple]:
    res: list[tuple] = []
    i, n = 0, len(blk)
    while i < n:
        b = blk[i]
        if b == 0xFF:
            break
        if b == 0x80:
            if i + 1 < n and tbl[blk[i + 1]]:
                res.append(("c", chr(tbl[blk[i + 1]])))
            i += 2
        elif b >= 0x81:
            if i + 1 < n:
                res.append(("g", ((b - 0x80) << 8) | blk[i + 1]))
            i += 2
        else:
            i += 1
            if b == 0x01:
                res.append(("s1",))
            elif b == 0x02:
                res.append(("s2",))
            elif b in (0x0C, 0x11, 0x12, 0x13):
                i += 2
            elif b in (0x04, 0x15):
                i = _expr_end(blk, i)
    return res


def build_repaired_charmap(entries: dict[str, bytes], tbl: tuple[int, ...]) -> dict[int, str]:
    cm = dict(load_char_map())
    if NITRO_PATH.exists():
        nitro = json.loads(NITRO_PATH.read_text(encoding="utf-8"))
        sec_recs: dict[str, list[dict]] = defaultdict(list)
        cur = None
        for r in nitro.get("records", []):
            if r.get("kind") == "section":
                cur = r.get("text")
            elif cur and r.get("kind") in ("narration", "speech"):
                sec_recs[cur].append(r)

        votes: dict[int, Counter] = defaultdict(Counter)
        for sname, recs in sec_recs.items():
            fname = sname + ".scx"
            buf = entries.get(fname)
            if not buf:
                continue
            _, str_off, ret_off = struct.unpack_from("<III", buf, 0)
            ns = (ret_off - str_off) // 4
            offs = struct.unpack_from(f"<{ns}I", buf, str_off)
            scx_items = []
            for k in range(ns):
                s = offs[k]
                e = offs[k + 1] if k + 1 < ns else len(buf)
                toks = tokenize_sc3_str(buf[s:e], tbl)
                spk_t, txt_t, in_spk = [], [], False
                for t in toks:
                    if t[0] == "s1":
                        in_spk = True
                    elif t[0] == "s2":
                        in_spk = False
                    elif in_spk:
                        spk_t.append(t)
                    else:
                        txt_t.append(t)
                if txt_t:
                    scx_items.append((spk_t, txt_t))

            j = 0
            for r in recs:
                rt = r["text"].replace("\n", "")
                if len(rt) < 2:
                    continue
                found = -1
                for look in range(j, min(j + 15, len(scx_items))):
                    st, tt = scx_items[look]
                    if len(tt) == len(rt):
                        same = sum(
                            1 for idx, t in enumerate(tt)
                            if (t[0] == "c" and t[1] == rt[idx])
                            or (t[0] == "g" and cm.get(t[1]) == rt[idx])
                        )
                        if same >= len(rt) * 0.5:
                            found = look
                            break
                if found >= 0:
                    st, tt = scx_items[found]
                    j = found + 1
                    for idx, t in enumerate(tt):
                        if t[0] == "g":
                            votes[t[1]][rt[idx]] += 1
                    spk = r.get("speaker", "")
                    if spk and len(st) == len(spk):
                        for idx, t in enumerate(st):
                            if t[0] == "g":
                                votes[t[1]][spk[idx]] += 1

        for code, cnt in votes.items():
            orig = cm.get(code)
            non_orig = [(ch, n) for ch, n in cnt.most_common() if ch != orig]
            if non_orig and non_orig[0][1] >= 3:
                cm[code] = non_orig[0][0]

    # Verified global glyph slot overrides
    cm[0x05F6] = "宫"
    cm[0x05F1] = "宠"
    cm[0x13A4] = "＠"
    cm[0x019A] = "—"
    cm[0x019F] = "”"
    cm[0x0181] = "×"
    cm[0x0185] = "é"
    return cm


def decode_sc3_record(blk: bytes, cm: dict[int, str], tbl: tuple[int, ...]) -> dict | None:
    toks = tokenize_sc3_str(blk, tbl)
    spk_chars, txt_chars, in_spk = [], [], False
    for t in toks:
        if t[0] == "s1":
            in_spk = True
        elif t[0] == "s2":
            in_spk = False
        elif in_spk:
            spk_chars.append(t[1] if t[0] == "c" else cm.get(t[1], ""))
        else:
            txt_chars.append(t[1] if t[0] == "c" else cm.get(t[1], ""))
    spk = clean_text("".join(spk_chars))
    txt = clean_text("".join(txt_chars))
    if not txt:
        return None
    if spk:
        return {"kind": "speech", "speaker": spk, "text": txt}
    return {"kind": "narration", "speaker": "", "text": txt}


def eval_sc3_int(buf: bytes, pos: int) -> int | None:
    b = buf[pos]
    if 0x80 <= b <= 0x9F:
        return b - 0x80
    if 0xA0 <= b <= 0xAF:
        return ((b & 0x0F) << 8) | buf[pos + 1]
    return None


def bg_location_key(fname: str) -> str | None:
    stem = Path(fname).stem.upper()
    if stem.startswith("CC_EFF"):
        return None
    if stem.startswith("BG000") or stem in ("BLACK", "WHITE"):
        return None
    m = re.match(r"^(BG\d+|CC_IBG\d+|IBG\d+)", stem)
    if m:
        return m.group(1)
    return stem


def parse_scx(
    buf: bytes,
    cm: dict[int, str],
    tbl: tuple[int, ...],
    bg1: list[str],
    bg2: list[str],
    assets_by_id: dict[str, dict],
) -> dict:
    _, str_off, ret_off = struct.unpack_from("<III", buf, 0)
    lbl0 = struct.unpack_from("<I", buf, 12)[0]
    nl = (lbl0 - 12) // 4
    lbls = list(struct.unpack_from(f"<{nl}I", buf, 12))
    ns = (ret_off - str_off) // 4
    soffs = list(struct.unpack_from(f"<{ns}I", buf, str_off))

    def get_rec(sid: int) -> dict | None:
        if sid < 0 or sid >= ns:
            return None
        s = soffs[sid]
        e = soffs[sid + 1] if sid + 1 < ns else len(buf)
        return decode_sc3_record(buf[s:e], cm, tbl)

    labels_data = []
    for li in range(nl):
        s = lbls[li]
        e = lbls[li + 1] if li + 1 < nl else str_off
        ch = buf[s:e]

        # Collect ordered events (offset, type, payload)
        ev: list[tuple[int, str, object]] = []

        # 1) var[0x26] BG / CG assignments
        p = 0
        while True:
            idx = ch.find(b"\xfe\x28\x0a\xa0\x26\x14\x14\x00", p)
            if idx < 0:
                break
            v = eval_sc3_int(ch, idx + 8)
            if v is not None and 0 <= v < len(bg1) + len(bg2):
                if v < len(bg1):
                    lk = bg_location_key(bg1[v])
                    if lk:
                        ev.append((idx, "bg", lk))
                else:
                    stem = Path(bg2[v - len(bg1)]).stem
                    if stem in assets_by_id:
                        ev.append((idx, "img", stem))
            p = idx + 8

        # 2) Mes calls (01 0b 01 0c ... <sid:u16> 01 0d)
        p = 0
        while True:
            idx = ch.find(b"\x01\x0b\x01\x0c", p)
            if idx < 0:
                break
            end = ch.find(b"\x01\x0d", idx + 5, idx + 64)
            if end > idx + 5:
                sid = struct.unpack_from("<H", ch, end - 2)[0]
                rec = get_rec(sid)
                if rec:
                    ev.append((idx, "rec", rec))
                p = end + 2
            else:
                p = idx + 4

        ev.sort(key=lambda x: x[0])

        # 3) Control-flow markers: 00 08 28 0a c0 <vid:u16> 14 00 <def:u16>
        sw = None
        sw_idx = ch.find(b"\x00\x08\x28\x0a\xc0")
        if sw_idx >= 0 and sw_idx + 11 <= len(ch) and ch[sw_idx + 7 : sw_idx + 9] == b"\x14\x00":
            vid = struct.unpack_from("<H", ch, sw_idx + 5)[0]
            def_lbl = struct.unpack_from("<H", ch, sw_idx + 9)[0]
            # Switch table may be at end of this label or start of def_lbl (= li + 1)
            tbl_bytes = ch[sw_idx + 11 :]
            tbl_lbls = []
            # Scan u16s from sw_idx+11 or from next label if sw_idx+11 is tiny/padding
            if len(tbl_bytes) >= 4:
                pos = 0
                if tbl_bytes[:2] == b"\x00\x00":
                    pos = 2
                while pos + 2 <= len(tbl_bytes):
                    v = struct.unpack_from("<H", tbl_bytes, pos)[0]
                    if 0 < v < nl:
                        tbl_lbls.append(v)
                        pos += 2
                    else:
                        break
            if not tbl_lbls and def_lbl == li + 1 and li + 1 < nl:
                ns_off, ne_off = lbls[li + 1], (lbls[li + 2] if li + 2 < nl else str_off)
                nch = buf[ns_off:ne_off]
                pos = 0
                while pos + 2 <= len(nch):
                    v = struct.unpack_from("<H", nch, pos)[0]
                    if 0 < v < nl:
                        tbl_lbls.append(v)
                        pos += 2
                    else:
                        break
            sw = {"vid": vid, "def_lbl": def_lbl, "tbl_lbls": tbl_lbls}

        jmps = []
        jp = 0
        while jp < len(ch) - 3:
            if ch[jp : jp + 2] == b"\x00\x07":
                tl = struct.unpack_from("<H", ch, jp + 2)[0]
                if tl < nl:
                    jmps.append(tl)
                jp += 4
            else:
                jp += 1

        has_reset_462 = b"\x00\x12\xa1\xce" in ch
        has_set_462 = b"\x00\x13\xa1\xce" in ch
        has_if_not_462 = b"\x00\x10\x01\xa1\xce" in ch

        labels_data.append({
            "li": li,
            "events": ev,
            "sw": sw,
            "jmps": jmps,
            "reset_462": has_reset_462,
            "set_462": has_set_462,
            "if_not_462": has_if_not_462,
        })
    return {"nl": nl, "labels": labels_data}


def events_to_records(
    events: list[tuple[int, str, object]],
    assets_by_id: dict[str, dict],
    last_bg: str | None = None,
) -> tuple[list[dict], str | None]:
    """Convert ordered (bg / img / rec) events into clean records with valid scene_sep placement."""
    raw_items: list[tuple[str, object]] = []
    cur_bg = last_bg
    last_img = None

    for _, kind, val in events:
        if kind == "bg":
            if cur_bg is not None and val != cur_bg:
                raw_items.append(("sep", SCENE_SEP))
            cur_bg = str(val)
        elif kind == "img":
            stem = str(val)
            if stem != last_img:
                cap = assets_by_id[stem].get("caption", stem)
                raw_items.append(("img", {"kind": "image", "asset_id": stem, "caption": cap}))
                last_img = stem
        elif kind == "rec":
            raw_items.append(("rec", dict(val)))  # type: ignore[arg-type]

    # Filter scene_sep so it is NEVER at start, NEVER at end, NEVER consecutive,
    # and NEVER immediately before or after an image record.
    recs: list[dict] = []
    pending_sep = False
    for typ, obj in raw_items:
        if typ == "sep":
            if recs and recs[-1].get("kind") != "image":
                pending_sep = True
        elif typ == "img":
            pending_sep = False  # never adjacent to image
            recs.append(obj)  # type: ignore[arg-type]
        else:
            if pending_sep and recs and recs[-1].get("kind") != "image":
                recs.append(dict(SCENE_SEP))
            pending_sep = False
            recs.append(obj)  # type: ignore[arg-type]
    return recs, cur_bg


def snippet(recs: list[dict], max_len: int = 24) -> str:
    for r in recs:
        if r.get("kind") in ("narration", "speech"):
            t = r.get("text", "").strip()
            if t:
                return (t[: max_len - 1] + "…") if len(t) > max_len else t
    return "继续"


def build_script_subgraph(
    script_stem: str,
    parsed: dict,
    assets_by_id: dict[str, dict],
    nodes: dict[str, dict],
    edges: list[dict],
    forced_title: str | None = None,
) -> tuple[str | None, list[tuple[str, dict]]]:
    """Build DAG subgraph for one .scx script.

    Returns (entry_node_id, list of (exit_node_id, edge_meta)).
    `edge_meta` may carry `{"effects": ...}` or `{"is_bad_branch": True}` (e.g. cc_04_03 wrong deduction).
    """
    lbls = parsed["labels"]
    nl = parsed["nl"]

    # Identify jump-table-only labels so we never treat them as content
    table_only_lbls: set[int] = set()
    for ld in lbls:
        sw = ld["sw"]
        if sw and sw["def_lbl"] == ld["li"] + 1 and not lbls[ld["li"] + 1]["events"]:
            table_only_lbls.add(ld["li"] + 1)

    # Walk linearly starting from L00 (or L01) using switch structure
    cur_li = 0
    visited_heads: set[int] = set()
    sub_idx = 0
    entry_nid: str | None = None
    prev_exits: list[tuple[str, str, str, dict]] = []  # (src_nid, etype, label, meta)
    last_bg: str | None = None

    def new_nid(suffix: str = "") -> str:
        nonlocal sub_idx
        sub_idx += 1
        return f"{script_stem}_n{sub_idx:02d}{suffix}"

    def link_from_prev(dst_nid: str) -> None:
        for idx, (src, etype, lbl, meta) in enumerate(prev_exits):
            edges.append({
                "src_node": src,
                "dst_node": dst_nid,
                "order_idx": meta.get("order_idx", idx),
                "edge_type": etype,
                "choice_text": lbl if etype == "choice" else "",
                "condition": lbl if etype == "cond" else "",
                "effects": meta.get("effects", {}),
                "is_dead_end": 0,
            })

    def collect_range(start_li: int, stop_set: set[int]) -> tuple[list[tuple], int | None, dict]:
        ev_all: list[tuple] = []
        meta = {"reset_462": False, "set_462": False, "jmps": []}
        li = start_li
        while li < nl and li not in stop_set:
            if li in table_only_lbls:
                li += 1
                continue
            ld = lbls[li]
            ev_all.extend(ld["events"])
            if ld["reset_462"]:
                meta["reset_462"] = True
            if ld["set_462"]:
                meta["set_462"] = True
            meta["jmps"].extend(ld["jmps"])
            if ld["sw"] is not None:
                return ev_all, li, meta
            li += 1
        return ev_all, None, meta

    while cur_li < nl and cur_li not in visited_heads:
        visited_heads.add(cur_li)
        ev_acc, sw_li, meta = collect_range(cur_li, set())
        recs, last_bg = events_to_records(ev_acc, assets_by_id, last_bg)

        if sw_li is None:
            if recs:
                nid = new_nid()
                title = forced_title if (entry_nid is None and forced_title) else f"{script_stem} · {snippet(recs, 16)}"
                nodes[nid] = {"title": title, "node_type": "scene", "records": recs}
                if entry_nid is None:
                    entry_nid = nid
                else:
                    link_from_prev(nid)
                prev_exits = [(nid, "flow", "", {})]
            break

        ld_sw = lbls[sw_li]
        sw = ld_sw["sw"]
        vid = sw["vid"]
        def_lbl = sw["def_lbl"]
        tbl_lbls = sw["tbl_lbls"]

        # Create pre-switch node if we have content (or create a hub if entry doesn't exist yet)
        if recs:
            pre_nid = new_nid()
            title = forced_title if (entry_nid is None and forced_title) else f"{script_stem} · {snippet(recs, 16)}"
            nodes[pre_nid] = {"title": title, "node_type": "scene", "records": recs}
            if entry_nid is None:
                entry_nid = pre_nid
            else:
                link_from_prev(pre_nid)
        elif prev_exits:
            # Attach switch choices directly onto the single preceding node if possible
            if len(prev_exits) == 1 and prev_exits[0][1] == "flow":
                pre_nid = prev_exits[0][0]
            else:
                pre_nid = new_nid("_hub")
                nodes[pre_nid] = {
                    "title": forced_title if (entry_nid is None and forced_title) else f"{script_stem} · 分支选择",
                    "node_type": "hub",
                    "records": [{"kind": "narration", "speaker": "", "text": "请选择接下来的行动或妄想方向。"}],
                }
                if entry_nid is None:
                    entry_nid = pre_nid
                else:
                    link_from_prev(pre_nid)
        else:
            pre_nid = new_nid("_hub")
            nodes[pre_nid] = {
                "title": forced_title if (entry_nid is None and forced_title) else f"{script_stem} · 分支选择",
                "node_type": "hub",
                "records": [{"kind": "narration", "speaker": "", "text": "请选择接下来的行动或妄想方向。"}],
            }
            if entry_nid is None:
                entry_nid = pre_nid

        # Case 1: Delusion Switch (vid == 0x190c)
        if vid == 0x190C and len(tbl_lbls) >= 2:
            l_pos = def_lbl
            l_cont = tbl_lbls[0]
            l_neg = tbl_lbls[1]
            l_neu = tbl_lbls[2] if len(tbl_lbls) >= 3 else None

            # Bounds for each branch: up to next branch or continuation
            b_stops = {x for x in (l_pos, l_neg, l_neu, l_cont) if x is not None and x > sw_li}
            branch_specs = [("积极妄想（绿）", l_pos, "_pos")]
            branch_specs.append(("消极妄想（红）", l_neg, "_neg"))
            if l_neu is not None:
                branch_specs.append(("无视（现实）", l_neu, "_neu"))

            new_exits = []
            for oidx, (clabel, bl, suf) in enumerate(branch_specs):
                stops = {x for x in b_stops if x > bl}
                # Stop at any nested switch or continuation
                bev, nested_sw, bmeta = collect_range(bl, stops)
                brecs, _ = events_to_records(bev, assets_by_id, last_bg)
                if not brecs:
                    brecs = [{"kind": "narration", "speaker": "", "text": f"（选择：{clabel}）"}]
                bnid = new_nid(suf)
                nodes[bnid] = {
                    "title": f"{script_stem} · {clabel}",
                    "node_type": "scene",
                    "records": brecs,
                }
                eff = {}
                if script_stem == "cc_uk_01" and suf == "_neg":
                    eff = {"羽希失误": 1}
                elif script_stem == "cc_uk_07" and suf == "_neu":
                    eff = {"羽希失误": 1}
                edges.append({
                    "src_node": pre_nid,
                    "dst_node": bnid,
                    "order_idx": oidx,
                    "edge_type": "choice",
                    "choice_text": clabel,
                    "condition": "",
                    "effects": eff,
                    "is_dead_end": 0,
                })
                new_exits.append((bnid, "flow", "", {}))
            prev_exits = new_exits
            cur_li = l_cont
            continue

        # Case 2: Map / Deduction / Quiz Switch (0x10de or 0x18df)
        if tbl_lbls:
            # Determine continuation label (usually tbl_lbls[0] for 0x10de, or max(tbl)+1 / L12 for 0x18df)
            if vid == 0x18DF:  # cc_04_03 deduction
                # L07 (clue 1), L08 (clue 2), L11 (wrong deduction -> bad flag)
                cont_li = max(tbl_lbls) + 1  # L12 (clears bad flag and continues)
                choices = [
                    ("调查线索：能知道未来的大叔（正确思路）", tbl_lbls[0], "_c1", False),
                    ("调查线索：外星人假说（补充线索）", tbl_lbls[2] if len(tbl_lbls) > 2 else tbl_lbls[0], "_c2", False),
                    ("仓促下结论（错误推理 → Common Bad End）", tbl_lbls[1] if len(tbl_lbls) > 1 else tbl_lbls[-1], "_bad", True),
                ]
                new_exits = []
                for oidx, (clabel, bl, suf, is_bad) in enumerate(choices):
                    stops = {x for x in tbl_lbls if x > bl} | {cont_li, cont_li - 1}
                    bev, _, _ = collect_range(bl, stops)
                    brecs, _ = events_to_records(bev, assets_by_id, last_bg)
                    if not brecs:
                        brecs = [{"kind": "narration", "speaker": "", "text": clabel}]
                    bnid = new_nid(suf)
                    nodes[bnid] = {
                        "title": f"{script_stem} · {clabel[:14]}",
                        "node_type": "scene",
                        "records": brecs,
                    }
                    eff = {"共通坏结局": 1} if is_bad else {}
                    edges.append({
                        "src_node": pre_nid,
                        "dst_node": bnid,
                        "order_idx": oidx,
                        "edge_type": "choice",
                        "choice_text": clabel,
                        "condition": "",
                        "effects": eff,
                        "is_dead_end": 0,
                    })
                    new_exits.append((bnid, "flow", "", {}))
                prev_exits = new_exits
                cur_li = cont_li
                continue

            # Standard 0x10de map/quiz switch: tbl_lbls[0] is correct/continuation, rest are optional/wrong tries
            l_cont = tbl_lbls[0]
            wrong_lbls = [x for x in tbl_lbls[1:] if x != l_cont and x > sw_li]
            b_stops = set(tbl_lbls) | {l_cont}
            new_exits = []

            # Add wrong/optional map choices that converge forward into l_cont (zero cycles!)
            for oidx, wl in enumerate(wrong_lbls):
                stops = {x for x in b_stops if x > wl}
                bev, _, _ = collect_range(wl, stops)
                brecs, _ = events_to_records(bev, assets_by_id, last_bg)
                if not brecs:
                    continue
                clabel = f"选项 {oidx + 1}：{snippet(brecs, 18)}"
                bnid = new_nid(f"_opt{oidx + 1}")
                nodes[bnid] = {
                    "title": f"{script_stem} · {clabel[:16]}",
                    "node_type": "scene",
                    "records": brecs,
                }
                edges.append({
                    "src_node": pre_nid,
                    "dst_node": bnid,
                    "order_idx": oidx,
                    "edge_type": "choice",
                    "choice_text": clabel,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
                new_exits.append((bnid, "flow", "", {}))

            # Add direct correct/continue choice -> l_cont node (which will be created next iteration)
            cev, _, _ = collect_range(l_cont, set())
            crecs, _ = events_to_records(cev, assets_by_id, last_bg)
            cont_label = f"正确/继续：{snippet(crecs, 18)}" if crecs else "推进调查（继续剧情）"
            new_exits.append((pre_nid, "choice", cont_label, {"order_idx": len(wrong_lbls)}))
            prev_exits = new_exits
            cur_li = l_cont
            continue

        # Fallback if switch had empty table
        cur_li = sw_li + 1

    exits = [(src, meta) for src, _, _, meta in prev_exits]
    return entry_nid, exits


def build_tips_records(entries: dict[str, bytes], cm: dict[int, str], tbl: tuple[int, ...]) -> list[dict]:
    buf = entries["_tips.scx"]
    _, str_off, ret_off = struct.unpack_from("<III", buf, 0)
    ns = (ret_off - str_off) // 4
    soffs = struct.unpack_from(f"<{ns}I", buf, str_off)
    strs = []
    for k in range(ns):
        s = soffs[k]
        e = soffs[k + 1] if k + 1 < ns else len(buf)
        rec = decode_sc3_record(buf[s:e], cm, tbl)
        strs.append(rec["text"] if rec else "")

    recs: list[dict] = [
        {"kind": "narration", "speaker": "", "text": "以下收录游戏内解锁的 ＴＩＰＳ 百科词条。"},
    ]
    # TIPS entries start at string 11 in 5-tuples: [cat, title_cn, title_sub, kana, body]
    idx = 11
    count = 0
    while idx + 4 < len(strs):
        cat, t_cn, t_sub, _, body = strs[idx : idx + 5]
        idx += 5
        t_cn = clean_text(t_cn).replace("☒", "")
        t_sub = clean_text(t_sub).replace("☒", "")
        body = clean_text(body).replace("☒", "")
        if not t_cn or not body:
            continue
        if count > 0:
            recs.append(dict(SCENE_SEP))
        head = f"【{cat}】{t_cn}" + (f"（{t_sub}）" if t_sub and t_sub != t_cn else "")
        recs.append({"kind": "narration", "speaker": "", "text": head})
        recs.append({"kind": "narration", "speaker": "", "text": body})
        count += 1
    return recs


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assets = manifest["assets"]
    assets_by_id = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    tbl = load_halfwidth_table()
    raw_mpk = (GAME_DIR / "script.mpk").read_bytes()
    mpk_list = read_mpk(GAME_DIR / "script.mpk")
    entries = {name: raw_mpk[off : off + size] for name, off, size in mpk_list}
    bg1 = [x[0] for x in read_mpk(GAME_DIR / "bg1.mpk")]
    bg2 = [x[0] for x in read_mpk(GAME_DIR / "bg2.mpk")]

    cm = build_repaired_charmap(entries, tbl)

    # Parse all story cc_*.scx scripts
    parsed_scripts: dict[str, dict] = {}
    for name in sorted(entries):
        if not name.startswith("cc_") or name in SKIP_SCRIPTS:
            continue
        parsed_scripts[Path(name).stem] = parse_scx(entries[name], cm, tbl, bg1, bg2, assets_by_id)

    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def add_chain(stems: list[str], first_title: str | None = None) -> tuple[str | None, list[tuple[str, dict]], dict[str, tuple[str, list[tuple[str, dict]]]]]:
        chain_entry = None
        prev_exits: list[tuple[str, dict]] = []
        per_stem: dict[str, tuple[str, list[tuple[str, dict]]]] = {}
        for i, stem in enumerate(stems):
            if stem not in parsed_scripts:
                continue
            ft = first_title if i == 0 else PART_HEADERS.get(stem)
            ent, exs = build_script_subgraph(stem, parsed_scripts[stem], assets_by_id, nodes, edges, forced_title=ft)
            if not ent:
                continue
            per_stem[stem] = (ent, exs)
            if chain_entry is None:
                chain_entry = ent
            for idx, (src, meta) in enumerate(prev_exits):
                edges.append({
                    "src_node": src,
                    "dst_node": ent,
                    "order_idx": idx,
                    "edge_type": "flow",
                    "choice_text": "",
                    "condition": "",
                    "effects": meta.get("effects", {}),
                    "is_dead_end": 0,
                })
            prev_exits = exs
        return chain_entry, prev_exits, per_stem

    # 1. Split cc_01_01 into Prologue and Chapter 1
    p_ent, p_exs, _ = add_chain(["cc_01_01"], first_title="序章　二〇〇九年十一月六日　涩谷地震")
    assert p_ent and p_ent in nodes
    # Split prologue node records at PROLOGUE_SPLIT_HINT if inside first node
    first_recs = nodes[p_ent]["records"]
    split_i = None
    for idx, r in enumerate(first_recs):
        if PROLOGUE_SPLIT_HINT in r.get("text", ""):
            split_i = idx
            break
    if split_i and split_i > 0:
        pro_recs = first_recs[:split_i]
        ch1_recs = first_recs[split_i:]
        # Trim trailing/leading scene_sep around split
        while pro_recs and pro_recs[-1].get("role") == "scene_sep":
            pro_recs.pop()
        while ch1_recs and ch1_recs[0].get("role") == "scene_sep":
            ch1_recs.pop(0)
        nodes[p_ent]["records"] = pro_recs
        ch1_nid = "cc_01_01_ch1"
        nodes[ch1_nid] = {
            "title": PART_HEADERS["cc_01_01"],
            "node_type": "scene",
            "records": ch1_recs,
        }
        # Redirect outgoing edges of p_ent to ch1_nid
        for e in edges:
            if e["src_node"] == p_ent:
                e["src_node"] = ch1_nid
        edges.append({
            "src_node": p_ent,
            "dst_node": ch1_nid,
            "order_idx": 0,
            "edge_type": "flow",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })
        if p_exs and p_exs[0][0] == p_ent:
            p_exs = [(ch1_nid, p_exs[0][1])]
    else:
        ch1_nid = p_ent

    # 2. Build Common Chapters 1..11 segments cleanly around route forks
    ch1_4a_stems = [
        "cc_01_02", "cc_01_02b", "cc_01_03", "cc_01_04", "cc_01_05", "cc_01_06",
        "cc_01_07", "cc_01_08", "cc_01_09", "cc_01_10", "cc_01_11", "cc_01_12",
        "cc_01_13", "cc_01_14", "cc_01_15", "cc_01_16",
        "cc_02_01", "cc_02_02", "cc_02_03", "cc_02_04", "cc_02_05", "cc_02_06",
        "cc_02_07", "cc_02_08", "cc_02_09", "cc_02_10", "cc_02_11", "cc_02_12",
        "cc_02_13", "cc_02_14", "cc_02_16", "cc_02_17",
        "cc_03_01", "cc_03_02", "cc_03_02b", "cc_03_03", "cc_03_04", "cc_03_05",
        "cc_03_06", "cc_03_07", "cc_03_08", "cc_03_09",
        "cc_04_00", "cc_04_01", "cc_04_03", "cc_04_03b", "cc_04_04", "cc_04_05", "cc_04_06",
    ]
    c14_ent, c14_exs, _ = add_chain(ch1_4a_stems)
    for idx, (src, meta) in enumerate(p_exs):
        edges.append({"src_node": src, "dst_node": c14_ent, "order_idx": idx, "edge_type": "flow", "choice_text": "", "condition": "", "effects": meta.get("effects", {}), "is_dead_end": 0})

    # Common Bad End after cc_04_06
    nodes["end_common_bad"] = {
        "title": "【共通 ＢＡＤ ＥＮＤ】",
        "node_type": "end_bad",
        "records": [{"kind": "narration", "speaker": "", "text": "在推理展示环节未能得出正确结论，调查陷入僵局，达成【共通 BAD END】。"}],
    }

    ch5_6_stems = [
        "cc_05_01", "cc_05_02", "cc_05_03", "cc_05_04", "cc_05_05", "cc_05_06",
        "cc_06_01", "cc_06_02", "cc_06_04", "cc_06_05", "cc_06_06", "cc_06_07",
    ]
    c56_ent, c56_exs, _ = add_chain(ch5_6_stems)
    for idx, (src, meta) in enumerate(c14_exs):
        edges.append({"src_node": src, "dst_node": "end_common_bad", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若共通坏结局 ≥ 1", "effects": {}, "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": c56_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    # Common 6b..8a (cc_06_08 .. cc_08_06)
    ch6b_8a_stems = [
        "cc_06_08", "cc_06_09",
        "cc_07_01", "cc_07_02", "cc_07_03", "cc_07_04", "cc_07_05", "cc_07_06", "cc_07_07", "cc_07_08", "cc_07_10", "cc_07_11",
        "cc_08_01", "cc_08_02", "cc_08_03", "cc_08_04", "cc_08_05", "cc_08_06",
    ]
    c68_ent, c68_exs, _ = add_chain(ch6b_8a_stems)

    # Common 8b..9 (cc_08_07 .. cc_09_10)
    ch8b_9_stems = [
        "cc_08_07",
        "cc_09_01", "cc_09_02", "cc_09_04", "cc_09_05", "cc_09_06", "cc_09_07", "cc_09_08", "cc_09_09", "cc_09_10",
    ]
    c89_ent, c89_exs, _ = add_chain(ch8b_9_stems)

    # Common 10..11 (cc_10_01 .. cc_11_14)
    ch10_11_stems = [f"cc_10_{i:02d}" for i in range(1, 9)] + [f"cc_11_{i:02d}" for i in range(1, 15)]
    c1011_ent, c1011_exs, _ = add_chain(ch10_11_stems)

    # Common End (Over sky end)
    nodes["end_over_sky"] = {
        "title": "【Ｏｖｅｒ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "共通线通关，达成结局【Over sky end】。"}],
    }

    # 3. Heroine Routes & True End
    # Hinae Arimura (cc_ah_01..24)
    ah_ent, ah_exs, _ = add_chain([f"cc_ah_{i:02d}" for i in range(1, 25)])
    nodes["end_ah_bad"] = {
        "title": "【有村雏绘 ＢＡＤ ＥＮＤ】",
        "node_type": "end_bad",
        "records": [{"kind": "narration", "speaker": "", "text": "未满足好感条件，达成【有村雏绘 BAD END】。"}],
    }
    nodes["end_dark_sky"] = {
        "title": "【Ｄａｒｋ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "有村雏绘线通关，达成结局【Dark sky end】。"}],
    }
    for src, _ in ah_exs:
        edges.append({"src_node": src, "dst_node": "end_ah_bad", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若雏绘好感不足 ≥ 1", "effects": {}, "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": "end_dark_sky", "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    # Kazuki Hana (cc_kh_01..12)
    kh_11_ent, kh_11_exs, _ = add_chain([f"cc_kh_{i:02d}" for i in range(1, 12)])
    kh_12_ent, kh_12_exs, _ = add_chain(["cc_kh_12"])
    nodes["end_kh_bad"] = {
        "title": "【香月华 ＢＡＤ ＥＮＤ】",
        "node_type": "end_bad",
        "records": [{"kind": "narration", "speaker": "", "text": "香月华线未满足通关条件，达成【香月华 BAD END】。"}],
    }
    nodes["end_deep_sky"] = {
        "title": "【Ｄｅｅｐ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "香月华线通关，达成结局【Deep sky end】。"}],
    }
    for src, _ in kh_11_exs:
        edges.append({"src_node": src, "dst_node": "end_kh_bad", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若香月线失误 ≥ 1", "effects": {}, "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": kh_12_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})
    for src, _ in kh_12_exs:
        edges.append({"src_node": src, "dst_node": "end_deep_sky", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})

    # Nono Kurusu (cc_kn_01..20)
    kn_ent, kn_exs, _ = add_chain([f"cc_kn_{i:02d}" for i in range(1, 21)])
    nodes["end_real_sky"] = {
        "title": "【Ｒｅａｌ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "来栖乃乃线通关，达成结局【Real sky end】。"}],
    }
    for src, _ in kn_exs:
        edges.append({"src_node": src, "dst_node": "end_real_sky", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})

    # Uki Yamazoe (cc_uk_01..11)
    uk1_ent, uk1_exs, _ = add_chain(["cc_uk_01"])
    uk27_ent, uk27_exs, _ = add_chain([f"cc_uk_{i:02d}" for i in range(2, 8)])
    uk89_ent, uk89_exs, _ = add_chain(["cc_uk_08", "cc_uk_09"])
    uk10_ent, uk10_exs, _ = add_chain(["cc_uk_10"])
    uk11_ent, uk11_exs, _ = add_chain(["cc_uk_11"])
    for bi in range(1, 5):
        nodes[f"end_uk_bad_{bi}"] = {
            "title": f"【山添羽希 ＢＡＤ ＥＮＤ {bi}】",
            "node_type": "end_bad",
            "records": [{"kind": "narration", "speaker": "", "text": f"山添羽希线分支失败，达成【山添羽希 BAD END {bi}】。"}],
        }
    nodes["end_dream_sky"] = {
        "title": "【Ｄｒｅａｍ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "山添羽希线结局一通关，达成【Dream sky end】。"}],
    }
    nodes["end_another_sky"] = {
        "title": "【Ａｎｏｔｈｅｒ ｓｋｙ ｅｎｄ】",
        "node_type": "end_good",
        "records": [{"kind": "narration", "speaker": "", "text": "山添羽希线结局二通关，达成【Another sky end】。"}],
    }
    for src, meta in uk1_exs:
        edges.append({"src_node": src, "dst_node": "end_uk_bad_1", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若羽希失误 ≥ 1", "effects": meta.get("effects", {}), "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": uk27_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": meta.get("effects", {}), "is_dead_end": 0})
    for src, meta in uk27_exs:
        edges.append({"src_node": src, "dst_node": "end_uk_bad_2", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若羽希失误 ≥ 1", "effects": meta.get("effects", {}), "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": "end_uk_bad_3", "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "若羽希分歧二 ≥ 1", "effects": {}, "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": uk89_ent, "order_idx": 2, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": meta.get("effects", {}), "is_dead_end": 0})
    for src, _ in uk89_exs:
        edges.append({"src_node": src, "dst_node": "end_uk_bad_4", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若羽希终盘失误 ≥ 1", "effects": {}, "is_dead_end": 1})
        edges.append({"src_node": src, "dst_node": uk11_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "若选择另一天空线 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": uk10_ent, "order_idx": 2, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})
    for src, _ in uk10_exs:
        edges.append({"src_node": src, "dst_node": "end_dream_sky", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
    for src, _ in uk11_exs:
        edges.append({"src_node": src, "dst_node": "end_another_sky", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})

    # True End: Serika Onoe (cc_tr_01..12)
    tr_ent, tr_exs, _ = add_chain([f"cc_tr_{i:02d}" for i in range(1, 13)])
    nodes["end_silent_sky"] = {
        "title": "【Ｓｉｌｅｎｔ ｓｋｙ ｅｎｄ】",
        "node_type": "end_true",
        "records": [{"kind": "narration", "speaker": "", "text": "全路线通关解锁真结局，达成【Silent sky end】。"}],
    }
    for src, _ in tr_exs:
        edges.append({"src_node": src, "dst_node": "end_silent_sky", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})

    # Connect Common Route Forks cleanly
    for src, _ in c56_exs:
        edges.append({"src_node": src, "dst_node": ah_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若进入有村雏绘线 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": kh_11_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "若进入香月华线 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": c68_ent, "order_idx": 2, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    for src, _ in c68_exs:
        edges.append({"src_node": src, "dst_node": uk1_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若进入山添羽希线 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": c89_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    for src, _ in c89_exs:
        edges.append({"src_node": src, "dst_node": kn_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若进入来栖乃乃线 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": c1011_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    for src, _ in c1011_exs:
        edges.append({"src_node": src, "dst_node": tr_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若已解锁真结局 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": "end_over_sky", "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否则", "effects": {}, "is_dead_end": 0})

    # Standalone Appendix: TIPS
    nodes["appendix_tips"] = {
        "title": "附录　ＴＩＰＳ用语集",
        "node_type": "scene",
        "records": build_tips_records(entries, cm, tbl),
    }

    config = {
        "long_fork_chars": 100000,
        "walkthrough_routes": [
            {
                "id": "common",
                "part_title": "共通线　序章～第十一章（Over sky end）",
                "divider_title": "共通线　Over sky end",
                "entry": p_ent,
                "target_ends": ["end_over_sky"],
                "avoid_nodes": ["end_common_bad", ah_ent, kh_11_ent, uk1_ent, kn_ent, tr_ent],
                "clear_effects": {"共通坏结局": 0, "进入有村雏绘线": 0, "进入香月华线": 0, "进入山添羽希线": 0, "进入来栖乃乃线": 0, "已解锁真结局": 0},
            },
            {
                "id": "hinae",
                "part_title": "支线一　有村雏绘线（Dark sky end）",
                "divider_title": "有村雏绘线　Dark sky end",
                "entry": ah_ent,
                "target_ends": ["end_dark_sky"],
                "avoid_nodes": ["end_ah_bad"],
                "clear_effects": {"雏绘好感不足": 0},
            },
            {
                "id": "kazuki",
                "part_title": "支线二　香月华线（Deep sky end）",
                "divider_title": "香月华线　Deep sky end",
                "entry": kh_11_ent,
                "target_ends": ["end_deep_sky"],
                "avoid_nodes": ["end_kh_bad"],
                "clear_effects": {"香月线失误": 0},
            },
            {
                "id": "uki_dream",
                "part_title": "支线三　山添羽希线（Dream sky end / Another sky end）",
                "divider_title": "山添羽希线　Dream / Another sky end",
                "entry": uk1_ent,
                "target_ends": ["end_dream_sky", "end_another_sky"],
                "avoid_nodes": ["end_uk_bad_1", "end_uk_bad_2", "end_uk_bad_3", "end_uk_bad_4"],
                "clear_effects": {"羽希失误": 0, "羽希分歧二": 0, "羽希终盘失误": 0},
            },
            {
                "id": "nono",
                "part_title": "支线四　来栖乃乃线（Real sky end）",
                "divider_title": "来栖乃乃线　Real sky end",
                "entry": kn_ent,
                "target_ends": ["end_real_sky"],
                "avoid_nodes": [],
                "clear_effects": {},
            },
            {
                "id": "true_end",
                "part_title": "终章　尾上世莉架线（Silent sky end）",
                "divider_title": "真结局　Silent sky end",
                "entry": tr_ent,
                "target_ends": ["end_silent_sky"],
                "avoid_nodes": [],
                "clear_effects": {},
            },
            {
                "id": "tips",
                "part_title": "附录　ＴＩＰＳ用语集",
                "divider_title": "附录　ＴＩＰＳ用语集",
                "entry": "appendix_tips",
                "standalone": True,
            },
        ],
    }

    db = StoryGraphDB(DEFAULT_DB_PATH)
    db.replace_book(
        book_id=BOOK_ID,
        title=BOOK_ID,
        engine="MAGES/5pb SC3 (MPK v2 + .scx bytecode + BG/CG inline)",
        entry_node=p_ent,
        config=config,
        nodes=nodes,
        edges=edges,
        assets=assets,
    )
    print(f"Imported {BOOK_ID}: {len(nodes)} nodes, {len(edges)} edges, {len(assets)} assets")


if __name__ == "__main__":
    main()
