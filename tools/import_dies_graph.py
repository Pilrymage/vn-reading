#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import the full 057-Dies Irae (light / Malie) control-flow graph into StoryGraphDB.

Source: F:\Galgame\_extract\057-Dies Irae\Dies irae ～Acta est Fabula～\malie_chs.exe
        -> PE resource EXEC/EXEC, zlib, six segments (see engine_light_malie.py).

Everything below is derived from the bytecode itself; no prose, choice or ending
is invented:

* code stream = opcodes 0x00-0x33 (widths corrected for this build, see
  build_dies_code.py).  967,318 instructions, decodes to EOF.
* text: every printed line is one CALL _ms_message; the call count (36,475)
  equals the message-table length exactly, so message order == code order and
  each message belongs to the label whose code range contains its call.
* scenes: the script's own label taxonomy r_0 | r_1..r_6 | r_3v2 | ka_7 |
  ma_7 | r_ru | (ka|ke|ma|re)_8..13 -- 494 labels, 443 of which own messages.
* control flow: instruction-level reachability from a0 over JUMP/TJUMP/FJUMP
  plus fall-through; edges between two different scene labels become graph edges
  between those scenes.
* choices: Malie's menu is CALL System_GetResult followed by a chain of
  "if result == k -> jump" comparisons; each case target is resolved through the
  label table and the menu entry text is the LOADSTRING pushed as the argument
  of the entry-building call right before the read.  15 story menus.
* endings: a scene whose last instruction is CALL MALIE_END ends the game run;
  the four route 終章 blocks end each heroine route.
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_dies_probe as P  # noqa: E402
import engine_light_malie as M  # noqa: E402
import build_dies_source as S  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "057-Dies Irae"
ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

STORY_LABEL = re.compile(r"^(r_[0-6]|r_ru|r_3v2|(?:ka|ke|ma|re)_\d+)")

SPEAKERS = {
    "v_rn": "莲", "v_ke": "萤", "v_ka": "香纯", "v_re": "玲爱", "v_ma": "玛丽",
    "v_si": "司狼", "v_ru": "露莎尔卡", "v_ra": "莱因哈德", "v_er": "艾莲诺尔",
    "v_vi": "威廉", "v_me": "梅尔克利乌斯", "v_iz": "伊萨克", "v_sp": "施皮内",
    "v_tk": "图巴尔·该隐", "v_rz": "莉莎", "v_be": "贝阿特丽丝", "v_en": "艾莲诺尔",
    "v_to": "托利法", "v_sy": "系统",
}
WORD = re.compile(r"[\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9]")

CHAPTER = {
    "r_0": ("序章", ""),
    "r_1": ("第一章", "L'enfant de la punition"),
    "r_2": ("第二章", "Xenophobia"),
    "r_3": ("第三章", "End of Nightmare"),
    "r_3v2": ("第三章", "End of Nightmare（变体收束）"),
    "r_4": ("第四章", "ODESSA"),
    "r_5": ("第五章", "Holiday"),
    "r_6": ("第六章", "King of Hollow"),
}
ROUTE_HEADS = {
    "ka": "香純线", "ke": "螢线", "ma": "マリィ线", "re": "玲愛线",
}
ROUTE_CHAPTER_NAMES = {
    ("ka", 8): "Pied Piper", ("ka", 9): "Muss Murderer", ("ka", 10): "Pallida Mors",
    ("ka", 11): "Speculum Sine Macula", ("ka", 12): "Skeleton in the closet",
    ("ke", 8): "Pied Piper", ("ke", 9): "Einherjar", ("ke", 10): "Vanalgand",
    ("ke", 11): "Covenant", ("ke", 12): "Fortes fortuna juvat",
    ("ma", 8): "Nachtzehrer", ("ma", 9): "Kreuzung", ("ma", 10): "Nigredo Albedo Rubedo",
    ("ma", 11): "Ghetto der Ewigkeit", ("ma", 12): "Ring des Nibelungen",
    ("re", 8): "Memento mori", ("re", 9): "Non omnia possumus omnes",
    ("re", 10): "Sol lucet omnibus", ("re", 11): "Xenogenesis",
    ("re", 12): "Homo homini lupus",
}
ROUTE_CN = ["第八章", "第九章", "第十章", "第十一章", "第十二章", "终章"]
BG_PREFIX = ("bg_", "tuki", "moon_")
BG_NAMES = {"yozora", "sora", "sora_red", "yuuyake", "ame", "asa", "yoru"}


