#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Two follow-ups on 103-Newton's `scene.int`:

A. recover the 4 CSTL blobs whose `u8`-length walk desyncs;
B. crack the KIF name obfuscation (498 entries must decode to `.cst`).
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402
from extract_newton import cstl_header, walk_records  # noqa: E402


def load_blobs():
    p = E.GAME / "scene.int"
    _raw, ents = E.read_kif(p)
    dec, filekey, _seed = E.decrypt_table(p, ents)
    out = []
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            out.append((e, E.decrypt_data(fh.read(e["len"]), filekey)))
    return dec, out


def diagnose(blobs) -> None:
    print("=== A. desync diagnosis")
    for e, b in blobs:
        if b[:4] != b"CSTL":
            continue
        pos, tags = cstl_header(b)
        nmsg = b[pos]
        recs, endpos, exact = walk_records(b, pos + 1)
        if exact and len(recs) == nmsg * 4:
            continue
        print(f"\n entry#{e['i']} len={len(b)} tags={tags} nmsg={nmsg} "
              f"recs={len(recs)} exact={exact} stopped@{endpos} "
              f"spare={len(b)-endpos}")
        # look for the byte that broke it
        if endpos < len(b):
            n = b[endpos]
            print(f"   failing len byte={n:#04x} ({n}) remaining={len(b)-endpos-1}")
            print(f"   context {b[max(0,endpos-24):endpos+24].hex(' ')}")
        print(f"   0xff count={b.count(0xff)}  0x00 count={b.count(0)}")
        if 0xff in b:
            i = b.index(0xff)
            print(f"   0xff at {i}: {b[max(0,i-16):i+24].hex(' ')}")
        print(f"   first 3 recs: {[r.decode('utf-8','replace')[:18] for r in recs[:3]]}")


def names(dec, blobs) -> None:
    print("\n=== B. name obfuscation search")
    cstl_idx = {e["i"] for e, b in blobs if b[:4] == b"CSTL"}
    probe = [e for e in dec[1:60] if e["i"] not in cstl_idx and e["ok"]]
    print(f"   CatScene entries to test: {len(probe)}")
    vc = E.read_vcode()
    best = []
    for sname, sbytes in E.vcode_strings(vc).items():
        for feed in (24, 16, 8, 0):
            for inv_loop in (False, True):
                for inv_final in (False, True):
                    for magic in (0x04C11DB7, 0xEDB88320):
                        toc = E.toc_seed(sbytes, feed=feed, inv_loop=inv_loop,
                                         inv_final=inv_final, magic=magic)
                        hits = 0
                        for e in probe:
                            nm = E.unobfuscate_name(
                                e["name_raw"], (toc + e["i"]) & 0xFFFFFFFF)
                            if nm.lower().endswith(b".cst"):
                                hits += 1
                        best.append((hits, toc,
                                     f"{sname}/feed{feed}/loop{inv_loop}/"
                                     f"fin{inv_final}/magic{magic:#x}"))
    best.sort(reverse=True)
    for row in best[:8]:
        print(f"   {row[0]}/{len(probe)}  toc={row[1]:#010x}  {row[2]}")
    hits, toc, how = best[0]
    if hits:
        print(f"\n   winner {how}")
        allc = 0
        exts = collections.Counter()
        for e in dec[1:]:
            if not e["ok"]:
                continue
            nm = E.unobfuscate_name(e["name_raw"], (toc + e["i"]) & 0xFFFFFFFF)
            s = nm.decode("latin1")
            allc += s.lower().endswith(".cst")
            if "." in s:
                exts[(s.rsplit(".", 1)[-1], e["i"] in cstl_idx)] += 1
        print(f"   all 833 names ending .cst: {allc}")
        print(f"   ext x isCSTL: {exts.most_common(12)}")
        for e in dec[1:14]:
            nm = E.unobfuscate_name(e["name_raw"], (toc + e["i"]) & 0xFFFFFFFF)
            print(f"    #{e['i']:<4} {nm.decode('latin1'):26s} "
                  f"{'CSTL' if e['i'] in cstl_idx else 'scene'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    dec, blobs = load_blobs()
    diagnose(blobs)
    names(dec, blobs)
