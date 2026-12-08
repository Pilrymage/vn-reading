#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""077-Aoishiro (アオイシロ HD): re-lay the flat book as a tree; no prose touched.

What the scripts say
--------------------
``AS_zh_cn/AS`` (official Simplified-Chinese script, plain UTF-8) is a call
graph, not a chapter list::

    sce_scr.as          5 days; day 2 splits on SUF_FL_c1_00 ("saw Kohaku"),
                        days 3-5 dispatch on SUF_*_ROOT route flags
    a1_root.as          day 1, every route
    a2_root.as          day 2 first half, every route (carries the Kohaku fork:
                        a2_01_* vs c2_01_* arms, both reachable by all six)
    a2_root_02.as       day 2 second half for 保美/奈美/グランド
    c2_root.as          day 2 second half for 汀/夏夜/琥珀
    a3..a5/b3..b5/...   one chapter of one route (GosubS in reading order)

The route flags are set in exactly four scripts (scan of every ``FLAG_ON``):

    a2_root_02  YASUMI (and clears NAMI), NAMI     -> day-2 A side
    c2_root     MIGIWA, KAYA, KOHAKU              -> day-2 C side
    b3_root_02  GROUND, NAMI                      -> グランド day 3 lives inside 奈美 day 3
    c3_root     NAMI                              -> 汀 day 3 may jump into b3_root_02

so the tree is

    第一部 共通线              every scene all six routes reach (day 1 + day 2)
    第二部 二日目后半 A侧       保美・奈美・グランド
    第三部 二日目后半 C侧       汀・夏夜・琥珀
    第四～十部 六条线           保美 / 奈美 / 汀 / 夏夜 / 琥珀 / グランド
    第十一部 结局一览           56 个 w_end_NN（只含 GosubS，无正文）
    第十二部 附录              封印解除、おまけ、空壳/受控变体索引

A scene id letter names its own route (a=保美 b=奈美 c=汀 d=夏夜 e=琥珀
f=グランド); a3_04_00 & co. are called by five day-3 roots, so they stay in
保美线 (their id home) and the other four route parts carry a
「▸ 接第X部」marker instead of a second copy.

Usage:
    python build_aoishiro.py             # conservation check
    python build_aoishiro.py --dump      # print the emitted skeleton
    python build_aoishiro.py --write     # write 077-Aoishiro-tree.json
    python build_aoishiro.py --struct    # write data/engine_trials/struct_aoi.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "077-Aoishiro.json"
OUT = DATA / "nitro_records" / "077-Aoishiro-tree.json"
STRUCT = DATA / "engine_trials" / "struct_aoi.json"
AS_ROOT = Path(
    r"F:\Galgame\_extract\077-Aoishiro\AOISHIRO HD"
    r"\AOISHIRO_HD_REMASTER_Data\StreamingAssets\SCRIPT\AS_zh_cn\AS"
)

ROUTES = ("yasumi", "nami", "migiwa", "kaya", "kohaku", "ground")
ROUTE_CN = {
    "yasumi": "保美线", "nami": "奈美线", "migiwa": "汀线",
    "kaya": "夏夜线", "kohaku": "琥珀线", "ground": "グランド线",
}
ROUTE_BARE = {
    "yasumi": "保美", "nami": "奈美", "migiwa": "汀",
    "kaya": "夏夜", "kohaku": "琥珀", "ground": "グランド",
}
LETTER_ROUTE = {"a": "yasumi", "b": "nami", "c": "migiwa",
                "d": "kaya", "e": "kohaku", "f": "ground"}
ALL = frozenset(ROUTES)
SIDE_A = frozenset(("yasumi", "nami", "ground"))
SIDE_C = frozenset(("migiwa", "kaya", "kohaku"))

# Which route set may pass through each root script.  Derived from sce_scr.as
# (`IF_FLAG_ON(SUF_FL_c1_00)L_C2_ROOT`, the SUF_*_ROOT dispatch chains at
# L_03_DAY/L_04_DAY/L_05_DAY) and from the four scripts that set route flags.
ROOT_MASK: dict[str, frozenset[str]] = {
    "a1_root": ALL,
    "a2_root": ALL,
    "a2_root_02": SIDE_A,
    "c2_root": SIDE_C,
    "a3_root": frozenset(("yasumi",)), "a4_root": frozenset(("yasumi",)),
    "a5_root": frozenset(("yasumi",)),
    "b3_root": frozenset(("nami",)),
    # 奈美 day-3 second half: 汀 can jump in (`IF_FLAG_ON(SUF_NAMI_ROOT)L_B3_ROOT_02`
    # inside sce_scr's L_C3_ROOT) and グランド is *entered* here.
    "b3_root_02": frozenset(("nami", "migiwa", "ground")),
    "b4_root": frozenset(("nami",)), "b5_root": frozenset(("nami",)),
    "c3_root": frozenset(("migiwa",)), "c3_root_02": frozenset(("migiwa",)),
    "c4_root": frozenset(("migiwa",)), "c5_root": frozenset(("migiwa",)),
    "d3_root": frozenset(("kaya",)), "d4_root": frozenset(("kaya",)),
    "d5_root": frozenset(("kaya",)),
    "e3_root": frozenset(("kohaku",)), "e4_root": frozenset(("kohaku",)),
    "e5_root": frozenset(("kohaku",)),
    "f4_root": frozenset(("ground",)), "f5_root": frozenset(("ground",)),
}

