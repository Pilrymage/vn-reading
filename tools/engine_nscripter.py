#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""NScripter script parsing with choice-aware control flow.

`月姬`-style scripts interleave two layers:

    *f116a                                  one scene slot
        gosub *s116a                        play the scene (text lives elsewhere)
        if %cleared!=0 goto *f117
        select "1、可能是爱尔奎特。", *f118,
               "2、可能是希尔学姐。", *f119

The menu belongs to *this* scene slot, so it must be emitted at that point in
the reading order — not hoisted to the front. Parsing therefore walks the file
block by block: text and choices from a block are emitted together, and the
routing commands (`goto`/`gosub`/`skip`) are dropped because they carry no
prose.
"""
from __future__ import annotations

import re
from pathlib import Path

XOR = 0x84
CMD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*(?=[,\s\"]|$)")
SPEAKER = re.compile(r"^`([^`]*)`\s*(.*)$")
# `Killer Queen` marks the speaker inline instead of using a backtick line:
#
#     [总一/]「台词」          the name, then a voice slot that may be empty
#     [总一/08100010]「台词」  name + voice id
#     [/08100010]「台词」      no name: the character is still unnamed here
#
# Without this the name survives as literal text in every line.
INLINE_SPEAKER = re.compile(r"^\[([^\[\]/]{0,16})/([0-9A-Za-z_]*)\](.*)$", re.S)
# `Rose Guns Days` names the speaker in a comment line above the dialogue:
#
#     ;【ローズ】
#     ros「まずは基本中の基本っ。」\
#
# 26,770 such markers name 133 characters, so they are the authoritative
# speaker source for that script; the `ros` prefix is a voice id, not a name.
COMMENT_SPEAKER = re.compile(r"^;【(.+?)】$")

CONFIG_ONLY = {"stralias", "numalias", "defsub", "getparam", "menuset", "rmenu"}

UI_LINES = {
    "!sd", "该场景曾显示过。", "跳过吗？", "２、不跳过", "１、跳过",
    "要跳过么？",
}
# The engine's "scene already seen — skip?" dialog. These lines always name the
# scene inside 「」 or 【】, or are the bare buttons; a story line that merely
# contains the word 跳过 (e.g. 「……直接跳过那些寒暄」) must survive.
UI_SKIP_PAT = re.compile(
    r"^(?:该场景|这个场景|在)?.{0,40}[「【].{1,60}[」】].{0,10}已经显示。?$"
    r"|^(?:该场景|这个场景).{0,40}已经显示。?$"
    r"|^(?:要|想要)?跳过(?:么|吗)？?$"
    r"|^你已经度过.{0,24}跳过吗？?$"
    r"|^[１２12]、(?:不)?跳过。?$"
)
UI_PAT = re.compile(r"^#?[0-9a-fA-F]{6}$|^!\w+$")
# Lines that survive as "text" but carry no words: the `~` command renders a
# rule across the text box, and a lone bracket is the remnant of a split line.
JUNK_PAT = re.compile(r"^[~\-=_*#\s]{1,4}$|^[「」『』（）()]{1,2}$")

# commands that only route control flow
FLOW = {
    "goto", "gosub", "return", "skip", "if", "notif", "mov", "inc", "dec",
    "add", "sub", "mul", "div", "mod", "jumpf", "jumpb", "jump", "selgosub",
    "resettimer", "click", "wait", "waittimer", "delay", "br", "erasetextwindow",
    "setwindow", "textclear", "texthide", "textshow", "csp", "lsp", "vsp", "sp",
    "bg", "ld", "cl", "blt", "wave", "wavestop", "bgm", "mp3", "mp3loop",
    "mp3stop", "se", "movie", "effect", "effectblank", "monocro", "quakex",
    "quakey", "rubyon", "rubyoff", "savedir", "savegame", "loadgame", "reset",
    "end", "caption", "versionstr", "nsa", "game", "humanz", "automode_time",
    "textspeed", "windoweffect", "killmenu", "setcursor", "fileexist", "nsa",
}


def _choose_line(line: bytes) -> str:
    """Decode one line, preferring the encoding that yields real prose.

    Trying GBK first is wrong for a script that mixes a Chinese patch with
    Japanese system messages: CP932 bytes almost always *also* decode as valid
    GBK, so the Japanese comes out as rare-kanji noise (`第１ステータス` →
    `戞侾僗僥乕僞僗`) while the Chinese looks perfect. Both candidates are scored
    and the less-mojibake one wins, which keeps the Chinese Chinese and the
    Japanese Japanese.
    """
    candidates: list[str] = []
    for enc in ("gbk", "cp932", "utf-8"):
        try:
            candidates.append(line.decode(enc))
        except UnicodeDecodeError:
            continue
    if not candidates:
        return line.decode("gbk", "replace")
    if len(candidates) == 1:
        return candidates[0]
    import engine_nitroplus as _NP

    return min(candidates, key=_NP._mojibake_score)


def decode_nsc(raw: bytes) -> str:
    """Decode an NScripter script, handling mixed-encoding bundles.

    `nscript.dat` is XOR-0x84 CP932. A Chinese patch may instead ship a plain
    `0.txt` that is GBK for most of its length but ends with a CP932 fragment,
    so a whole-file decode fails; those are decoded line by line.
    """
    head = raw[:1]
    data = raw if head in (b";", b"*", b'"') else bytes(b ^ XOR for b in raw)

    for enc in ("cp932", "gbk", "utf-8", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue

    out: list[str] = []
    for line in data.splitlines(keepends=True):
        out.append(_choose_line(line))
    return "".join(out)


def drop_broken(text: str) -> str:
    """Remove lines the mixed-encoding decoder could not resolve.

    `0.txt` switches encoding mid-file (GBK body, CP932 tail). At the seam a
    multi-byte character can be split, yielding U+FFFD; such a line carries no
    recoverable meaning, so it is dropped rather than shown as debris.
    """
    if "\ufffd" not in text:
        return text
    return "\n".join(l for l in text.splitlines() if "\ufffd" not in l)


def strip_inline(text: str) -> str:
    """Remove NScripter's in-text control marks.

    `@` is a line break *inside* one text box and `/` is a click-to-continue at
    the end of one, so both are layout rather than content: keeping them leaves
    `…だった。@` littered through every paragraph of `Higanbana` and
    `Rose Guns Days`. Deleting a mid-sentence `@` rejoins the two halves into
    the sentence the author wrote; a trailing `/` is dropped the same way.

    A backslash terminates the text line, so anything after it is engine code
    or a trailing comment (`…？！」\\;＜青ハゲ`) and must be cut, not joined.
    """
    text = text.split("\\", 1)[0]
    text = re.sub(r"!w\d+", "", text)
    text = re.sub(r"%[A-Za-z_][A-Za-z0-9_]*", "", text)
    text = text.replace("@", "")
    text = re.sub(r"/+\s*$", "", text)
    return text.strip("\u3000 \t").rstrip()


def parse_choices(stmt: str) -> list[str]:
    """Pull the option labels out of a `select`/`selgosub` statement."""
    opts = re.findall(r'"([^"]*)"', stmt)
    out = []
    for raw in opts:
        body = strip_inline(raw)
        # drop the leading full-width space and the numbering is kept on purpose
        body = body.strip("\u3000 ")
        if not body or body in UI_LINES or UI_PAT.match(body) or UI_SKIP_PAT.match(body):
            continue
        out.append(body)
    return out


def parse_script(text: str) -> list[dict]:
    """Walk the script linearly, emitting text and choices in reading order."""
    out: list[dict] = []
    speaker = ""
    in_define = False
    # a `;【名前】` comment names the speaker for the lines that follow it
    pending_name = ""
    # collect a multi-line `select` statement
    pending: list[str] = []
    for raw in text.splitlines():
        s = raw.rstrip("\r").strip()

        # A line the mixed-encoding decode could not resolve carries U+FFFD and
        # no recoverable meaning. Dropping it here (rather than in each caller)
        # keeps the guarantee for every builder, including the route and tree
        # books that parse scene bodies straight from `split_slots`.
        if "\ufffd" in s:
            continue

        if pending:
            pending.append(s)
            if not s.endswith(","):
                stmt = " ".join(pending)
                for opt in parse_choices(stmt):
                    out.append({"kind": "choice", "speaker": "", "text": opt})
                pending = []
            continue

        if s.startswith(";"):
            m = COMMENT_SPEAKER.match(s)
            if m:
                pending_name = m.group(1).strip()
            continue
        if not s or s[0] in ";*" or s.startswith("//"):
            if s.startswith("*"):
                in_define = s[1:].split()[0].lower() in ("define", "config", "header") if len(s) > 1 else False
            continue
        if in_define:
            continue
        if s == "\\":
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            continue

        m = SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = strip_inline(m.group(2).strip().strip('"'))
            if rest:
                out.append({"kind": "text", "speaker": speaker, "text": rest})
            continue

        cm = CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in parse_choices(s):
                        out.append({"kind": "choice", "speaker": "", "text": opt})
                else:
                    pending = [s]
                continue
            continue

        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body = strip_inline(s)
        if (
            not body
            or body in UI_LINES
            or UI_PAT.match(body)
            or UI_SKIP_PAT.match(body)
            or JUNK_PAT.match(body)
        ):
            continue

        # a stray option row: `text", *label,`
        m_route = re.search(r'"?\s*,\s*\*([A-Za-z0-9_]+)\s*,?\s*$', body)
        body = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body).strip().strip('"').strip()
        if not body:
            continue
        # `ros「…」` — a voice id glued to the line; the comment above holds the
        # real name, so strip the id and attach that name instead.
        m_id = re.match(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(])", body)
        if m_id and pending_name:
            body = body[m_id.end():].lstrip()
            out.append({"kind": "speech", "speaker": pending_name, "text": body})
            continue
        out.append(
            {
                "kind": "choice" if m_route else "text",
                "speaker": pending_name or speaker,
                "text": body,
            }
        )
    return out


def split_bracket_speakers(records: list[dict]) -> list[dict]:
    """Turn `[名字/语音号]台词` into a proper speaker field.

    Done as a post-pass so `parse_script()` stays a plain line walker: the
    inline form is a presentation detail of one engine, not a control-flow
    construct. Only a record that *starts* with a bracket and whose bracket has
    the `name/` or `/digits` shape is rewritten, so a line of prose that merely
    begins with `[` is left alone.
    """
    out: list[dict] = []
    for rec in records:
        text = rec.get("text") or ""
        if text.startswith("["):
            m = INLINE_SPEAKER.match(text)
            if m:
                name = m.group(1).strip()
                rest = (m.group(3) or "").strip("\u3000 ")
                if not rest:
                    continue
                kind = "speech" if rest.startswith(("「", "『", "（", "(")) else rec.get("kind", "text")
                out.append({**rec, "kind": kind, "speaker": name, "text": rest})
                continue
        out.append(rec)
    return out


def trim_leading_system(text: str) -> str:
    """Drop the engine/menu layer that precedes the story entry point.

    `月姬` packs the define block, the title/gallery/option menus and hundreds
    of `*fNNN` routing blocks ahead of the scenario in the same file, so the
    first ten thousand lines are choices and system commands with no prose.
    The story proper begins at `*gamestart`; everything before it is skipped.
    """
    m = re.search(r"^\*gamestart\b", text, re.M)
    if not m:
        return text
    # keep the option menus out but retain the story that follows
    return text[m.start() :]


def read(path: Path) -> list[dict]:
    text = trim_leading_system(decode_nsc(path.read_bytes()))
    return split_bracket_speakers(parse_script(text))


if __name__ == "__main__":
    import sys
    import collections

    recs = read(Path(sys.argv[1]))
    print(len(recs), dict(collections.Counter(r["kind"] for r in recs)))
    for r in recs[:20]:
        print(f'{r["kind"]:<8} {r["text"][:64]!r}')
