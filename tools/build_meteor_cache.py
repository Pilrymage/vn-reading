#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""One-shot reader for the 126 `.ast` blocks inside the 035 patch exe.

F: is slow enough that re-reading the 406 MB exe on every experiment costs
minutes, so this reads it once and writes a compact cache to %TEMP%.  Entry
boundaries come from the `[n]={` markers (C-speed regex) instead of a
per-byte brace counter: an entry never nests another `[n]=`, verified by the
record count matching `extract_advhd.parse_ast` block for block.

Cache shape: {"blocks": [[title, [entry, ...]], ...]} where entry is
  {"k": "rec"|"menu", "scene": "0517", "lang": "0517_00141",
   "kind": "speech"|"narration", "speaker": "...", "text": "...",
   "opts": ["..."], "prompt": "..."}
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

EXE = Path(
    r"F:\Galgame\_extract\035-Meteor World Actor\流星·世界演绎者"
    r"\流星·世界演绎者V1.01.exe"
)
CACHE = Path(os.environ.get("TEMP", ".")) / "mwa_ast_cache.json"
AST_START = re.compile(rb"ast = \{\r\n")
ENTRY = re.compile(r"\[(\d+)\]=\{")
LANG = re.compile(r'lang="([0-9]{4})_([0-9]+)"')
SAVETITLE = re.compile(r'\{"savetitle",text="([^"]*)"\}')
AST_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


def main() -> int:
    data = EXE.read_bytes()
    print(f"read {len(data)} bytes")
    starts = [m.start() for m in AST_START.finditer(data)]
    starts.append(len(data))
    print(f"blocks {len(starts) - 1}")

    blocks = []
    for k in range(len(starts) - 1):
        region = data[starts[k]:starts[k + 1]].decode("utf-8", "replace")
        m = re.search(r"\btext=\{", region)
        if not m:
            blocks.append(["", []])
            continue
        title = SAVETITLE.search(region)
        title = title.group(1) if title else ""
        body = region[m.end():]
        pos = [e.start() for e in ENTRY.finditer(body)]
        entries = []
        for a, b in zip(pos, pos[1:] + [len(body)]):
            ent = body[a:b]
            sel = re.findall(r'\{"select",([^\n]*)', ent)
            if sel:
                opts, prompt = [], ""
                for s in sel:
                    mo = re.search(r'ja="([^"]*)"', s)
                    if mo:
                        opts.append(mo.group(1))
                    mp = re.search(r'mw="([^"]*)"', s)
                    if mp:
                        prompt = mp.group(1)
                if opts:
                    entries.append({"k": "menu", "opts": opts, "prompt": prompt})
                continue
            nm = re.search(r'name=\{[^}]*?name="([^"]*)"', ent)
            if nm:
                speaker = nm.group(1)
            else:
                nm = re.search(r'name=\{[^}]*?ja="([^"]*)"', ent)
                speaker = nm.group(1) if nm else ""
            sm = re.search(r"\r?\n(?:ja|zh|cn)=\{", ent)
            lines = []
            if sm:
                # brace-match the sub-block: `crc ="deadbeef"` / `path=":bg/"`
                # sit outside it and must not be mistaken for a page
                k = sm.end()
                depth = 1
                while k < len(ent) and depth:
                    ch = ent[k]
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                    k += 1
                for am in AST_STRING.finditer(ent[sm.end():k - 1]):
                    val = am.group(1)
                    if val and not re.fullmatch(r"[a-z0-9_]+", val):
                        lines.append(val)
            text = "".join(lines).strip()
            if not text:
                continue
            lm = LANG.search(ent)
            entries.append(
                {
                    "k": "rec",
                    "scene": lm.group(1) if lm else "",
                    "lang": f"{lm.group(1)}_{lm.group(2)}" if lm else "",
                    "kind": "speech" if speaker else "narration",
                    "speaker": speaker,
                    "text": text,
                }
            )
        blocks.append([title, entries])
        print(f"  block {k:>3} {title:<10} entries={len(entries)}")
    CACHE.write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
    print(f"cache -> {CACHE}  {CACHE.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
