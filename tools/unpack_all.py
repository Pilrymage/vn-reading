#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Unpack every downloaded archive, resumable and quiet.

Extraction is separated from parsing because unpacking is IO-bound and slow
while parsing is fast; a killed unpack must not force a re-parse of everything.
Existing non-empty target directories are skipped.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
EXTRACT = Path("F:/Galgame/_extract")


def seven_zip() -> str:
    found = shutil.which("7z") or shutil.which("7za")
    if not found:
        raise SystemExit("7z not found")
    return found


def slug(text: str, limit: int = 48) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:limit].strip(" .") or "untitled"


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    report = json.loads((DATA / "download_report.json").read_text(encoding="utf-8"))
    done = {r["row"]: r for r in report if r["state"] in ("ok", "skip")}
    skip_existing = "--force" not in sys.argv
    ok = skipped = failed = 0
    for item in plan:
        row = item["row"]
        if row not in done:
            continue
        dest = EXTRACT / f"{row:03d}-{slug(item['title_en'])}"
        if skip_existing and dest.exists() and any(p.is_file() for p in dest.rglob("*")):
            skipped += 1
            continue
        archive = Path(done[row]["path"])
        if not archive.exists():
            print(f"row{row:>6} archive missing", flush=True)
            failed += 1
            continue
        dest.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [seven_zip(), "x", str(archive), f"-o{dest}", "-y"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            print(f"row{row:>6} FAILED {item['title_en'][:26]} {(proc.stderr or '')[-80:]}", flush=True)
            failed += 1
            continue
        n = sum(1 for p in dest.rglob("*") if p.is_file())
        print(f"row{row:>6} ok {n:>4} files  {item['title_en'][:26]}", flush=True)
        ok += 1
    print(f"\nunpacked={ok} skipped={skipped} failed={failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
