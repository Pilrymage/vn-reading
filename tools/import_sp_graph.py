#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""091-Summer Pockets -- Tier 2 StoryGraph importer (SiglusEngine, Steam ZH).

Evidence chain (all measured on this install, no invention)
----------------------------------------------------------
1. 'SceneZH.pck' carries the logic only; the prose lives in the external text
   library 'Summer Pockets/dat/*.dbs' (one table per chapter, 7 columns =
   jp / en / zh / 4 empty).  Container: engine_sp_dbs.py.
2. A message is emitted as

       ELM_POINT; PUSH int $get_db_mes; PUSH int <text id>; COMMAND forms=[10] ret=20

   with text id = chapter * 10000000 + row * 100 + sub.  Checked against every
   chapter table: id -> row -> Chinese column is the line the game shows
   (e.g. 100000100 -> 10_Prologue row 0 = 「客船即将抵达鸟白镇渔港。」).
3. The speaker of a block is set by

       ELM_POINT; PUSH int $get_db_namae;           PUSH str <scene string index>
       ELM_POINT; PUSH int $get_db_namae_direction; PUSH int <namae_all row>

   and the Chinese form is the third column of namae_all.dbs.
4. A choice is a run of >= 2 consecutive $get_db_mes results pushed into one
   command (forms=[20,20,20]), e.g. scene 1's 「生鱼片套餐／猪排饭／奶油面包套餐／
   开心套餐」.  Quoted dialogue and repeated identical strings are rejected.
5. Event CG are mounted where the script pushes the CG resource name; 1,210 such
   pushes match data/cg_assets/<book>/manifest.json (84 groups).
6. A background switch is a bg* resource-name push -> scene_sep (guarded).

Graph shape
-----------
* one node per story scene (10_/11_/20_/30_/40_/50_/60_/70_/80_), pack order,
  chained with next edges inside its part;
* one hub per map slot of 99_マップ選択 (that scene's own string table:
  '0729a' -> 80_食堂 / 20_しろは0729AM / 80_駄菓子屋0729 ...), choice edges from the
  hub to those scenes, hubs chained in slot order;
