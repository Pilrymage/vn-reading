#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract real Event CGs (.lim LMS\\xf5 + .wcg) for 042-Cannonball.

Decodes `F:\\Galgame\\_extract\\042-Cannonball\\grpe\\0001..0345.lim` and
`0350..0352.wcg` into `data/cg_assets/042-Cannonball/*.jpg`, keeping existing
`cover.jpg` (`is_cover=1`), excluding CG gallery UI files (`0902..0905`), and
prioritizing all CG IDs actually referenced by `var[0x0065]` in the scripts.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import os
import struct
import sys
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_gsc as G  # noqa: E402
import engine_liarsoft_names as N  # noqa: E402

BOOK_ID = "042-Cannonball"
DEFAULT_SRC = Path(r"F:\Galgame\_extract\042-Cannonball")
DEFAULT_OUT = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MAX_CGS = 220


def decode_lim(blob: bytes) -> Image.Image:
    """Decode a Liar-soft `LMS\\xf5` (`.lim`) 24-bit planar RLE image to RGB."""
    m0, m1, hsz, bpp, w, h, npix, _sz0 = struct.unpack_from("<HHHHIIII", blob, 0)
    if m0 != 0x4D4C or m1 != 0xF553:
        raise ValueError(f"Unexpected .lim magic: {m0:#x} {m1:#x}")
    pos = blob.find(struct.pack("<I", npix), hsz)
    if pos < hsz:
        raise ValueError("Could not locate planar channel blocks in .lim")

    chans: list[bytes] = []
    gi = N._get_index
    for _ in range(3):
        unpacked, data_sz, idx_cnt, _unk = struct.unpack_from("<IIHH", blob, pos)
        pal = blob[pos + 12 : pos + 12 + idx_cnt]
        data_pos = pos + 12 + idx_cnt
        bs = N._Bits(blob, data_pos)
        small = idx_cnt < 0x1002
        limit = 6 if small else 14
        bit_len = 3 if small else 4
        out = bytearray()
        append = out.append
        extend = out.extend
        get = bs.get
        left = unpacked
        while left > 0:
            ln = get(bit_len)
            if ln == 0:
                run = get(4) + 2
                ln = get(bit_len)
                val = pal[gi(bs, ln, limit)]
                extend(bytes((val,)) * run)
                left -= run
            else:
                append(pal[gi(bs, ln, limit)])
                left -= 1
        chans.append(bytes(out[: w * h]))
        pos = data_pos + data_sz
    return Image.merge("RGB", [Image.frombytes("L", (w, h), c) for c in chans])


def _decode_one(task: tuple[str, str, str]) -> dict[str, Any]:
    stem, src_path, out_path = task
    p = Path(src_path)
    out = Path(out_path)
    if out.is_file() and out.stat().st_size > 1000:
        with Image.open(out) as im:
            w, h = im.size
        return {
            "asset_id": stem,
            "group_id": stem,
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/{stem}.jpg",
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": f"CG {stem}",
            "is_cover": 0,
        }

    blob = p.read_bytes()
    if p.suffix.lower() == ".wcg":
        w, h, bgra = N.decode_wcg(blob)
        im_rgba = Image.frombytes("RGBA", (w, h), bytes(bgra), "raw", "BGRA")
        im = Image.new("RGB", (w, h), (0, 0, 0))
        im.paste(im_rgba, mask=im_rgba.split()[3])
    else:
        im = decode_lim(blob)

    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88, optimize=True)
    out.write_bytes(buf.getvalue())
    w, h = im.size
    return {
        "asset_id": stem,
        "group_id": stem,
        "variant_idx": 0,
        "rel_path": f"data/cg_assets/{BOOK_ID}/{stem}.jpg",
        "mime": "image/jpeg",
        "width": w,
        "height": h,
        "caption": f"CG {stem}",
        "is_cover": 0,
    }


def _collect_script_cg_ids(src_dir: Path) -> set[str]:
    ids: set[str] = set()
    evb = E.read_evb(src_dir / "cannonball.r514783")
    for k, blob in evb.items():
        if not k.lower().endswith(".gsc"):
            continue
        _, code, _ = G.parse_gsc(blob, "gbk")
        ops, _ = G.scan_opcodes_tolerant(code, "042")
        for _off, _op, raw in ops:
            if raw[:4] == b"\x00\x18\x01\x00" and len(raw) >= 8:
                vid, val = struct.unpack_from("<HH", raw, 4)
                if vid == 0x0065 and 1 <= val < 400:
                    ids.add(f"{val:04d}")
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract 042-Cannonball Event CGs")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    cover_path = args.out / "cover.jpg"
    if not cover_path.is_file():
        raise FileNotFoundError(f"Missing cover.jpg at {cover_path}")
    with Image.open(cover_path) as cov:
        cw, ch = cov.size

    # Remove stale CG gallery UI jpgs (0902..0905) if present
    for ui_id in ("0902", "0903", "0904", "0905"):
        stale = args.out / f"{ui_id}.jpg"
        if stale.is_file():
            stale.unlink()

    grpe = args.src / "grpe"
    all_files: dict[str, Path] = {}
    for ext in ("*.lim", "*.wcg"):
        for p in sorted(grpe.glob(ext)):
            if p.stem.isdigit() and 1 <= int(p.stem) < 400:
                all_files[p.stem] = p

    prio_ids = sorted(i for i in _collect_script_cg_ids(args.src) if i in all_files)
    prio_set = set(prio_ids)
    # Include 0350..0352 wcg if space permits, then fill ascending from remaining 0001..0345
    extra_ids = [s for s in sorted(all_files) if s not in prio_set]
    selected_stems = (prio_ids + extra_ids)[:MAX_CGS]
    selected_stems.sort()

    tasks = [(s, str(all_files[s]), str(args.out / f"{s}.jpg")) for s in selected_stems]
    workers = min(8, max(2, (os.cpu_count() or 4)))
    cg_assets: list[dict[str, Any]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        for res in ex.map(_decode_one, tasks):
            cg_assets.append(res)

    cg_assets.sort(key=lambda a: a["asset_id"])
    assets = [
        {
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        },
        *cg_assets,
    ]
    manifest = {
        "book_id": BOOK_ID,
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "cg_asset_count": len(cg_assets),
        "assets": assets,
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Extracted {len(cg_assets)} Event CGs (+ cover) into {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