# Canonical script order = the order a reader needs it in.
ROOT_ORDER = [
    "a1_root", "a2_root", "a2_root_02", "c2_root",
    "a3_root", "b3_root", "b3_root_02", "c3_root", "c3_root_02",
    "d3_root", "e3_root",
    "a4_root", "b4_root", "c4_root", "d4_root", "e4_root", "f4_root",
    "a5_root", "b5_root", "c5_root", "d5_root", "e5_root", "f5_root",
]
PART_TRUNK, PART_A, PART_C = "trunk", "a_side", "c_side"
PART_ROUTE = {r: f"r_{r}" for r in ROUTES}
PART_END, PART_EXTRA = "endings", "extra"
PART_TITLE = {
    PART_TRUNK: "第一部　共通线（第一日目・第二日目：六线全经）",
    PART_A: "第二部　第二日目后半　Ａ侧共用段（保美・奈美・グランド）",
    PART_C: "第三部　第二日目后半　Ｃ侧共用段（汀・夏夜・琥珀）",
    PART_ROUTE["yasumi"]: "第四部　保美线（第三～五日目）",
    PART_ROUTE["nami"]: "第五部　奈美线（第三～五日目）",
    PART_ROUTE["migiwa"]: "第六部　汀线（第三～五日目）",
    PART_ROUTE["kaya"]: "第七部　夏夜线（第三～五日目）",
    PART_ROUTE["kohaku"]: "第八部　琥珀线（第三～五日目）",
    PART_ROUTE["ground"]: "第九部　グランド线（第三～五日目）",
    PART_END: "第十部　结局一览（56 条结局脚本，无独立正文）",
    PART_EXTRA: "第十一部　附录　封印解除・おまけ・空壳与受控变体索引",
}
PART_ORDINAL = {
    PART_TRUNK: "第一部", PART_A: "第二部", PART_C: "第三部",
    **{PART_ROUTE[r]: f"第{'四五六七八九'[i]}部" for i, r in enumerate(ROUTES)},
    PART_END: "第十部", PART_EXTRA: "第十一部",
}
PART_SHORT = {
    PART_TRUNK: "第一部 共通线",
    PART_A: "第二部 二日目后半Ａ侧",
    PART_C: "第三部 二日目后半Ｃ侧",
    **{PART_ROUTE[r]: f"{PART_ORDINAL[PART_ROUTE[r]]} {ROUTE_CN[r]}" for r in ROUTES},
    PART_END: "第十部 结局一览",
    PART_EXTRA: "第十一部 附录",
}
PART_ORDER = ([PART_TRUNK, PART_A, PART_C] + [PART_ROUTE[r] for r in ROUTES]
              + [PART_END, PART_EXTRA])
DAY_CN = {1: "第一日目", 2: "第二日目", 3: "第三日目", 4: "第四日目", 5: "第五日目"}
CIRCLED = "①②③④⑤⑥⑦⑧"

# ---------------------------------------------------------------------------
# .as parser
# ---------------------------------------------------------------------------

GOSUB = re.compile(r"^GosubS\s*\(\s*([A-Za-z0-9_]+)\s*\)")
GOTO = re.compile(r"^Goto\s*\(\s*([A-Za-z0-9_]+)\s*\)")
LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:")
COND = re.compile(r"^(IF_[A-Z_]+|if_[A-Za-z_]+)\s*\(([^)]*)\)\s*([A-Za-z0-9_]+)\s*$")
FLAGSET = re.compile(r"^(FLAG_ON|FLAG_OFF|SYS_FLAG_ON|SYS_FLAG_OFF)\s*\(\s*([A-Za-z0-9_]+)\s*\)")
MENU = re.compile(r"^WIN_SELECT\w*\s*\(\s*\)\s*\{")
SWITCH = re.compile(r"^SWITCH\s*\(\s*\)\s*\{")
TITLE = re.compile(r"^//■◇?(.+)$")


def strip_comment(line: str) -> str:
    i = line.find("//")
    return (line[:i] if i >= 0 else line).strip()


class Script:
    """One .as file: labels, statements, menus, banner titles."""

    __slots__ = ("path", "stem", "top", "labels", "stmts", "menus", "titles")

    def __init__(self, path: Path, top: str):
        self.path = path
        self.stem = path.stem
        self.top = top
        self.labels: dict[str, int] = {}
        self.stmts: list[tuple] = []
        self.menus: list[tuple[list[str], list[str]]] = []
        self.titles: list[str] = []
        self._parse()

    def _parse(self) -> None:
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i].rstrip()
            line = strip_comment(raw)
            i += 1
            mt = TITLE.match(raw.strip())
            if mt and not line:
                self.titles.append(mt.group(1).strip())
            if not line:
                continue
            m = LABEL.match(line)
            if m and line.split(":")[0].strip() == m.group(1):
                self.labels[m.group(1)] = len(self.stmts)
                continue
            m = GOSUB.match(line)
            if m:
                self.stmts.append(("gosub", m.group(1), "", ""))
                continue
            m = GOTO.match(line)
            if m:
                self.stmts.append(("goto", m.group(1), "", ""))
                continue
            m = COND.match(line)
            if m:
                self.stmts.append(("cond", m.group(1), m.group(2), m.group(3)))
                continue
            m = FLAGSET.match(line)
            if m:
                self.stmts.append((m.group(1).lower(), m.group(2), "", ""))
                continue
            m = MENU.match(line)
            if m:
                opts: list[str] = []
                while i < len(lines):
                    t = strip_comment(lines[i])
                    i += 1
                    if t == "}":
                        break
                    if t:
                        opts.append(t)
                self.stmts.append(("menu", opts, "", ""))
                continue
            m = SWITCH.match(line)
            if m:
                tgts: list[str] = []
                while i < len(lines):
                    t = strip_comment(lines[i])
                    i += 1
                    if t == "}":
                        break
                    tgts.extend(t.split())
                opts = []
                for k in range(len(self.stmts) - 1, -1, -1):
                    if self.stmts[k][0] == "menu":
                        opts = self.stmts[k][1]
                        break
                self.stmts.append(("switch", tgts, "", ""))
                self.menus.append((opts, tgts))
                continue


