#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: reproduce `extract_io.collect()` with per-script grouping (044-IO).

Reads Rio.arc, splits it the *same way* `extract_io.py` does, but keeps a
`script -> records` mapping instead of a flat list, then proves the mapping by
comparing the concatenation against the flat record `data/nitro_records/044-IO.json`.

Also dumps, for every scenario script, the ordered `0x07 <name>` script
transfers found in the un-rotated bytecode, which is the flow evidence used by
`build_io_tree.py`.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract_io import CTRL, RUN, TOK_COLOR, TOK_REF, TOK_SIMPLE, TOK_TERM, clean  # noqa
from extract_io import strip_quotes

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "044-IO.json"
RIO = Path(r"F:\Galgame\_extract\044-IO\Ｉ／Ｏ‐revisionⅡ\Rio.arc")

CJK = re.compile(r"[\u3400-\u9fff]")
ASCII_LETTER = re.compile(r"[A-Za-z]")


def unrot(raw: bytes) -> bytes:
    return bytes((((b >> 2) | (b << 6)) & 0xFF) for b in raw)


def read_index(data: bytes) -> list[tuple[str, int, int]]:
    count = struct.unpack_from("<I", data, 8)[0]
    index_off = struct.unpack_from("<I", data, 12)[0]
    out = []
    for i in range(count):
        base = index_off + i * 17
        name = data[base:base + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, base + 9)
        out.append((name, size, off))
    return out


def collect_grouped() -> list[tuple[str, list[dict]]]:
    """[(script, records)] in archive order, same filters as extract_io."""
    data = RIO.read_bytes()
    groups: list[tuple[str, list[dict]]] = []
    for name, size, off in read_index(data):
        blob = unrot(data[off:off + size])
        recs: list[dict] = []
        pending = ""
        for m in RUN.finditer(blob):
            raw = m.group()[:-1]
            if raw.startswith(b"\x0f\x0f"):
                pending = clean(raw.decode("gbk", "replace").lstrip("\x0f"))
                if len(pending) > 24 or pending[:1] in "{}$@#%" or not pending:
                    pending = ""
                continue
            if b"%K%P" not in raw:
                continue
            if raw.startswith(b"\x0f"):
                body = clean(raw[1:].decode("gbk", "replace"))
            else:
                try:
                    body = strip_quotes(clean(raw.decode("gbk")))
                except UnicodeDecodeError:
                    continue
            if not (CJK.search(body) or ASCII_LETTER.search(body)):
                continue
            if raw.startswith(b"\x0f"):
                recs.append({"kind": "narration", "speaker": "", "text": body})
                pending = ""
            else:
                recs.append({"kind": "speech" if pending else "narration",
                             "speaker": pending, "text": body})
        groups.append((name, recs))
    return groups


def calls(data: bytes, tally: dict[str, tuple[int, int]], name: str) -> list[str]:
    size, off = tally[name]
    raw = unrot(data[off:off + size])
    out = []
    for m in re.finditer(rb"\x07([A-Z0-9]{2,9})\x00", raw):
        out.append(m.group(1).decode())
    return out


def main() -> int:
    groups = collect_grouped()
    flat = [r for r in json.loads(RECORD.read_text(encoding="utf-8"))["records"]]
    seq = [r for _n, recs in groups for r in recs]
    print(f"scripts={len(groups)}  replayed={len(seq)}  record={len(flat)}")
    same_text = len(seq) == len(flat) and all(
        a["text"] == b["text"] and a["speaker"] == b["speaker"] and a["kind"] == b["kind"]
        for a, b in zip(seq, flat))
    print(f"identical to 044-IO.json (text/speaker/kind, same order): {same_text}")
    print(f"chars replayed={sum(len(r['text']) for r in seq)} "
          f"record={sum(len(r['text']) for r in flat)}")
    if not same_text:
        for i, (a, b) in enumerate(zip(seq, flat)):
            if a != b:
                print(f"  first diff at {i}: {a} != {b}")
                break

    data = RIO.read_bytes()
    tally = {n: (s, o) for n, s, o in read_index(data)}
    print("\nper-script records:")
    for name, recs in groups:
        if not recs:
            continue
        n = len(recs)
        c = sum(len(r["text"]) for r in recs)
        who = ",".join(sorted({r["speaker"] for r in recs if r["speaker"]})[:4])
        cl = [x for x in calls(data, tally, name) if x in tally and x != name]
        print(f"  {name:9s} {n:5d} rec {c:7d} ch  next={cl}  spk={who}")
    return 0 if same_text else 1


if __name__ == "__main__":
    raise SystemExit(main())
