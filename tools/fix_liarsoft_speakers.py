#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Replace Liar-soft speaker slots with the names the game actually shows.

For 039 (Sekien no Inganock) and 043 (Forest) the extractor could only emit the
`^gNNN` slot as `角色NNN`; `tools/engine_liarsoft_names.py` carries the slot ->
name table transcribed from the game's own `gfNNN.wcg` name plates.  This script

  1. rewrites only the `speaker` field of `speech` records,
  2. leaves every unmapped slot (blank plate -> no name shown) untouched,
  3. proves `text` is byte-identical, record for record,
  4. writes the result as `<root>-named.json` through `emit.write_book`, so the
     publisher / CI see the same contract as every other book,
  5. records the numbers in `data/engine_trials/liarsoft_names.json`.

Usage:  python fix_liarsoft_speakers.py [039 043] [--dry]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import emit                                    # noqa: E402
import engine_liarsoft_names as N              # noqa: E402

DATADIR = HERE.parent / "data"
RECORDS = DATADIR / "nitro_records"
TRIAL = DATADIR / "engine_trials" / "liarsoft_names.json"

TITLES = {
    "039": "039-Sekien no Inganock",
    "043": "043-Forest",
}


def load(root: str) -> dict:
    return json.loads((RECORDS / f"{root}.json").read_text(encoding="utf-8"))


def is_slot_label(speaker: str) -> bool:
    """True while the speaker is still a raw `角色NNN` / `キャラNNN` slot."""
    return N.slot_of(speaker) is not None


def rewrite(root: str, data: dict) -> tuple[list[dict], dict]:
    """Return (records with named speakers, statistics)."""
    records = data["records"]
    out: list[dict] = []
    mapped = unmapped = already = blank = 0
    by_slot: Counter = Counter()
    unmapped_slots: Counter = Counter()
    unknown_plates: dict[str, str] = {}
    renamed: Counter = Counter()
    for rec in records:
        rec = dict(rec)
        speaker = rec.get("speaker") or ""
        if rec.get("kind") == "speech":
            slot = N.slot_of(speaker) if speaker else None
            if slot is None:
                if speaker:
                    already += 1          # a real name was already there
                else:
                    blank += 1            # already blank: nothing to map
            else:
                name = N.name_for(root, speaker)
                if name:
                    rec["speaker"] = name
                    mapped += 1
                    by_slot[slot] += 1
                    renamed[f"角色{slot}"] = name
                else:
                    unmapped += 1
                    unmapped_slots[slot] += 1
                    unknown_plates[slot] = N.UNNAMED.get(root, {}).get(slot, "no name plate")
        out.append(rec)
    stats = {
        "root": root,
        "speech": sum(1 for r in out if r.get("kind") == "speech"),
        "mapped": mapped,
        "unmapped": unmapped,
        "already_named": already,
        "blank_speaker": blank,
        "slots_mapped": len(by_slot),
        "slots_unmapped": len(unmapped_slots),
        "unmapped_slots": dict(sorted(unmapped_slots.items())),
        "unmapped_reason": unknown_plates,
        "names": dict(sorted(renamed.items())),
    }
    if stats["speech"]:
        stats["named_before"] = round(already / stats["speech"], 4)
        stats["named_after"] = round((already + mapped) / stats["speech"], 4)
    return out, stats


def check_text_unchanged(old: list[dict], new: list[dict], root: str) -> None:
    if len(old) != len(new):
        raise SystemExit(f"{root}: record count changed {len(old)} -> {len(new)}")
    for i, (a, b) in enumerate(zip(old, new)):
        if a.get("text") != b.get("text") or a.get("kind") != b.get("kind"):
            raise SystemExit(f"{root}: record {i} text/kind changed: {a!r} -> {b!r}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*", default=[], help="039 / 043 (default: both)")
    ap.add_argument("--dry", action="store_true", help="count only, write nothing")
    args = ap.parse_args()
    keys = args.keys or list(TITLES)
    report: dict = {"source": "grps.xfl gfNNN.wcg name plates", "titles": {}}
    for key in keys:
        root = TITLES[key]
        data = load(root)
        records, stats = rewrite(root, data)
        check_text_unchanged(data["records"], records, root)
        print(f"[{key}] {root}")
        print(f"   speech {stats['speech']}  mapped {stats['mapped']}  unmapped {stats['unmapped']}"
              f"  ({stats['slots_mapped']} / {stats['slots_unmapped']} slots)")
        print(f"   named share {stats['named_before']:.1%} -> {stats['named_after']:.1%}")
        if stats["unmapped_slots"]:
            print(f"   kept as-is: {stats['unmapped_slots']}")
        if not args.dry:
            path = emit.write_book(
                root=f"{root}-named",
                records=records,
                file=data.get("file", ""),
                codec=data.get("codec", ""),
                engine=data.get("engine", "liarsoft"),
                title=data.get("title", ""),
                note="说话人槽位已按游戏内名片图（grps.xfl 的 gfNNN.wcg）还原为角色名；"
                     "名片为空白（无名显示）的槽位保留「角色NNN」原样。",
            )
            written = json.loads(Path(path).read_text(encoding="utf-8"))
            check_text_unchanged(data["records"], written["records"], root + "-named")
            print(f"   -> {Path(path).name}  {len(written['records'])} records, text identical")
        report["titles"][root] = stats
    if not args.dry:
        TRIAL.parent.mkdir(parents=True, exist_ok=True)
        TRIAL.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  -> {TRIAL.relative_to(DATADIR.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