def script_files() -> dict[str, Script]:
    out: dict[str, Script] = {}
    for top in sorted(p for p in AS_ROOT.iterdir() if p.is_dir()):
        for f in sorted(top.rglob("*.as")):
            out[f.stem] = Script(f, top.name)
    for f in sorted(AS_ROOT.glob("*.as")):
        out[f.stem] = Script(f, ".")
    return out


def walk(scripts: dict[str, Script], stem: str,
         stack: tuple[str, ...] = ()) -> list[tuple]:
    """Depth-first walk of a script: ('scene', id) / ('menu', opts, arms)."""
    sc = scripts.get(stem)
    if sc is None:
        return []
    events: list[tuple] = []
    visited: set[int] = set()
    menus = list(sc.menus)
    menu_i = 0
    n = len(sc.stmts)

    def first_scene_from(pos: int) -> str:
        seen: set[int] = set()
        while 0 <= pos < n and pos not in seen:
            seen.add(pos)
            op, a, _b, _c = sc.stmts[pos]
            if op == "gosub":
                return a
            if op == "goto":
                nxt = sc.labels.get(a)
                if nxt is None:
                    return ""
                pos = nxt
                continue
            if op == "switch":
                return ""
            pos += 1
        return ""

    def step(pos: int) -> int | None:
        nonlocal menu_i
        if pos < 0 or pos >= n or pos in visited:
            return None
        visited.add(pos)
        op, a, _b, c = sc.stmts[pos]
        if op == "gosub":
            events.append(("scene", a))
            if a in scripts and a not in stack and len(stack) < 12:
                events.extend(walk(scripts, a, stack + (stem,)))
            return pos + 1
        if op == "goto":
            tgt = sc.labels.get(a)
            return tgt if tgt is not None else pos + 1
        if op == "cond":
            nxt = step(pos + 1)
            while nxt is not None:
                nxt = step(nxt)
            tgt = sc.labels.get(c)
            return tgt if tgt is not None else None
        if op == "menu":
            return pos + 1
        if op == "switch":
            opts: list[str] = []
            if menu_i < len(menus):
                opts = menus[menu_i][0]
                menu_i += 1
            arms = [(t, first_scene_from(sc.labels.get(t, -1))) for t in a]
            events.append(("menu", opts, arms))
            for tgt_name in a:
                tgt = sc.labels.get(tgt_name)
                while tgt is not None:
                    tgt = step(tgt)
            return None
        return pos + 1

    pos: int | None = 0
    guard = 0
    while pos is not None and guard < 20000:
        guard += 1
        pos = step(pos)
    return events


# ---------------------------------------------------------------------------
# flat book -> per-file record lists
# ---------------------------------------------------------------------------

def flat_layout() -> dict[str, list[Path]]:
    """Part label -> file list, exactly as extract_unity_aoishiro walked them."""
    import extract_unity_aoishiro as X
    out: dict[str, list[Path]] = {}
    for top in sorted(p for p in AS_ROOT.iterdir() if p.is_dir()):
        label = X.ROUTE_NAMES.get(top.name, top.name)
        out[label] = sorted(top.rglob("*.as"))
    return out


def load_flat() -> tuple[dict, dict[str, list[dict]], list[str], list[str]]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    layout = flat_layout()
    files: dict[str, list[dict]] = {}
    order: list[str] = []
    parts_seen: list[str] = []
    i, recs = 0, d["records"]
    pending: list[Path] = []
    part = ""
    while i < len(recs):
        r = recs[i]
        if r["kind"] == "part":
            part = r["text"]
            parts_seen.append(part)
            pending = list(layout[part])
            i += 1
            continue
        if pending and r["kind"] == "section" and r["text"] == pending[0].stem.replace("_", " "):
            f = pending.pop(0)
            if f.stem in files:
                raise SystemExit(f"duplicate stem {f.stem}")
            bucket: list[dict] = []
            files[f.stem] = bucket
            order.append(f.stem)
            i += 1
            while i < len(recs):
                nxt = recs[i]
                if nxt["kind"] == "part":
                    break
                if (pending and nxt["kind"] == "section"
                        and nxt["text"] == pending[0].stem.replace("_", " ")):
                    break
                bucket.append(nxt)
                i += 1
            continue
        raise SystemExit(f"unexpected record in {part}: {r['kind']} {r['text'][:40]!r}")
    if any(pending for pending in []):
        pass
    return d, files, order, parts_seen


