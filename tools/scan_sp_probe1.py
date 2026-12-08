#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe the `.dbs` files shipped in `Summer Pockets/dat/`.

Hypothesis under test: `.dbs` is the *external text library* the scene pack
points at with `___sp_text_<id>` markers (the chapter file names match the
scene chapter names one-to-one: 10_Prologue / 20_shiroha / ...).

This probe does not assume a format.  It measures:
  A. period-16 / period-32 / period-256 byte histograms  -> repeating XOR key?
  B. LZSS framing after every plausible (offset, key) combination
  C. UTF-16LE CJK ratio of every candidate plaintext
  D. ciphertext-only structure: which byte positions are constant across the
     three language variants of the same table (sfight_character*.dbs)
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
from probe_siglus8 import GAMEEXE_KEY  # noqa: E402

DAT = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\dat")
ELEM_091 = bytes.fromhex("cc cf 57 c8 6b 92 14 90 93 2d b7 16 88 57 15 30")


def period_report(buf: bytes, period: int, label: str) -> None:
    print(f"  -- period {period} ({label})")
    for r in range(period):
        cnt = collections.Counter(buf[i] for i in range(r, min(len(buf), r + period * 4096), period))
        v, c = cnt.most_common(1)[0]
        tot = sum(cnt.values())
        if 100 * c / tot >= 25:
            print(f"     r={r:3d} dominant {v:02X} {100*c/tot:5.1f}%  (n={tot})")


def cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    cjk = sum(1 for ch in text if 0x4E00 <= ord(ch) <= 0x9FFF or 0x3400 <= ord(ch) <= 0x4DBF)
    good = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
    return cjk / len(text), good / len(text)


def try_plain(buf: bytes, label: str) -> None:
    txt = buf.decode("utf-16le", "replace")
    cj, gp = cjk_ratio(txt)
    if cj > 0.05:
        print(f"     [{label}] utf16 cjk={cj:.3f} printable={gp:.3f} :: {txt[:120]!r}")


def main() -> None:
    files = sorted(p for p in DAT.glob("*.dbs"))
    print(f"{len(files)} .dbs files, {sum(p.stat().st_size for p in files)} bytes\n")

    # ---- A. header layout + periodicity on the biggest file -----------------
    big = DAT / "10_Prologue.dbs"
    raw = big.read_bytes()
    print(f"=== {big.name} len={len(raw)}")
    print("  head :", raw[:48].hex(" "))
    period_report(raw[4:], 16, "raw[4:], key aligned to offset 4")
    period_report(raw, 16, "raw, key aligned to offset 0")
    period_report(raw[4:], 32, "raw[4:]")
    print()

    # ---- D. same-table language variants -----------------------------------
    for stem in ("sfight_character", "sfight_skill", "sfight_feed", "sfight_map",
                 "sfight_capture_spot"):
        plain = DAT / f"{stem}.dbs"
        if not plain.exists():
            continue
        a = plain.read_bytes()
        for suf in ("_en", "_ch"):
            alt = DAT / f"{stem}{suf}.dbs"
            if not alt.exists():
                continue
            bb = alt.read_bytes()
            n = min(len(a), len(bb))
            zeros = sum(1 for i in range(n) if a[i] == bb[i])
            print(f"  {stem} vs {stem}{suf}: len {len(a)}/{len(bb)} identical-bytes-in-prefix={zeros}/{n}"
                  f" ({100*zeros/n:.1f}%)")
            if stem == "sfight_character":
                same = [i for i in range(n) if a[i] == bb[i]]
                print("     identical offsets:", same[:40])
    print()

    # ---- B/C. LZSS framing after candidate XOR combinations ---------------
    keys = {
        "SCENE_KEY": S.SCENE_KEY,
        "GAMEEXE_KEY": GAMEEXE_KEY,
        "none": bytes(256),
    }
    elems = {"elem091": ELEM_091, "zero16": bytes(16)}
    for fname in ("chara_name.dbs", "sfight_base.dbs", "10_Prologue.dbs"):
        raw = (DAT / fname).read_bytes()
        print(f"=== {fname} len={len(raw)}")
        for skip in (0, 4, 8):
            body = raw[skip:]
            if len(body) < 16:
                continue
            for kn, key in keys.items():
                for en, el in elems.items():
                    ks = bytes(key[j % 256] ^ el[j % 16] for j in range(256))
                    dec = S.xor_cycle_fast(body, ks)
                    arc, org = struct.unpack_from("<II", dec, 0)
                    ok = 8 <= arc <= len(body) and 33 * 4 <= org <= 64 << 20
                    tag = "LZSS?" if ok else "     "
                    if ok or (skip == 4 and kn != "none"):
                        print(f"   skip={skip} {kn:11s} + {en:8s} arc={arc:>10d} org={org:>10d} {tag}")
                    if skip == 4 and kn == "none" and en == "zero16":
                        try_plain(dec, f"skip{skip}/raw")
        print()


if __name__ == "__main__":
    main()
