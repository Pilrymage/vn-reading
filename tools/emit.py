#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Shared output contract for every extraction backend.

All backends, hand-written or written by a delegated agent, must end in these
two calls so that `publish.py` / `ci_text.py` / `validate_epub.py` keep working
without per-engine special cases:

    from emit import write_book
    write_book(root="069-9 Nine", records=records, file="data.xp3", codec="utf-16le")

`records` is a list of dicts. Only these `kind` values are understood:

    speech      a character line        {"kind","speaker","text"}
    narration   prose, no speaker
    choice      a menu option the player picks
    text        any other readable body text
    section     a sub-heading inside a chapter
    part        starts a new top-level section (共通线 / a route / an episode);
                `publish.py` turns it into a part-divider page and a nav branch
    pagebreak   closes the current chapter
    status      engine/simulation feedback, rendered in an appendix
    image       an inline Event CG / gallery image {"kind","src",...}

Nothing else may be emitted: an unknown `kind` is silently dropped by the
EPUB builder, which is how books lose text without anybody noticing.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"

KINDS = {"speech", "narration", "choice", "text", "section", "part", "pagebreak", "status", "image"}
TEXT_KINDS = {"speech", "narration", "choice", "text"}

# A line that is only an engine label or command is never prose, whichever
# engine emitted it: `*top`, `*debug_point`, `;end`, `@macro name=x`.
# Backends are supposed to strip these, but a line-perfect strip in every
# backend is unrealistic, and one leaked label per hundred lines is the kind of
# defect a reader notices on page one.
LABEL_ONLY = re.compile(
    r"^\*[A-Za-z_][A-Za-z0-9_]*\s*$"
    r"|^\*[A-Za-z_][A-Za-z0-9_]*\s+\*[A-Za-z_][A-Za-z0-9_]*\s*$"
    r"|^[;#]\s*[A-Za-z_][A-Za-z0-9_]*\s*$"
    r"|^@{1,2}[A-Za-z_][A-Za-z0-9_]*\b.*$"
)
# An `@`-line is only engine syntax when it is also ASCII-only. Robotics;Notes
# renders Twipo as in-game social posts that begin with a handle (`@URU さん…`),
# and the bare `@word` rule deleted 31k characters of that story text.
HAS_CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
# Words that engines put where a character name goes.
NOT_A_NAME = {
    "return", "end", "goto", "gosub", "if", "else", "endif", "null", "none",
    "true", "false", "text", "voice", "system", "void", "narrator", "?",
}


def is_engine_junk(text: str) -> bool:
    """True for a line that carries engine syntax instead of words.

    Deliberately narrow: `「…………」` and `――――` look like debris to a
    "must contain a letter" rule but are real silent beats in a VN, and there
    are thousands of them across the library. Only an unambiguous engine label
    is dropped here; anything else is the backend's job to clean.
    """
    return bool(text) and bool(LABEL_ONLY.match(text)) and not (
        text.startswith("@") and HAS_CJK.search(text)
    )


def _copy_optional_meta(src: dict, dst: dict) -> dict:
    """Copy non-empty optional graph/EPUB metadata fields onto a normalised record."""
    for str_key in ("anchor", "chapter_title", "variant", "role"):
        val = src.get(str_key)
        if isinstance(val, str):
            val = val.strip()
        if val:
            dst[str_key] = val
    if src.get("soft") is True:
        dst["soft"] = True
    alt = src.get("alt")
    if isinstance(alt, list) and alt:
        cleaned_alt = [str(x).strip() for x in alt if str(x).strip()]
        if cleaned_alt:
            dst["alt"] = cleaned_alt
    links = src.get("links")
    if isinstance(links, list) and links:
        cleaned_links = [
            {"label": str(lnk.get("label", "")).strip(), "target": str(lnk.get("target", "")).strip()}
            for lnk in links
            if isinstance(lnk, dict) and str(lnk.get("label", "")).strip() and str(lnk.get("target", "")).strip()
        ]
        if cleaned_links:
            dst["links"] = cleaned_links
    return dst