* in-scene choices become choice edges from the scene to its continuation node
  (the options of one block merge back into the same scene, so they share the
  target; the option texts are the game's own);
* terminals: 11_バッドエンド = end_bad, heroine finales + ALKA end = end_good,
  70_終章_9999 = end_true.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import engine_siglus as S  # noqa: E402
import engine_sp_dbs as D  # noqa: E402
from story_graph import StoryGraphDB  # noqa: E402

BOOK_ID = "091-Summer Pockets"
ENGINE = "siglus"
INSTALL = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets")
PCK = INSTALL / "SceneZH.pck"
DAT = INSTALL / "dat"
MANIFEST = ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
DB_PATH = ROOT / "data" / "story_graphs.sqlite"
ELEMENT = bytes.fromhex("CCCF57C86B921490932DB71688571530")

CHAPTERS = {
    10: "10_Prologue.dbs", 20: "20_shiroha.dbs", 30: "30_ao.dbs", 40: "40_kamome.dbs",
    50: "50_tsumugi.dbs", 60: "60_umi.dbs", 70: "70_Epilogue.dbs", 80: "80_etc.dbs",
}
MAP_SCENE = "99_マップ選択"

PARTS = [
    ("10", "part_001", "第一部　序章（七月二十五日～八月七日）"),
    ("20", "part_002", "第二部　白羽（鳴瀬しろは）"),
    ("30", "part_003", "第三部　蒼（空門蒼）"),
    ("40", "part_004", "第四部　鴎（久島鴎）"),
    ("50", "part_005", "第五部　紬（紬ヴェンダース）"),
    ("60", "part_006", "第六部　ALKA（羽未／海的轮回之夏）"),
    ("70", "part_007", "第七部　Pockets　终章"),
    ("80", "part_008", "第八部　番外（地图支线：幻想段・神社・秘密基地・粗点心店）"),
    ("11", "part_009", "附录　BAD END（11_バッドエンド）"),
]
PART_TITLE = {p[0]: p[2] for p in PARTS}
PART_ID = {p[0]: p[1] for p in PARTS}

FAMILY_ZH = [
    ("プロローグ", "序章"), ("バッドエンド", "BE"), ("幻想パート", "幻想段"),
    ("秘密基地", "秘密基地"), ("駄菓子屋", "粗点心店"), ("しろは", "白羽"),
    ("日常", "日常"), ("終章", "终章"), ("神社", "神社"), ("蒼", "苍"),
    ("鴎", "鸥"), ("紬", "紬"), ("うみ", "羽未"),
]

END_GOOD = {"20_しろは0906", "30_蒼0826", "40_鴎9999", "50_紬0999", "60_うみ0829", "70_終章_9999"}
END_TRUE = {"70_終章_9999"}
END_BAD = {"11_バッドエンド"}

CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
JUNK_AT = re.compile(r'@[^\s"]*')
SCENE_RE = re.compile(r"^(\d\d)_(.+)$")


def clean(s: str) -> str:
    if not s:
        return ""
    s = s.replace("\ufffd", "")
    s = CTRL.sub("", s)
    if "@" in s:
        s = JUNK_AT.sub("", s).replace('"', "").replace("+", "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u3000", " ").replace("\u00a0", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


class Library:
    """The .dbs text library: chapter tables + the name table."""

    def __init__(self) -> None:
        self.tables: dict[int, list[list]] = {}
        for num, fn in CHAPTERS.items():
            p = DAT / fn
            if not p.exists():
                continue
            data = D.decode(p)
            h = D.parse_header(data)
            ncol = len(D.column_types(data, h))
            vals = D.values(data, h, D.detect_codec(data, h))
            self.tables[num] = [vals[i * ncol:(i + 1) * ncol] for i in range(len(vals) // ncol)]
        self.names: dict[str, str] = {}
        self.name_rows: list[str] = []
        p = DAT / "namae_all.dbs"
        if p.exists():
            data = D.decode(p)
            h = D.parse_header(data)
            ncol = len(D.column_types(data, h))
            vals = D.values(data, h, D.detect_codec(data, h))
            rows = [vals[i * ncol:(i + 1) * ncol] for i in range(len(vals) // ncol)]
            for r in rows:
                jp = clean(str(r[0])) if len(r) > 0 else ""
                zh = clean(str(r[2])) if len(r) > 2 else ""
                self.name_rows.append(zh or jp)
                if jp and zh:
                    self.names[jp] = zh
                    if jp.startswith("@"):
                        self.names[jp[1:]] = zh

    def line(self, tid: int) -> str | None:
        tbl = self.tables.get(tid // 10000000)
        if not tbl:
            return None
        row = (tid % 10000000) // 100 - 1
        if 0 <= row < len(tbl) and len(tbl[row]) > 2:
            s = clean(str(tbl[row][2]))
            return s or None
        return None

    def speaker(self, raw: str) -> str:
        raw = clean(raw)
        if not raw:
            return ""
        if raw in self.names:
            return self.names[raw]
        for part in reversed(raw.split("／")):
            part = part.strip()
            if part in self.names:
                return self.names[part]
        return raw.split("／")[0].strip() or raw

    def speaker_row(self, idx: int) -> str:
        if 0 <= idx < len(self.name_rows):
            return self.name_rows[idx]
        return ""


# --- exact byte patterns of the scene bytecode -----------------------------
P_INT = struct.pack("<i", 10)
P_STR = struct.pack("<i", 20)
ELM = b"\x08"
MES = ELM + b"\x02" + P_INT + struct.pack("<I", 0x7E000010) + b"\x02" + P_INT
NAMED = ELM + b"\x02" + P_INT + struct.pack("<I", 0x7E000013) + b"\x02" + P_STR
NAMEDIR = ELM + b"\x02" + P_INT + struct.pack("<I", 0x7E000014) + b"\x02" + P_INT
CMD_TAIL = (b"\x30" + struct.pack("<i", 0) + struct.pack("<i", 1) + P_INT
            + struct.pack("<i", 0) + struct.pack("<i", 20))
SPAN = len(MES) + 4 + len(CMD_TAIL)


def find_all(code: bytes, pat: bytes) -> list[int]:
    out = []
    i = code.find(pat)
    while i >= 0:
        out.append(i)
        i = code.find(pat, i + 1)
    return out


def option_blocks(code: bytes) -> list[tuple[int, list[int]]]:
    out: list[tuple[int, list[int]]] = []
    pos = 0
    while True:
        j = code.find(MES, pos)
        if j < 0:
            break
        ids: list[int] = []
        p = j
        ok = True
        while code[p:p + len(MES)] == MES:
            tid = struct.unpack_from("<i", code, p + len(MES))[0]
            q = p + len(MES) + 4
            if code[q:q + len(CMD_TAIL)] != CMD_TAIL:
                ok = False
                break
            ids.append(tid)
            p = q + len(CMD_TAIL)
            if code[p:p + len(MES)] != MES:
                break
        if ok and len(ids) >= 2:
            out.append((j, ids))
            pos = j + SPAN * len(ids)
        else:
            pos = j + 1
    return out


def str_pushes(code: bytes):
    p = b"\x02" + P_STR
    for j in find_all(code, p):
        q = j + len(p)
        if q + 4 <= len(code):
            yield j, struct.unpack_from("<i", code, q)[0]


def cg_events(code: bytes, strs: list[str], asset_by_lname: dict[str, str]) -> list[tuple[int, str]]:
    out = []
    for j, v in str_pushes(code):
        if 0 <= v < len(strs):
            aid = asset_by_lname.get(strs[v].strip().lower())
            if aid:
                out.append((j, aid))
    return out


def bg_events(code: bytes, strs: list[str]) -> list[int]:
    out = []
    for j, v in str_pushes(code):
        if 0 <= v < len(strs) and re.fullmatch(r"bg[A-Za-z0-9_]+", strs[v].strip()):
            out.append(j)
    return out


def scene_title(name: str) -> str:
    m = SCENE_RE.match(name)
    if not m:
        return name
    rest = m.group(2)
    variant = ""
    mv = re.search(r"_u([79])$", rest)
    if mv:
        variant = f"（羽未{mv.group(1)}岁版本）"
        rest = rest[:mv.start()]
    family, num = rest, ""
    for jp, zh in FAMILY_ZH:
        if rest.startswith(jp):
            family, num = zh, rest[len(jp):].lstrip("_")
            break
    when = ""
    md = re.fullmatch(r"(\d\d)(\d\d)(am|pm)?", num)
    if md:
        mon, day, half = int(md.group(1)), int(md.group(2)), md.group(3)
        if 1 <= mon <= 12 and 1 <= day <= 31:
            when = f"{mon}月{day}日"
            if half == "am":
                when += " 上午"
            elif half == "pm":
                when += " 下午"
    elif re.fullmatch(r"\d{4}", num):
        when = f"终幕 {num}"
    elif num:
        when = f"第 {num} 幕"
    head = " ".join(x for x in (when, family) if x)
    return (head or name) + variant


def slot_label(key: str) -> str:
    md = re.fullmatch(r"(\d\d)(\d\d)([a-z])", key)
    if not md:
        return key
    mon, day, half = int(md.group(1)), int(md.group(2)), md.group(3)
    return f"{mon}月{day}日 " + ("上午" if half == "a" else "下午")


def part_of(name: str) -> str | None:
    m = SCENE_RE.match(name)
    return m.group(1) if m else None


def build() -> dict:
    lib = Library()
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets_json = man["assets"]
    asset_by_lname = {a["asset_id"].lower(): a["asset_id"]
                      for a in assets_json if not a.get("is_cover")}

    pk = S.open_pack(PCK)
    pk.element = ELEMENT
    names = list(pk.scene_names)
    lower_map = {n.lower(): n for n in names}

    story = sorted((i, n) for i, n in enumerate(names) if part_of(n) in PART_ID)

    nodes: list[dict] = []
    edges: list[dict] = []
    node_of: dict[str, str] = {}
    pending_choices: list[tuple[str, list[str]]] = []
    parsed = failed = 0
    stats = {"lines": 0, "speech": 0, "images": 0, "seps": 0, "choices": 0}
    used_cg: set[str] = set()

    for idx, sname in story:
        try:
            data = pk.scene_bytes(idx)
        except S.SiglusError:
            failed += 1
            continue
        if not data:
            failed += 1
            continue
        h = S.parse_scene_header(data)
        code = data[h.scn_ofs:h.scn_ofs + h.scn_size]
        strs = S.scene_strings(data, S.detect_codec(data))
        parsed += 1

        node_id = f"s{idx:03d}"

        timeline: list[tuple[int, int, object]] = []
        for j in find_all(code, MES):
            timeline.append((j + len(MES), 3, struct.unpack_from("<i", code, j + len(MES))[0]))
        for j in find_all(code, NAMED):
            timeline.append((j + len(NAMED), 1, struct.unpack_from("<i", code, j + len(NAMED))[0]))
        for j in find_all(code, NAMEDIR):
            timeline.append((j + len(NAMEDIR), 1, ("row", struct.unpack_from("<i", code, j + len(NAMEDIR))[0])))
        for j, ids in option_blocks(code):
            timeline.append((j, 4, ids))
        for j, aid in cg_events(code, strs, asset_by_lname):
            timeline.append((j, 2, aid))
        for j in bg_events(code, strs):
            timeline.append((j, 0, None))
        timeline.sort(key=lambda t: (t[0], t[1]))

        recs: list[dict] = []
        speaker = ""
        last_cg: str | None = None
        chars_since_sep = 0
        seen_bg = 0
        last_text: tuple[int, int] | None = None

        def push_sep() -> None:
            nonlocal chars_since_sep
            if not recs or chars_since_sep < 320:
                return
            if recs[-1].get("kind") in ("section", "image", "pagebreak"):
                return
            recs.append({"kind": "section", "role": "scene_sep", "text": "— ✦ —"})
            chars_since_sep = 0
            stats["seps"] += 1

        for _off, order, payload in timeline:
            if order == 1:
                if isinstance(payload, tuple):
                    speaker = lib.speaker_row(int(payload[1]))
                else:
                    sidx = int(payload)
                    if 0 <= sidx < len(strs):
                        speaker = lib.speaker(strs[sidx])
                continue
            if order == 0:
                seen_bg += 1
                if seen_bg > 1:
                    push_sep()
                continue
            if order == 2:
                aid = str(payload)
                push_sep()
                if last_cg == aid:
                    continue
                if recs and recs[-1].get("kind") == "image" and recs[-1].get("asset_id") == aid:
                    continue
                while recs and recs[-1].get("kind") == "section" and recs[-1].get("role") == "scene_sep":
                    recs.pop()
                recs.append({"kind": "image", "asset_id": aid, "caption": ""})
                last_cg = aid
                chars_since_sep = 0
                stats["images"] += 1
                used_cg.add(aid)
                continue
            if order == 4:
                ids = list(payload)
                opts = [lib.line(int(t)) for t in ids]
                keep = [o for o in opts if o]
                if len(set(keep)) < 2:
                    continue
                if any(o.startswith(("「", "『")) for o in keep):
                    continue
                if any(len(o) > 60 for o in keep):
                    continue
                pending_choices.append((node_id, keep))
                stats["choices"] += len(keep)
                continue
            tid = int(payload)
            body = lib.line(tid)
            if not body:
                continue
            if body.startswith(("「", "『")):
                kind_txt = "speech"
                spk = speaker
            else:
                kind_txt = "narration"
                spk = ""
            # The engine pushes one text id twice when it re-reads the message
            # object (prefetch / name-only repaint).  Same id back-to-back means
            # the very same line: keep a single record and take the speaker that
            # belongs to the second (displayed) call.
            if last_text is not None and last_text[0] == tid and last_text[1] == len(recs) - 1:
                recs[-1]["speaker"] = spk
                recs[-1]["kind"] = kind_txt
                continue
            recs.append({"kind": kind_txt, "speaker": spk, "text": body})
            last_text = (tid, len(recs) - 1)
            chars_since_sep += len(body)
            stats["lines"] += 1
            if kind_txt == "speech" and spk:
                stats["speech"] += 1

        part = part_of(sname)
        ordered = [n for _i, n in story if part_of(n) == part]
        if ordered and ordered[0] == sname and part:
            recs.insert(0, {"kind": "pagebreak", "soft": False,
                            "chapter_title": PART_TITLE[part]})

        while recs and recs[-1].get("kind") == "section" and recs[-1].get("role") == "scene_sep":
            recs.pop()

        if not recs:
            continue
        ntype = "scene"
        if sname in END_TRUE:
            ntype = "end_true"
        elif sname in END_BAD:
            ntype = "end_bad"
        elif sname in END_GOOD:
            ntype = "end_good"
        node_of[sname] = node_id
        nodes.append({
            "node_id": node_id,
            "title": scene_title(sname),
            "node_type": ntype,
            "records": recs,
        })

    # ---- part chains -----------------------------------------------------
    by_part: dict[str, list[str]] = {}
    for _i, sname in story:
        if sname in node_of:
            by_part.setdefault(part_of(sname) or "", []).append(node_of[sname])
    order_idx = 0
    term = {n["node_id"] for n in nodes if n["node_type"] in ("end_true", "end_good", "end_bad")}
    for part, seq in by_part.items():
        for a, b in zip(seq, seq[1:]):
            if a in term:
                continue
            edges.append({"src_node": a, "dst_node": b, "edge_type": "next",
                          "order_idx": order_idx})
            order_idx += 1

    next_of = {e["src_node"]: e["dst_node"] for e in edges if e["edge_type"] == "next"}
    for node_id, opts in pending_choices:
        dst = next_of.get(node_id)
        if not dst:
            continue
        for opt in opts:
            edges.append({"src_node": node_id, "dst_node": dst,
                          "edge_type": "choice", "choice_text": opt,
                          "order_idx": order_idx})
            order_idx += 1

    # ---- map hubs --------------------------------------------------------
    hub_ids: list[str] = []
    midx = None
    for i, n in enumerate(names):
        if n == MAP_SCENE:
            midx = i
            break
    if midx is not None:
        data = pk.scene_bytes(midx)
        strs = S.scene_strings(data, S.detect_codec(data))
        key_re = re.compile(r"^\d{4}[a-z](_[a-z]+)?$")
        slots: list[tuple[str, list[str]]] = []
        cur_key: str | None = None
        cur_list: list[str] = []
        for s in strs:
            t = clean(s)
            if not t:
                continue
            if key_re.fullmatch(t):
                if cur_key:
                    slots.append((cur_key, cur_list))
                cur_key, cur_list = t, []
            elif cur_key:
                target = lower_map.get(t.lower())
                if target and target != MAP_SCENE:
                    cur_list.append(target)
        if cur_key:
            slots.append((cur_key, cur_list))

        for key, targets in slots:
            if not targets:
                continue
            hid = f"hub_{key}"
            hub_ids.append(hid)
            label = slot_label(key) if key_re.fullmatch(key) else key
            nodes.append({
                "node_id": hid,
                "title": f"地图选择 {label}",
                "node_type": "hub",
                "records": [{
                    "kind": "narration", "speaker": "",
                    "text": f"{label}的行动选择（原作地图选择：{MAP_SCENE}）",
                }],
            })
            for t in targets:
                nid = node_of.get(t)
                if not nid:
                    continue
                edges.append({"src_node": hid, "dst_node": nid, "edge_type": "choice",
                              "choice_text": scene_title(t), "order_idx": order_idx})
                order_idx += 1

        for a, b in zip(hub_ids, hub_ids[1:]):
            edges.append({"src_node": a, "dst_node": b, "edge_type": "next",
                          "order_idx": order_idx})
            order_idx += 1
        if hub_ids:
            seq10 = by_part.get("10") or []
            if seq10:
                edges.append({"src_node": seq10[-1], "dst_node": hub_ids[0],
                              "edge_type": "next", "order_idx": order_idx})
                order_idx += 1

    # ---- route progression: part N (last non-terminal node) -> part N+1 -----
    # Every part is reachable from the prologue: prologue -> map hubs -> 20 ->
    # 30 -> 40 -> 50 -> 60 -> 70 -> 80 -> appendix.  A terminal (end_good /
    # end_true / end_bad) never gets an outgoing edge, so the link leaves from
    # the last still-open node of the part instead.
    def last_open(seq: list[str]) -> str | None:
        for nid in reversed(seq):
            if nid not in term:
                return nid
        return None

    tail = hub_ids[-1] if hub_ids else last_open(by_part.get("10") or [])
    for part, _pid, _title in PARTS:
        if part == "10":
            continue
        seq = by_part.get(part) or []
        if not seq:
            continue
        if tail:
            edges.append({"src_node": tail, "dst_node": seq[0],
                          "edge_type": "next", "order_idx": order_idx})
            order_idx += 1
        tail = last_open(seq) or seq[-1]

    # ---- assets ----------------------------------------------------------
    assets = []
    for a in assets_json:
        assets.append({
            "asset_id": a["asset_id"],
            "group_id": a.get("group_id") or a["asset_id"],
            "variant_idx": int(a.get("variant_idx") or 0),
            "rel_path": a["rel_path"],
            "mime": a.get("mime") or "image/jpeg",
            "width": int(a.get("width") or 0),
            "height": int(a.get("height") or 0),
            "caption": a.get("caption") or "",
            "is_cover": int(a.get("is_cover") or 0),
        })

    known = {n["node_id"] for n in nodes}
    edges = [x for x in edges if x["src_node"] in known and x["dst_node"] in known]

    routes = []
    for part, pid, title in PARTS:
        seq = by_part.get(part) or []
        if not seq:
            continue
        routes.append({"id": pid, "title": title, "entry": seq[0], "standalone": True})

    entry = (by_part.get("10") or [None])[0]
    if not entry:
        raise SystemExit("no prologue node")

    config = {
        "is_kinetic": False,
        "loop_mode": False,
        "walkthrough_routes": routes,
        "parts": routes,
        "import_meta": {
            "parsed_scripts": parsed,
            "total_story_scripts": len(story),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_ID,
        "engine": ENGINE,
        "entry_node": entry,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
        "stats": stats,
        "parsed": parsed,
        "failed": failed,
        "story": len(story),
        "used_cg": len(used_cg),
        "hubs": len(hub_ids),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    book = build()
    stats = book.pop("stats")
    parsed, failed, story = book.pop("parsed"), book.pop("failed"), book.pop("story")
    used_cg, hubs = book.pop("used_cg"), book.pop("hubs")
    nodes, edges = book["nodes"], book["edges"]
    chars = sum(len(r.get("text") or "") for n in nodes for r in n["records"])
    print(f"scenes decoded {parsed}/{story} (failed {failed}); nodes={len(nodes)} "
          f"(hubs={hubs}) edges={len(edges)} chars={chars:,}")
    print(f"lines={stats['lines']} speech={stats['speech']} images={stats['images']} "
          f"seps={stats['seps']} choices={stats['choices']} used_cg={used_cg}")
    kinds: dict[str, int] = {}
    for n in nodes:
        for r in n["records"]:
            kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print("record kinds:", kinds)
    db = StoryGraphDB(DB_PATH)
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
    print("wrote", DB_PATH)


if __name__ == "__main__":
    main()
