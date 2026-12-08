#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Walk 月姬 as a scene graph and emit one linear book per route.

Graph semantics proven from the script
---------------------------------------
    *fNNN    slot NNN: `gosub *sNNN` (scene NNN) then, if it has a menu,
             `select` options whose targets are other slots
    *skipNNN menu belonging to slot NNN (the `select` lives here)
    *sNNN    the prose of scene NNN

So picking an option whose target is `fMMM` means "control transfers to slot
MMM". A route is a traversal of that graph. Scenes met on more than one route
are emitted once and referenced afterwards, which is what makes the result read
like the game's own skip mode instead of repeating the shared prologue.

The traversal starts at slot 20 — the first slot that offers a menu.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nscripter as NS  # noqa: E402
import nscripter_route as R  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
SCRIPT = Path(r"F:\Galgame\_extract\059-Tsukihime\月姬 v1.6\0.txt")
START = 20


def num(label: str) -> int:
    m = re.search(r"(\d+)", label)
    return int(m.group(1)) if m else -1


class Book:
    def __init__(self) -> None:
        self.bodies = dict(R.split_slots(NS.decode_nsc(SCRIPT.read_bytes())))
        self.trace = R.read(SCRIPT, [])[1]
        # trace options are plain strings; keep slots that own a menu
        self.options_by_slot: dict[int, list[str]] = {
            num(t["slot"]): t["options"] for t in self.trace
        }
        self.menus = self.options_by_slot
        # route name -> the scene label its Far Side branch should take
        self.forks: dict[str, str] = {}
        # scene label -> route that already printed it (shared across routes)
        self.published: dict[str, str] = {}
        # slot -> option substring, taken verbatim from route_picks
        self.exact_picks: dict[int, str] = {}
        self.current_route = ""

    def scene(self, n: int) -> list[dict]:
        return [r for r in NS.parse_script(self.bodies.get(f"s{n}", "")) if r.get("text")]

    def trailing_goto(self, slot: int) -> str:
        """The `goto` a menu executes once its options are handled."""
        for lab in (f"skip{slot}", f"f{slot}"):
            body = self.bodies.get(lab, "")
            gotos = re.findall(r"^\s*goto\s+\*([A-Za-z0-9_]+)", body, re.M)
            if gotos:
                return gotos[-1]
        return ""

    def target_label(self, slot: int, option_text: str) -> str:
        """Exact `*fMMM` label an option jumps to.

        A target can carry a suffix (`*f46b` is the Far Side branch of slot 46),
        so the label must be kept verbatim: reducing it to a number would send
        the walk back to an already-visited scene.
        """
        for lab in (f"skip{slot}", f"f{slot}"):
            body = self.bodies.get(lab, "")
            for m in re.finditer(r'"([^"]{1,160})"\s*,\s*\*([A-Za-z0-9_]+)', body):
                label = NS.strip_inline(m.group(1)).strip("\u3000 ")
                if label == option_text or label.strip() == option_text.strip():
                    return m.group(2)
        return ""

    def is_fork(self, label: str) -> bool:
        body = self.bodies.get(label, "")
        return "%" in body and "goto" in body and not re.search(r"gosub\s+\*s", body)

    def resolve_fork(self, label: str) -> str:
        """Pick the branch a conditional slot should take for this route."""
        import re as _re

        body = self.bodies.get(label, "")
        if "%" not in body or "goto" not in body:
            return ""
        jumps = _re.findall(r"goto\s+\*([A-Za-z0-9_]+)", body)
        want = self.forks.get(self._route_name, "")
        for j in jumps:
            if j == want:
                return j
        # fall back to the last unconditional jump (the "else" branch)
        m = _re.findall(r"^\s*goto\s+\*([A-Za-z0-9_]+)", body, _re.M)
        return m[-1] if m else ""

    def target_of(self, slot: int, option_text: str) -> int:
        return num(self.target_label(slot, option_text))

    def slot_menu(self, n: int) -> list[dict]:
        return self.options_by_slot.get(n, [])

    def walk(self, picks: list[str], label: str) -> tuple[list[dict], dict]:
        """Traverse from START, choosing from `picks` at each menu."""
        out: list[dict] = []
        trace: list[dict] = []
        visited: set[str] = set()
        order: list[str] = []
        self._route_name = label
        self.current_route = label
        cur_label = f"f{START}"
        pick = 0
        while True:
            n = num(cur_label)
            if cur_label in visited:
                out.append({"kind": "section", "text": f"※ 场景 {n} 已在上文出现，剧情同上（快进）"})
                break
            visited.add(cur_label)
            order.append(cur_label)
            # a scene another route already printed is referenced, not repeated
            repeat_of = ""
            if cur_label in self.published and self.published[cur_label] != self.current_route:
                repeat_of = self.published[cur_label]
            else:
                self.published[cur_label] = self.current_route
            # a fork slot carries only conditionals; resolve it before playing
            if self.is_fork(cur_label):
                nxt = self.resolve_fork(cur_label)
                if nxt:
                    cur_label = nxt
                    continue
                break
            if repeat_of:
                out.append(
                    {
                        "kind": "section",
                        "text": (
                            f"※ 场景 {n} 与《{repeat_of}》线完全相同，此处快进略过"
                        ),
                    }
                )
            else:
                scene_recs = self.scene(n)
                for r in scene_recs:
                    r["scene"] = cur_label
                out.extend(scene_recs)
            opts = self.slot_menu(n)
            if not opts:
                # A slot without a menu usually ends with its own `goto`
                # (`skip48` -> `f204` reaches the Far Side). Follow that first;
                # only fall back to numeric order when there is none.
                jump = self.trailing_goto(n)
                # A rejoin (`f21` -> `f23`) only skips ahead when it moves
                # forward; a jump backwards is part of the menu loop, so the
                # numeric successor is the real next scene there.
                if jump and num(jump) > n:
                    cur_label = jump
                    continue
                nxt = n + 1
                limit = n + 40
                while nxt <= limit and not self.bodies.get(f"f{nxt}", "").strip():
                    nxt += 1
                if nxt > limit or f"f{nxt}" not in self.bodies:
                    break
                cur_label = f"f{nxt}"
                continue
            # Consume the walkthrough out of order: a guide step names a menu
            # that may come later, so search the remaining picks for any match
            # instead of pairing them positionally.
            chosen = None
            want = None
            hit_idx = -1
            # exact mode: this slot has a declared option, use it or fail loudly
            declared = self.exact_picks.get(n)
            if self.exact_picks and declared is None:
                # this menu belongs to another route; keep walking without
                # recording a decision, but follow its branch target so the
                # traversal stays on the main line
                jump = self.trailing_goto(n) or ""
                cand_opts = self.slot_menu(n)
                tgt = ""
                if cand_opts:
                    tgt = self.target_label(n, cand_opts[0])
                if tgt:
                    cur_label = tgt if tgt.startswith("f") else f"f{tgt}"
                    continue
                if jump and num(jump) > n:
                    cur_label = jump
                    continue
                break
            if declared is not None:
                cand = next((o for o in opts if R.matches(o, declared)), None)
                if cand is None:
                    chosen = None
                    want = f"MISSING:{declared}"
                else:
                    chosen, want = cand, declared
            for j in range(pick, len(picks)):
                if chosen is not None:
                    break
                cand = next((o for o in opts if R.matches(o, picks[j])), None)
                if cand is not None:
                    chosen, want, hit_idx = cand, picks[j], j
                    break
            hit = chosen is not None and not (want or "").startswith("MISSING:")
            if chosen is None:
                want = picks[pick] if pick < len(picks) else None
                chosen = opts[0]
            else:
                pick = hit_idx + 1
            trace.append({"slot": n, "options": opts, "picked": chosen, "matched": hit})
            out.append(
                {
                    "kind": "choice",
                    "speaker": "",
                    "text": chosen,
                    "options": opts,
                    "alt": [o for o in opts if o != chosen],
                }
            )
            picked_opt = next((o for o in opts if o == chosen), chosen)
            tgt_label = self.target_label(n, picked_opt)
            # A conditional slot routes by heroine points:
            #   `if %hisui_regard>%akiha_regard ... goto *f49` etc.
            # The caller states which branch it wants, so resolve it here.
            if tgt_label and self.forks and tgt_label in self.bodies:
                chosen_fork = self.resolve_fork(tgt_label)
                if chosen_fork:
                    tgt_label = chosen_fork
            if not tgt_label:
                # no usable branch: rejoin the line via the slot's own `goto`
                tgt_label = self.trailing_goto(n)
                if not tgt_label:
                    break
            # A slot may rejoin the main line right after its menu:
            #   select ... *f118, *f119
            #   goto *f116a          <- the scene that continues the story
            # Following the `goto` when present keeps the traversal on the
            # route instead of drifting into numeric order.
            cur_label = tgt_label if tgt_label.startswith("f") else f"f{tgt_label}"
        return out, {"scenes": order, "trace": trace}
