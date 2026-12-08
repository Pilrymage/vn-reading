#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: map every NScripter record of `051-Rose Guns Days` to its `*label`.

`engine_nscripter.read()` walks the script linearly and throws the block
structure away, so the existing record file has no scene boundaries at all.
This probe replays the *same* walk with a label cursor attached, then verifies
that the replay is byte-identical to the shipped record file. Only when the two
lists agree record for record is the label attribution trustworthy.

Usage:
    python build_rgd_probe.py            # per-label census
    python build_rgd_probe.py --verify   # only the identity check
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nscripter as NS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "051-Rose Guns Days.json"
SCRIPT = Path(r"F:\Galgame\_extract\051-Rose Guns Days\Rose Guns Days\nscript.dat")

LABEL = re.compile(r"^\*([^\s*]+)\s*$")


def parse_labelled(text: str) -> list[dict]:
    """`NS.parse_script` verbatim, plus the label each record was produced under.

    Kept as a copy rather than a patch of the shared module: the shared parser is
    used by six other books and must not grow a `label` field on my account.
    """
    out: list[dict] = []
    speaker = ""
    in_define = False
    pending_name = ""
    pending: list[str] = []
    label = ""
    for raw in text.splitlines():
        s = raw.rstrip("\r").strip()
        m = LABEL.match(s)
        if m:
            label = m.group(1)
        if "\ufffd" in s:
            continue
        if pending:
            pending.append(s)
            if not s.endswith(","):
                stmt = " ".join(pending)
                for opt in NS.parse_choices(stmt):
                    out.append({"kind": "choice", "speaker": "", "text": opt, "label": label})
                pending = []
            continue
        if s.startswith(";"):
            mc = NS.COMMENT_SPEAKER.match(s)
            if mc:
                pending_name = mc.group(1).strip()
            continue
        if not s or s[0] in ";*" or s.startswith("//"):
            if s.startswith("*"):
                in_define = s[1:].split()[0].lower() in ("define", "config", "header") if len(s) > 1 else False
            continue
        if in_define:
            continue
        if s == "\\":
            out.append({"kind": "pagebreak", "speaker": "", "text": "", "label": label})
            continue
        m = NS.SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = NS.strip_inline(m.group(2).strip().strip('"'))
            if rest:
                out.append({"kind": "text", "speaker": speaker, "text": rest, "label": label})
            continue
        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in NS.parse_choices(s):
                        out.append({"kind": "choice", "speaker": "", "text": opt, "label": label})
                else:
                    pending = [s]
                continue
            continue
        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body = NS.strip_inline(s)
        if (
            not body
            or body in NS.UI_LINES
            or NS.UI_PAT.match(body)
            or NS.UI_SKIP_PAT.match(body)
            or NS.JUNK_PAT.match(body)
        ):
            continue
        m_route = re.search(r'"?\s*,\s*\*([A-Za-z0-9_]+)\s*,?\s*$', body)
        body = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body).strip().strip('"').strip()
        if not body:
            continue
        m_id = re.match(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(])", body)
        if m_id and pending_name:
            body = body[m_id.end() :].lstrip()
            out.append({"kind": "speech", "speaker": pending_name, "text": body, "label": label})
            continue
        out.append(
            {
                "kind": "choice" if m_route else "text",
                "speaker": pending_name or speaker,
                "text": body,
                "label": label,
            }
        )
    return out


def replay() -> list[dict]:
    text = NS.trim_leading_system(NS.decode_nsc(SCRIPT.read_bytes()))
    return NS.split_bracket_speakers(parse_labelled(text))


def verify() -> list[dict]:
    got = replay()
    orig = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    # the shipped file went through emit.write_book(), whose normalise() drops
    # empty text and re-classifies unknown kinds; compare on that contract
    got_n, _ = _normalise_like_emit(got)
    same = len(got_n) == len(orig) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(got_n, orig)
    )
    print(f"replay 记录 {len(got_n)} 条 / 原书 {len(orig)} 条 -> {'完全一致' if same else '不一致'}")
    if not same:
        for i, (a, b) in enumerate(zip(got_n, orig)):
            if a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]:
                print(f"  首个分歧 @{i}: replay={a} orig={b}")
                break
    return got_n


def _normalise_like_emit(recs: list[dict]) -> tuple[list[dict], list[dict]]:
    """emit.normalise() with the private `label` key carried through."""
    body: list[dict] = []
    for rec in recs:
        kind = rec.get("kind") or "text"
        text = (rec.get("text") or "").strip()
        if rec.get("kind") == "pagebreak":
            body.append({"kind": "pagebreak", "speaker": "", "text": "", "label": rec["label"]})
            continue
        if not text:
            continue
        if kind not in NS_EMIT_KINDS:
            kind = "text"
        speaker = (rec.get("speaker") or "").strip()
        if speaker and (len(speaker) > 24 or speaker[0] in "{}$@#%" or speaker.lower() in NS_NOT_A_NAME):
            speaker = ""
        out = {"kind": kind, "speaker": speaker, "text": text, "label": rec["label"]}
        if kind in {"speech", "narration", "choice", "text"} and _is_junk(text):
            continue
        body.append(out)
    return body, []


sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit as _E  # noqa: E402

NS_EMIT_KINDS = _E.KINDS
NS_NOT_A_NAME = _E.NOT_A_NAME
_is_junk = _E.is_engine_junk


def census(recs: list[dict]) -> None:
    order: list[str] = []
    agg: dict[str, dict] = {}
    for r in recs:
        lab = r["label"]
        if lab not in agg:
            agg[lab] = {"n": 0, "chars": 0, "speech": 0}
            order.append(lab)
        agg[lab]["n"] += 1
        agg[lab]["chars"] += len(r["text"])
        if r["kind"] == "speech":
            agg[lab]["speech"] += 1
    print(f"{'label':<26} {'段':>6} {'字':>8} {'台词':>6}")
    total = 0
    for lab in order:
        a = agg[lab]
        total += a["n"]
        print(f"{lab:<26} {a['n']:>6} {a['chars']:>8} {a['speech']:>6}")
    print(f"\nlabels with prose: {len(order)}   records: {total}")
    story = [l for l in order if "opning" in l]
    print(f"*_opning blocks: {len(story)}  -> {story}")


def main() -> int:
    recs = verify()
    if "--verify" not in sys.argv:
        census(recs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
