#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe, part 2: remaining engines with a countable index.

Each entry prints the authority count, and where cheap, how many of those units
carry text.  Nothing is written; nothing is rebuilt.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

E = Path(r"F:\Galgame\_extract")


def show(book: str, label: str, n: int, detail: str = "") -> None:
    print(f"#### {book}\n   {label} = {n}   [{detail}]")


def count_glob(book, base: Path, pattern: str, label: str) -> None:
    if not base.is_dir():
        show(book, label, 0, f"missing dir {base}")
        return
    files = sorted(base.rglob(pattern))
    show(book, label, len(files), f"bytes={sum(f.stat().st_size for f in files)} sample={[f.name for f in files[:3]]}")


# ---- 101 Maggot Baits: YSTB .ypf -------------------------------------------------
def maggot():
    import engine_misc_ystb as Y  # noqa: F401
    for cand in ("entries", "read_index", "read_ypf", "list_entries"):
        if hasattr(Y, cand):
            print("   ystb api:", cand)
            break
    p = E / "101-Maggot Baits" / "Maggotbaits" / "pac" / "bn.ypf"
    raw = p.read_bytes()
    print(f"#### 101-Maggot Baits\n   bn.ypf bytes={len(raw)} head={raw[:16].hex()}")
    if raw[:4] == b"YSTB":
        cnt = struct.unpack_from("<I", raw, 8)[0]
        show("101-Maggot Baits", "YSTB 条目", cnt, "u32@8")


# ---- 076 Pygmalion: MPK ----------------------------------------------------------
def pygmalion():
    import engine_mpk as M
    p = E / "076-Pygmalion of Overlapping Shadows" / "愿望的碎片与白银契约者" / "Scenario.mpk"
    for fn in ("read_mpk", "parse_mpk", "open_mpk"):
        if hasattr(M, fn):
            print("   mpk api:", fn)
    try:
        items = M.read_mpk(p) if hasattr(M, "read_mpk") else None
    except Exception as exc:  # noqa: BLE001
        print("   mpk read failed", exc)
        items = None
    if items:
        names = list(items) if isinstance(items, dict) else [getattr(i, "name", str(i)) for i in items]
        msc = [n for n in names if str(n).lower().endswith(".msc")]
        show("076-Pygmalion of Overlapping Shadows", ".msc 脚本", len(msc), f"members={len(names)}")


# ---- 025 Island: KIF (Blowfish) --------------------------------------------------
def island():
    import engine_cs2_newton as CN
    p = E / "025-Island" / "ISLAND" / "cnscene.int"
    raw, ents = CN.read_kif(p)
    enc = CN.is_encrypted(ents)
    print(f"#### 025-Island\n   KIF entries={len(ents)} encrypted={enc} bytes={len(raw)}")
    if enc:
        ents2, filekey, seed = CN.decrypt_table(p, ents)
        cst = [e for e in ents2 if b"." in e["name"] and e["name"].split(b".")[-1].lower() == b"cst"]
        show("025-Island", ".cst 条目", len(cst), f"seed={seed} other={len(ents2) - len(cst)}")


# ---- 093 Symphonic Rain ---------------------------------------------------------
def symphonic():
    for base in (E / "093-Symphonic Rain" / "Symphonic Rain").glob("*.pak"):
        if "Script" in base.name:
            raw = base.read_bytes()
            print(f"#### 093-Symphonic Rain\n   {base.name} bytes={len(raw)} head={raw[:24].hex()}")


# ---- 034 Flowers / 077 Aoishiro / 026 Hapymaher ---------------------------------
def misc_counts():
    count_glob("077-Aoishiro", E / "077-Aoishiro" / "Aoishiro" / "StreamingAssets" / "SCRIPT" / "AS_zh_cn", "*.as", ".as 脚本")
    count_glob("026-Hapymaher", E / "026-Hapymaher" / "Hapymaher", "*.ps3", ".ps3 脚本")
    for cand in E.glob("034-Flowers/**/script.iga"):
        raw = cand.read_bytes()
        print(f"#### 034-Flowers\n   {cand.name} bytes={len(raw)} head={raw[:24].hex()}")


for fn in (maggot, pygmalion, island, symphonic, misc_counts):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        import traceback
        print(f"!! {fn.__name__}: {exc}")
        traceback.print_exc(limit=1)
