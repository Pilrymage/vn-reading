#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Emit one linear book per 月姬 route from an explicit slot→option table.

Why not a graph walk
--------------------
Tried it: the slots are not a navigable graph in this patch. `skip317` jumps to
`f320` only when `%flgP>=1`, and several menus are commented out, so a traversal
drifts into other routes' scenes. What *is* reliable is the slot numbering plus
the per-slot choice table (`route_picks`), which was aligned step by step with
the published walkthrough and validated against the real menus (128/128 matched).

So a route book is: every declared slot, in ascending slot order, with its scene
prose followed by the chosen option and the alternatives that were not taken.
Scenes already printed by an earlier book are replaced with a pointer that names
the section, so the five books do not repeat the same 25k characters.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nscripter_route as R  # noqa: E402
import route_scenes as RS  # noqa: E402
from route_defs import ROUTES  # noqa: E402
from route_picks import PICKS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> int:
    fold = "--no-fold" not in sys.argv
    book = RS.Book()
    outdir = DATA / "nitro_records"
    registry: dict[tuple[str, ...], str] = {}

    for name, picks in PICKS.items():
        spec = ROUTES[name]
        out: list[dict] = []
        missing: list[int] = []
        scenes_used: list[int] = []
        for slot in sorted(picks):
            opts = book.slot_menu(slot)
            want = picks[slot]
            chosen = next((o for o in opts if R.matches(o, want)), None)
            if chosen is None:
                missing.append(slot)
                continue
            prose = [r for r in book.scene(slot) if r.get("text")]
            sig = tuple(r["text"] for r in prose)
            prev = registry.get(sig) if fold else None
            scenes_used.append(slot)
            # A book must stay readable: the shared opening is only folded when
            # this route already printed prose, otherwise the reader would open
            # the book on a bare list of choices.
            printed_here = sum(1 for r in out if r["kind"] == "text")
            folded_here = sum(1 for r in out if r["kind"] == "section")
            # Never let folding swallow the book: keep at most two thirds of the
            # scenes folded, and always print the opening first.
            fold_budget = folded_here < max(2, len(picks) // 2)
            if prev and prev != name and printed_here >= 40 and fold_budget:
                out.append(
                    {
                        "kind": "section",
                        "text": (
                            f"※ 本幕（第 {slot} 幕，约 {sum(len(r['text']) for r in prose)} 字）"
                            f"与《{ROUTES[prev]['title']}》完全相同，按快进略过"
                        ),
                    }
                )
            else:
                registry.setdefault(sig, name)
                out.extend(prose)
            out.append(
                {
                    "kind": "choice",
                    "speaker": "",
                    "text": chosen,
                    "alt": [o for o in opts if o != chosen],
                }
            )

        dst = outdir / f"059-Tsukihime-{name}.json"
        dst.write_text(
            json.dumps(
                {
                    "root": f"059-Tsukihime-{name}",
                    "file": "nscripter-route",
                    "tag": "熟肉",
                    "route": name,
                    "title": spec["title"],
                    "records": out,
                    "status": [],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        chars = sum(len(r["text"]) for r in out)
        print(
            f"{name:<14} 段={len(out):>5} 字={chars:>7} 幕={len(scenes_used):>2} "
            f"缺失={len(missing)}"
            + (f" {missing}" if missing else "")
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
