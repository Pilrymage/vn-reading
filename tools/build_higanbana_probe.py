#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""052 / 52001 Higanbana (彼岸花の咲く夜に 第一夜 / 第二夜, NScripter) — probe.

The flat books are `engine_nscripter.read` output: every text line in script
order, no labels.  Higanbana is an episode collection (夜 → 話), so the labels
are the only structure the script carries.  This probe decodes `nscript.dat`,
lists every `*label` with the prose it owns, and shows the lines around each
label so an episode boundary can be told apart from a `*define`/`*menu` block.

Modes
-----
  labels [regex]   label, line number, records before it, first prose line
  head <label> [n] source lines from a label
  grep <regex>     every source line matching the regex
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_nscripter as NS  # noqa: E402

BOOKS = {
    "052": Path(r"F:\Galgame\_extract\052-Higanbana no Saku Yoru ni\彼岸花盛开之夜 第一夜\nscript.dat"),
    "52001": Path(r"F:\Galgame\_extract\52001-Higanbana no Saku Yoru ni - Dai Ni Ya\彼岸花盛开之夜 第二夜\nscript.dat"),
}


def script_text(book: str) -> str:
    return NS.trim_leading_system(NS.decode_nsc(BOOKS[book].read_bytes()))


def lines(book: str) -> list[str]:
    return script_text(book).splitlines()


def walk(text: str) -> list[dict]:
    """`engine_nscripter.parse_script`, one label annotation per record.

    The loop is copied on purpose: the label of a record is only known where the
    line is read, and `parse_script` does not expose it.  Every record carries
    `label` (the `*label` it was read under) and `line`; the caller asserts that
    dropping those two fields reproduces `parse_script` exactly, so the copy
    cannot drift unnoticed.
    """
    out: list[dict] = []
    label = ""
    speaker = ""
    in_define = False
    pending_name = ""
    pending: list[str] = []

    def emit(kind: str, text_: str, spk: str = "", line: int = 0) -> None:
        out.append({"kind": kind, "speaker": spk, "text": text_, "label": label, "line": line})

    body = text.splitlines()
    for n, raw in enumerate(body, 1):
        s = raw.rstrip("\r").strip()
        if "\ufffd" in s:
            continue
        if pending:
            pending.append(s)
            if not s.endswith(","):
                stmt = " ".join(pending)
                for opt in NS.parse_choices(stmt):
                    emit("choice", opt, line=n)
                pending = []
            continue
        if s.startswith(";"):
            m = NS.COMMENT_SPEAKER.match(s)
            if m:
                pending_name = m.group(1).strip()
            continue
        if not s or s[0] in ";*" or s.startswith("//"):
            if s.startswith("*"):
                label = s[1:].split()[0] if len(s) > 1 else ""
                in_define = label.lower() in ("define", "config", "header")
            continue
        if in_define:
            continue
        if s == "\\":
            emit("pagebreak", "", line=n)
            continue
        m = NS.SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = NS.strip_inline(m.group(2).strip().strip('"'))
            if rest:
                emit("text", rest, speaker, n)
            continue
        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in NS.parse_choices(s):
                        emit("choice", opt, line=n)
                else:
                    pending = [s]
                continue
            continue
        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body_text = NS.strip_inline(s)
        if (
            not body_text
            or body_text in NS.UI_LINES
            or NS.UI_PAT.match(body_text)
            or NS.UI_SKIP_PAT.match(body_text)
            or NS.JUNK_PAT.match(body_text)
        ):
            continue
        m_route = re.search(r'"?\s*,\s*\*([A-Za-z0-9_]+)\s*,?\s*$', body_text)
        body_text = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body_text).strip().strip('"').strip()
        if not body_text:
            continue
        m_id = re.match(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(])", body_text)
        if m_id and pending_name:
            body_text = body_text[m_id.end():].lstrip()
            emit("speech", body_text, pending_name, n)
            continue
        emit("choice" if m_route else "text", body_text, pending_name or speaker, n)
    return out


def label_rows(book: str) -> list[tuple[int, int, str, str]]:
    """(first_record, count, label, first_prose) per label segment, in order."""
    text = script_text(book)
    recs = walk(text)
    ref = NS.parse_script(text)
    assert len(recs) == len(ref), (len(recs), len(ref))
    for a, b in zip(recs, ref):
        assert (a["kind"], a["speaker"], a["text"]) == (b["kind"], b["speaker"], b["text"]), (a, b)
    segs: list[tuple[int, int, str, str]] = []
    for i, rec in enumerate(recs):
        if not segs or segs[-1][2] != "*" + rec["label"]:
            segs.append((i, 0, "*" + rec["label"], rec["text"][:44]))
        first, count, name, sample = segs[-1]
        segs[-1] = (first, count + 1, name, sample)
    return segs


def mode_labels(book: str, pat: str = "") -> None:
    rx = re.compile(pat) if pat else None
    rows = label_rows(book)
    total = len(NS.parse_script(script_text(book)))
    print(f"# {book} labels={len(rows)} parsed_records={total}")
    for line, recs, label, first in rows:
        if rx and not rx.search(label + " " + first):
            continue
        print(f"{line:6d} {recs:6d}  {label:<20} {first}")


def mode_head(book: str, label: str, n: int = 40) -> None:
    body = lines(book)
    for i, raw in enumerate(body):
        if raw.strip().split(" ")[0].startswith(label):
            for j in range(i, min(i + n, len(body))):
                print(f"{j + 1:6d}| {body[j].rstrip()[:150]}")
            return
    print("not found")


def mode_grep(book: str, pat: str) -> None:
    rx = re.compile(pat)
    for i, raw in enumerate(lines(book), 1):
        if rx.search(raw):
            print(f"{i:6d}| {raw.strip()[:170]}")


if __name__ == "__main__":
    book = sys.argv[1] if len(sys.argv) > 1 else "052"
    mode = sys.argv[2] if len(sys.argv) > 2 else "labels"
    arg = sys.argv[3] if len(sys.argv) > 3 else ""
    if mode == "labels":
        mode_labels(book, arg)
    elif mode == "head":
        mode_head(book, arg, int(sys.argv[4]) if len(sys.argv) > 4 else 40)
    elif mode == "grep":
        mode_grep(book, arg)
    else:
        print(__doc__)
