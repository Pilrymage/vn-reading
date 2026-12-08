#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Quick probe: dump XP3 index (plain KiriKiri2 style and chained KiriKiriZ style).

Usage:
    python extract_kkz_probe.py index  <archive.xp3> [--json out.json] [--limit N]
    python extract_kkz_probe.py dump   <archive.xp3> <name-substr> [--outdir D] [--raw]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

SIG = b"XP3\r\n \n\x1a\x8b\x67\x01"


def _u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def read_chained_blocks(path: Path):
    """KiriKiriZ continuation chain (see engine_kirikiri_xp3z.read_blocks)."""
    blocks = []
    with open(path, "rb") as f:
        head = f.read(19)
        if head[:11] != SIG:
            raise ValueError("not an XP3 archive")
        rel = _u64(head, 11)
        for _ in range(1_000_000):
            f.seek(rel)
            flags = f.read(1)[0]
            method = flags & 0x07
            if method == 0:
                size = _u64(f.read(8), 0)
                decoded = f.read(size)
                pos = rel + 9 + size
            elif method == 1:
                stored, original = struct.unpack("<QQ", f.read(16))
                decoded = zlib.decompress(f.read(stored))
                if len(decoded) != original:
                    raise ValueError("zlib size mismatch")
                pos = rel + 17 + stored
            else:
                raise ValueError(f"unknown index method {method}")
            blocks.append({"offset": rel, "flags": flags, "decoded": decoded})
            if not flags & 0x80:
                break
            f.seek(pos)
            rel = _u64(f.read(8), 0)
    return blocks


def chunks(body: bytes):
    pos = 0
    while pos + 12 <= len(body):
        tag = body[pos : pos + 4]
        length = _u64(body, pos + 4)
        start = pos + 12
        if start + length > len(body):
            return
        yield tag, body[start : start + length]
        pos = start + length


def parse_files(path: Path):
    out = []
    for blk in read_chained_blocks(path):
        for tag, body in chunks(blk["decoded"]):
            if tag != b"File":
                continue
            info = {}
            segs = []
            adler = None
            for ctag, cbody in chunks(body):
                if ctag == b"info" and len(cbody) >= 22:
                    flags, orig, arc = struct.unpack_from("<IQQ", cbody, 0)
                    nlen = struct.unpack_from("<H", cbody, 20)[0]
                    info = {
                        "flags": flags,
                        "size": orig,
                        "arc_size": arc,
                        "name": cbody[22 : 22 + nlen * 2].decode("utf-16-le", "replace"),
                    }
                elif ctag == b"segm" and cbody and len(cbody) % 28 == 0:
                    for i in range(0, len(cbody), 28):
                        segs.append(struct.unpack_from("<IQQQ", cbody, i))
                elif ctag == b"adlr" and len(cbody) >= 4:
                    adler = struct.unpack_from("<I", cbody, 0)[0]
            if not info or not segs:
                continue
            info["adler"] = adler
            info["segments"] = segs
            info["block"] = blk["offset"]
            out.append(info)
    return out


def read_entry_raw(path: Path, entry) -> bytes:
    out = bytearray()
    with open(path, "rb") as f:
        for sflags, off, orig, arc in entry["segments"]:
            method = sflags & 0x07
            f.seek(off)
            blob = f.read(arc)
            if method == 1:
                blob = zlib.decompress(blob)
            elif method != 0:
                raise ValueError(f"segment method {method}")
            out.extend(blob)
    return bytes(out)


def cmd_index(args):
    path = Path(args.archive)
    files = parse_files(path)
    print(f"{path.name}: {len(files)} entries")
    named = sum(1 for f in files if f["name"] and not _is_md5(f["name"]))
    print(f"  named={named} md5-token={len(files)-named}")
    for f in files[: args.limit]:
        seg = f["segments"][0]
        print(
            f"  flags=0x{f['flags']:08x} size={f['size']:>10} adler={f['adler']} "
            f"off={seg[1]} arc={seg[3]} name={f['name']}"
        )
    if args.json:
        slim = [
            {
                "name": f["name"],
                "size": f["size"],
                "flags": f["flags"],
                "adler": f["adler"],
                "segments": f["segments"],
            }
            for f in files
        ]
        Path(args.json).write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  -> {args.json}")


def _is_md5(name: str) -> bool:
    return len(name) == 32 and all(c in "0123456789abcdef" for c in name.lower())


def cmd_dump(args):
    path = Path(args.archive)
    files = parse_files(path)
    hits = [f for f in files if args.substr.lower() in f["name"].lower()]
    print(f"{len(hits)} entries match {args.substr!r}")
    outdir = Path(args.outdir) if args.outdir else None
    for f in hits:
        blob = read_entry_raw(path, f)
        print(f"  {f['name']} size={f['size']} raw={len(blob)} head={blob[:16].hex()}")
        if outdir:
            outdir.mkdir(parents=True, exist_ok=True)
            dest = outdir / f["name"].replace("\\", "/").split("/")[-1]
            dest.write_bytes(blob)
    if outdir:
        print(f"  -> {outdir}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index")
    p.add_argument("archive")
    p.add_argument("--json")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_index)
    p = sub.add_parser("dump")
    p.add_argument("archive")
    p.add_argument("substr")
    p.add_argument("--outdir")
    p.add_argument("--raw", action="store_true")
    p.set_defaults(func=cmd_dump)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
