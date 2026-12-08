#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Whole-install scan for large CJK payloads (UTF-16LE runs and GBK runs).

Task requirement: scan *every* file under the install root regardless of
extension and rank candidates by `hits * avg_run_len`.

Two independent detectors, both numpy-vectorised so 8 GB is a few minutes:

  UTF-16LE  every CJK ideograph is a `uint16` in [0x4E00,0x9FFF] / [0x3400,0x4DBF].
            Count maximal runs of >= MIN_RUN such words, at both byte alignments.
  GBK       GB2312 hanzi are the byte pairs `0xB0..0xF7` + `0xA1..0xFE`.
            Count maximal runs of >= MIN_RUN such pairs, at both byte phases.

Output: JSON with per-file stats plus a ranked top list.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

MIN_RUN = 8
CHUNK = 32 << 20
OVERLAP = 64


def _runs(mask: np.ndarray) -> tuple[int, int, int]:
    """Return (num_runs, total_len, max_len) of maximal True runs."""
    if mask.size == 0:
        return 0, 0, 0
    m = mask.astype(np.int8)
    d = np.diff(np.concatenate(([0], m, [0])))
    starts = np.flatnonzero(d == 1)
    ends = np.flatnonzero(d == -1)
    if starts.size == 0:
        return 0, 0, 0
    lens = ends - starts
    keep = lens >= MIN_RUN
    if not keep.any():
        return 0, 0, 0
    lens = lens[keep]
    return int(lens.size), int(lens.sum()), int(lens.max())


def _utf16(buf: np.ndarray) -> tuple[int, int, int]:
    hits = chars = longest = 0
    n = (buf.size // 2) * 2
    if n < 2 * MIN_RUN:
        return 0, 0, 0
    for align in (0, 1):
        body = buf[align:align + ((n - align) // 2) * 2]
        if body.size < 2 * MIN_RUN:
            continue
        u = body.view("<u2")
        cjk = ((u >= 0x4E00) & (u <= 0x9FFF)) | ((u >= 0x3400) & (u <= 0x4DBF))
        h, c, m = _runs(cjk)
        hits += h
        chars += c
        longest = max(longest, m)
    return hits, chars, longest


def _gbk(buf: np.ndarray) -> tuple[int, int, int]:
    hits = chars = longest = 0
    if buf.size < 2 * MIN_RUN:
        return 0, 0, 0
    lead = (buf >= 0xB0) & (buf <= 0xF7)
    trail = (buf >= 0xA1) & (buf <= 0xFE)
    for phase in (0, 1):
        a = lead[phase::2]
        b = trail[phase + 1::2]
        n = min(a.size, b.size)
        if n < MIN_RUN:
            continue
        ok = a[:n] & b[:n]
        h, c, m = _runs(ok)
        hits += h
        chars += c * 2
        longest = max(longest, m * 2)
    return hits, chars, longest


def scan_file(path: Path) -> dict:
    st = path.stat()
    size = st.st_size
    uh = uc = ug = 0
    ul = 0
    gh = gc = 0
    gl = 0
    keep = CHUNK + OVERLAP
    with path.open("rb") as fh:
        while True:
            data = fh.read(keep)
            if not data:
                break
            buf = np.frombuffer(data, dtype=np.uint8)
            h, c, m = _utf16(buf)
            uh += h
            uc += c
            ul = max(ul, m)
            h, c, m = _gbk(buf)
            gh += h
            gc += c
            gl = max(gl, m)
            if len(data) < keep:
                break
            fh.seek(-OVERLAP, 1)
    avg_u = uc / uh if uh else 0.0
    avg_g = gc / gh if gh else 0.0
    return {
        "size": size,
        "utf16_hits": uh,
        "utf16_chars": uc,
        "utf16_avg": round(avg_u, 2),
        "utf16_max": ul,
        "utf16_score": round(uh * avg_u, 1),
        "gbk_hits": gh,
        "gbk_chars": gc,
        "gbk_avg": round(avg_g, 2),
        "gbk_max": gl,
        "gbk_score": round(gh * avg_g, 1),
    }


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else r"F:\Galgame\_extract\091-Summer Pockets")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else r"D:\github\vn-reading\data\engine_trials\sp_scan.json")
    files = sorted(p for p in root.rglob("*") if p.is_file())
    total_bytes = sum(p.stat().st_size for p in files)
    print(f"root={root} files={len(files)} bytes={total_bytes}", flush=True)
    results: list[dict] = []
    t0 = time.time()
    done_bytes = 0
    for i, p in enumerate(files, 1):
        try:
            r = scan_file(p)
        except OSError as exc:
            print(f"  SKIP {p}: {exc}", flush=True)
            continue
        r["rel"] = str(p.relative_to(root))
        results.append(r)
        done_bytes += r["size"]
        if i % 250 == 0 or i == len(files):
            el = time.time() - t0
            print(f"  {i}/{len(files)}  {done_bytes/1e9:.2f} GB  {el:.0f}s  "
                  f"({done_bytes/1e6/max(el,1e-9):.0f} MB/s)", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "root": str(root),
        "files": len(results),
        "bytes": done_bytes,
        "min_run": MIN_RUN,
        "results": results,
    }, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {out}")
    for key in ("utf16_score", "gbk_score"):
        top = sorted(results, key=lambda r: -r[key])[:12]
        print(f"\n=== top by {key}")
        for r in top:
            print(f"  {r[key]:12.1f}  hits={r[key.split('_')[0]+'_hits']:6d} "
                  f"avg={r[key.split('_')[0]+'_avg']:6.1f} max={r[key.split('_')[0]+'_max']:5d} "
                  f"size={r['size']:>10d}  {r['rel']}")


if __name__ == "__main__":
    main()
