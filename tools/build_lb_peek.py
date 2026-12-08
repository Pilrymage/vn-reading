#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Print the body text of chosen 078-LB scenes (read-only).

Usage: python build_lb_peek.py 4444 3800 2500 [--n 20]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_lb_graph as G  # noqa: E402
import build_lb_tree as T  # noqa: E402


def main() -> int:
    n = 20
    args = sys.argv[1:]
    if "--n" in args:
        i = args.index("--n")
        n = int(args[i + 1])
        del args[i:i + 2]
    bodies = T.scene_bodies()
    for s in args:
        idx = int(s)
        body = bodies[idx]
        import json
        # reuse the extractor's own record builder, then print
        from engine_reallive import ScenarioParser, decode_with
        out = []
        for raw in ScenarioParser(body).parse():
            t = decode_with(raw, "cp932").strip().strip('"')
            if not t:
                continue
            t = T.clean(t)
            if not t:
                continue
            m = T.SPEAKER.match(t)
            if m and m.group(2).strip():
                out.append(f"{m.group(1)}「{m.group(2).strip()}」")
            else:
                out.append((t.replace("「", "").replace("」", "") if m else t).strip())
        print(f"===== scene {idx}  {len(out)} records =====")
        for line in out[:n]:
            print("  " + line)
        if len(out) > n * 2:
            print(f"  ... {len(out) - 2 * n} more ...")
            for line in out[-n:]:
                print("  " + line)
        elif len(out) > n:
            for line in out[n:]:
                print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
