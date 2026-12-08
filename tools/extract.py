#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Route a game directory to the right extraction backend and report findings.

Currently implemented backends:
    nscripter   nscript.dat / *.txt (XOR 0x84) - full dialogue extraction
    nitroplus   script.pak (Nitro+ / Nitroplus engine) - listing only, needs the
                engine's own text table, reported as unsupported for now
    kirikiri    .xp3 archives - listed, not decoded yet

The point of this tool is honesty: it says what it can extract and what it
cannot, per game, instead of producing a plausible-looking empty epub.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nscripter  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"


def detect(root: Path) -> dict:
    files = [p for p in root.rglob("*") if p.is_file()]
    names = {p.name.lower() for p in files}
    nsc = [p for p in files if p.name.lower() in ("nscript.dat", "nscript.txt", "00.txt")]
    pak = [p for p in files if p.suffix.lower() == ".pak"]
    xp3 = [p for p in files if p.suffix.lower() == ".xp3"]
    nsa = [p for p in files if p.suffix.lower() == ".nsa"]
    exe = [p for p in files if p.suffix.lower() == ".exe"]
    if nsc:
        engine = "nscripter"
    elif xp3:
        engine = "kirikiri"
    elif pak:
        engine = "nitroplus"
    elif exe:
        engine = "unknown-exe"
    else:
        engine = "unknown"
    return {
        "root": str(root),
        "engine": engine,
        "nscript": [str(p) for p in nsc],
        "pak": [str(p) for p in pak],
        "xp3": [str(p) for p in xp3],
        "nsa": [str(p) for p in nsa],
        "exe": [str(p.name) for p in exe][:6],
        "file_count": len(files),
    }


def extract_nscripter(info: dict) -> dict:
    best = max(info["nscript"], key=lambda p: Path(p).stat().st_size)
    recs = engine_nscripter.read(Path(best))
    lines = [r for r in recs if r["kind"] == "text" and r["text"]]
    chars = sum(len(r["text"]) for r in lines)
    speakers = {r["speaker"] for r in lines if r["speaker"]}
    return {
        "script": best,
        "records": len(recs),
        "text_lines": len(lines),
        "chars": chars,
        "names": sorted(speakers),
        "name_source": "backtick speaker lines" if speakers else "none in script (name shown by game UI)",
        "sample": [r["text"] for r in lines[:5]],
        "records_raw": recs,
    }


def main() -> int:
    roots = [Path(a) for a in sys.argv[1:]] or [Path("F:/Galgame/_extract/059-Tsukihime/歌月十夜")]
    report = []
    for root in roots:
        info = detect(root)
        row = {"dir": root.name, **info}
        if info["engine"] == "nscripter":
            got = extract_nscripter(info)
            got.pop("records_raw", None)
            row["extract"] = got
            print(
                f"{root.name}: nscripter, {got['text_lines']} lines, {got['chars']} chars, "
                f"names={len(got['names'])}",
                flush=True,
            )
            for s in got["sample"]:
                print("   |", s[:70], flush=True)
        else:
            print(f"{root.name}: {info['engine']} (not extractable yet)", flush=True)
        report.append(row)
    (DATA / "extract_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
