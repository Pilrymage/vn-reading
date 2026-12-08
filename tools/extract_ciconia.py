#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""033-Ciconia: PONScripter `pscript.dat` -> `emit` records.

The archive trio (`arc.nsa` / `arc1.nsa` / `arc2.nsa`) only holds images and
movies — scanning 8 MiB of each index shows `.png` / `.jpg` / `.bmp` / `.mpg`
and zero `.txt`, so the scenario is *not* in the NSA files.  It is all in
`pscript.dat`, which is a NScripter source XOR-0x84'd and **UTF-8** (not CP932
like a stock `nscript.dat` — that is why a CP932 decode yields the classic
`繧ｨ繝ｩ繝ｼ` mojibake).

The 汉化 patch `汉化补丁单独备份分流\\steam版cicopatch.rar` ships a `pscript.dat`
of exactly 5,320,025 bytes — byte-identical in size to the one already on disk,
so this copy *is* the patched build.  Its text really is Chinese (Traditional):

    langjp【解說員】
    langen！s0^Narrator:^
    langjp「這就是空降機兵。
    langen！s0^"The Aerial Augmented Infantry, ^！w600^otherwise known as ..."^\\
    langjp　俗稱，臂鎧

`langen` is the English half of the same page — skipped, since only Chinese
counts as a translation here.  One Chinese page may be split over several
`langjp` lines while English fits in one, so pages are re-assembled by bracket
state rather than by "one line = one page".
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

XOR = 0x84
LANG_ZH = "langjp"          # the patch reuses the JP slot for Chinese
LANG_EN = "langen"

SPEAKER = re.compile(r"^【([^】]{1,20})】\s*$")
# PONScripter inline control: `！sd` (system), `！s0` (speed), `！w600` (wait)
CTRL = re.compile(r"！[a-z]\d*|！w\d+|\^")
# `#8df270【絕緣護盾】……#FFFFFF` — per-span colour for a character's console text
COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
SYS_LINE = {"！sd"}


def decode(path: Path) -> str:
    raw = path.read_bytes()
    data = bytes(b ^ XOR for b in raw)
    return data.decode("utf-8", "replace")


def clean(body: str) -> str:
    body = CTRL.sub("", body)
    body = COLOUR.sub("", body)
    body = body.replace("\\", "")
    body = body.replace("@", "").replace("＠", "")
    # a page that hard-breaks mid-sentence is written `…？@/` in the source;
    # the trailing `/` is the break marker, not prose.
    body = re.sub(r"/+$", "", body.rstrip())
    body = body.replace("\u3000", " ")
    body = re.sub(r"[ \t]{2,}", " ", body)
    return body.strip()


QUOTES_OPEN = "\u300c\uff62"      # 「 ｢
QUOTES_CLOSE = "\u300d\uff63"     # 」 ｣


def tidy(text: str) -> str:
    """Drop the wrapping quote marks — the speaker name already marks the line.

    The patch nests them (`「…話？｣」`, and ASCII `｢｣` sits next to `「」`),
    so peel repeatedly until nothing changes; a quote mark is never prose.
    """
    text = text.strip()
    for _ in range(4):
        before = text
        text = text.strip()
        if text[:1] in tuple(QUOTES_OPEN):
            text = text[1:]
        if text[-1:] in tuple(QUOTES_CLOSE):
            text = text[:-1]
        text = text.strip()
        if text == before:
            break
    return text


def parse(text: str) -> list[dict]:
    out: list[dict] = []
    speaker = ""
    pending: list[str] = []
    page_speaker = ""

    def flush() -> None:
        nonlocal pending, page_speaker
        if not pending:
            return
        body = tidy(clean("".join(pending)))
        whose = page_speaker
        pending = []
        page_speaker = ""
        if not body:
            return
        # the patch sometimes restates the name inline (`【安普杜】「…」`) when
        # the bubble is opened by a different window; the inline one wins.
        m = SPEAKER.match(body)
        if m:
            whose = m.group(1).strip() or whose
            body = tidy(body[m.end() :])
            if not body:
                return
        if whose:
            out.append({"kind": "speech", "speaker": whose, "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})

    def open_page(body: str) -> None:
        """Decide the speaker of a *new* page from its first character.

        NScripter renders a name only when `【name】` precedes the page, and the
        patch always opens dialogue with 「 while narration starts with an
        ideographic space.  Anything else keeps the last name (a page that
        continues the same speech bubble).
        """
        nonlocal page_speaker
        lead = body[:1]
        if lead == "「":
            page_speaker = speaker
        elif lead in ("\u3000", " ", "\t"):
            page_speaker = ""
        else:
            page_speaker = speaker

    for raw in text.split("\n"):
        s = raw.strip()
        if not s:
            # a blank line ends a page — unless a 「-quote is still open,
            # because the patch wraps those over several `langjp` lines.
            if pending and not pending[0].lstrip().startswith("「"):
                flush()
            continue
        if s.startswith(LANG_EN):
            continue
        if s.startswith(LANG_ZH):
            body = s[len(LANG_ZH) :]
            m = SPEAKER.match(body.strip())
            if m:
                flush()
                speaker = m.group(1).strip()
                continue
            body = body.strip()
            if not body or body in SYS_LINE:
                continue
            if not pending:
                open_page(body)
            pending.append(body)
            if body.rstrip("\\").rstrip().endswith("」"):
                flush()
            continue
        # any other line is a command: it closes the current page
        flush()
    flush()
    return out


def main() -> None:
    base = Path(r"F:\Galgame\_extract\033-Ciconia")
    src = base / "Ciconia When They Cry Phase 1" / "pscript.dat"
    print(f"== 033-Ciconia  {src.name}  {src.stat().st_size} bytes")
    records = parse(decode(src))
    write_book(
        root="033-Ciconia",
        records=records,
        file="pscript.dat",
        codec="utf-8 (xor 0x84)",
        engine="PONScripter (07th Expansion)",
        note="pscript.dat 为汉化版（langjp 槽位为繁体中文）；arc.nsa/1/2 仅图像音频",
    )


if __name__ == "__main__":
    main()
