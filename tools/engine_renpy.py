#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read Ren'Py `.rpa` archives and pull out the `.rpy`/`.rpyc` script text.

RPA format
----------
    header   "RPA-3.0 <hex offset> <hex key>\n"   (3.0)
             "RPA-3.2 <hex offset> <hex key> <hex key2>\n"
    index    at <offset>: zlib stream of a pickled dict
             { "<name>": [(offset ^ key, length ^ key, b""), ...], ... }

Scripts live as `.rpyc` (compiled) or `.rpy` (source). `.rpyc` needs Ren'Py's
own opcode table, so this reader extracts `.rpy` when present and otherwise
reports the archive as compiled-only, which is honest rather than guessing.
"""
from __future__ import annotations

import pickletools
import re
import zlib
from pathlib import Path

HDR = re.compile(rb"^RPA-(\d)\.(\d) ([0-9a-fA-F]+) ([0-9a-fA-F]+)(?: ([0-9a-fA-F]+))?")


def read_index(raw: bytes) -> dict[str, list[tuple[int, int]]]:
    m = HDR.match(raw[:100])
    if not m:
        raise ValueError("not an RPA archive")
    major, minor = int(m.group(1)), int(m.group(2))
    offset = int(m.group(3), 16)
    key = int(m.group(4), 16)
    key2 = int(m.group(5), 16) if m.group(5) else 0
    if major == 3 and minor >= 2:
        offset ^= key2
    blob = raw[offset:]
    try:
        data = zlib.decompress(blob)
    except zlib.error:
        obj = zlib.decompressobj()
        data = obj.decompress(blob)
    index = _unpickle(data)
    out: dict[str, list[tuple[int, int]]] = {}
    for name, entries in index.items():
        segs = []
        for ent in entries:
            off, length = ent[0] ^ key, ent[1] ^ key
            if key2:
                off ^= key2
            segs.append((off, length))
        out[name] = segs
    return out


def _unpickle(data: bytes):
    """Load a pickled dict without importing the whole pickle surface."""
    import io
    import pickle

    class SafeUnpickler(pickle.Unpickler):
        def find_class(self, module, name):  # noqa: D102
            raise pickle.UnpicklingError(f"blocked {module}.{name}")

    return SafeUnpickler(io.BytesIO(data)).load()


def extract(path: Path) -> dict:
    raw = path.read_bytes()
    index = read_index(raw)
    scripts = {n: s for n, s in index.items() if n.lower().endswith(".rpy")}
    compiled = {n: s for n, s in index.items() if n.lower().endswith(".rpyc")}
    texts: dict[str, str] = {}
    for name, segs in scripts.items():
        data = b"".join(raw[o : o + l] for o, l in segs)
        for enc in ("utf-8", "cp932", "gbk"):
            try:
                texts[name] = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            texts[name] = data.decode("utf-8", "replace")
    return {
        "archive": str(path),
        "entries": len(index),
        "rpy": sorted(scripts),
        "rpyc": sorted(compiled),
        "texts": texts,
    }


def strip_script(src: str) -> list[str]:
    """Keep dialogue-bearing lines from a Ren'Py script.

    Ren'Py stores dialogue as a bare quoted string (`"..."`) or as
    `<speaker> "..."`. Statements such as `scene`, `show`, `play`, `$`, `if`
    and `label` are structure, not prose.
    """
    out: list[str] = []
    for line in src.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith(("scene", "show", "hide", "play", "stop", "with", "image",
                         "define", "transform", "init", "menu", "label", "jump",
                         "call", "return", "if ", "elif", "else", "while", "$",
                         "python", "class", "def ")):
            continue
        m = re.match(r'^(?:(\w+)\s+)?"(.*)"\s*$', s)
        if m:
            who, text = m.group(1) or "", m.group(2)
            out.append(f'{who}\t{text}' if who else text)
    return out


if __name__ == "__main__":
    import sys

    p = Path(sys.argv[1])
    info = extract(p)
    print(f"{p.name}: {info['entries']} entries, rpy={len(info['rpy'])}, rpyc={len(info['rpyc'])}")
    for name in info["rpy"][:3]:
        lines = strip_script(info["texts"][name])
        print(f"\n--- {name} ({len(lines)} dialogue lines) ---")
        for l in lines[:8]:
            print("  ", l[:80])