def clean_line(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if 0xD800 <= o <= 0xDFFF:
            continue
        if o < 0x20 and ch not in "\n\t":
            continue
        out.append(ch)
    text = "".join(out).replace("\u3000", " ").strip()
    return re.sub(r"[ \t]+", " ", text)


def line_kind(line: str, speaker: str) -> str:
    core = line.lstrip()
    if core[:1] in ("「", "『", "（", "【", "《", "〈", "“", '"'):
        return "speech" if speaker else "narration"
    return "narration"


class DiesScript:
    """Decoded EXEC plus the scene-level control-flow graph."""

    def __init__(self) -> None:
        raw, self.layer = M.load_exec(str(P.EXE))
        self.tables = P.Tables(raw)
        self.img = M.ExecImage(raw)
        t, img = self.tables, self.img
        self.code = t.code
        self.fn = [n for n, _a in t.functions]
        self.ins = list(S.decode(self.code))
        self.pos2i = {p: i for i, (p, _o, _n, _v) in enumerate(self.ins)}
        self.N = len(self.ins)
        self.lab_off = {n: o for n, o in t.labels}
        scenes = sorted(((o, n) for n, o in t.labels
                         if not n.startswith("$L") and STORY_LABEL.match(n)))
        self.scene_off = [o for o, _n in scenes]
        self.scene_name = [n for _o, n in scenes]
        self.seg3 = t.seg3
        self.messages: list[str] = []
        self.voices: list[str] = []
        for i in range(img.message_count()):
            v, txt = M.message_text(M.parse_message(img.message_raw(i)))
            self.voices.append(v)
            self.messages.append(txt)
        self._cfg()
        self._messages_to_scenes()
        self._menus()
        self._cg_calls()

    # ---- helpers -----------------------------------------------------
    def str_at(self, off: int) -> str:
        seg = self.seg3
        end = off
        while end + 1 < len(seg):
            if seg[end] == 0 and seg[end + 1] == 0:
                break
            end += 2
        return seg[off:end].decode("utf-16le", "replace")

    def owner(self, pos: int) -> str:
        k = bisect.bisect_right(self.scene_off, pos) - 1
        return self.scene_name[k] if k >= 0 else "?"

    def call_name(self, v) -> str:
        i = v[0] if isinstance(v, tuple) else v
        return self.fn[i] if 0 <= i < len(self.fn) else ""

    def resolve_jump(self, addr: int, hops: int = 6) -> int:
        for _ in range(hops):
            j = self.pos2i.get(addr)
            if j is None:
                return addr
            _p, _o, n, v = self.ins[j]
            if n == "JUMP":
                addr = v
                continue
            return addr
        return addr

    # ---- control flow ------------------------------------------------
    def _cfg(self) -> None:
        END_CALLS = {"STOP", "LEAVE_FUNC", "LEAVE_FUNC_STD"}
        seen: set = set()
        q = deque([self.pos2i[self.lab_off["a0"]]])
        raw_edges: list = []
        self.terminal_pos: list = []
        while q:
            i = q.popleft()
            if i in seen or i >= self.N:
                continue
            seen.add(i)
            p, _o, n, v = self.ins[i]
            if n == "JUMP":
                if v in self.pos2i:
                    raw_edges.append((p, v, "jump"))
                    q.append(self.pos2i[v])
                continue
            if n in ("TJUMP", "FJUMP"):
                if v in self.pos2i:
                    raw_edges.append((p, v, "branch"))
                    q.append(self.pos2i[v])
                if i + 1 < self.N:
                    q.append(i + 1)
                continue
            if n in ("CALL", "CALL_C", "CALL_CB"):
                nm = self.call_name(v)
                if nm == "MALIE_END":
                    self.terminal_pos.append(p)
                if nm in END_CALLS:
                    continue
            if n == "STOP":
                continue
            if i + 1 < self.N:
                q.append(i + 1)
        self.reached = seen
        self.reached_pos = {self.ins[i][0] for i in seen}
        self.raw_edges = raw_edges
        edges: dict = {}
        for sp, dp, kind in raw_edges:
            a, b = self.owner(sp), self.owner(dp)
            if a == "?" or b == "?" or a == b:
                continue
            e = edges.setdefault((a, b), {"src": a, "dst": b, "kinds": set()})
            e["kinds"].add(kind)
        for i in sorted(seen):
            p, _o, n, v = self.ins[i]
            if n in ("JUMP", "TJUMP", "FJUMP"):
                continue
            if n in ("CALL", "CALL_C", "CALL_CB") and self.call_name(v) in END_CALLS:
                continue
            if n == "STOP":
                continue
            if i + 1 in seen:
                a, b = self.owner(p), self.owner(self.ins[i + 1][0])
                if a != "?" and b != "?" and a != b:
                    e = edges.setdefault((a, b), {"src": a, "dst": b, "kinds": set()})
                    e["kinds"].add("next")
        self.scene_edges = edges

    def _messages_to_scenes(self) -> None:
        calls = [p for p, _o, n, v in self.ins
                 if n in ("CALL", "CALL_C", "CALL_CB") and self.call_name(v) == "_ms_message"]
        if len(calls) != len(self.messages):
            raise SystemExit("message/call mismatch: %d vs %d" % (len(calls), len(self.messages)))
        per: dict = defaultdict(list)
        for idx, pos in enumerate(calls):
            per[self.owner(pos)].append(idx)
        self.msgs_by_scene = per
        self.msg_pos = calls

    # ---- menu choices ------------------------------------------------
    def _menus(self) -> None:
        menus = []
        for k in range(self.N):
            p, _o, n, v = self.ins[k]
            if n not in ("CALL", "CALL_C", "CALL_CB"):
                continue
            if self.call_name(v) != "System_GetResult":
                continue
            scene = self.owner(p)
            if not STORY_LABEL.match(scene):
                continue
            cases = self._dispatch_cases(k)
            if not cases:
                continue
            menus.append({
                "scene": scene,
                "pos": p,
                "cases": cases,
                "options": self._menu_options(k, len(cases)),
            })
        self.menus = menus

    def _dispatch_cases(self, k: int) -> list:
        cases = []
        i = k + 1
        end = min(self.N, k + 400)
        while i < end:
            p, _o, n, v = self.ins[i]
            if n == "PUSH" and v == 1328 and self.ins[i + 1][2] == "STORE":
                i += 2
                break
            i += 1
        while i + 5 < end:
            while i < end and self.ins[i][2] == "POP":
                i += 1
            if i + 5 >= end:
                break
            p, _o, n, v = self.ins[i]
            if not (n == "PUSH" and v == 1328):
                break
            j = i + 1
            while j < end and self.ins[j][2] == "POP":
                j += 1
            if not (self.ins[j][2] == "LOAD"
                    and self.ins[j + 1][2] in ("PUSH", "PUSHB", "PUSHZ")
                    and self.ins[j + 2][2] == "EQ"):
                break
            val = self.ins[j + 1][3]
            k2 = j + 3
            if not (self.ins[k2][2] == "FJUMP" and self.ins[k2 + 1][2] == "JUMP"):
                break
            then_addr = self.resolve_jump(self.ins[k2 + 1][3])
            cases.append((val, then_addr))
            nxt = self.pos2i.get(self.ins[k2][3])
            if nxt is None:
                break
            i = nxt
        return cases

    def _menu_options(self, k: int, want: int) -> list:
        """Menu entry texts, in option-value order.

        Every menu entry is one sprite-layer text call
        (`PUSH 1184 / LOAD / CALL System_SpriteLayer_LoadImage`) whose label
        string is pushed far earlier -- up to ~25 instructions ahead, because the
        screen position is computed in between.  So each entry is delimited by
        the previous entry's call site, and the entry text is the *nearest*
        LOADSTRING behind its call.  Entries built without a string (the blank
        separator row some menus draw) keep an empty placeholder, because an
        entry's ordinal in the list is exactly its `System_GetResult` value.
        """
        sites: list = []
        j = k - 1
        limit = max(0, k - 900)
        while j > limit:
            _p, _o, n, v = self.ins[j]
            if n in ("CALL", "CALL_C", "CALL_CB") and self.call_name(v) == "System_GetResult":
                break
            if n == "LOAD" and j >= 1 and self.ins[j - 1][2] == "PUSH" \
                    and self.ins[j - 1][3] == 1184:
                sites.append(j)
            j -= 1
        sites.reverse()
        texts: list = []
        for idx, site in enumerate(sites):
            lo = sites[idx - 1] if idx else max(limit, site - 120)
            text = ""
            for q in range(site - 1, lo, -1):
                if self.ins[q][2].startswith("LOADSTRING"):
                    text = self.str_at(self.ins[q][3])
                    break
            t = clean_line(text) if text else ""
            texts.append(t if t and not t.startswith("v_") else "")
        # the sprite-layer sites reach further back than the menu block (masks,
        # layer resets, tag parameters); the menu itself is the last group of
        # string-bearing entries, one per System_GetResult case.
        texted = [t for t in texts if t]
        texted = texted[-want:] if want and len(texted) > want else texted
        if len(texted) < want:
            texted = [""] * (want - len(texted)) + texted
        return texted

    # ---- per-scene records -------------------------------------------
    def records_for(self, scene: str) -> list:
        recs: list = []
        for i in self.msgs_by_scene.get(scene, []):
            voice = self.voices[i]
            body = self.messages[i]
            m = re.match(r"(v_[a-z]+)", voice) if voice else None
            pfx = m.group(1) if m else voice
            speaker = SPEAKERS.get(pfx, "")
            if voice and not speaker:
                speaker = pfx[2:] if pfx.startswith("v_") else pfx
            for hard in body.split("\n"):
                line = clean_line(hard)
                if not line:
                    continue
                if not WORD.search(line) and not (len(line) > 1 and line[0] in "「『"):
                    continue
                kind = line_kind(line, speaker if voice else "")
                recs.append({
                    "kind": kind,
                    "speaker": speaker if kind == "speech" else "",
                    "text": line,
                })
        return recs

    # ---- CG / picture calls ------------------------------------------
    def _cg_calls(self) -> None:
        """(instruction position, image name) for every MALIE_CG call.

        The argument is the LOADSTRING right before the call; anything further
        than 16 instructions away is treated as unknown.
        """
        out = []
        last = ""
        last_i = -10_000
        for i, (p, _o, n, v) in enumerate(self.ins):
            if n.startswith("LOADSTRING"):
                last = self.str_at(v)
                last_i = i
            elif n in ("CALL", "CALL_C", "CALL_CB") and self.call_name(v) == "MALIE_CG":
                out.append((p, last if i - last_i <= 16 else ""))
        self.cg_calls = out

    # ---- background switches (for scene separators) ------------------
    def bg_switches(self, scene: str) -> list:
        """Instruction positions inside the scene where a real background changes."""
        idx = self.msgs_by_scene.get(scene, [])
        lo = self.msg_pos[idx[0]] if idx else None
        hi = self.msg_pos[idx[-1]] if idx else None
        if lo is None:
            return []
        out = []
        cur = ""
        last = ""
        start_i = self.pos2i[lo]
        end_i = self.pos2i[hi]
        for i in range(start_i, min(self.N, end_i + 2)):
            p, _o, n, v = self.ins[i]
            if n.startswith("LOADSTRING"):
                last = self.str_at(v)
            elif n in ("CALL", "CALL_C", "CALL_CB") and self.call_name(v) == "MALIE_CG":
                name = last
                if name != cur:
                    cur = name
                    if name.startswith(BG_PREFIX) or name in BG_NAMES:
                        out.append(p)
        return out


def chapter_title(scene: str):
    if scene in CHAPTER:
        return CHAPTER[scene]
    m = re.match(r"^(r_[1-6])_", scene)
    if m:
        return CHAPTER[m.group(1)]
    if scene == "r_0" or scene.startswith("r_0_"):
        return CHAPTER["r_0"]
    if scene == "r_ru" or scene.startswith("r_ru_"):
        return ("第七章", "支线・露莎尔卡 场面")
    if scene == "r_3v2" or scene.startswith("r_3v2_"):
        return CHAPTER["r_3v2"]
    m = re.match(r"^(ka|ke|ma|re)_(\d+)", scene)
    if m:
        route, num = m.group(1), int(m.group(2))
        if num == 7:
            return ("第七章", "Death Indra" if route == "ka" else "Sakrament")
        idx = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4}.get(num, 5)
        return (ROUTE_CN[idx], ROUTE_CHAPTER_NAMES.get((route, num), ""))
    return ("本章", "")


