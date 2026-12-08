#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""021-Chaos;Head: read the Ren'Py `.rpyc` scenes with speakers and labels.

The flat book `021-Chaos;Head.json` has 39,798 `narration` and exactly 5
`speech` records: the earlier pass kept every `Say` node but dropped `who`, so
a Chinese dialogue novel reads as one long monologue.  This module re-walks the
same AST with the same pickling stub and keeps, per `Say` node:

    who    the character *variable* the script greets (`n`, `taku`, `sena` …)
    what   the line

and per `Label` node its name, so the chapter/side-story/bad-end layout can be
rebuilt from the script instead of guessed.  `who` is mapped to a display name
through the script's own `define x = Character("…")` statements; unmapped
variables stay as-is (no invention).

Usage:
    python build_chaoshead_source.py            # census: labels, characters, counts
    python build_chaoshead_source.py --json     # dump the ordered scene stream
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_renpy_ast as R  # noqa: E402

ROOT = "021-Chaos;Head"
EXTRACT = Path(r"F:\Galgame\_extract\021-Chaos;Head")
SCRIPT_DIR = EXTRACT / "game" / "script"
RECORD = TOOLS.parent / "data" / "nitro_records" / f"{ROOT}.json"


def scene_files() -> list[Path]:
    return sorted(SCRIPT_DIR.glob("sce_*.rpyc"), key=lambda p: int(p.stem.split("_")[1]))


def walk_ordered(node, out: list[dict], depth: int = 0) -> None:
    """Document-order walk that also reports Label and Define nodes.

    `engine_renpy_ast.walk` collects dialogue only.  Labels matter here because
    they are the only in-script chapter boundaries, and `Define` carries the
    `Character("…")` display names.
    """
    if depth > 60 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            walk_ordered(item, out, depth + 1)
        return
    if isinstance(node, dict):
        for item in node.values():
            walk_ordered(item, out, depth + 1)
        return
    if not isinstance(node, R.Stub):
        return
    cls = type(node).__name__
    what = getattr(node, "what", None)
    who = getattr(node, "who", None)
    if isinstance(what, str) and what.strip():
        menu = getattr(node, "items", None)
        out.append(
            {
                "node": cls,
                "kind": "speech" if isinstance(who, str) and who.strip() else "narration",
                "speaker": who.strip() if isinstance(who, str) else "",
                "text": what.strip(),
                "menu": bool(menu),
            }
        )
    if cls == "Label":
        name = getattr(node, "name", None)
        if isinstance(name, str):
            out.append({"node": "Label", "kind": "label", "label": name})
    if cls in ("Define", "Default"):
        var = getattr(node, "varname", None) or getattr(node, "name", None)
        val = getattr(node, "code", None) or getattr(node, "value", None)
        out.append(
            {
                "node": cls,
                "kind": cls.lower(),
                "var": var if isinstance(var, str) else "",
                "src": (val.source if isinstance(getattr(val, "source", None), str) else "")
                if val is not None
                else "",
                "obj": val,
            }
        )
    for key, val in list(node.__dict__.items()):
        if key in ("what", "who"):
            continue
        if isinstance(val, (R.Stub, list, tuple)):
            walk_ordered(val, out, depth + 1)


def character_names(stream: list[dict]) -> dict[str, str]:
    """`define taku = Character("拓巳")` -> {"taku": "拓巳"}.

    The display name is the first literal argument of `Character(...)`.  When
    the script builds a character differently (e.g. `Character(_("…"))`) the
    literal is still the first string in the source line; anything else is left
    unmapped rather than guessed.
    """
    import re

    out: dict[str, str] = {}
    pat = re.compile(r'Character\(\s*(?:name\s*=\s*)?["\']([^"\']+)["\']')
    for rec in stream:
        if rec.get("kind") != "define" or not rec.get("var"):
            continue
        m = pat.search(rec.get("src") or "")
        if m:
            out[rec["var"]] = m.group(1)
    return out


def build_stream() -> tuple[list[dict], dict[str, str]]:
    stream: list[dict] = []
    for path in scene_files():
        ast = R.load_ast(path)
        if ast is None:
            continue
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        stream.append({"node": "File", "kind": "file", "file": path.name})
        walk_ordered(body, stream)
    return stream, character_names(stream)


def census() -> None:
    stream, names = build_stream()
    kinds = Counter(r["kind"] for r in stream)
    say = [r for r in stream if r["kind"] in ("speech", "narration")]
    who = Counter(r["speaker"] for r in say)
    labels = [r["label"] for r in stream if r["kind"] == "label"]
    print(f"files      {kinds['file']}")
    print(f"say nodes  {len(say)}  ({sum(len(r['text']) for r in say)} 字)")
    print(f"with who   {sum(1 for r in say if r['speaker'])}")
    print(f"labels     {len(labels)} unique {len(set(labels))}")
    print(f"characters {len(names)}")
    print("--- who ---")
    for k, v in who.most_common(60):
        print(f"  {v:>6}  {k!r:<16} -> {names.get(k, '')!r}")
    print("--- first labels ---")
    print(labels[:40])
    print("--- last labels ---")
    print(labels[-40:])


if __name__ == "__main__":
    if "--json" in sys.argv:
        stream, names = build_stream()
        say = [r for r in stream if r["kind"] in ("speech", "narration")]
        print(json.dumps({"names": names, "stream": say}, ensure_ascii=False, indent=1)[:4000])
    else:
        census()
