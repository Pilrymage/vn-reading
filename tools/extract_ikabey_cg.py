#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract 066 Ikabey Event CGs from the encrypted Malie `data.dat` archive.

Source facts (all verified against the shipped package):
  * `data.dat` is a CFI-encrypted LIBP archive.  Each 16-byte block at block
    index `n` is first tweaked with 32-bit rotates (`cl = (n & 0xF) + 0x10`,
    ROL/ROR/ROL/ROR on the four little-endian dwords) and then Camellia-128
    decrypted with the key `Cwdb(5A4iF+Dx@xe` (hard-coded in `malie.exe`).
  * The decrypted stream is a `LIBP` archive: 16-byte header
    (magic, entry_count, offset_table_count, 0), `entry_count` 32-byte
    entries (name[22], u16 type, u32 a, u32 size) and `offset_table_count`
    u32 block offsets.  File data lives at `(dir_blocks + offset_table[a]) *
    1024` in the decrypted stream.
  * The game's event-CG gallery is `data/extra/cg.csv` and the 130 official
    thumbnails under `data/picture/event/thumbnl/`.  Full-resolution CG frames
    are Deep-Zoom tile pyramids: `data/picture/event/<stem>.dzi` is the index
    (native size, per-level grid, one tile reference per cell) and the 256x256
    webp tiles live under `data/picture/event/tex/<tile stem>/<level>/`.
    Variants share tiles — `001_b.dzi` borrows 27 of its 28 level-0 tiles from
    `001_a` and stores only `001_b\0\04` — so the .dzi is the only correct map
    from cell to file.  A thumbnail is used only if a descriptor is missing.

Usage:
    python extract_ikabey_cg.py [--dry-run] [--only STEM ...]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import struct
import sys
import warnings
from pathlib import Path
from typing import Any

from PIL import Image

try:  # cryptography >= 43 moved Camellia to `decrepit`
    from cryptography.hazmat.primitives.ciphers import Cipher, modes
    try:
        from cryptography.hazmat.primitives.ciphers import algorithms as _alg
        _Camellia = _alg.Camellia
    except Exception:  # pragma: no cover
        from cryptography.hazmat.decrepit.ciphers import algorithms as _alg  # type: ignore
        _Camellia = _alg.Camellia
except Exception as exc:  # pragma: no cover
    raise SystemExit(f"cryptography with Camellia is required: {exc}")

warnings.filterwarnings("ignore", category=DeprecationWarning)

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
BOOK_ID = "066-Ikabey"
GAME_DIR = Path(r"F:\Galgame\_extract\066-Ikabey\Dies Irae～Interview with Kaziklu Bey～")
DAT_PATH = GAME_DIR / "data.dat"
ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
CG_DIR = ASSETS_DIR / "cg"
MANIFEST_PATH = ASSETS_DIR / "manifest.json"

CFI_KEY = b"Cwdb(5A4iF+Dx@xe"
LIBP_MAGIC = b"LIBP"
ENTRY_SIZE = 32
IO_BLOCK = 1024
TILE = 256


# ---------------------------------------------------------------------------
# CFI (Camellia) stream decryption
# ---------------------------------------------------------------------------
def _pre_rotate(raw: bytes, start_block: int) -> bytes:
    """Rotate each 16-byte block's dwords per the CFI tweak schedule."""
    n = len(raw) // 16
    if n == 0:
        return b""
    try:
        import numpy as np  # type: ignore

        src = np.frombuffer(raw, dtype="<u1", count=n * 16).reshape(n, 16)
        dst = np.empty_like(src)
        su = src.view("<u4")
        du = dst.view("<u4")
        idx = (np.arange(n, dtype=np.uint32) + np.uint32(start_block)) & np.uint32(0xF)
        for r in range(16):
            rows = np.nonzero(idx == r)[0]
            if rows.size == 0:
                continue
            cl = np.uint32(r + 0x10)
            inv = np.uint32(32) - cl
            v = su[rows]
            du[rows, 0] = (v[:, 0] << cl) | (v[:, 0] >> inv)
            du[rows, 1] = (v[:, 1] >> cl) | (v[:, 1] << inv)
            du[rows, 2] = (v[:, 2] << cl) | (v[:, 2] >> inv)
            du[rows, 3] = (v[:, 3] >> cl) | (v[:, 3] << inv)
        return dst.tobytes()
    except Exception:
        pass
    out = bytearray(len(raw))
    for i in range(n):
        cl = ((start_block + i) & 0xF) + 0x10
        d = list(struct.unpack_from("<4I", raw, i * 16))
        rol = lambda x: ((x << cl) | (x >> (32 - cl))) & 0xFFFFFFFF
        ror = lambda x: ((x >> cl) | (x << (32 - cl))) & 0xFFFFFFFF
        d[0], d[1], d[2], d[3] = rol(d[0]), ror(d[1]), rol(d[2]), ror(d[3])
        struct.pack_into("<4I", out, i * 16, *d)
    return bytes(out)