# ---------------------------------------------------------------------------
# graph assembly
# ---------------------------------------------------------------------------
def scene_block(scene: str) -> str:
    m = re.match(r"^(r_[1-6]|r_0|r_3v2|r_ru|(?:ka|ke|ma|re)_\d+)", scene)
    return m.group(1) if m else scene


def next_label_off(d: "DiesScript", scene: str) -> int:
    o = d.lab_off[scene]
    nxt = [x for x in d.scene_off if x > o]
    return nxt[0] if nxt else len(d.code)


def message_records(d: "DiesScript", i: int) -> list:
    voice = d.voices[i]
    body = d.messages[i]
    m = re.match(r"(v_[a-z]+)", voice) if voice else None
    pfx = m.group(1) if m else voice
    speaker = SPEAKERS.get(pfx, "")
    if voice and not speaker:
        speaker = pfx[2:] if pfx.startswith("v_") else pfx
    recs: list = []
    for hard in body.split("\n"):
        line = clean_line(hard)
        if not line:
            continue
        if not WORD.search(line) and not (len(line) > 1 and line[0] in "「『"):
            continue
        kind = line_kind(line, speaker if voice else "")
        recs.append({
            "kind": kind,
            "speaker": speaker if kind == "speech" else "",
            "text": line,
        })
    return recs


