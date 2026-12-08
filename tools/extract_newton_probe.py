#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Survey every KIF archive under 103-Newton And the Apple Tree.

Prints, per file:  entry count, encrypted (entry0 == __key__.dat), extension
histogram, plus -- for every `.cst`-looking entry -- whether the CatScene
payload decodes and how many message lines it holds.

Reads only the index block, so the 1.9 GB movie.int / 307 MB update10.int cost
nothing.
"""
from __future__ import annotations

import collections
import struct
import sys
import zlib
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\103-Newton And the Apple Tree")
NAME_LEN, ENTRY = 64, 72


def read_index(path: Path, limit: int = 0) -> tuple[int, list[dict]]:
    with path.open("rb") as fh:
        head = fh.read(8)
        if head[:4] != b"KIF\x00":
            raise ValueError(f"not KIF: {head[:8]!r}")
        count = struct.unpack_from("<I", head, 4)[0]
        blob = fh.read(count * ENTRY)
    ents = []
    for i in range(count):
        off = i * ENTRY
        if off + ENTRY > len(blob):
            break
        name = blob[off:off + NAME_LEN].split(b"\x00")[0]
        a, b = struct.unpack_from("<II", blob, off + NAME_LEN)
        ents.append({"i": i, "name": name, "offset": a, "length": b})
    return count, ents


def split_cst(data: bytes) -> bytes | None:
    if not data.startswith(b"CatScene") or len(data) < 16:
        return None
    clen, olen = struct.unpack_from("<II", data, 8)
    if clen == 0 and olen == 0:
        return None
    payload = data[16:16 + (clen or olen)]
    if not clen:
        return payload
    try:
        return zlib.decompress(payload)
    except zlib.error:
        try:
            return zlib.decompressobj().decompress(payload)
        except zlib.error:
            return None


def parse_cst(body: bytes) -> list[tuple[int, bytes]]:
    if len(body) < 16:
        return []
    _slen, _inputs, off_tab, str_tab = struct.unpack_from("<IIII", body, 0)
    if not (16 <= off_tab < str_tab <= len(body)):
        return []
    n = (str_tab - off_tab) // 4
    if n <= 0 or 16 + off_tab + n * 4 > len(body):
        return []
    offsets = struct.unpack_from(f"<{n}I", body, 16 + off_tab)
    base = 16 + str_tab
    out = []
    for o in offsets:
        pos = base + o
        if pos + 2 > len(body) or body[pos] != 0x01:
            continue
        end = body.find(b"\x00", pos + 2)
        out.append((body[pos + 1], body[pos + 2:end if end >= 0 else len(body)]))
    return out


def cst_stats(path: Path, e: dict) -> dict:
    with path.open("rb") as fh:
        fh.seek(e["offset"])
        blob = fh.read(e["length"])
    body = split_cst(blob)
    if body is None:
        return {"ok": False, "why": f"head={blob[:12]!r}", "lines": 0, "msg": 0}
    lines = parse_cst(body)
    msg = [c for t, c in lines if t in (0x20, 0x21)]
    types = collections.Counter(t for t, _ in lines)
    return {
        "ok": True,
        "lines": len(lines),
        "msg": len(msg),
        "types": types,
        "sample": msg[:2],
    }


def main() -> None:
    roots = [GAME, *sorted(p for p in GAME.rglob("*") if p.is_dir())]
    files = []
    for r in roots:
        files.extend(sorted(r.glob("*.int")))
    seen = set()
    for p in files:
        if p in seen:
            continue
        seen.add(p)
        rel = p.relative_to(GAME)
        try:
            count, ents = read_index(p)
        except ValueError as exc:
            print(f"{rel}  !! {exc}")
            continue
        enc = bool(ents) and ents[0]["name"] == b"__key__.dat"
        exts = collections.Counter(
            e["name"].rsplit(b".", 1)[-1].decode("latin1").lower()
            for e in ents if b"." in e["name"]
        )
        size = p.stat().st_size
        print(f"\n=== {rel}  {size:,}B  count={count} entries={len(ents)} encrypted={enc}")
        print(f"    ext: {exts.most_common(12)}")
        if enc:
            print(f"    seed(len of __key__.dat)={ents[0]['length']:#010x}")
            print(f"    names[:4]={[e['name'][:24] for e in ents[1:5]]}")
            continue
        print(f"    names[:6]={[e['name'].decode('latin1') for e in ents[:6]]}")
        cst = [e for e in ents if e["name"].lower().endswith(b".cst")]
        print(f"    .cst entries = {len(cst)}")
        hit = 0
        for e in cst[:6]:
            st = cst_stats(p, e)
            print(f"      {e['name'].decode('latin1'):32s} {e['length']:>9,}B "
                  f"ok={st['ok']} lines={st['lines']} msg={st['msg']} "
                  f"{st.get('why','')}")
            if st["ok"] and st["msg"]:
                hit += 1
                for t, c in st.get("sample", []):
                    print(f"          type={t:#04x} {c[:60]!r}")
        if cst:
            tot = sum(cst_stats(p, e)["msg"] for e in cst[:60])
            print(f"    message lines in first {min(60,len(cst))} .cst = {tot}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
