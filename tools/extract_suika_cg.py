#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs for 046-Suika (《水夏 A.S.+》 CN) from Circus `.CRX` (CRXG) images.

The Circus AdvPlayer data ships full-frame 800x600 24-bit illustrations as
`AdvData/GRP/back/*.CRX`.  The script bytecode addresses them with a
`0x2d "back\<name>"` graphic command.  In this title the Event CGs are the
`back\x*` family (57 files, e.g. `x02d`, `x05d_n`, `x17a`): the in-game CG
gallery script `AdvData/MES/gf.mes` enumerates `ed\gf01..gf34`, and the
gallery entries decode to the same pixels as those `x*` files (for instance
`gf06 == x02d`, `gf10 == x05d_n`, `gf14 == x07a`, `gf18 == x08a`,
`gf22 == x09a`, `gf26 == x13a`, `gf30 == x17a`; mean abs gray diff 0.0 on a
12x12 signature).  Backgrounds (`back\h*`, `a*`, `d*`, `e*`, `s*`, `m*`,
`t*`, `y*`, `i*`) are *not* included.

CRXG layout (little-endian):
    0x00 "CRXG"
    0x04 u32 (0)
    0x08 u16 width, u16 height
    0x0c u16 bpp(2), u16 flags(1)
    0x10 u32 palette_bytes (0 for 24-bit)
    0x14 zlib stream -> width*height*3 bytes, RGB24 top-down

Writes JPEGs (quality 90) to `data/cg_assets/046-Suika/`, preserves
`cover.jpg`, and rewrites `manifest.json` with the cover entry first.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
BOOK_ID = "046-Suika"
DEFAULT_GRP_DIR = Path(r"F:\Galgame\_extract_zh\046-Suika\水夏 A.S.+\AdvData\GRP")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

CG_NAME_PREFIXES = ("x",)


def decode_crxg(path: Path) -> tuple[int, int, bytes]:
    """Decode a Circus CRXG image into `(width, height, rgb24_bytes)`."""
    blob = path.read_bytes()
    if blob[:4] != b"CRXG":
        raise ValueError(f"{path.name}: not a CRXG file (magic {blob[:4]!r})")
    width, height = struct.unpack_from("<HH", blob, 8)
    pal_len = struct.unpack_from("<I", blob, 16)[0]
    data: bytes | None = None
    for off in (20, 20 + pal_len, 24, 32, 44):
        if off >= len(blob):
            continue
        try:
            data = zlib.decompress(blob[off:])
            break
        except zlib.error:
            continue
    if data is None:
        # fall back to scanning for a zlib header inside the header area
        for marker in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
            idx = blob.find(marker, 20)
            if idx > 0:
                try:
                    data = zlib.decompress(blob[idx:])
                    break
                except zlib.error:
                    continue
    if data is None:
        raise ValueError(f"{path.name}: no zlib stream found")
    need = width * height * 3
    if len(data) < need:
        raise ValueError(
            f"{path.name}: decompressed {len(data)} bytes < {width}x{height}x3 ({need})"
        )
    return width, height, data[:need]


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^([a-z]+\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _load_cover_entry(out_dir: Path) -> dict[str, Any]:
    manifest_path = out_dir / "manifest.json"
    cover_path = out_dir / "cover.jpg"
    if not cover_path.is_file():
        raise FileNotFoundError(f"cover.jpg missing: {cover_path}")
    width = height = 0
    try:
        from PIL import Image

        with Image.open(cover_path) as im:
            width, height = im.size
    except Exception:
        pass
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for item in manifest.get("assets") or []:
                if int(item.get("is_cover", 0)):
                    entry = dict(item)
                    entry["rel_path"] = cover_path.resolve().relative_to(
                        REPO_ROOT.resolve()
                    ).as_posix()
                    if width and not entry.get("width"):
                        entry["width"] = width
                    if height and not entry.get("height"):
                        entry["height"] = height
                    return entry
        except Exception:
            pass
    return {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": cover_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
        "mime": "image/jpeg",
        "width": width,
        "height": height,
        "caption": f"{BOOK_ID} 封面",
        "is_cover": 1,
    }


def _collect_cg_files(grp_dir: Path, prefixes: tuple[str, ...]) -> list[Path]:
    back_dir = grp_dir / "back"
    if not back_dir.is_dir():
        raise FileNotFoundError(f"GRP/back not found: {back_dir}")
    names: dict[str, Path] = {}
    for p in back_dir.iterdir():
        if not p.is_file() or p.suffix.lower() != ".crx":
            continue
        stem = p.stem.lower()
        if any(stem.startswith(pf) for pf in prefixes):
            names[stem] = p
    return [names[k] for k in sorted(names)]


def extract_all(
    grp_dir: Path = DEFAULT_GRP_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    quality: int = 90,
    overwrite: bool = False,
) -> dict[str, Any]:
    from PIL import Image

    out_dir.mkdir(parents=True, exist_ok=True)
    cover_entry = _load_cover_entry(out_dir)
    assets: list[dict[str, Any]] = [cover_entry]

    cg_files = _collect_cg_files(grp_dir, CG_NAME_PREFIXES)
    group_counts: dict[str, int] = {}
    extracted = 0
    skipped: list[str] = []

    for src in cg_files:
        stem = src.stem.lower()
        dst = out_dir / f"{stem.upper()}.jpg"
        if not overwrite and dst.is_file() and dst.stat().st_size > 0:
            with Image.open(dst) as im:
                width, height = im.size
        else:
            try:
                width, height, raw = decode_crxg(src)
            except ValueError as exc:
                skipped.append(f"{src.name}: {exc}")
                continue
            if width < 320 or height < 240:
                skipped.append(f"{src.name}: too small {width}x{height}")
                continue
            # x* family is all 24-bit RGB; guard against indexed variants
            if len(raw) < width * height * 3:
                skipped.append(f"{src.name}: incomplete rgb")
                continue
            im = Image.frombytes("RGB", (width, height), raw)
            im.save(dst, "JPEG", quality=quality, optimize=True)
        group_id = _cg_group_id(stem)
        variant_idx = group_counts.get(group_id, 0)
        group_counts[group_id] = variant_idx + 1
        assets.append(
            {
                "asset_id": stem.upper(),
                "group_id": group_id.upper(),
                "variant_idx": variant_idx,
                "rel_path": dst.resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
                "mime": "image/jpeg",
                "width": width,
                "height": height,
                "caption": f"水夏 A.S.+ · 事件CG {stem.upper()}",
                "is_cover": 0,
            }
        )
        extracted += 1

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(cg_files),
        "extracted_cgs": extracted,
        "groups": len(group_counts),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Extracted {extracted} Event CGs ({len(group_counts)} groups) -> {out_dir}"
    )
    if skipped:
        print("skipped:")
        for s in skipped:
            print("  ", s)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract 046-Suika Event CGs (CRXG)")
    ap.add_argument("--grp-dir", type=Path, default=DEFAULT_GRP_DIR)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    extract_all(args.grp_dir, args.out_dir, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