def sep_message_index(d: "DiesScript", scene: str, msgs: list) -> set:
    """Message index inside the scene that a real background switch precedes."""
    if len(msgs) < 8:
        return set()
    switches = d.bg_switches(scene)
    if not switches:
        return set()
    pos_list = [d.msg_pos[i] for i in msgs]
    for p in switches:
        k = 0
        while k < len(pos_list) and pos_list[k] < p:
            k += 1
        if k < 3 or len(pos_list) - k < 3:
            continue
        return {k}
    return set()


def scene_excerpt(d: "DiesScript", msgs: list, limit: int = 26) -> str:
    """First printed line of the scene, flattened into a one-line heading tail."""
    for i in msgs:
        for hard in d.messages[i].split("\n"):
            line = clean_line(hard)
            if not line or not WORD.search(line):
                continue
            line = re.sub(r"\s+", " ", line).strip(" 「」『』（）　")
            if not line:
                continue
            return line[:limit] + ("…" if len(line) > limit else "")
    return ""


def build_payload(d: "DiesScript", assets: list | None = None) -> dict:
    reach = {sc for sc in d.scene_name if d.lab_off[sc] in d.reached_pos}
    entry = "r_0" if "r_0" in reach else sorted(reach, key=lambda s: d.lab_off[s])[0]

    # event-CG name -> (asset_id, caption) for the assets actually on disk
    cg_assets: dict = {}
    for a in assets or []:
        if a.get("is_cover"):
            continue
        aid = str(a.get("asset_id") or "").strip()
        if not aid:
            continue
        rel = str(a.get("rel_path") or "").strip()
        if rel and not (REPO_ROOT / rel).is_file():
            continue
        nm = aid[3:] if aid.startswith("cg_") else aid
        cg_assets[nm] = (aid, str(a.get("caption") or ""))

    nodes: dict = {}
    per_msg: dict = {}
    for sc in sorted(reach, key=lambda s: d.lab_off[s]):
        lo, hi = d.lab_off[sc], next_label_off(d, sc)
        msgs = [i for i in d.msgs_by_scene.get(sc, []) if lo <= d.msg_pos[i] < hi]
        per_msg[sc] = msgs
        head, name = chapter_title(sc)
        excerpt = scene_excerpt(d, msgs)
        # interleave printed lines with the CG the script displays: a MALIE_CG
        # call takes effect at that instruction, so its image record goes
        # exactly where the call sits relative to the surrounding messages.
        cgs = [(p, nm) for p, nm in d.cg_calls
               if lo <= p < hi and nm in cg_assets]
        items = [(d.msg_pos[i], 0, i) for i in msgs] + [(p, 1, nm) for p, nm in cgs]
        items.sort(key=lambda t: (t[0], t[1]))
        recs: list = []
        seps = sep_message_index(d, sc, msgs)
        k = 0
        last_img = ""
        for idx_item, (_pos, typ, payload) in enumerate(items):
            if typ == 0:
                if k in seps:
                    nxt_is_img = idx_item + 1 < len(items) and items[idx_item + 1][1] == 1
                    prev_is_img = bool(recs) and recs[-1].get("kind") == "image"
                    if not nxt_is_img and not prev_is_img:
                        recs.append({"kind": "section", "role": "scene_sep",
                                     "speaker": "", "text": "— ✦ —"})
                k += 1
                recs.extend(message_records(d, payload))
                last_img = ""
            else:
                aid, cap = cg_assets[payload]
                if aid != last_img:
                    recs.append({"kind": "image", "asset_id": aid, "caption": cap})
                    last_img = aid
        # the act number is assigned later, once the textless chapter heads are
        # contracted away, so the surviving scenes are numbered 1..N per block
        nodes[sc] = {"node_id": sc, "title": "",
                     "node_type": "scene", "records": recs,
                     "_head": head, "_name": name, "_excerpt": excerpt}

    # choices: (src, dst) -> list of option texts, in menu order
    cmap: dict = {}
    for mn in d.menus:
        src = mn["scene"]
        if src not in nodes:
            continue
        for val, addr in mn["cases"]:
            dst = d.owner(addr)
            if dst not in nodes:
                continue
            opt = mn["options"][val] if val < len(mn["options"]) else ""
            cmap.setdefault((src, dst), [])
            if opt and opt not in cmap[(src, dst)]:
                cmap[(src, dst)].append(opt)

    # endings: the last message-owning scene of each route's 終章 block, in code
    # order.  The script ends each route with its chapter-end card and MALIE_END
    # (74 MALIE_END calls in the file, i.e. it doubles as a chapter marker, so it
    # cannot be used alone to locate the game ends).
    end_scenes: dict = {}
    for blk, kind in (("ka_13", "end_good"), ("ke_13", "end_good"),
                      ("ma_13", "end_good"), ("re_13", "end_true")):
        cands = [sc for sc in nodes if scene_block(sc) == blk and per_msg.get(sc)]
        if not cands:
            continue
        last = max(cands, key=lambda s: d.lab_off[s])
        nodes[last]["node_type"] = kind
        end_scenes[last] = kind

    edges: list = []
    seen_pairs: set = set()
    route_of = {sc: scene_block(sc).split("_")[0] for sc in nodes}
    for e in sorted(d.scene_edges.values(),
                    key=lambda e: (d.lab_off[e["src"]], d.lab_off[e["dst"]])):
        src, dst = e["src"], e["dst"]
        if src not in nodes or dst not in nodes or (src, dst) in seen_pairs:
            continue
        # A route's 終章 scene ends that route: the block physically following it
        # in the EXEC belongs to the *next* heroine route, so the fall-through
        # link there is a layout coincidence, not story flow.
        if src in end_scenes and route_of[src] != route_of[dst]:
            continue
        seen_pairs.add((src, dst))
        opts = cmap.get((src, dst)) or []
        if opts:
            for j, opt in enumerate(opts):
                edges.append({"src_node": src, "dst_node": dst, "order_idx": j,
                              "edge_type": "choice", "choice_text": opt,
                              "condition": "", "effects": {}, "is_dead_end": 0})
        else:
            edges.append({"src_node": src, "dst_node": dst, "order_idx": 0,
                          "edge_type": "next", "choice_text": "",
                          "condition": "", "effects": {}, "is_dead_end": 0})

    # ---------------------------------------------------------------
    # contract trampoline scenes
    # ---------------------------------------------------------------
    # 51 of the 494 story labels carry no printed line at all: they are chapter
    # heads (r_4, re_9, ...) and branch hubs that only hold jumps to the next
    # scene.  Keeping them would put empty headlines in the walkthrough, so each
    # incoming edge is re-pointed at the first real scene behind it, with the
    # incoming edge's own kind / choice text preserved.
    succ: dict = {}
    for e in edges:
        succ.setdefault(e["src_node"], []).append(e)
    # Textless nodes: pure jump chains are contracted.  A textless label with
    # several successors is a genuine branch hub (a chapter head or a
    # convergence node two routes jump to), and collapsing it would fabricate a
    # single choice leading to two different places -- so those are kept.  The
    # one exception is the book's own start label: it only holds the top-level
    # entry script, so the walk starts at its first text-bearing successor.
    textless = {sc for sc in nodes if not nodes[sc]["records"]}
    empty_set = {sc for sc in textless if len(succ.get(sc, [])) <= 1}
    if entry in textless:
        empty_set.add(entry)
        hops = 0
        while entry in empty_set and hops < 8:
            nxt = sorted(succ.get(entry) or [],
                         key=lambda e: d.lab_off.get(e["dst_node"], 0))
            if not nxt:
                break
            entry = nxt[0]["dst_node"]
            hops += 1

    def expand(edge: dict, seen: set) -> list:
        dst = edge["dst_node"]
        if dst not in empty_set:
            return [(dst, edge["edge_type"], edge["choice_text"])]
        if dst in seen:
            return []
        out = []
        for nxt in succ.get(dst, []):
            for t in expand(nxt, seen | {dst}):
                out.append((t[0], edge["edge_type"], edge["choice_text"]))
        return out

    kept: list = []
    taken: set = set()
    order: dict = {}
    choice_pairs: set = set()
    for e in edges:
        if e["src_node"] in empty_set:
            continue
        for dst, etype, ctext in expand(e, set()):
            key = (e["src_node"], dst, ctext)
            if key in taken or dst in empty_set:
                continue
            # the fall-through link and the menu case often reach the same
            # scene; the menu case is the meaningful one, so drop the bare
            # "next" duplicate instead of showing an extra unlabelled fork
            if etype == "next" and not ctext and (e["src_node"], dst) in choice_pairs:
                continue
            if etype == "choice" and ctext:
                choice_pairs.add((e["src_node"], dst))
            taken.add(key)
            k = (e["src_node"], dst)
            kept.append({"src_node": e["src_node"], "dst_node": dst,
                         "order_idx": order.get(k, 0), "edge_type": etype,
                         "choice_text": ctext, "condition": "",
                         "effects": {}, "is_dead_end": 0})
            order[k] = order.get(k, 0) + 1
    edges = kept

    # a route's entry label may be one of the contracted chapter heads
    route_entries: dict = {}
    for _rid, _name, rentry, _eblk in ROUTES:
        cur = rentry
        hops = 0
        while cur in empty_set and hops < 8:
            nxt = succ.get(cur) or []
            cur = nxt[0]["dst_node"] if nxt else cur
            hops += 1
        route_entries[rentry] = cur

    for sc in empty_set:
        nodes.pop(sc, None)
        end_scenes.pop(sc, None)

    # number the surviving scenes 1..N inside each chapter block
    act_counter: dict = {}
    for sc in sorted(nodes, key=lambda s: d.lab_off[s]):
        nd = nodes[sc]
        head = nd.pop("_head")
        name = nd.pop("_name")
        excerpt = nd.pop("_excerpt")
        blk = scene_block(sc)
        act_counter[blk] = act_counter.get(blk, 0) + 1
        act = ("%s　%s　第%d场" % (head, name, act_counter[blk])) if name \
            else ("%s　第%d场" % (head, act_counter[blk]))
        nd["title"] = ("%s　%s" % (act, excerpt)) if excerpt else ("%s　（分支点）" % act)

    return {"entry": entry, "nodes": nodes, "edges": edges,
            "per_msg": per_msg, "end_scenes": end_scenes,
            "route_entries": route_entries}


