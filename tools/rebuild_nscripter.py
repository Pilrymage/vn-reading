#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Re-extract every NScripter book with the current parser.

`engine_nscripter` gained three fixes that change existing output (bracket and
comment speakers, `@`/`/` line-break marks, per-line mojibake scoring), so the
record files must be rebuilt rather than patched. Route and tree books are left
alone on purpose: they are assembled by their own builders from scene bodies,
and those builders call `parse_script` directly, so re-running the builders is
the correct way to refresh them.

Speaker/source metadata is preserved from the existing file so that a rebuilt
book keeps the same `kind` of attribution the original run had chosen.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"
ROOT = Path("F:/Galgame/_extract")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402
import engine_nscripter as NS  # noqa: E402
import nscripter_story as STORY_BUILDER  # noqa: E402

# `月姬` needs the slot-aware builder: the patch packs scene prose, its menu and
# an "already seen" helper into separate `*fNNN` / `*sNNN` / `*skipNNN` blocks,
# so a linear walk loses every choice. Going through `nscripter_story` keeps the
# 254 options attached to the scenes they belong to.
STORY = {"059-Tsukihime"}

# route/tree variants are built by nscripter_route / nscripter_story, not here
SKIP = ("-tree", "-arcueid", "-ciel", "-akiha", "-hisui", "-kohaku")


def best_script(root: Path) -> Path | None:
    """The script carrying the most prose.

    `月姬` ships `0.txt` (a plain GBK text with a CP932 tail) instead of
    `nscript.dat`, and `narcissu` uses `00.txt`; all three names are the same
    thing to `decode_nsc()`, so pick by size rather than by name.
    """
    names = {"nscript.dat", "nscript.txt", "0.txt", "00.txt"}
    best, best_len = None, -1
    for p in root.rglob("*"):
        if not p.is_file() or p.name.lower() not in names:
            continue
        n = p.stat().st_size
        if n > best_len:
            best, best_len = p, n
    return best


def main() -> int:
    todo = []
    for rec_file in sorted(RECORDS.glob("*.json")):
        if any(tag in rec_file.stem for tag in SKIP):
            continue
        d = json.loads(rec_file.read_text(encoding="utf-8"))
        if not str(d.get("file", "")).startswith("nscripter"):
            continue
        todo.append((rec_file, d))

    for rec_file, d in todo:
        root_name = d["root"]
        base = ROOT / root_name
        if not base.exists():
            # the folder may be named by row+slug, which can differ in case
            cands = [p for p in ROOT.iterdir() if p.is_dir() and p.name.split("-")[0] == root_name.split("-")[0]]
            if not cands:
                print(f"! {root_name}: 目录不存在")
                continue
            base = cands[0]
        script = best_script(base)
        if not script:
            print(f"! {root_name}: 未找到 nscript.dat")
            continue
        recs = STORY_BUILDER.read(script) if root_name in STORY else NS.read(script)
        if not recs:
            print(f"! {root_name}: 解析出 0 段")
            continue
        emit.write_book(
            root=root_name,
            records=recs,
            file="nscripter",
            codec=d.get("codec", ""),
            engine="nscripter",
            tag=d.get("tag"),
            note=f"重建自 {script.relative_to(base)}",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
