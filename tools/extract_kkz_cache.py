#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""One-shot cache: read what we need off the slow spinner, decode, write to TEMP.

F: is a slow HDD and Windows Defender makes the first touch of a multi-hundred-MB
archive cost minutes, so every pass over an archive must be *single* and *targeted*.
Everything downstream (parsers, tuning, re-runs) works on the local cache.

    python extract_kkz_cache.py 11eyes | nine | atri | all

Cache layout: %TEMP%\\kkz_cache\\<tag>\\<flattened name>
"""
from __future__ import annotations

import os
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache"

EYES = Path(r"F:\Galgame\_extract\068-11 Eyes\11eyes")
NINE = Path(r"F:\Galgame\_extract\069-9 Nine\9-nine-はるいろはるこいはるのかぜ")
ATRI = Path(r"F:\Galgame\_extract\094-Atri My Dear Moments\ATRI -My Dear Moments- v1.3")


def log(msg: str) -> None:
    print(msg, flush=True)


def flat(name: str) -> str:
    return name.replace("\\", "/").replace("/", "__")


def write(outdir: Path, name: str, data: bytes) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / flat(name)).write_bytes(data)


# --------------------------------------------------------------------------
def cache_11eyes() -> None:
    """Decrypt the CHS scenario patch (CXDEC + ECB from xp3filter.tjs)."""
    from engine_cxdec_tjs import CxdecTjs
    from extract_kkz_probe import parse_files, read_entry_raw

    patch = EYES / "补丁" / "解密补丁" / "11eyes_chs.xp3"
    tjs = EYES / "补丁" / "解密补丁" / "xp3filter.tjs"
    eng = CxdecTjs.from_tjs(tjs)
    t0 = time.time()
    files = parse_files(patch)
    log(f"11eyes: {len(files)} entries in patch ({time.time()-t0:.1f}s)")
    out = CACHE / "11eyes"
    n = 0
    tot = 0
    for f in files:
        name = f["name"]
        low = name.lower()
        if not low.startswith("scenario"):
            continue
        if not low.endswith((".txt", ".ks")):
            continue
        blob = read_entry_raw(patch, f)
        pt = eng.decrypt(blob, f["adler"])
        write(out, name, pt)
        n += 1
        tot += len(pt)
    log(f"11eyes: cached {n} scenario files, {tot} bytes -> {out}  ({time.time()-t0:.1f}s)")


def cache_scn(tag: str, archive: Path, pred) -> None:
    """Copy the raw (still XOR-masked) .scn payloads out of a KiriKiriZ archive."""
    from engine_kirikiri_xp3z import read_entry, read_index

    t0 = time.time()
    entries = read_index(archive)
    log(f"{tag}: {len(entries)} index entries ({time.time()-t0:.1f}s)")
    out = CACHE / tag
    n = 0
    tot = 0
    errs = 0
    for e in entries:
        if not pred(e["name"].lower()):
            continue
        try:
            blob = read_entry(archive, e)
        except Exception as ex:  # noqa: BLE001 - keep going, report at the end
            errs += 1
            log(f"  !! {e['name']}: {type(ex).__name__}: {ex}")
            continue
        # header carries everything we need downstream: raw bytes + adler + flags
        meta = f"{e['adler']:08x} {e['flags']:08x} {e['size']}\n".encode()
        write(out, e["name"] + ".raw", meta + blob)
        n += 1
        tot += len(blob)
        if n % 10 == 0:
            log(f"  {tag}: {n} files, {tot/1e6:.1f} MB, {time.time()-t0:.0f}s")
    log(f"{tag}: cached {n} files, {tot} bytes, {errs} errors -> {out}  ({time.time()-t0:.1f}s)")


def cache_nine() -> None:
    cache_scn("nine", NINE / "data.xp3", lambda n: n.endswith((".scn", ".ks")))


def cache_atri() -> None:
    cache_scn("atri", ATRI / "vol1.xp3", lambda n: n.endswith((".scn", ".ks")))
    cache_scn("atri_data", ATRI / "data.xp3", lambda n: n.endswith((".scn", ".ks")))


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "all"
    log(f"cache root: {CACHE}")
    if what in ("11eyes", "all"):
        cache_11eyes()
    if what in ("nine", "all"):
        cache_nine()
    if what in ("atri", "all"):
        cache_atri()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
