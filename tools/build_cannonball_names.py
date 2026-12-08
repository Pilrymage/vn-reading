#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""042-Cannonball: decode the `gfNNN.wcg` name plates out of the EVB.

`^gNNN` in a `.gsc` chunk is the *speaker slot*; the name the game shows is a
picture, `gfNNN.wcg`.  The Chinese patch's EVB carries 155 of them, so the slot
numbers in the book can be mapped to the names the game actually displays —
but only by reading those pictures, never by guessing from the dialogue.

This script decodes every plate and writes contact sheets (sorted by slot,
6 columns per sheet) plus one PNG per plate into a directory, so the sheets can
be read and the `SLOTS_042` table in `build_cannonball.py` filled in.

    python build_cannonball_names.py --out %TEMP%\cb_names
    python build_cannonball_names.py --out %TEMP%\cb_names --only 036 039 056

Uses `engine_liarsoft_names.decode_wcg` / `write_png` (the WCG container
decoder from the 039/043 work); this script only feeds it EVB entries.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_names as N  # noqa: E402

EVB = Path(r"F:\Galgame\_extract\042-Cannonball\cannonball.r514783")
COLS, ROWS, SCALE, GAP = 6, 12, 2, 6


def load_plates(only: set[str] | None = None) -> dict[str, tuple[int, int, bytearray]]:
    files = E.read_evb(EVB)
    names = sorted((n for n in files if n.startswith("gf") and n.endswith(".wcg")),
                   key=lambda n: int(n[2:5]))
    out: dict[str, tuple[int, int, bytearray]] = {}
    for nm in names:
        slot = nm[2:5]
        if only and slot not in only:
            continue
        try:
            out[slot] = N.decode_wcg(files[nm])
        except Exception as exc:                      # noqa: BLE001
            print(f"  ! {nm}: {exc}")
    return out


def sheet(slots: list[str], plates: dict[str, tuple[int, int, bytearray]]) -> tuple[int, int, bytearray]:
    cell_w = max(plates[s][0] for s in slots) * SCALE + GAP
    cell_h = max(plates[s][1] for s in slots) * SCALE + GAP
    w, h = cell_w * COLS, cell_h * ROWS
    canvas = bytearray(w * h * 4)
    for i in range(3, len(canvas), 4):
        canvas[i] = 255                                 # opaque black
    for k, slot in enumerate(slots[:COLS * ROWS]):
        pw, ph, bgra = plates[slot]
        cx = (k % COLS) * cell_w + 2
        cy = (k // COLS) * cell_h + 2
        for y in range(ph * SCALE):
            sy = y // SCALE
            for x in range(pw * SCALE):
                sx = x // SCALE
                si = (sy * pw + sx) * 4
                a = bgra[si + 3]
                di = ((cy + y) * w + cx + x) * 4
                for c in range(3):
                    canvas[di + c] = bgra[si + 2 - c] * a // 255
                canvas[di + 3] = 255
    return w, h, canvas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    out = Path(args.out) if args.out else Path(sys.argv[0]).resolve().parent / "_cb_plates"
    out.mkdir(parents=True, exist_ok=True)
    only = set(args.only) if args.only else None
    plates = load_plates(only)
    print(f"plates: {len(plates)}  -> {out}")
    for slot, (pw, ph, bgra) in sorted(plates.items()):
        N.write_png(out / f"gf{slot}.png", pw, ph, bgra)
    slots = sorted(plates)
    per = COLS * ROWS
    for i in range(0, len(slots), per):
        chunk = slots[i:i + per]
        w, h, canvas = sheet(chunk, plates)
        p = out / f"sheet{i // per + 1}.png"
        N.write_png(p, w, h, canvas, bg=(0, 0, 0))
        print(f"  {p.name}  {w}x{h}  cells (row-major, {COLS} per row):")
        for r in range(0, len(chunk), COLS):
            print("     " + "  ".join(f"gf{s}" for s in chunk[r:r + COLS]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
