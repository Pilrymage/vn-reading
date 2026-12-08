#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract dialogue from Ren'Py games: `.rpa` archives plus loose `.rpyc`.

Ren'Py ships scripts either loose in `game/` or inside a `.rpa`. Both end up as
`.rpyc` compiled scripts, which `engine_renpy_ast` unpickles into the AST tuple
`(metadata, statements)` and walks for `Say`/`Menu` dialogue.

The scenario archive is preferred when present (`scenario.rpa`) because it holds
only story scripts; falling back to every `.rpa` would walk engine internals.
Also picks up loose `.rpy` source when a game shipped it.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_renpy as RN  # noqa: E402
import engine_renpy_ast as RA  # noqa: E402
import engine_nscripter as NS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"

# an archive whose name suggests story content, best first
STORY_ARCHIVE = ("scenario", "script", "story", "main")


SPEAKER_OK = re.compile(r"^[\u3040-\u30ff\u4e00-\u9fff\u30fb\uff65 a-zA-Z0-9.・]{1,16}$")


def clean_speaker(who: str) -> str:
    """Drop Ren'Py variable names masquerading as speakers.

    `who` holds the character *variable*, so a game may hand back `alan_num` or
    `extend`. A real display name is short and has no code-ish punctuation.
    """
    who = (who or "").strip()
    if not who:
        return ""
    if "_" in who or who.lower() in ("extend", "nvl", "centered"):
        return ""
    if not SPEAKER_OK.match(who):
        return ""
    if who.isascii() and not who.istitle() and len(who) > 12:
        return ""
    if who.lower() in ("spk", "narrator", "nvl", "unknown", "none"):
        return ""
    return who


def is_raw_japanese(recs: list[dict]) -> bool:
    """Kana vs Han density tells a raw Japanese script from a translated one.

    Kana alone is not enough: a Chinese script with English borrowings can show
    a stray kana ratio, so Japanese also needs kana to rival the Han count.
    """
    sample = "".join(r["text"] for r in recs[:4000])
    if not sample:
        return False
    kana = sum(1 for c in sample if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in sample if "\u4e00" <= c <= "\u9fff")
    if han == 0:
        return kana > 0
    return kana / han > 0.25


def rank(path: Path) -> int:
    low = path.name.lower()
    for i, key in enumerate(STORY_ARCHIVE):
        if key in low:
            return i
    return len(STORY_ARCHIVE)


def from_archives(root: Path) -> tuple[list[dict], str]:
    archives = sorted(root.rglob("*.rpa"), key=rank)
    for arc in archives:
        if rank(arc) >= len(STORY_ARCHIVE):
            continue
        raw = arc.read_bytes()
        try:
            index = RN.read_index(raw)
        except ValueError:
            continue
        recs: list[dict] = []
        for name, segs in index.items():
            if not name.lower().endswith(".rpyc"):
                continue
            blob = b"".join(raw[o : o + ln] for o, ln in segs)
            recs.extend(RA.extract_bytes(blob))
        if len(recs) >= 50:
            return recs, arc.name
    return [], ""


def from_loose(root: Path) -> tuple[list[dict], str]:
    """Loose `.rpy` source or loose `.rpyc`, skipping the renpy/ engine tree."""
    recs: list[dict] = []
    used = ""
    for p in sorted(root.rglob("*.rpyc")):
        parts = {x.lower() for x in p.parts}
        if "renpy" in parts or p.name.startswith(("00", "01", "02")):
            continue
        got = RA.extract(p)
        if got:
            recs.extend(got)
            used = used or str(p.relative_to(root))
    return recs, used


def main() -> int:
    roots = sys.argv[1:]
    rows = []
    for arg in roots:
        root = Path(arg)
        recs, src = from_archives(root)
        if not recs:
            recs, src = from_loose(root)
        if not recs:
            print(f"  {root.name}: 无文本")
            continue
        chars = sum(len(r["text"]) for r in recs)
        out = DATA / "nitro_records" / f"{root.name}.json"
        out.write_text(
            json.dumps(
                {
                    "root": root.name,
                    "file": f"renpy:{src}",
                    "tag": "生肉" if is_raw_japanese(recs) else "熟肉",
                    "codec": "utf-8",
                    "records": [
                        {
                            "kind": r["kind"],
                            "speaker": clean_speaker(r["speaker"]),
                            "text": r["text"],
                        }
                        for r in recs
                        if r["text"]
                    ],
                    "status": [],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"  {root.name:<24} {len(recs):>6} 段 {chars:>8} 字  <- {src}")
        rows.append({"root": root.name, "records": len(recs), "chars": chars, "source": src})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
