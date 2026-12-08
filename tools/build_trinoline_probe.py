#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe pass 2: Trinoline `.sc` graph + per-group cast, structure evidence only."""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_paz import PazArchive, load_keys  # noqa: E402

ROOT = Path(r"F:\Galgame\_extract\088-Trinoline")
ARCHIVE = ROOT / "scr.paz"


def scene_key(name: str):
    m = re.search(r"([A-Z]+)(\d+)", name)
    return (m.group(1), int(m.group(2)), len(name)) if m else (name, 0, 0)


def main() -> int:
    key = load_keys()["Trinoline (en steam)"]["scr"]
    arc = PazArchive(ARCHIVE, key)
    ent = [e for e in arc.entries if e.name.lower().endswith(".sc")]
    ent.sort(key=lambda e: scene_key(e.name))

    scripts: dict[str, str] = {}
    for e in ent:
        scripts[e.name] = arc.read(e).decode("utf-8", "replace")

    print(f"{len(ent)} .sc entries")
    print("\n== files with no .message (flow-only) ==")
    for name in scripts:
        if ".message" not in scripts[name]:
            print("  ", name)

    print("\n== chain graph roots (never chained to) ==")
    targets = set()
    for name, txt in scripts.items():
        for m in re.finditer(r"^\.chain\s+(\S+)", txt, re.M):
            targets.add(m.group(1).lower())
    for name in sorted(scripts, key=scene_key):
        if name.lower() not in targets:
            print("  ", name, "| messages:", scripts[name].count(".message"))

    print("\n== references to A50/B50/C50 anywhere ==")
    for name, txt in scripts.items():
        for tok in ("A50", "B50", "C50", "a50", "b50", "c50"):
            if tok in txt:
                print("  ", name, "->", [ln.strip() for ln in txt.splitlines() if tok in ln][:4])

    print("\n== the 13-label dispatcher ==")
    for name, txt in scripts.items():
        if txt.count(".label") >= 10:
            print(f"--- {name} ({len(txt)} chars) ---")
            print(txt[:2000])

    print("\n== per-group cast ==")
    groups: dict[str, Counter] = defaultdict(Counter)
    for name, txt in scripts.items():
        g = scene_key(name)[0]
        for ln in txt.splitlines():
            if ln.startswith(".message"):
                f = ln.split("\t", 4)
                if len(f) >= 5:
                    nm = f[3].strip().lstrip("@#")
                    groups[g][nm or "(narration)"] += 1
    for g in sorted(groups):
        print(f"  {g}: ", groups[g].most_common(8))

    print("\n== .setGlobal flags ==")
    flags = Counter()
    for name, txt in scripts.items():
        for m in re.finditer(r"^\.setGlobal\s+(\S+)\s*(\S*)", txt, re.M):
            flags[(m.group(1), m.group(2))] += 1
    for k, v in flags.most_common(40):
        print("  ", k, v)

    print("\n== .movie (OP/ED boundary) ==")
    for name in sorted(scripts, key=scene_key):
        for ln in scripts[name].splitlines():
            if ln.startswith(".movie"):
                print(f"  {name}: {ln.strip()}")

    print("\n== first lines of key scripts ==")
    for name in ("A00.sc", "B00.sc", "C01.sc", "K00.sc", "K50.sc", "K55_PRE.sc",
                 "K60.sc", "K61.sc", "K16.sc"):
        if name not in scripts:
            print("  missing", name)
            continue
        body = [ln for ln in scripts[name].splitlines() if ln.startswith(".message")][:6]
        print(f"--- {name}")
        for ln in body:
            f = ln.split("\t", 4)
            print("     ", (f[3] if len(f) > 3 else ""), "|", (f[4][:90] if len(f) > 4 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