# ---------------------------------------------------------------------------
# structure
# ---------------------------------------------------------------------------

def scene_day(stem: str) -> int:
    m = re.match(r"[a-z](\d)_", stem) or re.match(r"[a-z](\d)", stem)
    return int(m.group(1)) if m else 0


def natkey(stem: str) -> tuple:
    """Natural sort on the scene id: a1_05_00 < a1_05_01 < a1_15_00a < c1_01_00."""
    return tuple((0, int(t)) if t.isdigit() else (1, t)
                 for t in re.split(r"(\d+)", stem))


def is_text(r: dict) -> bool:
    return r["kind"] in emit.TEXT_KINDS


def structure() -> dict:
    scripts = script_files()
    d, files, order, parts_seen = load_flat()
    prose = [s for s in order if any(is_text(r) for r in files[s])]
    prose_set = set(prose)
    walks = {r: [] for r in ROOT_ORDER}
    for r in ROOT_ORDER:
        seen: set[str] = set()
        # stubs (#include / GosubS shims) carry no prose: they only forward to
        # the real scene, which the walk reaches anyway, so they are dropped
        # from the sequences and listed in the appendix index instead.
        for ev in walk(scripts, r):
            if ev[0] == "scene" and ev[1] in prose_set and ev[1] not in seen:
                seen.add(ev[1])
                walks[r].append(ev[1])
    events = {r: walk(scripts, r) for r in ROOT_ORDER}

    trunk = set(walks["a1_root"]) | set(walks["a2_root"])
    aside = set(walks["a2_root_02"]) - trunk
    cside = set(walks["c2_root"]) - trunk - aside

    host: dict[str, str] = {}
    for s in prose:
        if s in trunk:
            host[s] = PART_TRUNK
        elif s in aside:
            host[s] = PART_A
        elif s in cside:
            host[s] = PART_C
        elif s[0] in LETTER_ROUTE:
            host[s] = PART_ROUTE[LETTER_ROUTE[s[0]]]
        else:
            host[s] = PART_EXTRA

    # sequences: part -> ordered scene ids
    seq: dict[str, list[str]] = {}
    seq[PART_TRUNK] = walks["a1_root"] + walks["a2_root"]
    seq[PART_A] = walks["a2_root_02"]
    seq[PART_C] = walks["c2_root"]
    seq[PART_ROUTE["yasumi"]] = walks["a3_root"] + walks["a4_root"] + walks["a5_root"]
    seq[PART_ROUTE["nami"]] = (walks["b3_root"] + walks["b3_root_02"]
                              + walks["b4_root"] + walks["b5_root"])
    seq[PART_ROUTE["migiwa"]] = (walks["c3_root"] + walks["c3_root_02"]
                                + walks["c4_root"] + walks["c5_root"])
    seq[PART_ROUTE["kaya"]] = walks["d3_root"] + walks["d4_root"] + walks["d5_root"]
    seq[PART_ROUTE["kohaku"]] = walks["e3_root"] + walks["e4_root"] + walks["e5_root"]
    seq[PART_ROUTE["ground"]] = ([s for s in walks["b3_root_02"] if s.startswith("f3")]
                                + walks["f4_root"] + walks["f5_root"])
    seq[PART_EXTRA] = [s for s in prose if host[s] == PART_EXTRA]

    callers: dict[str, set[str]] = defaultdict(set)
    for r in ROOT_ORDER:
        for s in walks[r]:
            callers[s].add(r)

    return {
        "scripts": scripts, "flat": d, "files": files, "order": order,
        "parts_seen": parts_seen, "prose": prose, "walks": walks,
        "events": events, "host": host, "seq": seq, "callers": callers,
    }


