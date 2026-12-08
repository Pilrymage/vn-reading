#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Shared loader for the 058-Demonbane structure work.

Reads `nss.npa` from the extracted game folder and returns every `.nss` script
decoded exactly the way `extract_nitronpa.py` decoded it when the flat book was
produced, so any re-ordering done later is applied to the same text.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_npa as N  # noqa: E402
import extract_nitronpa as EN  # noqa: E402

NPA = Path(r"F:\Galgame\_extract\058-Demonbane\nss.npa")
RECORD = TOOLS.parent / "data" / "nitro_records" / "058-Demonbane.json"


def load_nss() -> list[tuple[str, bytes]]:
    raw, h, entries = N.open_npa(NPA)
    out: list[tuple[str, bytes]] = []
    for e in entries:
        if not e.is_file:
            continue
        blob = N.read_entry(raw, h, e)
        if h.encrypted:
            blob = EN.decrypt_totono(blob, h, e)
        if h.compressed:
            import zlib

            try:
                blob = zlib.decompress(blob)
            except zlib.error:
                continue
        elif h.encrypted:
            blob = blob[: e.osize]
        out.append((e.name, blob))
    return out


_DOCS: tuple[list[tuple[str, str]], str] | None = None


def decode_all() -> tuple[list[tuple[str, str]], str]:
    """Decode every script once per process; decoding 11 MiB twice is wasteful."""
    global _DOCS
    if _DOCS is None:
        blobs = load_nss()
        codec = EN.detect_codec([b for _n, b in blobs])
        _DOCS = ([(Path(n).stem, EN.decode_nss(b, codec)) for n, b in blobs], codec)
    return _DOCS
