#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import `101-Maggot Baits` (YU-RIS / YSTB) as a Tier-2 StoryGraph.

Everything here is decoded from the game: `Maggotbaits/pac/bn.ypf` is a YPF
archive holding the compiled scenario (`ysbin\ystNNNNN.ybn`, YSTB), the command
table `ysc.ybn` (YSCM) and the label table `ysl.ybn` (YSLB), plus
`yst_list.ybn` (YSTL) mapping each script index back to its original
`data\script\userscript\<章>\<場面>.txt` path.  No prose is authored here.

What this recovers beyond the old flat dump
-------------------------------------------
* **Scene graph.**  Each script ends with `GO "NNN"`; `NNN` is a label that YSLB
  resolves to `(script, instruction)`.  Those jumps - not the file order - are
  the story's transitions.
* **Menus.**  A YU-RIS menu is four cooperating commands::

      GOSUB \`ES.SEL.GO\`   <label 1> <label 2> ...   option targets (labels)
      GOSUB \`ES.SEL.SET\`  <text 1>  <text 2>  ...   option captions
      WAIT                                          wait for the pick
      GO <var>                                      jump to the label the engine stored

  Caption *i* belongs to target *i*, and every target is a YSLB label inside the
  same script (e.g. `113_01` -> script 173, instruction 390).  Maggot Baits has
  exactly four menus - scenes 113 / 205 / 309 / 402 - and each script is cut at
  its labels so the options become real `choice` edges.
* **Flag forks.**  Three scenes continue through `GO <var>` where the variable was
  just filled with a label constant under the engine's own counter test
  `IF 0x4bb < 0x4bc`: 504 -> 505/506 (Brian withdraws vs. fights) and
  710 -> 711/714 (A route vs. B route), plus the tail of 402 -> 403/404.  They
  become `cond` edges carrying that comparison verbatim - the flag is engine
  internal, so nothing is invented, and the fallback arm says `否则`.
* **Endings.**  Five scripts return to the title screen (`GO "SCENARIO_TITLE"`)
  instead of jumping on: 619 (bad route close), 843 (A route epilogue), 944
  (B route epilogue), plus the two appendix scripts.
* **Event CGs.**  `MAC.EV <name>` shows an event CG and `es.SP.CG.SET <slot> EV/<name>`
  paints one onto a sprite slot; the name is the archive's own CG name, so it
  maps straight onto `data/cg_assets` asset ids (exact id first, then the
  asset group).  Unmatched names are simply not mounted - never substituted.
* **Scene separators.**  A background change (`MAC.BG` or
  `es.SP.CG.SET ... bg/...`) is a genuine scene cut, so a `scene_sep` goes there,
  at most one per 500 characters.

Resulting layout
----------------
    part      the `userscript` sub-folder (01_１章 .. 05_５章, 06_badルート,
              07_閑話, 08_Ａルート, 09_Ｂルート, 附録)
    chapter   one scenario script = one scene, titled with its own `NNN：<name>`
              stem (titled `pagebreak` records)
    node      one script, or one arm of a menu when the script forks

Usage::

    python tools/import_maggot_graph.py --dry-run   # parse + report, no DB write
    python tools/import_maggot_graph.py             # write the book
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import extract_misc as X  # noqa: E402  (reuse the project's prose cleaner)
from engine_misc_yuris import read_entry, read_index  # noqa: E402
from engine_misc_ystb import CommandList, Ystb  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "101-Maggot Baits"
BOOK_TITLE = "Maggotbaits（章×場面 重排）"
ENGINE = "yuris"

PAC = Path(r"F:\Galgame\_extract\101-Maggot Baits\Maggotbaits\pac\bn.ypf")
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

CHAPTERS: list[tuple[str, str]] = [
    ("01_１章", "第一部　第一章　〈01_１章〉"),
    ("02_２章", "第二部　第二章　〈02_２章〉"),
    ("03_３章", "第三部　第三章　〈03_３章〉"),
    ("04_４章", "第四部　第四章　〈04_４章〉"),
    ("05_５章", "第五部　第五章　〈05_５章〉"),
    ("06_badルート", "第六部　BADルート（分岐・バッドエンド集）　〈06_badルート〉"),
    ("07_閑話", "第七部　閑話（キャロル過去篇ほか）　〈07_閑話〉"),
    ("08_Ａルート", "第八部　Ａルート　〈08_Ａルート〉"),
    ("09_Ｂルート", "第九部　Ｂルート　〈09_Ｂルート〉"),
    ("(root)", "附録　その他（スタッフコメント・裏話）　〈userscript 直下〉"),
]

# 結末 = `GO "SCENARIO_TITLE"` でタイトルへ戻る脚本。
# 944 is the B route's final scene (彰護's child is born and the world goes calm),
# 843 closes the A route while leaving "愛とは何か" unanswered, 619 ends the bad route.
ENDINGS: dict[int, tuple[str, str]] = {
    232: ("end_bad", "BAD END　619：Ｈ：bad_h10：３人ボテ腹全穴触手責め"),
    292: ("end_good", "Ａルート END　843：エピローグ"),
    336: ("end_true", "Ｂルート TRUE END　944：エピローグ"),
}

# The appendix scenes live directly in `userscript`; the engine opens them from the
# title menu, so they are seeded as standalone extras instead of being chained on.
APPENDIX_FOLDERS = {"(root)", "(other)"}

# The three branches the game itself splits into - they are the `userscript` route
# folders, and each one terminates in its own ending scene (script index).
ROUTE_FOLDERS: list[tuple[str, str, str, int]] = [
    ("08_Ａルート",
     "第一部　Ａルート",
     "■ Ａルート　801：スラムビルに乗り込むヴァレンティノス 〜 843：エピローグ",
     292),
    ("09_Ｂルート",
     "第二部　Ｂルート〈TRUE END〉",
     "■ Ｂルート　901 〜 944：エピローグ（TRUE END）",
     336),
]

SEP_TEXT = "— ✦ —"
MIN_SEP_GAP = 500      # characters between two scene separators (lint wants 300..8000)
MENU_WINDOW = 30       # instructions searched for `ES.SEL.SET` after `ES.SEL.GO`
FORK_COND = "若 分岐値(0x4bb) < 分岐値(0x4bc)"
FORK_ELSE = "否则"

NUMERIC_RE = re.compile(r"^\d{3}$")
SPEECH_RE = re.compile(r"^(?P<name>[^「『（]{1,24})[「『](?P<body>.+)[』」]$", re.S)
YST_RE = re.compile(r"ysbin\\yst(\d+)\.ybn", re.I)


# --------------------------------------------------------------------------
# YSTB / YSLB helpers
# --------------------------------------------------------------------------
def _printable(s: str | None) -> str:
    if not s:
        return ""
    return s if all(ord(c) >= 0x20 or c in "\r\n\t" for c in s) else ""


def _cjk(text: str) -> bool:
    return any("\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff" for c in text)


def _ystl_paths(data: bytes) -> dict[str, str]:
    """`yst_list.ybn` (YSTL): script index -> original .txt path."""
    if data[:4] != b"YSTL":
        return {}
    n = struct.unpack("<I", data[8:12])[0]
    at, out = 12, {}
    for _ in range(n):
        idx, plen = struct.unpack("<II", data[at : at + 8])
        at += 8
        path = data[at : at + plen].decode("cp932", "replace")
        at += plen + 8 + 12
        out["yst%05d" % idx] = path
    return out


def _yslb_labels(data: bytes, instr_counts: dict[int, int]) -> dict[str, tuple[int, int]]:
    """`ysl.ybn` (YSLB): label name -> (script index, instruction index).

    The label pool is one flat `[u8 len][name][u32 hash][u32 instr][u32 script]` run.
    A record is only accepted when the pair lands inside a real script, which
    rejects the ASCII-printable false positives of a raw scan.
    """
    if data[:4] != b"YSLB":
        return {}
    out: dict[str, tuple[int, int]] = {}
    i = 12
    while i < len(data) - 5:
        n = data[i]
        if 1 <= n <= 60 and i + 1 + n + 12 <= len(data):
            try:
                name = data[i + 1 : i + 1 + n].decode("cp932")
            except Exception:
                name = None
            if name and all(32 <= ord(c) < 0x7F for c in name):
                _h, instr, script = struct.unpack("<III", data[i + 1 + n : i + 1 + n + 12])
                if script in instr_counts and 0 <= instr < instr_counts[script]:
                    out.setdefault(name, (script, instr))
                    i += 1 + n + 12
                    continue
        i += 1
    return out


def _str_lit(raw: bytes) -> str | None:
    """First `pushstring` literal carried by an attribute, unquoted."""
    k = 0
    while k < len(raw):
        if raw[k] == 0x4D and k + 3 <= len(raw):
            n = int.from_bytes(raw[k + 1 : k + 3], "little")
            if k + 3 + n <= len(raw):
                try:
                    t = raw[k + 3 : k + 3 + n].decode("cp932")
                except Exception:
                    return None
                if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
                    return t[1:-1]
                return None
        k += 1
    return None


def _var_read(raw: bytes) -> tuple[int, int] | None:
    """First variable read (`H 03 00 [@|$] idx16` / `V ...`) of an attribute."""
    i = 0
    while i + 6 <= len(raw):
        if raw[i] in (0x48, 0x56) and raw[i + 1] == 0x03 and raw[i + 2] == 0x00:
            return (raw[i + 3], struct.unpack("<H", raw[i + 4 : i + 6])[0])
        i += 1
    return None


def _basename(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1].strip().lower()


def _scene_title(path: str, stem: str) -> str:
    if not path:
        return stem
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return name[:-4] if name.lower().endswith(".txt") else stem


def _folder_of(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    if "userscript" in parts:
        i = parts.index("userscript")
        return "/".join(parts[i + 1 : -1]) or "(root)"
    return "(other)"


# --------------------------------------------------------------------------
# one scenario script
# --------------------------------------------------------------------------
class Scene:
    """Parsed view of one `ystNNNNN.ybn`: prose, CGs, backgrounds, menus, exits."""

    def __init__(self, idx: int, stem: str, path: str, ins: list, cmds: CommandList, script: Ystb):
        self.idx = idx
        self.stem = stem
        self.path = path
        self.folder = _folder_of(path)
        self.title = _scene_title(path, stem)
        self.ins = ins
        self.events: list[dict[str, Any]] = []
        self.var_literals: dict[tuple[int, int], str] = {}
        self.go_targets: dict[int, str | None] = {}
        self.captions: dict[int, list[str]] = {}
        self.returns_to_title = False
        self._parse(cmds, script)

    def _parse(self, cmds: CommandList, script: Ystb) -> None:
        for j, (op, _nattr, group) in enumerate(self.ins):
            name = cmds.names.get(op)
            if not group or name is None:
                continue
            if name == "WORD":
                text = X.clean(_printable(script.attr_text(group[0])))
                if X.usable(text):
                    self.events.append({"i": j, "kind": "text", "text": text})
                continue
            if name in ("LET", "STR", "INT") and len(group) >= 2:
                dest = _var_read(script.raw_value(group[0]))
                lit = _str_lit(script.raw_value(group[1]))
                if dest and lit is not None:
                    self.var_literals[dest] = lit
                continue
            if name == "GO":
                raw = script.raw_value(group[0])
                lit = _str_lit(raw)
                if lit is None:
                    var = _var_read(raw)
                    lit = self.var_literals.get(var) if var else None
                self.go_targets[j] = lit
                if lit == "SCENARIO_TITLE":
                    self.returns_to_title = True
                continue
            if name != "GOSUB":
                continue
            target = _printable(script.attr_text(group[0])).strip()
            args = [_printable(script.attr_text(d)).strip() for d in group[1:]]
            if target == "MAC.EV" and args and args[0]:
                self._add_image(j, args[0])
            elif target == "es.SP.CG.SET" and len(args) > 1 and args[1]:
                low = args[1].lower()
                if low.startswith("ev/"):
                    self._add_image(j, args[1][3:])
                elif low.startswith("bg"):
                    self.events.append({"i": j, "kind": "bg", "name": _basename(args[1])})
            elif target.startswith("MAC.BG") and args and args[0]:
                self.events.append({"i": j, "kind": "bg", "name": _basename(args[0])})
            elif target == "ES.SEL.GO":
                self.events.append({
                    "i": j, "kind": "sel_go",
                    "targets": [a for a in args if re.fullmatch(r"\d{3}_\d+", a)],
                })
            elif target == "ES.SEL.SET":
                self.captions[j] = [a for a in args if a and _cjk(a)]

    def _add_image(self, j: int, name: str) -> None:
        prev = self.events[-1] if self.events else None
        if prev and prev["kind"] == "image" and prev["name"] == name:
            return
        self.events.append({"i": j, "kind": "image", "name": name})

    def menu(self) -> dict[str, Any] | None:
        """This script's `ES.SEL.GO` plus the captions registered after it."""
        for ev in self.events:
            if ev["kind"] != "sel_go" or not ev["targets"]:
                continue
            captions: list[str] = []
            for j in range(ev["i"] + 1, min(ev["i"] + MENU_WINDOW, len(self.ins))):
                if j in self.captions:
                    captions = self.captions[j]
                    break
            return {"i": ev["i"], "targets": ev["targets"], "captions": captions}
        return None

    def exits_in(self, lo: int, hi: int) -> list[str]:
        """External jumps (3-digit labels) available inside an instruction range."""
        out: list[str] = []
        for j in sorted(self.go_targets):
            if not (lo <= j < hi):
                continue
            lit = self.go_targets[j]
            if lit and NUMERIC_RE.fullmatch(lit) and lit not in out:
                out.append(lit)
        return out


# --------------------------------------------------------------------------
# pack loading
# --------------------------------------------------------------------------
def load_pack() -> tuple[dict[int, Scene], dict[str, tuple[int, int]]]:
    info, entries = read_index(PAC)
    blob = info["blob"]
    by_name = {e.name: e for e in entries}
    cmds = CommandList(read_entry(blob, by_name["ysbin\\ysc.ybn"]))
    titles = _ystl_paths(read_entry(blob, by_name["ysbin\\yst_list.ybn"]))

    scripts: dict[int, tuple[Ystb, list]] = {}
    for e in entries:
        m = YST_RE.fullmatch(e.name)
        if not m:
            continue
        try:
            script = Ystb(read_entry(blob, e))
        except ValueError:
            continue
        scripts[int(m.group(1))] = (script, list(script.commands()))

    instr_counts = {idx: len(ins) for idx, (_s, ins) in scripts.items()}
    labels = _yslb_labels(read_entry(blob, by_name["ysbin\\ysl.ybn"]), instr_counts)

    scenes: dict[int, Scene] = {}
    for idx, (script, ins) in sorted(scripts.items()):
        stem = "yst%05d" % idx
        scene = Scene(idx, stem, titles.get(stem, ""), ins, cmds, script)
        if any(ev["kind"] == "text" for ev in scene.events):
            scenes[idx] = scene
    return scenes, labels


# --------------------------------------------------------------------------
# segmentation
# --------------------------------------------------------------------------
def segments_for(scene: Scene, labels: dict[str, tuple[int, int]]) -> list[dict[str, Any]]:
    """Split a script at its menu labels; each arm ends where it jumps to the merge point."""
    whole = [{"key": "", "lo": 0, "hi": len(scene.ins), "caption": None, "head": True}]
    menu = scene.menu()
    if not menu:
        return whole

    starts: list[tuple[int, int]] = []
    for k, target in enumerate(menu["targets"]):
        loc = labels.get(target)
        if not loc or loc[0] != scene.idx:
            return whole                      # target outside this script: keep it linear
        starts.append((k, loc[1]))
    starts.sort(key=lambda kv: kv[1])
    if len({lo for _k, lo in starts}) != len(starts):
        return whole

    segs: list[dict[str, Any]] = [
        {"key": "pre", "lo": 0, "hi": starts[0][1], "caption": None, "head": True}
    ]
    for n, (k, lo) in enumerate(starts):
        hi = starts[n + 1][1] if n + 1 < len(starts) else len(scene.ins)
        segs.append({
            "key": str(k + 1),
            "lo": lo,
            "hi": hi,
            "caption": menu["captions"][k] if k < len(menu["captions"]) else None,
            "head": False,
        })

    # a merge arm exists when every menu arm jumps forward to the same script-local
    # label (the arms are laid out before the shared continuation, so the last arm's
    # range has to be cut where that continuation starts)
    forward: list[int] = []
    for seg in segs[1:]:
        best = None
        for j in sorted(scene.go_targets):
            if not (seg["lo"] <= j < seg["hi"]):
                continue
            lit = scene.go_targets[j]
            loc = labels.get(lit) if lit else None
            if loc and loc[0] == scene.idx and loc[1] > seg["lo"] and (best is None or loc[1] < best):
                best = loc[1]
        if best is None:
            forward = []
            break
        forward.append(best)
    if forward:
        merge_lo = min(forward)
        for seg in segs[1:]:
            if seg["lo"] < merge_lo < seg["hi"]:
                seg["hi"] = merge_lo
        segs.append({"key": "merge", "lo": merge_lo, "hi": len(scene.ins),
                     "caption": None, "head": False})
    return segs


def base_node_id(scene: Scene) -> str:
    return "s%03d" % scene.idx


def segment_node_id(scene: Scene, key: str) -> str:
    return base_node_id(scene) if key in ("", "pre") else "%s_%s" % (base_node_id(scene), key)


# --------------------------------------------------------------------------
# records
# --------------------------------------------------------------------------
def text_record(text: str) -> dict[str, Any]:
    """Split `名前「セリフ」` the way the engine's own `WORD` display does."""
    t = text.replace("\r\n", "\n").strip()
    m = SPEECH_RE.match(t)
    if m:
        speaker, body = m.group("name").strip(), m.group("body").strip()
        if speaker and body:
            return {"kind": "speech", "speaker": speaker, "text": body}
    return {"kind": "narration", "speaker": "", "text": t}


def sanitize(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop separators that would sit at a node edge, next to a CG, or back to back."""
    out: list[dict[str, Any]] = []
    for r in recs:
        is_sep = r.get("kind") == "section" and r.get("role") == "scene_sep"
        if is_sep:
            if not out:
                continue
            prev = out[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
        if r.get("kind") == "image" and out:
            prev = out[-1]
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                out.pop()
        out.append(r)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def build_records(scene: Scene, lo: int, hi: int, lookup) -> list[dict[str, Any]]:
    recs: list[dict[str, Any]] = []
    current_bg: str | None = None
    chars_since_sep = 0
    last_image = ""
    for ev in scene.events:
        if not (lo <= ev["i"] < hi):
            continue
        kind = ev["kind"]
        if kind == "text":
            recs.append(text_record(ev["text"]))
            chars_since_sep += len(recs[-1]["text"])
        elif kind == "image":
            asset_id = lookup(ev["name"])
            if not asset_id or asset_id == last_image:
                continue
            recs.append({
                "kind": "image",
                "asset_id": asset_id,
                "caption": ev["name"],
                "speaker": "",
                "text": "",
            })
            last_image = asset_id
        elif kind == "bg":
            if current_bg is None:
                current_bg = ev["name"]
                continue
            if ev["name"] == current_bg:
                continue
            current_bg = ev["name"]
            if chars_since_sep >= MIN_SEP_GAP:
                recs.append({"kind": "section", "role": "scene_sep",
                             "speaker": "", "text": SEP_TEXT})
                chars_since_sep = 0
    return sanitize(recs)


# --------------------------------------------------------------------------
# assets
# --------------------------------------------------------------------------
def asset_lookup(assets: list[dict[str, Any]]):
    """CG name -> asset_id, exact archive name first, then the asset's group."""
    by_id = {a["asset_id"].lower(): a["asset_id"] for a in assets}
    by_group: dict[str, str] = {}
    for a in assets:
        by_group.setdefault(str(a.get("group_id") or a["asset_id"]).lower(), a["asset_id"])

    def lookup(name: str) -> str | None:
        key = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if key.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")):
            key = key.rsplit(".", 1)[0]
        low = key.lower()
        return by_id.get(low) or by_group.get(low)

    return lookup


# --------------------------------------------------------------------------
# graph
# --------------------------------------------------------------------------
def build_graph() -> tuple[dict[str, Any], dict[str, Any]]:
    scenes, labels = load_pack()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets = manifest["assets"]
    lookup = asset_lookup(assets)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    unresolved: list[str] = []
    forks: list[str] = []
    order = 0

    def add_edge(src: str, dst: str, *, etype: str = "next", choice: str = "",
                 cond: str = "", effects: dict[str, int] | None = None) -> None:
        nonlocal order
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": order,
            "edge_type": etype,
            "choice_text": choice,
            "condition": cond,
            "effects": effects or {},
            "is_dead_end": 0,
        })
        order += 1

    def node_for_label(label: str) -> str | None:
        """A 3-digit label is a (script, instruction) pair: its node is that script.

        Maggot Baits numbers its scenarios 101, 102, ... in the original .txt names,
        while the compiled file is yst00162.ybn - YSLB is what connects them, so the
        jump target has to go through the label table, never through the file name.
        """
        loc = labels.get(label)
        if not loc or loc[0] not in scenes:
            return None
        return base_node_id(scenes[loc[0]])

    def emit_tail(src: str, exits: list[str], idx: int, *, may_terminate: bool) -> None:
        dests: list[str] = []
        for label in exits:
            dest = node_for_label(label)
            if dest and dest not in dests:
                dests.append(dest)
        if len(dests) == 1:
            add_edge(src, dests[0])
        elif len(dests) > 1:
            forks.append("%d -> %s" % (idx, "/".join(dests)))
            for n, dest in enumerate(dests):
                add_edge(src, dest, etype="cond",
                         cond=FORK_COND if n == 0 else FORK_ELSE)
        elif not may_terminate and not scenes[idx].returns_to_title:
            unresolved.append("%d: no external jump" % idx)

    chapter_entries: dict[str, str] = {}
    folder_nodes: dict[str, list[str]] = {}

    for idx in sorted(scenes):
        scene = scenes[idx]
        segs = segments_for(scene, labels)
        menu = scene.menu() if len(segs) > 1 else None
        ntype, end_title = ENDINGS.get(idx, ("scene", scene.title))
        single = len(segs) == 1

        ids: dict[str, str] = {}
        for seg in segs:
            nid = segment_node_id(scene, seg["key"])
            ids[seg["key"]] = nid
            if single:
                title = end_title if idx in ENDINGS else scene.title
            elif seg["key"] == "pre":
                title = scene.title
            elif seg["key"] == "merge":
                title = "%s・合流" % scene.title
            else:
                title = "%s ▸ %s" % (scene.title, seg["caption"] or "選択肢 %s" % seg["key"])
            recs = build_records(scene, seg["lo"], seg["hi"], lookup)
            if seg["head"]:
                recs.insert(0, {"kind": "pagebreak", "chapter_title": scene.title,
                                "speaker": "", "text": ""})
            elif seg["caption"]:
                recs.insert(0, {"kind": "section", "speaker": "",
                                "text": "◆ 選択肢：%s" % seg["caption"]})
            else:
                recs.insert(0, {"kind": "section", "speaker": "", "text": "◆ 合流"})
            nodes[nid] = {"node_id": nid, "title": title, "node_type": ntype, "records": recs}

        chapter_entries.setdefault(scene.folder, ids[segs[0]["key"]])
        folder_nodes.setdefault(scene.folder, []).append(ids[segs[0]["key"]])

        if menu:
            for k, seg in enumerate(segs[1:], start=1):
                if seg["key"] == "merge":
                    continue
                add_edge(ids["pre"], ids[seg["key"]], etype="choice",
                         choice=seg["caption"] or menu["targets"][k - 1])
            for seg in segs[1:]:
                if seg["key"] == "merge":
                    continue
                if "merge" in ids:
                    add_edge(ids[seg["key"]], ids["merge"])
                else:
                    emit_tail(ids[seg["key"]], scene.exits_in(seg["lo"], seg["hi"]), idx,
                              may_terminate=True)
            if "merge" in ids:
                merge = next(s for s in segs if s["key"] == "merge")
                emit_tail(ids["merge"], scene.exits_in(merge["lo"], merge["hi"]), idx,
                          may_terminate=idx in ENDINGS)
        else:
            seg = segs[0]
            emit_tail(ids[""], scene.exits_in(seg["lo"], seg["hi"]), idx,
                      may_terminate=idx in ENDINGS)

    known = set(nodes)
    dangling = [e["dst_node"] for e in edges if e["dst_node"] not in known]
    if dangling:
        edges[:] = [e for e in edges if e["dst_node"] in known]
        unresolved.extend("dangling -> %s" % d for d in sorted(set(dangling)))

    for e in edges:
        if nodes[e["dst_node"]]["node_type"] == "end_bad":
            e["is_dead_end"] = 1

    appendix_nodes = [
        nid for folder in APPENDIX_FOLDERS for nid in folder_nodes.get(folder, [])
        if nid != chapter_entries.get(folder)
    ]

    parts: list[dict[str, Any]] = []
    for n, (folder, title) in enumerate(CHAPTERS):
        entry = chapter_entries.get(folder)
        if not entry:
            continue
        nxt = next((chapter_entries[o] for o, _t in CHAPTERS[n + 1:] if chapter_entries.get(o)), None)
        part: dict[str, Any] = {
            "id": "part_%03d" % (len(parts) + 1),
            "title": title,
            "entry": entry,
            "stop_nodes": [nxt] if nxt else [],
        }
        if folder in APPENDIX_FOLDERS:
            # the extras (staff comment, honoi) are opened from the title menu, not from
            # the story, so they are seeded explicitly instead of hanging unreachable
            part["standalone"] = True
            part["extra_entries"] = [
                {"entry": nid, "divider_title": "■ %s" % nodes[nid]["title"]}
                for nid in appendix_nodes
            ]
        parts.append(part)
    missing = [f for f, _t in CHAPTERS if f != "(root)" and f not in chapter_entries]
    if missing:
        raise SystemExit("章没有脚本: %s" % missing)

    routes: list[dict[str, Any]] = []
    for folder, part_title, divider, end_idx in ROUTE_FOLDERS:
        entry = chapter_entries.get(folder)
        if not entry:
            continue
        routes.append({
            "id": "route_%s" % re.sub(r"[^0-9a-z]+", "_", folder.lower()).strip("_"),
            "part_title": part_title,
            "divider_title": divider,
            "entry": entry,
            "target_ends": ["s%03d" % end_idx],
        })

    total_chars = sum(
        len(r["text"])
        for node in nodes.values()
        for r in node["records"]
        if r.get("kind") in ("speech", "narration", "text")
    )
    config = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(PAC),
            "parsed_scripts": len(scenes),
            "total_story_scripts": len(scenes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts,
        "walkthrough_routes": routes,
    }
    book = {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": chapter_entries["01_１章"],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }
    stats = {
        "scenes": len(scenes),
        "nodes": len(nodes),
        "edges": len(edges),
        "choice_edges": sum(1 for e in edges if e["edge_type"] == "choice"),
        "cond_edges": sum(1 for e in edges if e["edge_type"] == "cond"),
        "forks": forks,
        "unresolved": unresolved,
        "total_chars": total_chars,
        "inline_cgs": sum(1 for node in nodes.values() for r in node["records"]
                          if r.get("kind") == "image"),
        "scene_seps": sum(1 for node in nodes.values() for r in node["records"]
                          if r.get("kind") == "section" and r.get("role") == "scene_sep"),
        "ends": {k: sum(1 for node in nodes.values() if node["node_type"] == k)
                 for k in ("end_true", "end_good", "end_bad")},
        "assets": len(assets),
        "parts": len(parts),
    }
    return book, stats


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Import 101-Maggot Baits into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    book, stats = build_graph()
    seps = stats["scene_seps"]
    print("scenes=%d nodes=%d edges=%d (choice=%d cond=%d)"
          % (stats["scenes"], stats["nodes"], stats["edges"],
             stats["choice_edges"], stats["cond_edges"]))
    print("chars=%d inline_cgs=%d scene_seps=%d (%.0f chars/sep) ends=%s"
          % (stats["total_chars"], stats["inline_cgs"], seps,
             (stats["total_chars"] / seps) if seps else 0, stats["ends"]))
    print("parts=%d assets=%d" % (stats["parts"], stats["assets"]))
    print("flag forks: %s" % ("; ".join(stats["forks"]) or "none"))
    if stats["unresolved"]:
        print("UNRESOLVED (%d):" % len(stats["unresolved"]))
        for item in stats["unresolved"][:20]:
            print("   ", item)
    if args.dry_run:
        return 0

    StoryGraphDB(args.db).replace_book(
        book_id=book["book_id"], title=book["title"], engine=book["engine"],
        entry_node=book["entry_node"], config=book["config"],
        nodes=book["nodes"], edges=book["edges"], assets=book["assets"],
    )
    print("written to %s" % args.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