def decrypt_range(f, start_block: int, nblocks: int) -> bytes:
    """Read `nblocks` CFI blocks starting at `start_block` and decrypt them."""
    f.seek(start_block * 16)
    raw = f.read(nblocks * 16)
    if len(raw) % 16:
        raw += b"\0" * (16 - len(raw) % 16)
    if not raw:
        return b""
    tweaked = _pre_rotate(raw, start_block)
    dec = Cipher(_Camellia(CFI_KEY), modes.ECB()).decryptor()
    return dec.update(tweaked) + dec.finalize()


# ---------------------------------------------------------------------------
# LIBP archive index
# ---------------------------------------------------------------------------
class LibpArchive:
    def __init__(self, dat_path: Path = DAT_PATH):
        self.dat_path = Path(dat_path)
        self._fh = open(self.dat_path, "rb")
        head = decrypt_range(self._fh, 0, 1)
        if head[:4] != LIBP_MAGIC:
            raise ValueError(f"{dat_path}: not a CFI/LIBP archive (got {head[:4]!r})")
        self.entry_count, self.offtab_count, self._reserved = struct.unpack_from("<3I", head, 4)
        self.dir_size = 0x10 + self.entry_count * ENTRY_SIZE + self.offtab_count * 4
        self.dir_blocks = (self.dir_size + IO_BLOCK - 1) // IO_BLOCK
        raw = decrypt_range(self._fh, 0, (self.dir_size + 15) // 16)[: self.dir_size]
        self.entries: list[tuple[str, int, int, int]] = []
        for i in range(self.entry_count):
            e = raw[0x10 + i * ENTRY_SIZE : 0x10 + (i + 1) * ENTRY_SIZE]
            name = e[:22].split(b"\0", 1)[0].decode("utf-8", "replace")
            typ, a, b = struct.unpack_from("<HII", e, 22)
            self.entries.append((name, typ, a, b))
        self.offtab = list(struct.unpack_from(f"<{self.offtab_count}I", raw, 0x10 + self.entry_count * ENTRY_SIZE))
        self.by_path: dict[str, tuple[int, int, int]] = {}
        # root entry (index 0): type 0 directory whose children cover the whole tree
        root = self.entries[0]
        if root[1] == 0:
            stack = [("", root[2], root[3])]
        else:
            stack = [("", 0, self.entry_count)]
        while stack:
            prefix, start, count = stack.pop()
            for idx in range(start, start + count):
                if idx >= len(self.entries):
                    break
                nm, typ, a, b = self.entries[idx]
                path = f"{prefix}/{nm}" if prefix else nm
                if typ == 1:
                    self.by_path[path] = (a, b, idx)
                else:
                    stack.append((path, a, b))

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def read_file(self, path: str) -> bytes:
        if path not in self.by_path:
            raise KeyError(path)
        oi, size, _idx = self.by_path[path]
        offset = (self.dir_blocks + self.offtab[oi]) * IO_BLOCK
        nblocks = (size + 15) // 16
        return decrypt_range(self._fh, offset // 16, nblocks)[:size]


# ---------------------------------------------------------------------------
# Event CG reassembly
# ---------------------------------------------------------------------------
def _parse_dzi(text: str) -> tuple[int, int, list[tuple[int, int, list[str]]]]:
    """Parse a Malie DZI descriptor.

    Layout (verified on every one of the 130 gallery frames):

        DZI
        1600,900                  native size
        3                         level count
        7,4                       level 0 grid = native resolution
        001_a\0\00,... (4 lines of 7 comma-separated tile refs)
        4,2                       level 1
        ...
        2,1                       level 2 (smallest)
        ...

    A tile reference is the tile stem, the level and the tile name joined by
    backslashes, and the tile files are
    *shared* between variants: `001_b.dzi` borrows 27 of its 28 level-0 tiles
    from `001_a\0\*` and only stores `001_b\0\04` itself.  So the descriptor
    is the only correct index of which tile goes where — enumerating the files
    that sit under `tex/001_b/` is wrong (it yields a single tile).
    """
    lines = [ln.strip() for ln in text.splitlines()]
    if not lines or lines[0] != "DZI":
        raise ValueError("not a DZI descriptor")
    width, height = (int(x) for x in lines[1].split(","))
    levels = int(lines[2])
    pos = 3
    blocks: list[tuple[int, int, list[str]]] = []
    for _ in range(levels):
        if pos >= len(lines):
            raise ValueError("truncated DZI descriptor")
        cols, rows = (int(x) for x in lines[pos].split(","))
        pos += 1
        refs: list[str] = []
        for _r in range(rows):
            row = [c.strip() for c in lines[pos].split(",") if c.strip()]
            pos += 1
            if len(row) != cols:
                raise ValueError(f"DZI row of {len(row)} tiles, expected {cols}")
            refs.extend(row)
        blocks.append((cols, rows, refs))
    return width, height, blocks


def _tile_path(ref: str) -> str:
    """`001_a\0\04` -> `data/picture/event/tex/001_a/0/04.webp`."""
    stem, level, name = ref.replace("/", "\\").split("\\")
    return f"data/picture/event/tex/{stem}/{level}/{name}.webp"


def stitch_cg(arc: LibpArchive, stem: str) -> tuple[Image.Image, str]:
    """Return (RGB image, source note) for one gallery frame.

    Level 0 of the pyramid is the native-resolution frame; the DZI descriptor
    says which shared tile fills each cell.
    """
    dzi_key = f"data/picture/event/{stem}.dzi"
    if dzi_key in arc.by_path:
        width, height, blocks = _parse_dzi(arc.read_file(dzi_key).decode("utf-8", "replace"))
        cols, _rows, refs = blocks[0]
        canvas = Image.new("RGB", (width, height), (255, 255, 255))
        placed = 0
        for i, ref in enumerate(refs):
            key = _tile_path(ref)
            if key not in arc.by_path:
                continue
            with Image.open(io.BytesIO(arc.read_file(key))) as tile:
                rgba = tile.convert("RGBA")
                canvas.paste(rgba, ((i % cols) * TILE, (i // cols) * TILE), rgba)
            placed += 1
        if placed == len(refs) and placed:
            return canvas, "tiles"
    thumb_key = f"data/picture/event/thumbnl/{stem}.png"
    if thumb_key not in arc.by_path:
        raise KeyError(f"no tiles or thumbnail for {stem}")
    with Image.open(io.BytesIO(arc.read_file(thumb_key))) as im:
        return im.convert("RGB"), "thumbnail"


def gallery_stems(arc: LibpArchive) -> list[str]:
    stems: set[str] = set()
    thumb_prefix = "data/picture/event/thumbnl/"
    for key in arc.by_path:
        if key.startswith(thumb_prefix) and key.endswith(".png"):
            stems.add(key[len(thumb_prefix):-4])
    if "data/extra/cg.csv" in arc.by_path:
        text = arc.read_file("data/extra/cg.csv").decode("utf-8", "replace")
        for row in csv.reader(io.StringIO(text)):
            for col in row[1:]:
                col = col.strip()
                if col:
                    stems.add(col)
    return sorted(stems)


def _group_parts(stem: str) -> tuple[str, int]:
    m = re.match(r"^([0-9]+|[A-Za-z]+)_", stem)
    prefix = m.group(1) if m else stem
    # leading-zero forms belong to the same gallery group (001_a vs 001_b, etc.)
    gid = f"cg_{int(prefix):03d}" if prefix.isdigit() else f"cg_{prefix.lower()}"
    return gid, 0


def _load_cover_entry() -> dict[str, Any]:
    if MANIFEST_PATH.is_file():
        try:
            old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            for a in old.get("assets") or []:
                if a.get("is_cover"):
                    return dict(a)
        except Exception:
            pass
    return {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "mime": "image/jpeg",
        "width": 600,
        "height": 900,
        "caption": f"{BOOK_ID} 封面",
        "is_cover": 1,
    }


def extract(only: list[str] | None = None, dry_run: bool = False) -> dict[str, Any]:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    if not dry_run:
        CG_DIR.mkdir(parents=True, exist_ok=True)
    cover = _load_cover_entry()
    assets: list[dict[str, Any]] = [cover]
    extracted: list[dict[str, Any]] = []
    group_counts: dict[str, int] = {}
    with LibpArchive(DAT_PATH) as arc:
        stems = gallery_stems(arc)
        if only:
            want = set(only)
            stems = [s for s in stems if s in want]
        for stem in stems:
            img, source = stitch_cg(arc, stem)
            gid, _ = _group_parts(stem)
            vidx = group_counts.get(gid, 0)
            group_counts[gid] = vidx + 1
            rel = f"data/cg_assets/{BOOK_ID}/cg/{stem}.jpg"
            out_path = REPO_ROOT / rel
            if not dry_run:
                img.save(out_path, "JPEG", quality=90, optimize=True)
            w, h = img.size
            asset = {
                "asset_id": stem,
                "group_id": gid,
                "variant_idx": vidx,
                "rel_path": rel,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": f"Event CG {stem}",
                "is_cover": 0,
            }
            assets.append(asset)
            extracted.append({"asset_id": stem, "source": source, "width": w, "height": h})
        print(f"gallery stems: {len(stems)} ({sum(1 for x in extracted if x['source']=='tiles')} full-res tiles, "
              f"{sum(1 for x in extracted if x['source']=='thumbnail')} thumbnail fallback)")
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(extracted),
        "extracted_cgs": len(extracted),
        "groups": len(group_counts),
        "has_cover": True,
        "cover": cover["rel_path"],
        "deferred_reason": "",
        "cgs": [x["asset_id"] for x in extracted],
        "assets": assets,
    }
    if not dry_run:
        MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {MANIFEST_PATH} ({len(assets)} assets)")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract 066-Ikabey Event CGs from data.dat")
    ap.add_argument("--dry-run", action="store_true", help="list what would be extracted without writing")
    ap.add_argument("--only", nargs="+", help="only these gallery stems")
    args = ap.parse_args(argv)
    extract(args.only, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
