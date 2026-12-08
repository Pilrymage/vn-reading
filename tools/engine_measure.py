#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Detect the real engine of downloaded archives by reading their file lists.

A publisher guess is only a hypothesis; the archive itself is evidence. 7z -l
needs no extraction, so this can run over appoll archives cheaply and settle
the grouping with certainty.

Signatures checked (first match wins):
    nscript.dat / nscript.txt        NScripter
    script.pak / SCRIPT.PK2          Nitro+
    *.xp3                            KiriKiri
    data.xp3 / patch.xp3             KiriKiri (same thing, named later)
    seen.txt + *.dat                 RealLive / Key-style
    *.arc / *.pak generic            unknown-container
    *.iso / *.mdf / *.bin + *.cue    disc image (needs mount)
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
ROOT = Path("F:/Galgame")


def seven_zip() -> str:
    for name in ("7z", "7za", "7z.exe"):
        from shutil import which

        found = which(name)
        if found:
            return found
    raise SystemExit("7z not found")


def list_archive(path: Path) -> list[str]:
    """Return the file names inside an archive without extracting it."""
    proc = subprocess.run(
        [seven_zip(), "l", "-ba", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return []
    names = []
    for line in proc.stdout.splitlines():
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 4:
            names.append(parts[-1])
    return names


def detect(names: list[str]) -> tuple[str, str]:
    low = [n.lower() for n in names]
    joined = "\n".join(low)

    def has(*patterns: str) -> bool:
        return any(re.search(p, joined, re.M) for p in patterns)

    if has(r"nscript\.(dat|txt)$"):
        return "nscripter", "nscript.dat present"
    if has(r"script\.(pak|pk2)$", r"[\\/]script\.pak$"):
        return "nitroplus", "script.pak / SCRIPT.PK2 present"
    if has(r"\.xp3$"):
        xp3 = [n for n in low if n.endswith(".xp3")]
        return "kirikiri", f"{len(xp3)} xp3 archive(s)"
    if has(r"\.(cdi|ccd|img)$"):
        return "disc-image", "CDI/CCD/IMG disc image"
    if has(r"\.arc$") and has(r"\.dat$"):
        return "reallive", "arc + dat (RealLive)"
    if has(r"seen\.txt$"):
        return "reallive", "seen.txt (RealLive)"
    if has(r"\.(iso|mdf|nrg)$") or (has(r"\.bin$") and has(r"\.cue$")):
        return "disc-image", "ISO/MDF/BIN+CUE"
    # NScripter titles often ship only the exe plus .nsa archives
    if has(r"\.nsa$"):
        return "nscripter", ".nsa archive"
    if has(r"\.pak$"):
        return "unknown-pak", "generic .pak"
    return "unknown", "no known signature"


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    report = json.loads((DATA / "download_report.json").read_text(encoding="utf-8")) if (DATA / "download_report.json").exists() else []
    by_row = {r["row"]: r for r in report}
    rows = []
    for item in plan:
        row = item["row"]
        info = by_row.get(row) or {}
        path = Path(info.get("path", "")) if info.get("path") else None
        if not path or not path.exists():
            rows.append({**{
                "row": row, "title": item["title_en"], "tag": item.get("tag"),
                "gib": round((item.get("bytes") or 0) / 1024**3, 2),
                "folder": item.get("folder"),
            }, "engine": "not-downloaded", "evidence": ""})
            continue
        names = list_archive(path)
        eng, why = detect(names)
        rows.append(
            {
                "row": row,
                "title": item["title_en"],
                "tag": item.get("tag"),
                "gib": round((item.get("bytes") or 0) / 1024**3, 2),
                "folder": item.get("folder"),
                "engine": eng,
                "evidence": why,
                "files": len(names),
                "archive": path.name,
            }
        )
        print(f"row{row:>6} {eng:<14} {item['title_en'][:24]:<24} {why}")

    print("\n=== 实测引擎分布（已下载） ===")
    by_eng: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_eng[r["engine"]].append(r)
    for eng, items in sorted(by_eng.items(), key=lambda kv: -len(kv[1])):
        gib = sum(i["gib"] for i in items)
        print(f"  {eng:<16} {len(items):>3} 部  {gib:>7.1f} GiB")

    (DATA / "engine_measured.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
