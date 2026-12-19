#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Event CGs from 014-YU-NO (AI5WIN vBG.ARC / BG.ARC `.GP8` images).

Confirmed `.GP8` binary layout (verified across vBG.ARC):
  - `u16 x, u16 y, u16 width, u16 height` (top-left screen coordinates)
  - `256 * 4` bytes BGR0 palette (`B, G, R, 0`)
  - Silky/AI5WIN LZSS-compressed 8-bit indexed pixel stream, stored bottom-up
    (Windows DIB scanline order -> vertically flipped on decode).

Partial variant overlays (e.g., `0050B.GP8` over `0050.GP8`) are composited onto
their full-frame base CG at `(x - base_x, y - base_y)`. Split halves `0904.GP8`
+ `0904B.GP8` are stitched into a single 640x400 CG `0904`.

Outputs RGB JPEGs (`quality=85`) into `data/cg_assets/014-YU-NO/cg/<ASSET_ID>.jpg`
and updates `data/cg_assets/014-YU-NO/manifest.json` (preserving `cover.jpg`).
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_ai5 import Ai5Arc, lzss_decode  # noqa: E402

DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / "014-YU-NO"

# Location / cave / puzzle backgrounds & non-CG overlays (excluded from Event CGs)
EXCLUDED_STEMS = {
    "0223", "0305", "0380B", "0400", "0790", "0800",
    "0837", "0839C", "0937", "1330P", "2035", "2410", "2455",
}
EXCLUDED_PREFIXES = ("0810", "0830", "0835", "0840", "0850", "0855", "0860", "0915", "0930", "0941", "0942")


def decode_gp8(packed: bytes) -> tuple[int, int, int, int, np.ndarray]:
    """Decode a raw `.GP8` payload into `(x, y, w, h, rgb_uint8_array)`."""
    if len(packed) < 8 + 1024:
        raise ValueError(f"GP8 payload too short: {len(packed)} bytes")
    x, y, w, h = struct.unpack_from("<4H", packed, 0)
    if w <= 0 or h <= 0:
        raise ValueError(f"Invalid GP8 dimensions: {w}x{h}")
    pal = np.frombuffer(packed[8 : 8 + 1024], dtype=np.uint8).reshape(256, 4)
    raw_pix = lzss_decode(packed[8 + 1024 :])
    need = w * h
    if len(raw_pix) < need:
        raise ValueError(f"GP8 LZSS underflow: got {len(raw_pix)}, need {need}")
    pix = np.frombuffer(raw_pix[:need], dtype=np.uint8).reshape(h, w)[::-1, :]
    rgb = pal[pix][:, :, [2, 1, 0]].copy()
    return x, y, w, h, rgb


def _base_stem(stem: str) -> str:
    m = re.match(r"^((?:SP)?\d+)", stem)
    return m.group(1) if m else stem


def _is_event_cg_stem(stem: str, bg_gallery_stems: set[str]) -> bool:
    if "AN" in stem:
        return False
    if not (re.match(r"^\d{4}", stem) or re.match(r"^SP\d{3}", stem)):
        return False
    if stem in bg_gallery_stems or stem in EXCLUDED_STEMS:
        return False
    if stem.startswith(EXCLUDED_PREFIXES):
        return False
    base = _base_stem(stem)
    if base != stem and (base in bg_gallery_stems or base in EXCLUDED_STEMS):
        return False
    return True


def _collect_bg_gallery_stems(vmes_path: Path) -> set[str]:
    if not vmes_path.is_file():
        return set()
    vmes = Ai5Arc(vmes_path)
    bg_stems: set[str] = set()
    for e in vmes.entries:
        if e["name"].upper() in ("SP_CG3.MES", "SP_CG4.MES"):
            raw = vmes.read(e)
            for m in re.finditer(rb"([0-9a-z_]{2,16}\.gp8)", raw, re.I):
                st = m.group(1).decode("ascii").upper().rsplit(".", 1)[0]
                bg_stems.add(st)
    return bg_stems


