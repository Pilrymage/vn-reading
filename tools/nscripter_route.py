#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Turn a branching NScripter script into one linear walkthrough route.

`月姬` separates each scene slot (`*fNNN`) from its prose (`*sNNN`) and from the
branch it belongs to, and the slots are NOT reachable as a graph — they are a
numbered list. So a real path walk cannot be driven from `goto` alone.

What the script *does* offer is a stable reading order (slot number) plus the
options at each slot. A walkthrough therefore means: keep the option the guide
says to take, and drop the options it does not. The result reads as one route
while still showing the decision the player made at each point.
"""
from __future__ import annotations

import re
from pathlib import Path

import engine_nscripter as NS


def split_slots(text: str) -> list[tuple[str, str]]:
    """Split into (label, body) preserving file order."""
    out: list[tuple[str, list[str]]] = []
    cur: list[str] | None = None
    for line in text.splitlines():
        m = re.match(r"^\*([A-Za-z0-9_]+)\s*$", line.strip())
        if m:
            cur = []
            out.append((m.group(1), cur))
        elif cur is not None:
            cur.append(line)
    return [(k, "\n".join(v)) for k, v in out]


# the gallery's chapter jump menu uses bare numbers: `（１０７）`
CHAPTER_JUMP = re.compile(r"^[（(][０-９0-9]+[）)]$|^次$|^戻$|^プロローグ|^エピローグ|．[０-９0-9]+日目")
# a bare confirm dialog: ("１、是。","２、否。") carries no story branching
CONFIRM_ONLY = re.compile(r"^[１２12]、\s*(?:是|否)。?$")


def slot_choices(body: str) -> list[dict]:
    """Story options only: a bare chapter number is the gallery, not a choice."""
    out: list[dict] = []
    for m in re.finditer(r'"([^"]{1,160})"\s*,\s*\*([A-Za-z0-9_]+)', body):
        label = NS.strip_inline(m.group(1)).strip("\u3000 ")
        if not label or label in NS.UI_LINES or NS.UI_SKIP_PAT.match(label):
            continue
        if CHAPTER_JUMP.match(label) or CONFIRM_ONLY.match(label):
            continue
        out.append({"text": label, "target": m.group(2)})
    return out


def slot_scene(body: str) -> str | None:
    calls = re.findall(r"^\s*gosub\s+\*([A-Za-z0-9_]+)", body, re.M)
    return calls[-1] if calls else None


def normalise(text: str) -> str:
    """Strip the numbering so a walkthrough string can match loosely."""
    return re.sub(r"^[０-９0-9]+、\s*", "", text).strip()


PARTICLE = re.compile(r"(?:跟|向|和|与|对)")


def _core(text: str) -> str:
    """Drop numbering and the summoning particle so 「跟秋叶打招呼」 and
    「向秋叶打招呼」 compare equal — the patch is not consistent about them."""
    return PARTICLE.sub("", normalise(text)).strip()


def matches(option: str, want: str) -> bool:
    a, b = normalise(option), normalise(want)
    if not b:
        return False
    if a.startswith(b) or b.startswith(a) or b in a:
        return True
    ca, cb = _core(option), _core(want)
    if not cb:
        return False
    return ca.startswith(cb) or cb.startswith(ca) or cb in ca


def build_route(text: str, picks: list[str]) -> tuple[list[dict], list[dict]]:
    slots = split_slots(text)
    bodies = dict(slots)
    order = [k for k, _ in slots]
    trace: list[dict] = []
    records: list[dict] = []
    pick = 0
    emitted_scenes: set[str] = set()

    def scene_key(label: str) -> int:
        m = re.search(r"(\d+)", label)
        return int(m.group(1)) if m else 0

    # Reading order: slot number. A slot emits its scene, then its chosen option.
    for label in sorted(order, key=scene_key):
        body = bodies[label]
        opts = slot_choices(body)
        scene = slot_scene(body)
        if not scene:
            # a menu lives in `*skipNN`; its scene is the matching `*sNN`
            m = re.search(r"(\d+)", label)
            if m:
                for cand in ("s" + m.group(1), "f" + m.group(1)):
                    if cand in bodies:
                        scene = R_scene_of(bodies[cand]) or cand
                        break
        if scene and scene in bodies and scene not in emitted_scenes:
            emitted_scenes.add(scene)
            records.extend(NS.parse_script(bodies[scene]))
        if not opts:
            continue
        want = picks[pick] if pick < len(picks) else None
        pick += 1
        chosen = next((o for o in opts if want and matches(o["text"], want)), None)
        hit = chosen is not None
        if chosen is None:
            chosen = opts[0]
        trace.append(
            {
                "slot": label,
                "options": [o["text"] for o in opts],
                "picked": chosen["text"],
                "wanted": want or "",
                "matched": hit,
            }
        )
        records.append(
            {
                "kind": "choice",
                "speaker": "",
                "text": chosen["text"],
                "options": [o["text"] for o in opts],
                "slot": label,
            }
        )
    return records, trace


def R_scene_of(body: str) -> str | None:
    return slot_scene(body)


def read(path: Path, picks: list[str]) -> tuple[list[dict], list[dict]]:
    return build_route(NS.decode_nsc(path.read_bytes()), picks)
