#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump the bundled Japanese walkthrough (`攻略.mhtml`) and `language.txt` as text.

MHTML is a MIME multipart: the HTML part is quoted-printable, Shift_JIS.  Both
dumps are read-only helpers for deciding the route structure.
"""
from __future__ import annotations

import email
import html
import quopri
import re
import sys
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -")
OUT = Path(__file__).resolve().parent.parent / "data" / "engine_trials"


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|td|table|pre)>", "\n", text)
    text = re.sub(r"(?i)</t[dh]>", "\t", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text


def mhtml() -> str:
    src = GAME / "补丁＆附件" / "ひまわり -Pebble in the sky- PC版 攻略.mhtml"
    msg = email.message_from_bytes(src.read_bytes())
    chunks = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/html", "text/plain"):
            continue
        payload = part.get_payload(decode=True) or b""
        charset = part.get_content_charset() or "shift_jis"
        for enc in (charset, "cp932", "utf-8", "gbk"):
            try:
                chunks.append(payload.decode(enc))
                break
            except (UnicodeDecodeError, LookupError):
                continue
    return "\n".join(chunks)


def main() -> int:
    raw_html = mhtml()
    text = strip_html(raw_html)
    (OUT / "_hw_walk_jp.txt").write_text(text, encoding="utf-8")
    print(f"_hw_walk_jp.txt {len(text)} chars", file=sys.stderr)

    lang = GAME / "language.txt"
    if lang.exists():
        b = lang.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "cp932", "gbk"):
            try:
                t = b.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            t = b.decode("cp932", "replace")
        (OUT / "_hw_language.txt").write_text(t, encoding="utf-8")
        print(f"_hw_language.txt {len(t)} chars (enc={enc})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
