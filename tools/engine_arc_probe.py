#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Recon probe for the four `unknown .arc` titles (slug `arc`).

Pure read-only inspection: prints header fields and tries the three cheap
index hypotheses.  Nothing is written.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

E = Path(r"F:\Galgame\_extract")
G038 = E / "038-Adabana Odd Tales" / "Adabana Odd Tales"
G080 = E / "080-Kira Kira" / "KIRA☆KIRA 煌煌舞台"
G090 = E / "090-Nanairo Reincarnation" / "ないろリンカネーション"
G106 = E / "106-Yume Miru Kusuri" / "梦见之药"


def head(p: Path, n: int = 64) -> str:
    d = p.read_bytes()[:n]
    hexs = " ".join(f"{b:02x}" for b in d)
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in d)
    return f"{hexs}\n    |{asc}|"


def try_evb(p: Path) -> None:
    import engine_liarsoft as L

    t = L.read_evb(p)
    print(f"  EVB read_evb -> {len(t)} entries")
    if t:
        names = list(t)[:12]
        print("   names:", names)
        sizes = sum(len(v) for v in t.values())
        print(f"   payload {sizes} bytes")
        for n in names[:6]:
            b = t[n]
            print(f"   -- {n} {len(b)}B  head={b[:32]!r}")
            c = L.detect_codec(b)
            ch = L.gsc_chunks(b, c) if c else []
            print(f"      codec={c!r} chunks={len(ch)} first={ch[:3]}")


def try_bgi(p: Path) -> None:
    d = p.read_bytes()
    if d[:12] != b"PackFile    ":
        print(f"  BGI: magic mismatch {d[:12]!r}")
        return
    n = struct.unpack_from("<I", d, 12)[0]
    base = 16 + n * 24
    print(f"  BGI count={n} base={base} filesize={len(d)}")
    rows = []
    for i in range(n):
        o = 16 + i * 24
        name = d[o:o + 16].split(b"\0")[0].decode("cp932", "replace")
        off, size = struct.unpack_from("<II", d, o + 16)
        rows.append((name, off, size))
    print("   first:", rows[:6])
    print("   last :", rows[-3:])
    print("   max_end:", max(o + s for _n, o, s in rows), "sum:", sum(s for _n, o, s in rows))
    txt = [r for r in rows if r[0].lower().endswith((".sc", ".s", ".txt", ".ks", ".bgi", ".scc"))]
    print(f"   text-ish entries: {len(txt)} {[r[0] for r in txt][:20]}")
    ext = {}
    for name, _o, _s in rows:
        e = name.rsplit(".", 1)[-1].lower() if "." in name else "(none)"
        ext[e] = ext.get(e, 0) + 1
    print("   ext hist:", sorted(ext.items(), key=lambda kv: -kv[1])[:12])


def try_silky(p: Path) -> None:
    d = p.read_bytes()
    n = struct.unpack_from("<I", d, 0)[0]
    print(f"  silky? n={n} filesize={len(d)} rest16={d[4:20].hex(' ')}")
    # hypothesis: entry = 1 byte len + 12 byte name + u32 + u32 + u16  (23B)
    for esz in (17, 18, 20, 21, 22, 23, 24, 25, 28):
        base = 4 + n * esz
        if base >= len(d):
            continue
        # sample: first entry name bytes
        print(f"   try esz={esz} base={base} first16={d[4:20].hex(' ')}")


def main() -> None:
    targets = [
        ("090/chs.pck", G090 / "chs.pck", "evb"),
        ("090/Script.arc", G090 / "Script.arc", "silky"),
        ("090/data.arc", G090 / "data.arc", "silky"),
        ("038/script.arc", G038 / "script.arc", "silky"),
        ("038/data.arc", G038 / "data.arc", "silky"),
        ("080/data01000.arc", G080 / "data01000.arc", "bgi"),
        ("080/data03000.arc", G080 / "data03000.arc", "bgi"),
        ("080/sysprg.arc", G080 / "sysprg.arc", "bgi"),
        ("080/system.arc", G080 / "system.arc", "bgi"),
        ("080/KIRA.chs", G080 / "KIRA.chs", "bgi"),
    ]
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    for label, p, kind in targets:
        if want and want not in label:
            continue
        print(f"=== {label}  ({p.stat().st_size} B)")
        print("   " + head(p))
        try:
            if kind == "evb":
                try_evb(p)
            elif kind == "bgi":
                try_bgi(p)
            else:
                try_silky(p)
        except Exception as exc:  # noqa: BLE001
            print(f"   !! {type(exc).__name__}: {exc}")
        print()


if __name__ == "__main__":
    main()
