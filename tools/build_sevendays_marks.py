#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Mirror `engine_kirikiri_ks.parse_ks` line by line, keeping structure events.

`parse_ks` throws away `*label` lines and `[call storage=…]` commands, but in
`095-Seven Days` both carry structure:

    *お着替え完了|７月２０日　サクラ１日目        a scene-select entry = the day banner
    *紫戦スタート|魔法使いマリー　紫戦             a battle sub-scene banner (no date)
    [call storage=紫戦.ks target=*戦闘]           where that sub-scene actually runs

so this module re-walks the script with exactly the same line rules as
`parse_ks` and records `(index, event)` pairs:

    {"kind": "label", "label": "*マリ１", "title": "８月３日　マリ１日目", "idx": 0}
    {"kind": "call",  "storage": "紫戦.ks", "idx": 1503}

Indices count **text records only**, because the flat book dropped pagebreaks
(`engine_kirikiri_ks.main` writes `if r["text"]`).  The caller asserts the record
list is identical to `parse_ks`'s text output, so a mark map can only be trusted
when the walk is byte-identical.

Note the ordering trap: `parse_ks` drops `[call …]` through its `MACRO` regex,
so `call` must be intercepted *before* that skip here.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_kirikiri_ks as K  # noqa: E402

TITLED = re.compile(r"^\*([^|｜]+)[|｜](.*)$")
AUTO = re.compile(r"^\*label_\d+\s*$")
CALL = re.compile(r"\[call\s+storage=[\"']?([^\"'\s\]]+\.ks)")
DATE = re.compile(r"[０-９]{1,2}月[０-９]{1,2}日")


def walk(text: str) -> tuple[list[dict], list[dict]]:
    """Same rules as `engine_kirikiri_ks.parse_ks`, plus label/call events."""
    out: list[dict] = []
    events: list[dict] = []
    speaker = ""
    for line in text.splitlines():
        raw = line.rstrip("\r")
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("["):
            m = CALL.search(stripped)
            if m:
                events.append({"kind": "call", "storage": m.group(1), "idx": len(out)})
                continue
        if K.COMMENT.match(raw) or K.LABEL.match(raw) or K.MACRO.match(raw):
            m = TITLED.match(stripped)
            if m and not AUTO.match("*" + m.group(1).strip()):
                title = m.group(2).strip()
                if title:
                    events.append(
                        {
                            "kind": "label",
                            "label": "*" + m.group(1).strip(),
                            "title": title,
                            "idx": len(out),
                        }
                    )
            continue
        if stripped.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            continue
        body = K.TAG.sub("", raw).replace("`[", "[").strip()
        if not body:
            continue
        is_name = (
            len(body) <= 12
            and not re.search(r"[。、！？…．，,.]", body)
            and not body.startswith(("「", "『", "（", "("))
            and "　" not in body
        )
        if is_name and not speaker:
            speaker = body
            continue
        kind = "speech" if body.startswith(("「", "『")) else "narration"
        # `parse_ks` only keeps the pending name on a speech record; narration is
        # always speaker-less, and getting this wrong silently invents 84 speakers.
        out.append({"kind": kind, "speaker": speaker if kind == "speech" else "", "text": body})
        speaker = ""
    return out, events


def is_day(title: str) -> bool:
    return bool(DATE.search(title))


def main() -> int:
    from build_sevendays_probe import story_scripts

    scripts = story_scripts()
    for name in sorted(scripts):
        body, events = walk(scripts[name])
        flat = [r for r in K.parse_ks(scripts[name]) if r["text"]]
        assert [(r["kind"], r["speaker"], r["text"]) for r in body] == [
            (r["kind"], r["speaker"], r["text"]) for r in flat
        ], name
        print(f"== {name}  {len(body)} 段  events={len(events)}")
        for e in events:
            if e["kind"] == "label":
                flag = "DAY " if is_day(e["title"]) else "sub "
                print(f"    @{e['idx']:>5} {flag} {e['label']:<20} {e['title']}")
            else:
                print(f"    @{e['idx']:>5} CALL {e['storage']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
