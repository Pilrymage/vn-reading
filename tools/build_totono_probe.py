#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""029-Totono (君と彼女と彼女の恋。, N2System) — probe the script graph.

The flat book is `extract_nitronpa.py` output: one `part` per `.nss` in archive
order, then that file's `<PRE>` prose.  Before any re-ordering can be trusted,
the *code* has to be read: which file starts the game, what writes `$GameName`,
and how the second/third playthrough is gated.

Modes
-----
  ls                 every entry, size, prose-record count, code hits
  head <stem> [n]    first n source lines of one script
  flow <stem>        the routing statements of one script, in order
  grep <regex>       every line of every script matching the regex
  entry              follow `$GameName` from the archive's entry point
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_npa as N  # noqa: E402
import extract_nitronpa as EN  # noqa: E402

NPA = Path(r"F:\Galgame\_extract\029-Totono\nss.npa")
RECORD = TOOLS.parent / "data" / "nitro_records" / "029-Totono.json"

ASSIGN = re.compile(r'\$(\w+)\s*=\s*"([^"]*)"')
CALL = re.compile(r'(\w+)\s*\(\s*"([^"]*\.nss)"')
SCENE_WORD = re.compile(r'(\w+)\s*\(\s*"([a-c]\d{4}[a-z0-9_]*)"')


def load() -> list[tuple[str, str, bytes]]:
    raw, h, entries = N.open_npa(NPA)
    out = []
    for e in entries:
        if not e.is_file:
            continue
        blob = N.read_entry(raw, h, e)
        if h.encrypted:
            blob = EN.decrypt_totono(blob, h, e)
        if h.compressed:
            import zlib

            try:
                blob = zlib.decompress(blob)
            except zlib.error:
                continue
        elif h.encrypted:
            blob = blob[: e.osize]
        out.append((e.name, Path(e.name).stem, blob))
    return out


_CACHE: list[tuple[str, str, str]] | None = None


def docs() -> list[tuple[str, str, str]]:
    """(name, stem, decoded text) for every entry, decoded once."""
    global _CACHE
    if _CACHE is None:
        blobs = load()
        codec = EN.detect_codec([b for _n, _s, b in blobs])
        _CACHE = [(n, s, EN.decode_nss(b, codec)) for n, s, b in blobs]
    return _CACHE


def prose_count(text: str) -> int:
    return len(EN.parse_nss(text, "cp932"))


def mode_ls() -> None:
    rows = docs()
    print(f"entries={len(rows)}")
    with_prose = 0
    for name, stem, text in rows:
        n = prose_count(text)
        assigns = ASSIGN.findall(text)
        calls = CALL.findall(text)
        with_prose += 1 if n else 0
        print(f"{stem:<16} bytes={len(text):>7} prose={n:>5} assign={len(assigns):>3} call={len(calls):>3}")
    print(f"with prose: {with_prose}/{len(rows)}")


def mode_head(stem: str, n: int = 80) -> None:
    for _name, s, text in docs():
        if s == stem:
            lines = text.splitlines()
            print(f"## {stem}  lines={len(lines)}")
            for i, line in enumerate(lines[:n], 1):
                print(f"{i:4d}| {line}")
            return
    print("not found")


def mode_flow(stem: str) -> None:
    for _name, s, text in docs():
        if s == stem:
            for i, line in enumerate(text.splitlines(), 1):
                t = line.strip()
                if not t or t.startswith("//") or t.startswith("<"):
                    continue
                if re.search(r'\$GameName|CallScene|CallScript|\bselect\b|SetChoice|^\s*if\b|else', t):
                    print(f"{i:4d}| {t}")
            return
    print("not found")


def mode_grep(pat: str) -> None:
    rx = re.compile(pat)
    for _name, stem, text in docs():
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                print(f"{stem:<16} {i:4d}| {line.strip()[:160]}")


def mode_entry() -> None:
    """Which script is booted first, and what the `$GameName` chain walks."""
    for _name, stem, text in docs():
        if re.search(r'\$GameName\s*=', text):
            n = len(ASSIGN.findall(text))
            print(f"{stem:<16} assigns={n}")
    print()
    for _name, stem, text in docs():
        for m in SCENE_WORD.finditer(text):
            pass
    for _name, stem, text in docs():
        if "GameName" in text and "a0001" in text:
            print(f"## {stem} mentions a0001")


PRE_COMMENT = re.compile(r'^//前ファイル\s+"([^"]*)"')
NEXT_COMMENT = re.compile(r'^//次ファイル\s+"([^"]*)"')


def links() -> dict[str, dict[str, list[str]]]:
    """{stem: {"pre": [...], "next": [...]}} out of the editor's own banner."""
    out: dict[str, dict[str, list[str]]] = {}
    for _name, stem, text in docs():
        rec = {"pre": [], "next": []}
        for line in text.splitlines():
            t = line.strip()
            m = PRE_COMMENT.match(t)
            if m:
                rec["pre"].append(Path(m.group(1)).stem)
                continue
            m = NEXT_COMMENT.match(t)
            if m:
                rec["next"].append(Path(m.group(1)).stem)
        out[stem] = rec
    return out


def mode_graph() -> None:
    L = links()
    prose = {s for _n, s, t in docs() if prose_count(t)}
    stems = [s for _n, s, _t in docs()]
    print(f"{'stem':<12} prose  pre                              next")
    for s in stems:
        r = L[s]
        print(f"{s:<12} {'Y' if s in prose else '.':<5}  {','.join(r['pre']) or '-':<32} {','.join(r['next']) or '-'}")
    nxt = {t for r in L.values() for t in r["next"]}
    entry = [s for s in stems if s not in nxt and s in prose]
    print("\nentry (no predecessor):", entry)
    missing = {t for r in L.values() for t in r["next"]} - set(stems)
    print("dangling next targets:", sorted(missing))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "ls"
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    if mode == "ls":
        mode_ls()
    elif mode == "head":
        mode_head(arg, int(sys.argv[3]) if len(sys.argv) > 3 else 80)
    elif mode == "flow":
        mode_flow(arg)
    elif mode == "grep":
        mode_grep(arg)
    elif mode == "graph":
        mode_graph()
    elif mode == "entry":
        mode_entry()
    else:
        print(__doc__)
