#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generic KIF dump for 103-Newton: decrypt any archive, sniff payloads, and
hunt for plaintext scene names (`*.cst`) that script code may reference."""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402

TARGETS = ["config.int", "fes.int", "kcs.int", "kx2.int", "qdb.int", "mot.int",
           "ptcl.int"]
NAME_RE = re.compile(rb"[A-Za-z0-9_]{2,40}\.(?:cst|CST|kcs|txt)")


def dump(p: Path, show_names: bool = False) -> None:
    _raw, ents = E.read_kif(p)
    if not E.is_encrypted(ents):
        print(f"{p.name}: plain archive")
        return
    dec, fk, seed = E.decrypt_table(p, ents)
    ok = sum(1 for e in dec[1:] if e["ok"])
    magics = collections.Counter()
    found: collections.Counter = collections.Counter()
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            blob = E.decrypt_data(fh.read(e["len"]), fk)
            magics[blob[:4]] += 1
            for m in NAME_RE.finditer(blob):
                found[m.group(0)] += 1
    print(f"{p.name}: {len(ents)} entries seed={seed:#010x} valid={ok} "
          f"magics={ {k: v for k, v in magics.most_common(6)} }")
    if found:
        print(f"   filename hits ({len(found)}): {found.most_common(20)}")


def hunt_cst_names() -> None:
    p = E.GAME / "scene.int"
    _raw, ents = E.read_kif(p)
    dec, fk, _s = E.decrypt_table(p, ents)
    hits: collections.Counter = collections.Counter()
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            b = E.decrypt_data(fh.read(e["len"]), fk)
            for m in NAME_RE.finditer(b):
                hits[m.group(0)] += 1
    print(f"\nscene.int payload filename hits: {len(hits)}")
    print("  ", hits.most_common(25))
    # commands that look like script calls
    cmds = collections.Counter()
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            b = E.decrypt_data(fh.read(e["len"]), fk)
            if b[:8] != b"CatScene":
                continue
            body = E.split_cst(b)
            if not body:
                continue
            for t, c in E.parse_cst(body):
                if t == 0x30:
                    s = c.decode("cp932", "replace")
                    cmds[s.split(" ")[0]] += 1
    print("  0x30 command verbs:", cmds.most_common(30))


def main() -> None:
    for name in TARGETS:
        p = E.GAME / name
        if p.exists():
            try:
                dump(p)
            except Exception as exc:  # noqa: BLE001
                print(f"{name}: {exc}")
    hunt_cst_names()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
