#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: map every NScripter record of `054-Killer Queen` to its `*label`.

`engine_nscripter.read()` throws the block structure away, so the shipped flat
record file has no scene boundaries.  This probe replays the *identical* walk
with a label cursor attached and then verifies the replay against the shipped
file record for record.  Only when the two lists agree is the label attribution
trustworthy enough to re-cut the book.

Usage:
    python build_killerqueen_probe.py            # per-label census
    python build_killerqueen_probe.py --labels   # raw label order + sizes
    python build_killerqueen_probe.py --verify   # identity check only
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit as _E  # noqa: E402
import engine_nscripter as NS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "054-Killer Queen.json"
SCRIPT = Path(r"F:\Galgame\_extract\054-Killer Queen\Secret Game -KILLER QUEEN-\nscript.dat")

LABEL = re.compile(r"^\*([^\s*]+)\s*$")
# `;●卡琳0201` — the only in-block scene markers in the script, used by KQC2
# (卡琳編) to sub-divide a 2,300-record block into its seven scenes.
MARK = re.compile(r"^;●\s*(\S+)")


def parse_labelled(text: str) -> list[dict]:
    """`NS.parse_script` verbatim, plus the label each record was produced under."""
    out: list[dict] = []
    speaker = ""
    in_define = False
    pending_name = ""
    pending: list[str] = []
    label = ""
    mark = ""
    for raw in text.splitlines():
        s = raw.rstrip("\r").strip()
        m = LABEL.match(s)
        if m:
            label = m.group(1)
        mm = MARK.match(s)
        if mm:
            mark = mm.group(1)
        if "\ufffd" in s:
            continue
        if pending:
            pending.append(s)
            if not s.endswith(","):
                stmt = " ".join(pending)
                for opt in NS.parse_choices(stmt):
                    out.append({"kind": "choice", "speaker": "", "text": opt, "label": label, "mark": mark})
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
            out.append({"kind": "pagebreak", "speaker": "", "text": "", "label": label, "mark": mark})
            continue
        m = NS.SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = NS.strip_inline(m.group(2).strip().strip('"'))
            if rest:
                out.append({"kind": "text", "speaker": speaker, "text": rest, "label": label, "mark": mark})
            continue
        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in NS.parse_choices(s):
                        out.append({"kind": "choice", "speaker": "", "text": opt, "label": label, "mark": mark})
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
            body = body[m_id.end():].lstrip()
            out.append({"kind": "speech", "speaker": pending_name, "text": body, "label": label, "mark": mark})
            continue
        out.append(
            {
                "kind": "choice" if m_route else "text",
                "speaker": pending_name or speaker,
                "text": body,
                "label": label,
                "mark": mark,
            }
        )
    return out


def replay() -> list[dict]:
    text = NS.trim_leading_system(NS.decode_nsc(SCRIPT.read_bytes()))
    return NS.split_bracket_speakers(parse_labelled(text))


def _normalise_like_emit(recs: list[dict]) -> list[dict]:
    """emit.normalise() with the private `label` key carried through."""
    body: list[dict] = []
    for rec in recs:
        kind = rec.get("kind") or "text"
        text = (rec.get("text") or "").strip()
        if rec.get("kind") == "pagebreak":
            body.append({"kind": "pagebreak", "speaker": "", "text": "", "label": rec["label"], "mark": rec.get("mark", "")})
            continue
        if not text:
            continue
        if kind not in _E.KINDS:
            kind = "text"
        speaker = (rec.get("speaker") or "").strip()
        if speaker and (len(speaker) > 24 or speaker[0] in "{}$@#%" or speaker.lower() in _E.NOT_A_NAME):
            speaker = ""
        if kind in _E.TEXT_KINDS and _E.is_engine_junk(text):
            continue
        body.append({"kind": kind, "speaker": speaker, "text": text, "label": rec["label"], "mark": rec.get("mark", "")})
    return body


def verify() -> list[dict]:
    # `emit.write_book()` drops an empty-text `pagebreak` (normalise() tests the
    # text before the pagebreak branch), so the shipped file has none. Compare
    # without them — the same contract `build_rgd_story.py` works to.
    got_all = _normalise_like_emit(replay())
    got = [r for r in got_all if r["kind"] != "pagebreak"]
    print(f"replay 含 pagebreak {len(got_all)} 条（其中 pagebreak {len(got_all) - len(got)} 条）")
    orig = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    same = len(got) == len(orig) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(got, orig)
    )
    print(f"replay 记录 {len(got)} 条 / 原书 {len(orig)} 条 -> {'完全一致' if same else '不一致'}")
    if not same:
        for i, (a, b) in enumerate(zip(got, orig)):
            if a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]:
                print(f"  首个分歧 @{i}: replay={a}\n              orig  ={b}")
                break
        print(f"   长度差 {len(got) - len(orig):+d}")
    return got


def census(recs: list[dict]) -> None:
    order: list[str] = []
    agg: dict[str, dict] = {}
    for r in recs:
        if r["kind"] == "pagebreak":
            continue
        lab = r["label"]
        if lab not in agg:
            agg[lab] = {"n": 0, "chars": 0, "speech": 0, "first": ""}
            order.append(lab)
        agg[lab]["n"] += 1
        agg[lab]["chars"] += len(r["text"])
        if r["kind"] == "speech":
            agg[lab]["speech"] += 1
        if not agg[lab]["first"]:
            agg[lab]["first"] = r["text"][:28]
    print(f"{'label':<24} {'段':>6} {'字':>8} {'台词':>6}  首句")
    total = 0
    for lab in order:
        a = agg[lab]
        total += a["n"]
        print(f"{lab:<24} {a['n']:>6} {a['chars']:>8} {a['speech']:>6}  {a['first']}")
    print(f"\n带正文的 label：{len(order)}  记录：{total}")


def main() -> int:
    recs = verify()
    if "--verify" in sys.argv:
        return 0
    if "--labels" in sys.argv:
        text = NS.decode_nsc(SCRIPT.read_bytes())
        labs = [m.group(1) for m in (LABEL.match(l.strip()) for l in text.splitlines()) if m]
        print(f"脚本共 {len(labs)} 个 *label")
        for i, l in enumerate(labs):
            print(f"{i:>5}  *{l}")
        return 0
    census(recs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
