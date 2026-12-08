#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Identify the real engine of every unpacked game and report what is supported.

This is the map that matters: after downloading, the archives turn out to use
many more engines than the two implemented ones. Each engine below is detected
from concrete file evidence (an extension plus, where relevant, a companion
file), never from the publisher name.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
EXTRACT = Path("F:/Galgame/_extract")

SUPPORTED = {"nscripter", "nitroplus"}


def sniff(names: list[str]) -> tuple[str, str]:
    """Return (engine, evidence) from the file-name list of one install."""
    low = [n.lower() for n in names]
    joined = "\n".join(low)

    def has(*pats: str) -> bool:
        return any(re.search(p, joined, re.M) for p in pats)

    # --- implemented -------------------------------------------------------
    if has(r"nscript\.(dat|txt)$"):
        return "nscripter", "nscript.dat"
    if has(r"script\.(pak|pk2)$") or any(
        n.startswith("cn_") and n.endswith(".nps") for n in low
    ):
        return "nitroplus", "script.pak/SCRIPT.PK2 or cn_*.nps"
    # --- common commercial engines ----------------------------------------
    if has(r"\.xp3$"):
        return "kirikiri", ".xp3"
    if has(r"\.rpa$") or has(r"renpy"):
        return "renpy", ".rpa (Ren'Py)"
    if has(r"\.assets$") or has(r"globalgamemanagers$"):
        return "unity", ".assets (Unity)"
    if has(r"\.paz$"):
        return "minori-paz", ".paz (minori)"
    if has(r"\.g00$"):
        return "key-g00", ".g00 (Key/VisualArts)"
    if has(r"\.int$") and has(r"\.dat$"):
        return "unknown-int", ".int + .dat"
    if has(r"\.cpz$"):
        return "unknown-cpz", ".cpz"
    if has(r"\.npa$"):
        return "unknown-npa", ".npa"
    if has(r"\.mpk$"):
        return "unknown-mpk", ".mpk"
    if has(r"\.pfs$"):
        return "unknown-pfs", ".pfs"
    if has(r"\.paz$|\.pak$") and has(r"\.dat$"):
        return "unknown-pak-dat", ".pak + .dat"
    if any(n.endswith((".arc", ".ald")) for n in low) and any(
        n in ("ai5win.exe", "ai5chs.exe", "alice.exe") for n in low
    ):
        return "alicesoft-ai5", "AI5 exe + .ARC"
    if has(r"\.xfl$"):
        return "liar-soft-xfl", ".xfl (Liar-soft)"
    if has(r"\.afs$"):
        return "cri-afs", ".afs (KID/CRI middleware)"
    if has(r"\.pac$") and has(r"\.exe$"):
        return "unknown-pac", ".pac + exe"
    if has(r"\.(cdi|ccd)$"):
        return "disc-image", "CDI/CCD"
    if has(r"\.(iso|mdf|nrg)$") or (has(r"\.bin$") and has(r"\.cue$")):
        return "disc-image", "ISO/MDF/BIN+CUE"
    if has(r"\.nsa$"):
        return "nscripter", ".nsa"
    if has(r"\.ks$"):
        return "kirikiri-loose", "loose .ks scripts"
    if has(r"\.arc$"):
        return "unknown-arc", "generic .arc"
    if not names:
        return "empty", "no files"
    return "unknown", "no known signature"


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    report = json.loads((DATA / "download_report.json").read_text(encoding="utf-8"))
    done = {r["row"]: r for r in report if r["state"] in ("ok", "skip")}

    rows = []
    for item in plan:
        row = item["row"]
        if row not in done:
            continue
        slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", item["title_en"] or "")
        slug = re.sub(r"\s+", " ", slug).strip(" .")[:48].strip(" .") or "untitled"
        dest = EXTRACT / f"{row:03d}-{slug}"
        names = [p.name for p in dest.rglob("*") if p.is_file()] if dest.exists() else []
        engine, why = sniff(names)
        rows.append(
            {
                "row": row,
                "title": item["title_en"],
                "tag": item.get("tag"),
                "folder": item.get("folder"),
                "gib": round((item.get("bytes") or 0) / 1024**3, 2),
                "engine": engine,
                "evidence": why,
                "supported": engine in SUPPORTED,
                "files": len(names),
            }
        )

    print("=== 引擎分布（已解包） ===")
    by_eng: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_eng[r["engine"]].append(r)
    for eng, items in sorted(by_eng.items(), key=lambda kv: -len(kv[1])):
        mark = "✅" if eng in SUPPORTED else "  "
        print(f"  {mark} {eng:<18} {len(items):>3} 部  {sum(i['gib'] for i in items):>7.1f} GiB")

    ok = [r for r in rows if r["supported"]]
    print(f"\n可提取 {len(ok)} / {len(rows)} 部")
    print("\n=== 不支持明细 ===")
    for eng, items in sorted(by_eng.items(), key=lambda kv: -len(kv[1])):
        if eng in SUPPORTED:
            continue
        names = ", ".join(i["title"][:18] for i in items[:6])
        print(f"  {eng:<18} {len(items):>2} 部: {names}")

    (DATA / "engine_report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