def normalise(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split records into the body and the appendix, dropping junk.

    A backend that emits an unknown kind, an empty text, or a speaker whose
    value is really engine syntax would otherwise ship a broken book, so the
    filter lives here rather than in each backend.
    """
    body: list[dict] = []
    status: list[dict] = []
    for rec in records:
        kind = rec.get("kind") or "text"
        text = (rec.get("text") or "").strip()
        if kind not in KINDS:
            kind = "text"
        # A pagebreak carries no text by definition, so the empty-text guard has
        # to come *after* this branch. It used to sit above it, which silently
        # dropped every chapter break every backend ever emitted.
        if kind == "pagebreak":
            body.append(_copy_optional_meta(rec, {"kind": "pagebreak", "speaker": "", "text": ""}))
            continue
        if kind == "image":
            src = str(rec.get("src") or "").strip()
            if not src:
                continue
            img_rec: dict = {"kind": "image", "speaker": "", "text": text, "src": src}
            for k in ("asset_id", "group_id", "caption"):
                val = rec.get(k)
                if isinstance(val, str):
                    val = val.strip()
                if val:
                    img_rec[k] = val
            body.append(_copy_optional_meta(rec, img_rec))
            continue
        if not text:
            continue
        if kind == "status":
            status.append(_copy_optional_meta(rec, {"kind": "status", "speaker": "", "text": text}))
            continue
        speaker = (rec.get("speaker") or "").strip()
        # a "speaker" that is punctuation or a variable name is not a name
        if speaker and (len(speaker) > 24 or speaker[0] in "{}$@#%" or speaker.lower() in NOT_A_NAME):
            speaker = ""
        if kind in TEXT_KINDS and is_engine_junk(text):
            continue
        body.append(_copy_optional_meta(rec, {"kind": kind, "speaker": speaker, "text": text}))
    return body, status


def stats(records: list[dict]) -> dict:
    body = [r for r in records if r.get("kind") in TEXT_KINDS]
    joined = "".join(r["text"] for r in body)
    kana = sum(1 for c in joined if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in joined if "\u4e00" <= c <= "\u9fff")
    latin = sum(1 for c in joined if c.isascii() and c.isalpha())
    total = max(len(joined), 1)
    tag = "熟肉" if han and kana / max(han, 1) <= 0.30 else "生肉"
    if latin / total > 0.5:
        tag = "生肉"
    return {
        "records": len(body),
        "chars": len(joined),
        "speech": sum(1 for r in body if r["kind"] == "speech"),
        "narration": sum(1 for r in body if r["kind"] == "narration"),
        "choice": sum(1 for r in body if r["kind"] == "choice"),
        "speakers": len({r["speaker"] for r in body if r.get("speaker")}),
        "kana_ratio": round(kana / total, 3),
        "han_ratio": round(han / total, 3),
        "latin_ratio": round(latin / total, 3),
        "tag": tag,
    }


def write_book(
    root: str,
    records: list[dict],
    file: str = "",
    codec: str = "",
    tag: str | None = None,
    title: str = "",
    engine: str = "",
    note: str = "",
    cover: str | None = None,
) -> Path:
    """Persist one book as `<DATA>/nitro_records/<root>.json`.

    The directory name is historical: it holds records from every engine now,
    not just Nitro+, and `publish.py` reads all of them.
    """
    body, status = normalise(records)
    if not body:
        raise ValueError(f"{root}: no readable records")
    st = stats(body)
    out = RECORDS / f"{root}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "root": root,
        "file": file,
        "codec": codec,
        "engine": engine,
        "tag": tag or st["tag"],
        "note": note,
        "stats": st,
        "records": body,
        "status": status,
    }
    if title:
        payload["title"] = title
    if cover and str(cover).strip():
        payload["cover"] = str(cover).strip()
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"  -> {out.name}  {st['records']} 段 / {st['chars']} 字  "
        f"[{payload['tag']}]  spk={st['speakers']}"
    )
    return out


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        recs = [r for r in d.get("records", []) if r.get("kind") in TEXT_KINDS]
        print(p, stats(recs))
