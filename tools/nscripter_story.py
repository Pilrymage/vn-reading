#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild a linear reading order for NScripter scripts that separate menus.

`月姬` (Chinese patch) packs three layers into one file:

    *f20   scene slot: `gosub *s20` (play scene 20), then `select ... *f21 / *f22`
    *s20   the scene's prose
    *skip20  the "already seen — skip?" helper

The text order the reader wants is the *story* order: scene 20, its choice, then
whichever branch the guide says to take. This module builds that order:

  1. parse every `*NNN` block and classify it as scene / menu / helper
  2. emit scenes in numeric order, attaching each scene's menu choices to it
  3. record the branch targets so a walkthrough can pick one path
"""
from __future__ import annotations

import re
from pathlib import Path

import engine_nscripter as NS

LABEL = re.compile(r"^\*([A-Za-z0-9_]+)\s*$")


def split_blocks(text: str) -> list[dict]:
    blocks: list[dict] = []
    cur = None
    for line in text.splitlines():
        m = LABEL.match(line.strip())
        if m:
            if cur:
                blocks.append(cur)
            cur = {"label": m.group(1), "lines": []}
        elif cur is not None:
            cur["lines"].append(line)
    if cur:
        blocks.append(cur)
    return blocks


def classify(blk: dict) -> str:
    label = blk["label"]
    body = "\n".join(blk["lines"])
    if label.startswith("skip"):
        return "helper"
    if re.search(r"^\s*select\b", body, re.M):
        return "menu"
    quotes = sum(1 for l in blk["lines"] if "「" in l or "」" in l)
    prose = sum(1 for l in blk["lines"] if len(l.strip()) > 20)
    if quotes >= 3 or prose >= 5:
        return "scene"
    return "helper"


def scene_number(label: str) -> int:
    m = re.search(r"(\d+)", label)
    return int(m.group(1)) if m else 999999


def menu_of(blk: dict) -> list[dict]:
    """Extract the choices a menu block offers, with their branch targets."""
    out: list[dict] = []
    body = "\n".join(blk["lines"])
    for m in re.finditer(r'"([^"]{1,120})"\s*,\s*\*([A-Za-z0-9_]+)', body):
        text = NS.strip_inline(m.group(1)).strip("\u3000 ")
        target = m.group(2)
        if not text or text in NS.UI_LINES:
            continue
        if text.startswith("１、跳过") or text.startswith("２、不跳过"):
            continue
        out.append({"text": text, "target": target})
    return out


def build(text: str) -> list[dict]:
    blocks = split_blocks(text)
    by_label = {b["label"]: b for b in blocks}
    scenes = [b for b in blocks if classify(b) == "scene"]
    menus = [b for b in blocks if classify(b) == "menu"]

    # a menu is attached to the scene whose gosub it follows
    scene_menu: dict[str, list[dict]] = {}
    for blk in blocks:
        body = "\n".join(blk["lines"])
        calls = re.findall(r"gosub\s+\*([A-Za-z0-9_]+)", body)
        if not calls:
            continue
        # the last gosub before the select is the scene this menu belongs to
        opts = menu_of(blk)
        if not opts:
            continue
        scene_menu.setdefault(calls[-1], []).extend(opts)

    records: list[dict] = []
    emitted: set[str] = set()
    for blk in sorted(scenes, key=lambda b: (scene_number(b["label"]), b["label"])):
        records.extend(NS.parse_script("\n".join(blk["lines"])))
        for opt in scene_menu.get(blk["label"], []):
            key = opt["text"] + "|" + opt["target"]
            if key in emitted:
                continue
            emitted.add(key)
            records.append(
                {
                    "kind": "choice",
                    "speaker": "",
                    "text": opt["text"],
                    "target": opt["target"],
                }
            )
            # a menu is emitted once, at its first occurrence
    return records


def read(path: Path) -> list[dict]:
    return build(NS.drop_broken(NS.decode_nsc(path.read_bytes())))


if __name__ == "__main__":
    import collections
    import sys

    recs = read(Path(sys.argv[1]))
    print(len(recs), dict(collections.Counter(r["kind"] for r in recs)))
    for r in recs[:16]:
        extra = f' -> {r["target"]}' if r.get("target") else ""
        print(f'{r["kind"]:<8} {r["text"][:56]!r}{extra}')