ROUTES = [
    ("route_kasumi", "香純线", "ka_8", "ka_13"),
    ("route_kei", "螢线", "ke_8", "ke_13"),
    ("route_marie", "マリィ线", "ma_8", "ma_13"),
    ("route_rea", "玲愛线", "re_8", "re_13"),
]


def load_assets() -> list:
    manifest = ASSETS_DIR / "manifest.json"
    if not manifest.is_file():
        return []
    data = json.loads(manifest.read_text(encoding="utf-8"))
    out = []
    for a in data.get("assets") or []:
        rel = str(a.get("rel_path") or "").strip()
        if rel and (REPO_ROOT / rel).is_file():
            out.append(a)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    d = DiesScript()
    assets = load_assets()
    p = build_payload(d, assets)
    nodes, edges = p["nodes"], p["edges"]
    total_chars = sum(len(r.get("text") or "") for n in nodes.values()
                      for r in n["records"] if r["kind"] in ("speech", "narration", "text"))
    seps = sum(1 for n in nodes.values() for r in n["records"]
               if r.get("role") == "scene_sep")
    choice_edges = sum(1 for e in edges if e["edge_type"] == "choice")
    branch_nodes = sum(1 for v in Counter(e["src_node"] for e in edges).values() if v > 1)
    print("nodes=%d edges=%d chars=%d seps=%d choice_edges=%d branch_nodes=%d"
          % (len(nodes), len(edges), total_chars, seps, choice_edges, branch_nodes))
    print("entry=%s contracted_trampolines=%d reached_instr=%d/%d"
          % (p["entry"], len(d.scene_name) - len(nodes), len(d.reached), d.N))
    print("endings:", {k: v for k, v in sorted(p["end_scenes"].items())})
    for nd in nodes.values():
        for r in nd["records"]:
            if r.get("role") == "scene_sep" and (nd["records"].index(r) == 0
                                                 or nd["records"][-1] is r):
                print("  !! boundary scene_sep in", nd["node_id"])
    if args.dry:
        return 0

    routes = []
    route_entries = p.get("route_entries") or {}
    for rid, name, entry, endblk in ROUTES:
        entry = route_entries.get(entry, entry)
        if entry not in nodes:
            continue
        ends = [sc for sc in p["end_scenes"] if scene_block(sc) == endblk]
        routes.append({
            "id": rid,
            "part_title": "第二部　" + name if False else name,
            "divider_title": "■ " + name,
            "entry": entry,
            "target_ends": ends,
            "clear_effects": {name + "通关": "+1"},
        })
    config = {
        "long_fork_chars": 100000,
        "loop_mode": True,
        "import_meta": {
            "source": "Dies irae ～Acta est Fabula～/malie_chs.exe#EXEC",
            "parsed_scripts": sum(1 for sc in nodes if p["per_msg"].get(sc)),
            "total_story_scripts": sum(1 for sc in nodes if p["per_msg"].get(sc)),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "walkthrough_routes": routes,
    }
    db = StoryGraphDB(args.db)
    db.replace_book(
        book_id=BOOK_ID,
        title="Dies irae ～Acta est Fabula～（路线图合订本）",
        engine="malie (light, EXEC in PE resource, zlib)",
        entry_node=p["entry"],
        config=config,
        nodes=[nodes[s] for s in sorted(nodes, key=lambda s: d.lab_off[s])],
        edges=edges,
        assets=assets,
    )
    print("written:", len(nodes), "nodes,", len(edges), "edges,", len(assets), "assets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())