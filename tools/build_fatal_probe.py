#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe pass 2 for Fatal Twelve: per-label partition + branch edges."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_renpy as RN  # noqa: E402
import engine_renpy_ast as RA  # noqa: E402
import extract_renpy as ER  # noqa: E402

ARCHIVE = Path(r"F:\Galgame\_extract\075-Fatal Twelve\Fatal Twelve\game\scenario.rpa")
RECORD = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / "075-Fatal Twelve.json"


def norm(recs: list[dict]) -> list[tuple[str, str, str]]:
    return [(r["kind"], ER.clean_speaker(r.get("speaker", "")), r["text"])
            for r in recs if r.get("text")]


def scan(node, seen: set[int], labels: list, edges: list, depth: int = 0) -> None:
    """Walk the AST collecting Label nodes and jump/call targets, cycle-safe."""
    if depth > 60 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for x in node:
            scan(x, seen, labels, edges, depth + 1)
        return
    if not isinstance(node, RA.Stub):
        return
    if id(node) in seen:
        return
    seen.add(id(node))
    name = type(node).__name__
    if name == "Label":
        labels.append(node)
    elif name == "Jump":
        edges.append(str(getattr(node, "target", "")))
    elif name == "Call":
        edges.append("call:" + str(getattr(node, "label", "")))
    for v in list(node.__dict__.values()):
        if isinstance(v, (RA.Stub, list, tuple)):
            scan(v, seen, labels, edges, depth + 1)


def main() -> int:
    raw = ARCHIVE.read_bytes()
    idx = RN.read_index(raw)
    rec = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    flat = norm(rec)

    total_ok = 0
    for path, segs in idx.items():
        blob = b"".join(raw[o:o + ln] for o, ln in segs)
        ast = RA.load_ast_bytes(blob)
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        whole: list[dict] = []
        RA.walk(body, whole)
        whole_n = norm(whole)
        labels, edges = [], []
        scan(body, set(), labels, edges)

        pos, ok_all = 0, True
        rows = []
        for lab in labels:
            got: list[dict] = []
            RA.walk(getattr(lab, "block", None), got)
            g = norm(got)
            ok = whole_n[pos:pos + len(g)] == g
            ok_all &= ok
            rows.append((getattr(lab, "name", "?"), len(g), ok))
            if ok:
                pos += len(g)
        covered = pos == len(whole_n)
        total_ok += bool(ok_all and covered)

        if not (ok_all and covered) or "011" in path or "012" in path or "NG" in path:
            print(f"\n--- {path}: whole={len(whole_n)} labels={len(labels)} "
                  f"labelwise_ok={ok_all} covered={covered}")
            for nm, n, ok in rows:
                print(f"    {nm:26s} {n:5d} {'ok' if ok else 'MISMATCH'}")
            uniq = sorted({e for e in edges if e and not e.startswith("call:_")})
            print("    edges:", uniq[:24])

    print(f"\n{total_ok}/{len(idx)} files labelwise-consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
