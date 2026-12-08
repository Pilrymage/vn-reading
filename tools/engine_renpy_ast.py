#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read Ren'Py `.rpyc` compiled scripts and pull out dialogue.

`.rpyc` is a "RENPY RPC2" container: a slot table followed by zlib'd pickles.
The first slot holds the script's AST as a pickle of `renpy.ast.*` objects.

Rather than importing Ren'Py, unpickling substitutes a permissive stub for every
`renpy.*` class, so the object graph loads without the engine and can be walked
for nodes that carry dialogue:

    Say(who, what)       a line of dialogue; `what` is the text
    Menu(items)          choices, each item's text is dialogue too
    Label / Jump / If    structure only

This is the documented shape of the Ren'Py AST; only attribute names are relied
on, so minor version differences still work.
"""
from __future__ import annotations

import io
import pickle
import re
import struct
import sys
import zlib
from pathlib import Path

MAGIC = b"RENPY RPC2"


class Stub:
    """Stands in for any renpy.* class; keeps every attribute."""

    def __new__(cls, *a, **k):
        obj = object.__new__(cls)
        obj._args = a
        return obj

    def __init__(self, *a, **k):
        for key, val in k.items():
            setattr(self, key, val)

    def __setstate__(self, state):
        if isinstance(state, tuple) and len(state) == 2:
            d, slots = state
            if isinstance(d, dict):
                self.__dict__.update(d)
            if isinstance(slots, dict):
                self.__dict__.update(slots)
        elif isinstance(state, dict):
            self.__dict__.update(state)

    def __repr__(self) -> str:
        return f"<Stub {getattr(self, 'what', '')!r}>"


# Ren'Py's pickles build these via SETITEMS/ADDITEMS/APPEND, so they must be
# real containers; a plain attribute stub would reject the mutation ops.
# Subclasses, not the builtins: pickle's BUILD needs `obj.__dict__`, which a
# bare dict does not have.
class RevertableDict(dict):
    def __setstate__(self, state):
        if isinstance(state, dict):
            self.update(state)
        elif isinstance(state, tuple):
            for part in state:
                if isinstance(part, dict):
                    self.update(part)


class RevertableSet(set):
    def __setstate__(self, state):
        if isinstance(state, (list, tuple, set)):
            self.update(state)


class RevertableList(list):
    def __setstate__(self, state):
        if isinstance(state, (list, tuple)):
            self.extend(state)


CONTAINERS = {
    "RevertableDict": RevertableDict,
    "RevertableSet": RevertableSet,
    "RevertableList": RevertableList,
}


class StubUnpickler(pickle.Unpickler):
    def find_class(self, module, name):  # noqa: D102
        if name in CONTAINERS:
            return CONTAINERS[name]
        if module.startswith("renpy"):
            return type(name, (Stub,), {})
        if module in ("collections", "builtins", "copyreg"):
            return super().find_class(module, name)
        return type(name, (Stub,), {})

    def persistent_load(self, pid):  # noqa: D102
        return Stub()


def slots(raw: bytes) -> dict[int, tuple[int, int]]:
    """RPC2 slot table: index -> (offset, length)."""
    out: dict[int, tuple[int, int]] = {}
    # the slot table starts immediately after the 10-byte magic, as
    # (index, offset, length) u32 triples, terminated by an all-zero entry
    pos = len(MAGIC)
    while pos + 12 <= len(raw):
        idx, off, ln = struct.unpack_from("<III", raw, pos)
        if idx == 0 and off == 0 and ln == 0:
            break
        if off <= 0 or off >= len(raw) or ln <= 0 or off + ln > len(raw):
            break
        out[idx] = (off, ln)
        pos += 12
    return out


def load_ast_bytes(raw: bytes):
    """Parse a `.rpyc` image already in memory (e.g. read out of an .rpa)."""
    if raw[: len(MAGIC)] != MAGIC:
        return None
    table = slots(raw)
    if 1 not in table:
        return None
    off, ln = table[1]
    blob = raw[off : off + ln]
    try:
        data = zlib.decompress(blob)
    except zlib.error:
        try:
            data = zlib.decompressobj().decompress(blob)
        except zlib.error:
            return None
    try:
        return StubUnpickler(io.BytesIO(data), encoding="utf-8").load()
    except Exception:  # noqa: BLE001
        try:
            return StubUnpickler(io.BytesIO(data), encoding="bytes").load()
        except Exception:  # noqa: BLE001
            return None


def load_ast(path: Path):
    return load_ast_bytes(path.read_bytes())


def walk(node, out: list[dict], depth: int = 0) -> None:
    """Collect Say/Menu dialogue, keeping document order."""
    if depth > 40 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            walk(item, out, depth + 1)
        return
    if isinstance(node, dict):
        for item in node.values():
            walk(item, out, depth + 1)
        return
    if not isinstance(node, Stub):
        return
    what = getattr(node, "what", None)
    who = getattr(node, "who", None)
    if isinstance(what, str) and what.strip():
        out.append(
            {
                "kind": "speech" if isinstance(who, str) and who.strip() else "narration",
                "speaker": who.strip() if isinstance(who, str) else "",
                "text": what.strip(),
            }
        )
    for key, val in list(node.__dict__.items()):
        if key in ("what", "who"):
            continue
        if isinstance(val, (Stub, list, tuple)):
            walk(val, out, depth + 1)


def extract_bytes(raw: bytes) -> list[dict]:
    ast = load_ast_bytes(raw)
    if ast is None:
        return []
    # Ren'Py 8 stores (metadata, statements); older versions store a bare node
    body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
    out: list[dict] = []
    walk(body, out)
    return out


def extract(path: Path) -> list[dict]:
    ast = load_ast(path)
    if ast is None:
        return []
    out: list[dict] = []
    walk(ast, out)
    return out


if __name__ == "__main__":
    total = 0
    for arg in sys.argv[1:]:
        recs = extract(Path(arg))
        chars = sum(len(r["text"]) for r in recs)
        total += chars
        print(f"{Path(arg).name}: {len(recs)} 段 / {chars} 字")
        for r in recs[:3]:
            print(f"   {r['kind']:<10} {r['speaker'][:8]:<8} {r['text'][:50]}")
    print("合计", total, "字")
