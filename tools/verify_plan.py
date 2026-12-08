#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Verify every planned download: reachable, right size, right magic bytes.

Reads only the first bytes of each file, so this costs almost no bandwidth.
Results are written back into data/download_plan.json as `verified`.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "data"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
MAGIC = {
    b"Rar!": "rar",
    b"7z\xbc\xaf\x27\x1c": "7z",
    b"PK\x03\x04": "zip",
    b"MZ": "exe",
}


def sniff(head: bytes) -> str:
    for magic, name in MAGIC.items():
        if head.startswith(magic):
            return name
    return "unknown:" + head[:4].hex()


def probe(item: dict) -> dict:
    url = item["download"]
    try:
        r = requests.get(
            url,
            headers={"User-Agent": UA, "Range": "bytes=0-15", "Referer": "https://www.shinnku.com/"},
            timeout=90,
            stream=True,
            allow_redirects=True,
        )
        head = next(r.iter_content(16), b"")
        length = r.headers.get("content-range", "").split("/")[-1] or r.headers.get("content-length")
        r.close()
        size = int(length) if length and length.isdigit() else None
        kind = sniff(head)
        expected = item.get("bytes")
        size_ok = None
        if size and expected:
            size_ok = abs(size - expected) <= max(1024 * 1024, expected * 0.01)
        return {
            **item,
            "verified": {
                "status": r.status_code,
                "bytes": size,
                "magic": kind,
                "size_matches_index": size_ok,
                "ok": r.status_code in (200, 206) and kind not in ("unknown:", ) and (size_ok is not False),
            },
        }
    except requests.RequestException as exc:
        return {**item, "verified": {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:160]}}


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    only = None
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        only = int(sys.argv[1])
    todo = [p for p in plan if p.get("download")]
    if only:
        todo = todo[:only]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(probe, todo))
    got = {r["row"]: r for r in results}
    for p in plan:
        if p["row"] in got:
            p["verified"] = got[p["row"]]["verified"]
    (DATA / "download_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = []
    for r in results:
        v = r["verified"]
        state = "ok " if v.get("ok") else "BAD"
        print(
            f"{state} row{r['row']:>3} {str(v.get('status')):<4} {v.get('magic','?'):<8} "
            f"{str(v.get('bytes') or '?'):>13} {(r['size'] or '?'):>9} {r['title_en'][:22]}",
            flush=True,
        )
        if not v.get("ok"):
            bad.append(r)
    print(f"\nchecked={len(results)} bad={len(bad)}")
    for b in bad:
        print(f"  BAD row{b['row']} {b['title_en']} -> {b['verified']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
