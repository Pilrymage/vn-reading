#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""077-Aoishiro: read-only probe of the .as script flow (no book written).

The Chinese script tree under ``AS_zh_cn/AS`` is plain text and carries the
whole routing in ``*_root.as`` / ``sce_scr.as``:

    sce_scr.as         entry: 5 days, route dispatch by SUF_*_ROOT flags
    <letter><day>_root  one chapter: GosubS(scene) in reading order + menus
    <dir>/<scene>.as   the scenes themselves (may GosubS sub-scenes)

This probe parses that control flow and prints, for review:

  * where every route flag (SUF_YASUMI_ROOT …) is set,
  * each root's ordered scene list (control-flow walk, fall-through first),
  * the scene files no root reaches (dead / variant-only),
  * the ending files w_end_NN and which script calls them.

``python build_aoishiro_probe.py`` prints the report; nothing is written.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

AS_ROOT = Path(
    r"F:\Galgame\_extract\077-Aoishiro\AOISHIRO HD"
    r"\AOISHIRO_HD_REMASTER_Data\StreamingAssets\SCRIPT\AS_zh_cn\AS"
)

ROUTES = ("yasumi", "nami", "migiwa", "kaya", "kohaku", "ground")
ROUTE_FLAG = {f"SUF_{r.upper()}_ROOT": r for r in ROUTES}

GOSUB = re.compile(r"^GosubS\s*\(\s*([A-Za-z0-9_]+)\s*\)")
GOTO = re.compile(r"^Goto\s*\(\s*([A-Za-z0-9_]+)\s*\)")
LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:")
COND = re.compile(r"^(IF_[A-Z_]+|if_[A-Za-z_]+)\s*\(([^)]*)\)\s*([A-Za-z0-9_]+)\s*$")
FLAGSET = re.compile(r"^(FLAG_ON|FLAG_OFF|SYS_FLAG_ON|SYS_FLAG_OFF)\s*\(\s*([A-Za-z0-9_]+)\s*\)")
MENU = re.compile(r"^WIN_SELECT\w*\s*\(\s*\)\s*\{")
SWITCH = re.compile(r"^SWITCH\s*\(\s*\)\s*\{")


def strip_comment(line: str) -> str:
    """Drop a trailing `//` comment; a line that starts with `//` becomes empty."""
    i = line.find("//")
    if i >= 0:
        line = line[:i]
    return line.strip()


class Script:
    """One .as file parsed into (labels, statements)."""

    def __init__(self, path: Path):
        self.path = path
        self.stem = path.stem
        self.dir = path.parent.name
        self.labels: dict[str, int] = {}
        self.stmts: list[tuple] = []          # (op, arg, op2, arg2) tuples
        self.scenes: list[str] = []            # GosubS targets, file order
        self.menus: list[list[str]] = []
        self._parse()

    def _parse(self) -> None:
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i]
            line = strip_comment(raw)
            i += 1
            if not line:
                continue
            m = LABEL.match(line)
            if m and not line.startswith(("IF_", "if_", "Gosub", "Goto", "FLAG", "SYS")):
                self.labels[m.group(1)] = len(self.stmts)
                continue
            m = GOSUB.match(line)
            if m:
                self.stmts.append(("gosub", m.group(1), "", ""))
                self.scenes.append(m.group(1))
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
                self.menus.append(opts)
                continue
            m = SWITCH.match(line)
            if m:
                tgt: list[str] = []
                while i < len(lines):
                    t = strip_comment(lines[i])
                    i += 1
                    if t == "}":
                        break
                    tgt.extend(t.split())
                self.stmts.append(("switch", tgt, "", ""))
                continue
            # everything else (SET_*, FREE_ALL, EXEC…) is not control flow
        # if a file has no explicit End, fall through to the end


class Graph:
    def __init__(self, scripts: dict[str, Script]):
        self.scripts = scripts

    def walk(self, stem: str, memo_root: str = "") -> list[str]:
        """Scene ids called by `stem`, depth-first in program order."""
        seen_files: set[str] = set()
        out: list[str] = []

        def visit(name: str) -> None:
            sc = self.scripts.get(name)
            if sc is None or name in seen_files and not name == stem:
                return
            seen_files.add(name)
            for scene in self.order(stem=name):
                pass
            out.extend(_ordered_calls(name))

        def _ordered_calls(name: str) -> list[str]:
            sc = self.scripts[name]
            return list(sc.scenes)

        visit(stem)
        return out