def build(st: dict) -> tuple[list[dict], dict]:
    files, host, seq, scripts = st["files"], st["host"], st["seq"], st["scripts"]
    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []
    emitted: list[str] = []
    pointers = 0
    forks = 0

    def chars(stem: str) -> int:
        return sum(len(r["text"]) for r in files[stem] if is_text(r))

    def ntext(stem: str) -> int:
        return sum(1 for r in files[stem] if is_text(r))

    def part(pid: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": PART_TITLE[pid]})
        skeleton.append(("part", PART_TITLE[pid], 0))

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def emit_scene(stem: str) -> None:
        records.append({"kind": "section", "speaker": "",
                        "text": stem.replace("_", " ")})
        skeleton.append(("section", stem.replace("_", " "), 0))
        records.extend(files[stem])
        emitted.append(stem)
        skeleton.append(("scene", stem, chars(stem)))

    # menu sections: keyed by the first scene of the first arm we can place
    def menu_sections(root: str) -> dict[str, list[str]]:
        out: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        for ev in st["events"][root]:
            if ev[0] != "menu":
                continue
            opts, arms = ev[1], ev[2]
            arms = [(lab, tgt) for lab, tgt in arms if tgt]
            if len(arms) < 2 or not opts:
                continue
            lines = []
            for k, (lab, tgt) in enumerate(arms):
                opt = opts[k] if k < len(opts) else lab
                lines.append(f"{CIRCLED[k]} {opt} → {tgt}")
            txt = "▸ 分歧点　" + "　".join(lines)
            first = arms[0][1]
            out[first].append((txt, root, ""))
        return {k: [t[0] for t in v] for k, v in out.items()}

    part_menus = {pid: {} for pid in PART_ORDER}
    for pid, roots in (
        (PART_TRUNK, ["a1_root", "a2_root"]),
        (PART_A, ["a2_root_02"]),
        (PART_C, ["c2_root"]),
        (PART_ROUTE["yasumi"], ["a3_root", "a4_root", "a5_root"]),
        (PART_ROUTE["nami"], ["b3_root", "b3_root_02", "b4_root", "b5_root"]),
        (PART_ROUTE["migiwa"], ["c3_root", "c3_root_02", "c4_root", "c5_root"]),
        (PART_ROUTE["kaya"], ["d3_root", "d4_root", "d5_root"]),
        (PART_ROUTE["kohaku"], ["e3_root", "e4_root", "e5_root"]),
        (PART_ROUTE["ground"], ["f4_root", "f5_root"]),
    ):
        for r in roots:
            for k, v in menu_sections(r).items():
                part_menus[pid].setdefault(k, []).extend(v)

    def emit_part(pid: str, intro: str, skip_pos: set[str] | None = None) -> None:
        nonlocal pointers, forks
        part(pid)
        section(intro)
        seen: set[str] = set()
        day = None
        run: list[str] = []

        def flush() -> None:
            nonlocal pointers
            if not run:
                return
            host_part = host[run[0]]
            ids = " → ".join(run[:5])
            if len(run) > 5:
                ids += f" → … 共 {len(run)} 幕 → {run[-1]}"
            section(f"▸ 接{PART_SHORT[host_part]}：{ids}"
                    f"　本线也经过，正文印在该部，此处只标接续")
            pointers += 1
            run.clear()

        for stem in sorted(set(seq.get(pid, [])), key=lambda s: (scene_day(s), natkey(s))):
            if stem in seen or (skip_pos and stem in skip_pos):
                continue
            seen.add(stem)
            h = host.get(stem, PART_EXTRA)
            if h != pid:
                if h == PART_TRUNK:
                    continue           # common part, read before the routes
                if run and host[run[0]] != h:
                    flush()
                run.append(stem)
                continue
            flush()
            d = scene_day(stem)
            if d and d != day:
                section(f"▸ {DAY_CN.get(d, f'第{d}日目')}")
                day = d
            for m in part_menus.get(pid, {}).get(stem, []):
                section(m)
                forks += 1
            emit_scene(stem)
        flush()

    # ---------------- 第一部 共通线 ----------------
    trunk_ids = [s for s in seq[PART_TRUNK] if host.get(s) == PART_TRUNK]
    tr_rec = sum(ntext(s) for s in trunk_ids)
    tr_ch = sum(chars(s) for s in trunk_ids)
    emit_part(
        PART_TRUNK,
        f"共通线：六条路线全部经过的 {len(trunk_ids)} 幕 / {tr_rec} 段 / {tr_ch} 字。"
        "第一日目由 a1_root 串起（a1_* 与 c1_* 两族场景，c1_* 是「在岛上遇见琥珀」的分岔，"
        "其中的旗标 SUF_FL_c1_00 决定第二天走Ａ侧还是Ｃ侧）；第二日目前半由 a2_root 串起，"
        "六条线都读完这一整段，段内自带琥珀分岔的两套变体（a2_01_* 与 c2_01_*），"
        "两套都在这部里印一次。第二日目后半起分线，见第二、三部。",
    )
    section(
        "▸ 分线点（sce_scr.as 第二日目末）：GosubS(a2_root) 之后 IF_FLAG_ON(SUF_FL_c1_00) "
        "为真则进 c2_root（汀・夏夜・琥珀 的第二天后半，第三部），为假则进 a2_root_02"
        "（保美・奈美・グランド 的第二天后半，第二部）。这里的旗标就是第一日目"
        "「是否见到琥珀」的记录，所以第二、三部各只服务三条线。"
    )
    forks += 1

    # ---------------- 第二部 Ａ侧 ----------------
    a_ids = [s for s in seq[PART_A] if host.get(s) == PART_A]
    emit_part(
        PART_A,
        f"第二日目后半・Ａ侧共用段：保美・奈美・グランド 三线共用的 {len(a_ids)} 幕 / "
        f"{sum(ntext(s) for s in a_ids)} 段 / {sum(chars(s) for s in a_ids)} 字。"
        "本段在 a2_root_02 里同时承担分线任务：SCENE08 的两个选项分别 FLAG_ON(SUF_YASUMI_ROOT) "
        "与 FLAG_ON(SUF_NAMI_ROOT)，从那里开始保美线与奈美线分开，"
        "奈美线还要走 b2_* 插叙再回到 a2_16（脚本里 Goto(L_a22_SCENE16_CUT00)）。"
        "グランド线在本段只是路过，它的第三日目要到第五部 b3_root_02 里才岔出。",
    )

    # ---------------- 第三部 Ｃ侧 ----------------
    c_ids = [s for s in seq[PART_C] if host.get(s) == PART_C]
    emit_part(
        PART_C,
        f"第二日目后半・Ｃ侧共用段：汀・夏夜・琥珀 三线共用的 {len(c_ids)} 幕 / "
        f"{sum(ntext(s) for s in c_ids)} 段 / {sum(chars(s) for s in c_ids)} 字。"
        "c2_root 里先走 c2_09～c2_18 的汀线主线，再按旗标插 e2_*（琥珀）与 d2_*（夏夜）"
        "两族插叙；三条线的第三日目分岔见第六、七、八部。"
        "本段还会用 _cpy 空壳回调 a2_08_01 / a2_17_00 / a2_22_00 / b2_09_00 / b2_11_03 "
        "这几幕Ａ侧场景——它们是六线共用的，正文印在第二部。",
    )

    # ---------------- 第四～九部 六条线 ----------------
    for r in ROUTES:
        pid = PART_ROUTE[r]
        own = [s for s in seq[pid] if host.get(s) == pid]
        excl = [s for s in own if len(st["callers"].get(s, ())) <= 1]
        shared_in = [s for s in own if len(st["callers"].get(s, ())) >= 2]
        intro = (
            f"{ROUTE_CN[r]}：本线 {len(seq[pid])} 幕中正文印在这里的 {len(own)} 幕 / "
            f"{sum(ntext(s) for s in own)} 段 / {sum(chars(s) for s in own)} 字"
            f"（本线独占 {len(excl)} 幕 + 与其它线共用但按场景 id 归入本线的 {len(shared_in)} 幕）。"
        )
        if r == "ground":
            intro += ("グランド线没有自己的第三日目脚本：它的第三日目 f3_* 8 幕写在 b3_root_02 里"
                      "（第五部 b3_root_02 的 SCENE24 分岔：FLAG_OFF(SUF_NAMI_ROOT) + "
                      "FLAG_ON(SUF_GROUND_ROOT)），所以本部从 f3_01_00 起接 f4_root、f5_root。")
        elif r in ("nami", "migiwa"):
            intro += ("本线第三日目里穿插着 a3_* 共用场景（a3_01_00～a3_26_00 一族，五条线都经过），"
                      "正文印在第四部，这里以「▸ 接第四部」标出接续。")
        else:
            intro += "与其它线共用的场景只印一次，读到「▸ 接」请翻到所指的部按序读，读完回到本处继续。"
        emit_part(pid, intro)

    # ---------------- 第十部 结局一览 ----------------
    part(PART_END)
    ends = sorted(s for s in st["files"] if s.startswith("w_end_"))
    end_lines = []
    for e in ends:
        tgts = [ev[1] for ev in walk(scripts, e) if ev[0] == "scene"]
        # the flat book already holds this file's banner as a section record;
        # reuse it verbatim instead of re-parsing the comment
        title = "　".join(r["text"] for r in st["files"][e] if r["kind"] == "section")
        tgt = tgts[0] if tgts else "（无 GosubS）"
        route = ROUTE_CN.get(LETTER_ROUTE.get(tgt[:1], ""), "")
        end_lines.append({"scene": e, "title": title, "target": tgt, "route": route})
    section(
        f"结局一览：{len(ends)} 个 w_end_NN 脚本本身只有 #include / GosubS / End，"
        "没有独立正文——每个结局是把某一幕的 START_PAC～ENDING_PAC 片段重播一遍"
        "（w_end_01 的注释原话：「現状,START_PAC～ENDING_PACになっている」），"
        "所以正文都在前九部里，这里只列「结局名 → 引用的幕」与归属路线，不算字数。"
        "其中 w_end_49 只被 main_scr → test_scr 调用（调试入口），仍照录。"
    )
    for e in end_lines:
        section(f"{e['scene'].replace('_', ' ')}　{e['title']}　→ 引用 {e['target']}（{e['route']}）")

    # ---------------- 第十一部 附录 ----------------
    part(PART_EXTRA)
    ext_ids = [s for s in seq[PART_EXTRA] if host.get(s) == PART_EXTRA]
    section(
        f"非主线文本 {len(ext_ids)} 幕 / {sum(ntext(s) for s in ext_ids)} 段 / "
        f"{sum(chars(s) for s in ext_ids)} 字：封印解除 6 幕（seal_scr 在 L_GAME_END 里调用，"
        "六线通关后按旗标一部一部解锁）与おまけ剧本 2 幕（g_omake_*，没有任何脚本引用，"
        "推测从鉴赏模式进入）。它们不属于任何一条路线，原样保留。"
    )
    for stem in ext_ids:
        emit_scene(stem)
    # stub index: every file that carries no prose (no-prose #include/GosubS shims)
    stubs: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for s in st["order"]:
        if any(is_text(r) for r in files[s]) or s.startswith("w_end_"):
            continue
        titles = [r["text"] for r in files[s] if r["kind"] == "section"]
        group = scripts[s].path.parent.name if s in scripts else "?"
        stubs[group].append((s, titles))
    section(
        "▸ 空壳与受控变体脚本（正文 0 段）：这些文件只含 #include 与一行 GosubS，"
        "用来给同一幕挂不同路线的前置（_org＝原版、_cpy＝他线复用、_bnk＝背景替换、"
        "_w_scr＝结局复播）。它们的逐文件小标题在这里合并成索引行，正文记录本来就是 0 条，"
        "字数不变；文件自带的横幅注释（若有）随名字一起保留。"
    )
    for top in sorted(stubs):
        names = stubs[top]
        section(f"▸ {top}（{len(names)} 个空壳）：" + "、".join(
            f"{s}（{'／'.join(t)}）" if t else s for s, t in names))

    stats = {
        "part_scenes": {pid: [s for s in seq.get(pid, []) if host.get(s) == pid]
                        for pid in PART_ORDER},
        "emitted": emitted,
        "skeleton": skeleton,
        "pointers": pointers,
        "forks": forks,
        "endings": end_lines,
        "stubs": {k: v for k, v in stubs.items()},
        "records": records,
    }
    return records, stats


def verify(records: list[dict], st: dict, stats: dict) -> dict:
    flat = st["flat"]
    body = [r for r in records if is_text(r)]
    new_st = emit.stats(body)
    old_chars = flat["stats"]["chars"]
    got = Counter(r["text"] for r in body)
    want = Counter(r["text"] for r in flat["records"] if is_text(r))
    report = {
        "flat_records": flat["stats"]["records"],
        "flat_chars": old_chars,
        "tree_records": new_st["records"],
        "tree_chars": new_st["chars"],
        "char_delta": new_st["chars"] - old_chars,
        "prose_multiset_equal": got == want,
        "missing": [t for t in (want - got)][:5],
        "extra": [t for t in (got - want)][:5],
        "scenes_emitted": len(stats["emitted"]),
        "scenes_duplicated": [k for k, n in Counter(stats["emitted"]).items() if n > 1],
        "prose_files_total": len(st["prose"]),
        "prose_files_not_emitted": sorted(set(st["prose"]) - set(stats["emitted"])),
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
        "pointers": stats["pointers"],
        "forks": stats["forks"],
    }
    # --- heading audit: every original `section` is either re-emitted verbatim
    # or folded into an index line (stub file names / ending table), never lost.
    orig = [r["text"] for r in flat["records"] if r["kind"] == "section"]
    new = Counter(r["text"] for r in records if r["kind"] == "section")
    folded: list[str] = []
    kept = 0
    for t in orig:
        if new.get(t):
            new[t] -= 1
            kept += 1
        else:
            folded.append(t)
    allsec = "\n".join(r["text"] for r in records if r["kind"] == "section")
    stems = set(st["order"])
    unaccounted = []
    for t in folded:
        s = t.strip().replace(" ", "_")
        if s not in allsec and t not in allsec:
            unaccounted.append(t)
    report["sections_original"] = len(orig)
    report["sections_verbatim"] = kept
    report["sections_folded"] = len(folded)
    report["sections_folded_unaccounted"] = unaccounted[:10]
    report["stub_files"] = sum(len(v) for v in stats["stubs"].values())
    return report


def main() -> int:
    st = structure()
    records, stats = build(st)
    rep = verify(records, st, stats)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   "
          f"差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条 "
          f"（分歧点 {rep['forks']} / 接续 {rep['pointers']}）")
    for pid in PART_ORDER:
        v = stats["part_scenes"].get(pid, [])
        n = sum(1 for r in sum((st["files"][s] for s in v), []) if is_text(r))
        c = sum(len(r["text"]) for r in sum((st["files"][s] for s in v), []) if is_text(r))
        print(f"  {pid:<10} {len(v):>3} 幕 {n:>6} 段 {c:>7} 字")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    print("重复幕:", rep["scenes_duplicated"] or "无")
    print("漏印幕:", rep["prose_files_not_emitted"] or "无")
    if not rep["prose_multiset_equal"]:
        for t in rep["missing"]:
            print("  少:", repr(t[:60]))
        for t in rep["extra"]:
            print("  多:", repr(t[:60]))
    if "--dump" in sys.argv:
        for kind, text, ch in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "scene":
                print(f"    {text:<20} {ch:>6}字")
            else:
                print(f"  -- {text[:110]}")
    if "--write" in sys.argv:
        out = emit.write_book(
            root="077-Aoishiro-tree",
            records=records,
            file="StreamingAssets/SCRIPT/AS_zh_cn/AS/**/*.as",
            codec="utf-8",
            engine="unity-as",
            tag="熟肉",
            title="AOISHIRO HD（树状合订本）",
            note=(
                "由 077-Aoishiro.json 原样重排：正文零增删（多重集逐条一致，字数差 0），"
                "只加 part/section。结构依据 AS_zh_cn/AS 的调用图与旗标：sce_scr.as 五日流程、"
                "SUF_*_ROOT 六线分派（旗标只在 a2_root_02 / c2_root / b3_root_02 / c3_root 设定）、"
                "a1_root/a2_root 两条共通线、以及每个场景由哪些 *_root 调用。"
                "两条以上路线共用的场景只印一次，另一条线用「▸ 接第X部」标接续。"
            ),
        )
        print("->", out)
    if "--struct" in sys.argv:
        payload = {
            "slug": "struct_aoishiro",
            "root": "077-Aoishiro",
            "engine": "unity-as (Agnes-style .as)",
            "source": str(AS_ROOT),
            "method": (
                "解析 AS_zh_cn/AS 下 1247 个 .as 的 GosubS / Goto / 标签 / IF_FLAG / WIN_SELECT+SWITCH，"
                "以 sce_scr.as 为入口做深度优先走查（子程序调用就地展开）；场景＝一个含 MES 文本块的文件，"
                "其归属由「哪些 *_root 走到它」决定，再按 scene id 的字母（a=保美 b=奈美 c=汀 d=夏夜 e=琥珀 f=グランド）"
                "界定第三日目以后的归属。"
            ),
            "route_rule": {
                "entry": "sce_scr.as",
                "day2_split": {
                    "code": "GosubS(a2_root) → IF_FLAG_ON(SUF_FL_c1_00)L_C2_ROOT → a2_root_02 / c2_root",
                    "reading": "第一日目见到琥珀(SUF_FL_c1_00) → 第二天后半走Ｃ侧(汀・夏夜・琥珀)；未见 → Ａ侧(保美・奈美・グランド)",
                },
                "route_flags_set_at": {
                    "a2_root_02": ["SUF_YASUMI_ROOT", "SUF_NAMI_ROOT"],
                    "c2_root": ["SUF_MIGIWA_ROOT", "SUF_KAYA_ROOT", "SUF_KOHAKU_ROOT"],
                    "b3_root_02": ["SUF_GROUND_ROOT", "SUF_NAMI_ROOT"],
                    "c3_root": ["SUF_NAMI_ROOT"],
                },
                "day3_dispatch": "sce_scr L_03_DAY：GROUND→(无入口)/KOHAKU→e3_root/KAYA→d3_root/MIGIWA→c3_root/NAMI→b3_root/YASUMI→a3_root（无旗标则落到 a3_root）",
                "cross_jumps": {
                    "c3_root→b3_root_02": "sce_scr L_C3_ROOT 内 IF_FLAG_ON(SUF_NAMI_ROOT)L_B3_ROOT_02",
                    "b3_root_02→f3": "SCENE24 分岔 FLAG_OFF(SUF_NAMI_ROOT)+FLAG_ON(SUF_GROUND_ROOT) 后走 f3_01_00…f3_06_02",
                },
            },
            "counts": {
                "scripts": len(st["scripts"]),
                "book_files": len(st["order"]),
                "prose_files": len(st["prose"]),
                "parts": rep["parts"],
                "sections": rep["sections"],
                "divergence_sections": rep["forks"],
                "cross_part_pointers": rep["pointers"],
                "by_part": {pid: {"scenes": len(stats["part_scenes"][pid])} for pid in PART_ORDER},
            },
            "scenes": [
                {
                    "scene": s,
                    "day": scene_day(s),
                    "host": st["host"].get(s, PART_EXTRA),
                    "callers": sorted(st["callers"].get(s, [])),
                    "records": sum(1 for r in st["files"][s] if is_text(r)),
                    "chars": sum(len(r["text"]) for r in st["files"][s] if is_text(r)),
                    "titles": [r["text"] for r in st["files"][s]
                               if r["kind"] == "section"],
                }
                for s in st["order"] if any(is_text(r) for r in st["files"][s])
            ],
            "stub_files": {k: v for k, v in stats["stubs"].items()},
            "endings": stats["endings"],
            "verification": {
                "flat_records": rep["flat_records"],
                "flat_chars": rep["flat_chars"],
                "tree_records": rep["tree_records"],
                "tree_chars": rep["tree_chars"],
                "char_delta": rep["char_delta"],
                "prose_multiset_equal": rep["prose_multiset_equal"],
                "scenes_emitted_once": not rep["scenes_duplicated"],
                "prose_files_not_emitted": rep["prose_files_not_emitted"],
            },
            "doubts": [
                "SUF_FL_c1_00 与「第二天走Ａ侧还是Ｃ侧」是等价关系（sce_scr 直接用它分派），"
                "但它在第一日目由哪一幕置起，脚本里没有一行注释说明；本树按「见琥珀」理解。",
                "b3_root_02 归部：它既是奈美线第三日目后半，又能在汀线中途跳进来"
                "（c3_root 里 FLAG_ON(SUF_NAMI_ROOT) + sce_scr 的 L_B3_ROOT_02），还是グランド线的第三日目；"
                "本树按场景 id 的 b 字母归第五部，f3_* 归第九部，汀线只留接续标。",
                "a3_01_00 / a3_04_00 / a3_11_00 等 a3_* 场景被五条线共同调用，"
                "按 id 字母归第四部（保美线），其余四线只标接续——这是口径选择，脚本没有明示「谁的家」。",
                "c3_root 里 FLAG_ON(SUF_NAMI_ROOT) 之后再走 b3_root_02，"
                "第四日目分派时 MIGIWA 优先于 NAMI（sce_scr 的判定顺序），"
                "所以那条路径仍算汀线；若原作设计的是「转线」，则汀线的第四日目该从 b4_root 起，未验证。",
                "第二天后半的 a2_08_01 / a2_17_00 / a2_22_00 / b2_09_00 / b2_11_03 被Ｃ侧用 _cpy 空壳回调，"
                "按「首个走到它的 root 在Ａ侧」归第二部，第三部只留一行说明。",
                "w_end_01～56 只含 #include / GosubS / End，没有正文；"
                "它们与哪一幕的 START_PAC～ENDING_PAC 对应，脚本里只写了注释"
                "（如「現状,START_PAC～ENDING_PACになっている」），未逐条核对。",
                "g_omake_1/2 没有任何脚本引用（g_etc 目录），推测从鉴赏模式进入，未验证。",
                "seal_b1/d1/d2/e1/f1/f2 由 seal_scr 在 L_GAME_END 调用，通关后逐部解锁，"
                "属于「封印解除」追加内容，不算任何一条线。",
                "原抽取器只走 AS 下的目录、跳过 AS 根目录的 24 个 *_root.as 与 sce_scr/main_scr 等流程脚本；"
                "本次核对：那些文件里 MES 文本块为 0，没有漏正文（但它们的菜单选项文字从未进过书）。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("->", STRUCT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
