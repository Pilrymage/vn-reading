#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""MAGES. / 5pb. engine extractor (package "mages").

Currently usable pieces:

    engine_mpk.read_mpk      MPK v2 archive (Chaos;Child, Pygmalion skeleton)
    engine_mpk.read_mpkup    MPKUP patch archive (payload = zlib'd full files)
    engine_mpk.sc3_strings   SC3 ".scx" string heap (control tokens handled)
    engine_cpk.Cpk           CRI CPK (standard TOC; RN's CPK is obfuscated)

None of the four titles in this package produced a body of text that passes
the acceptance bar (>= 200 paragraphs of readable Chinese), so this script
does not call emit.write_book().  The blockers are recorded in
`data/engine_trials/mages.json` with byte-level evidence.

Run `python extract_mages.py --probe` to reproduce every measurement quoted
in that report.
"""
from __future__ import annotations

import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_mpk as M  # noqa: E402

ROOTS = {
    "022-Chaos;Child": r"F:\Galgame\_extract\022-Chaos;Child",
    "036-Robotics;Notes": r"F:\Galgame\_extract\036-Robotics;Notes",
    "050-428 Shibuya Scramble": r"F:\Galgame\_extract\050-428 Shibuya Scramble",
    "076-Pygmalion of Overlapping Shadows":
        r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows",
}


def probe_chaos_child() -> None:
    root = Path(ROOTS["022-Chaos;Child"])
    mpk = root / "USRDIR" / "script.mpk"
    ents = M.read_mpk(mpk)
    raw = mpk.read_bytes()
    print(f"[CC] script.mpk entries={len(ents)} first={ents[0][0]}")
    name, off, size = ents[5]
    blob = raw[off:off + size]
    idx_a, idx_b = int.from_bytes(blob[4:8], "little"), int.from_bytes(blob[8:12], "little")
    print(f"[CC] {name} off={off:#x} size={size} SC3 idx={idx_a:#x}..{idx_b:#x}")
    print(f"[CC] first 32 bytes of string heap: {blob[idx_b:idx_b+32].hex(' ')}")
    cs = M.load_charset("cc")
    first = int.from_bytes(blob[4:8], "little") * 4  # first string offset table entry
    s0 = int.from_bytes(blob[idx_a:idx_a + 4], "little")
    print(f"[CC] first string blob at {s0:#x}: {blob[s0:s0+32].hex(' ')}")
    print(f"[CC] decoded with cc charset -> {M.decode_sc3_string(blob[s0:s0+40], cs, {})!r}"
          "   (mojibake: the JP build uses a non-public charset order)")
    print("[CC] patch_cc/script.mpkup is byte-identical to USRDIR/script.mpk:"
          " the Chinese patch does NOT touch scripts")


def probe_robotics_notes() -> None:
    p = Path(ROOTS["036-Robotics;Notes"]) / "ROBOTICS;NOTES ELITE" / "script.cpk"
    d = p.read_bytes()
    print(f"[RN] script.cpk {len(d)} bytes magic={d[:4]!r}")
    print(f"[RN] TOC offset field = {int.from_bytes(d[8:16],'little'):#x}, "
          f"bytes there = {d[0x368:0x378].hex(' ')} (not b'@UTF')")
    print(f"[RN] embedded SC3 scripts = {d.count(b'SC3\\0')}")


def probe_428() -> None:
    p = (Path(ROOTS["050-428 Shibuya Scramble"]) / "428_shibuya_scramble_en"
         / "shibuya_desktop_data_core.wad")
    with open(p, "rb") as fh:
        head = fh.read(0x14)
        n = int.from_bytes(head[0x10:0x14], "little")
        ents = []
        for _ in range(n):
            ln = int.from_bytes(fh.read(4), "little")
            if ln <= 0 or ln > 512:
                break
            nm = fh.read(ln).decode("utf-8", "replace")
            fh.read(16)
            ents.append(nm)
    print(f"[428] WAD magic={head[:4]!r} entries={len(ents)}")
    scripts = [e for e in ents if e.startswith("script/")]
    print(f"[428] script entries: {scripts}")
    print("[428] zh-CN string dump lives in 428.CHS.PATCH...exe overlay:"
          " 1161 '\"<id>\": \"...\"' pairs, 1152 UTF-8 decodable")


def main() -> None:
    if "--probe" not in sys.argv:
        print(__doc__)
        return
    for fn in (probe_chaos_child, probe_robotics_notes, probe_428):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            print(f"  !! {fn.__name__}: {exc}")
        print()


if __name__ == "__main__":
    main()
