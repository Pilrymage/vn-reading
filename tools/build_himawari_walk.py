#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump the bundled walkthrough (`补丁＆附件\中文攻略.html`) as plain text.

The file is a mixed-encoding HTML (a GBK body with some UTF-8 fragments), so
each line is decoded on its own.  Read-only.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

SRC = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -"
           r"\补丁＆附件\中文攻略.html")


def decode_line(b: bytes) -> str:
    for enc in ("utf-8", "gbk", "big5"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("gbk", "replace")


def main() -> int:
    raw = SRC.read_bytes()
    text = "\n".join(decode_line(line) for line in raw.split(b"\n"))
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|td|table)>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    out = Path(__file__).resolve().parent.parent / "data" / "engine_trials" / "_hw_walkthrough.txt"
    out.write_text(text, encoding="utf-8")
    print(f"{out}  {len(text)} chars", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