def ordered_walk(scripts: dict[str, Script], stem: str, depth: int = 0,
                 stack: tuple[str, ...] = ()) -> list[str]:
    """Depth-first walk of one script, following labels/gotos, and recursing
    into every GosubS target.  Order: program order, fall-through first."""
    sc = scripts[stem]
    visited: set[int] = set()
    out: list[str] = []
    i = 0
    n = len(sc.stmts)

    def step(pos: int) -> int | None:
        if pos < 0 or pos >= n or pos in visited:
            return None
        visited.add(pos)
        op, a, b, c = sc.stmts[pos]
        if op == "gosub":
            out.append(a)
            if a in scripts and a not in stack and len(stack) < 8:
                out.extend(ordered_walk(scripts, a, depth + 1, stack + (a,)))
            return pos + 1
        if op == "goto":
            tgt = sc.labels.get(a)
            return tgt if tgt is not None else pos + 1
        if op == "cond":
            # fall-through first, then the labelled arm
            nxt = step(pos + 1)
            if nxt is not None:
                while nxt is not None:
                    nxt = step(nxt)
            tgt = sc.labels.get(c)
            return tgt if tgt is not None else None
        if op in ("flag_on", "flag_off", "sys_flag_on", "sys_flag_off"):
            return pos + 1
        if op == "menu":
            return pos + 1
        if op == "switch":
            # each option arm is a label; walk them left to right, sharing
            # the visited set so a shared continuation is only read once
            for tgt_name in a:
                tgt = sc.labels.get(tgt_name)
                while tgt is not None:
                    tgt = step(tgt)
            return None
        return pos + 1

    pos: int | None = 0
    guard = 0
    while pos is not None and guard < 10_000:
        guard += 1
        pos = step(pos)
    return out


def load() -> tuple[dict[str, Script], dict[str, list[Path]]]:
    files = sorted(AS_ROOT.rglob("*.as"))
    scripts = {f.stem: Script(f) for f in files}
    by_dir: dict[str, list[Path]] = defaultdict(list)
    for f in files:
        by_dir[f.parent.name if f.parent != AS_ROOT else "."].append(f)
    return scripts, by_dir


def main() -> int:
    scripts, by_dir = load()
    print(f"files: {len(scripts)}  dirs: {len(by_dir)}")
    for d in sorted(by_dir):
        print(f"  {d:<14} {len(by_dir[d]):>4}")

    print("\n=== route flags: where each SUF_*_ROOT is set ===")
    for stem, sc in sorted(scripts.items()):
        for op, a, _b, _c in sc.stmts:
            if op == "flag_on" and a in ROUTE_FLAG:
                print(f"  {ROUTE_FLAG[a]:<8} {op:<10} in {stem}")

    print("\n=== scene calls per root script (program order, with recursion) ===")
    roots = sorted(s for s in scripts if s.endswith("_root") or s in ("sce_scr", "seal_scr",
                                                                       "main_scr", "test_scr"))
    reached: set[str] = set()
    for stem in roots:
        seq = ordered_walk(scripts, stem)
        flat = []
        for s in seq:
            if s not in flat:
                flat.append(s)
        reached.update(flat)
        print(f"\n  [{stem}] {len(seq)} calls, {len(flat)} unique")
        print("     " + " → ".join(flat))

    print("\n=== called but missing as a file ===")
    missing = sorted(s for s in reached if s not in scripts)
    print("  " + (", ".join(missing) if missing else "none"))

    print("\n=== scene files never called from any root ===")
    unused = sorted(s for s in scripts
                    if s not in reached and not s.endswith("_root") and s != "sce_scr")
    print(f"  {len(unused)}: " + ", ".join(unused))

    print("\n=== ending files: who calls w_end_NN ===")
    callers: dict[str, list[str]] = defaultdict(list)
    for stem, sc in scripts.items():
        for tgt in set(sc.scenes):
            callers[tgt].append(stem)
    ends = sorted(s for s in scripts if s.startswith("w_end_"))
    for e in ends:
        print(f"  {e:<12} <- {', '.join(sorted(callers.get(e, []))) or 'UNREACHED'}")

    print("\n=== menu count per root ===")
    for stem in roots:
        print(f"  {stem:<14} menus={len(scripts[stem].menus)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