def extract_cgs(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    quality: int = 85,
) -> dict[str, Any]:
    vbg_path = game_dir / "vBG.ARC"
    if not vbg_path.is_file():
        vbg_path = game_dir / "BG.ARC"
    arc = Ai5Arc(vbg_path)
    bg_gallery_stems = _collect_bg_gallery_stems(game_dir / "vMES.ARC")

    entries_by_stem: dict[str, dict[str, Any]] = {}
    for e in arc.entries:
        stem = e["name"].rsplit(".", 1)[0].upper()
        if _is_event_cg_stem(stem, bg_gallery_stems):
            entries_by_stem[stem] = e

    # Decode all selected GP8s first so base frames are ready for partial overlays
    decoded: dict[str, tuple[int, int, int, int, np.ndarray]] = {}
    for stem in sorted(entries_by_stem):
        decoded[stem] = decode_gp8(arc.packed(entries_by_stem[stem]))

    # Special case: 0904 (0,0,320,400) + 0904B (320,0,320,400) -> full 640x400 0904
    if "0904" in decoded and "0904B" in decoded:
        x1, y1, w1, h1, r1 = decoded["0904"]
        x2, y2, w2, h2, r2 = decoded["0904B"]
        if (x1, y1, w1, h1) == (0, 0, 320, 400) and (x2, y2, w2, h2) == (320, 0, 320, 400):
            canvas = np.zeros((400, 640, 3), dtype=np.uint8)
            canvas[:, :320] = r1
            canvas[:, 320:] = r2
            decoded["0904"] = (0, 0, 640, 400, canvas)
            del decoded["0904B"]

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    # Composite partials onto base frames and export JPEGs
    final_images: dict[str, tuple[int, int, str]] = {}
    skipped_partials: list[str] = []

    for stem in sorted(decoded):
        x, y, w, h, rgb = decoded[stem]
        if (w, h) in ((512, 288), (640, 400), (512, 200)):
            out_rgb = rgb
        else:
            base_st = _base_stem(stem)
            if base_st not in decoded:
                skipped_partials.append(stem)
                continue
            bx, by, bw, bh, brgb = decoded[base_st]
            dx, dy = x - bx, y - by
            if dx < 0 or dy < 0 or dx + w > bw or dy + h > bh:
                skipped_partials.append(stem)
                continue
            out_rgb = brgb.copy()
            out_rgb[dy : dy + h, dx : dx + w] = rgb

        out_path = cg_dir / f"{stem}.jpg"
        Image.fromarray(out_rgb, mode="RGB").save(out_path, format="JPEG", quality=quality)
        oh, ow = out_rgb.shape[:2]
        rel_path = f"data/cg_assets/014-YU-NO/cg/{stem}.jpg"
        final_images[stem] = (ow, oh, rel_path)

    # Verify 100% of extracted JPEGs
    verified = 0
    low_std: list[tuple[str, float]] = []
    for stem, (ow, oh, rel_path) in sorted(final_images.items()):
        p = REPO_ROOT / rel_path
        with Image.open(p) as im:
            im.verify()
        with Image.open(p) as im:
            im.load()
            arr = np.asarray(im, dtype=np.float32)
            std = float(arr.std())
            if std < 3.0:
                low_std.append((stem, round(std, 3)))
            assert im.size == (ow, oh), f"{stem}: size {im.size} != {(ow, oh)}"
        verified += 1

    # Load existing manifest to preserve cover asset
    manifest_path = out_dir / "manifest.json"
    cover_asset = None
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover"):
                cover_asset = a
                break
    if cover_asset is None:
        cover_path = out_dir / "cover.jpg"
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
        cover_asset = {
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": "data/cg_assets/014-YU-NO/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": "014-YU-NO 封面",
            "is_cover": 1,
        }

    # Group variants by base stem
    groups: dict[str, list[str]] = defaultdict(list)
    for stem in sorted(final_images):
        groups[_base_stem(stem)].append(stem)

    assets: list[dict[str, Any]] = [cover_asset]
    for grp in sorted(groups):
        members = sorted(groups[grp], key=lambda s: (0 if s == grp else 1, len(s), s))
        for v_idx, stem in enumerate(members):
            ow, oh, rel_path = final_images[stem]
            assets.append({
                "asset_id": stem,
                "group_id": grp.lower(),
                "variant_idx": v_idx,
                "rel_path": rel_path,
                "mime": "image/jpeg",
                "width": ow,
                "height": oh,
                "caption": f"YU-NO 事件CG {stem}",
                "is_cover": 0,
            })

    manifest = {
        "book_id": "014-YU-NO",
        "candidates_total": len(entries_by_stem),
        "extracted_cgs": len(final_images),
        "groups": len(groups),
        "has_cover": True,
        "cover": cover_asset["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "source_arc": vbg_path.name,
        "candidates_total": len(entries_by_stem),
        "extracted_cgs": len(final_images),
        "groups": len(groups),
        "verified": verified,
        "skipped_partials": skipped_partials,
        "low_std": low_std,
        "manifest": str(manifest_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract 014-YU-NO Event CGs from vBG.ARC")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--quality", type=int, default=85)
    args = parser.parse_args(argv)
    res = extract_cgs(args.game_dir, args.out_dir, quality=args.quality)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
