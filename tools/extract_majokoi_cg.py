#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract canonical Event CGs (one per group) for 099-Majo Koi Nikki.

Reads SoftPal `ev.pac` (`GE \x00` method-3 PGD images) from:
  F:\Galgame\_extract\099-Majo Koi Nikki\魔女恋爱日记\ev.pac
decodes each canonical group representative (e.g. `EV001A.PGD`, `EV101A.PGD`, ...),
converts to RGB JPEG (`quality=85`, max width 1280px) under:
  data/cg_assets/099-Majo Koi Nikki/cg/
and updates `manifest.json` while preserving `cover.jpg`.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_pac import PacArchive  # noqa: E402

BOOK_ID = "099-Majo Koi Nikki"
DEFAULT_EV_PAC = Path(
    r"F:\Galgame\_extract\099-Majo Koi Nikki\魔女恋爱日记\ev.pac"
)
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def unpack_pgd_ge3(raw: bytes) -> Image.Image:
    """Decode SoftPal `GE \\x00` method-3 compressed image into an RGB PIL Image."""
    if raw[:4] != b"GE \x00":
        raise ValueError(f"Unsupported PGD magic: {raw[:4]!r}")
    method = struct.unpack_from("<H", raw, 28)[0]
    if method != 3:
        raise ValueError(f"Unsupported GE compression method: {method}")
    uncomp_size, comp_size = struct.unpack_from("<II", raw, 32)
    comp = raw[40:40 + comp_size]

    out = bytearray(uncomp_size)
    spos = 0
    dpos = 0
    slen = len(comp)
    mask = 2
    while dpos < uncomp_size and spos < slen:
        mask >>= 1
        if mask == 1:
            mask = comp[spos] | 0x100
            spos += 1
        if mask & 1:
            lo, hi = comp[spos], comp[spos + 1]
            spos += 2
            val = lo | (hi << 8)
            count = val & 7
            if (val & 8) == 0:
                count = (count << 8) | comp[spos]
                spos += 1
            count += 4
            off = val >> 4
            for _ in range(count):
                if dpos >= uncomp_size:
                    break
                out[dpos] = out[dpos - off]
                dpos += 1
        else:
            cnt = comp[spos]
            spos += 1
            out[dpos:dpos + cnt] = comp[spos:spos + cnt]
            spos += cnt
            dpos += cnt

    _, bpp, w, h = struct.unpack_from("<4H", out, 0)
    bpp_bytes = bpp // 8
    stride = w * bpp_bytes
    filters = out[8:8 + h]
    pix = np.frombuffer(out, dtype=np.uint8, count=h * stride, offset=8 + h).reshape(h, w, bpp_bytes)
    dst = np.empty((h, w, bpp_bytes), dtype=np.uint8)

    for y in range(h):
        f = filters[y]
        row_p = pix[y]
        if f == 0:
            dst[y] = row_p
        elif f == 1:
            arr = row_p.astype(np.int32)
            arr[1:] = -arr[1:]
            dst[y] = (np.cumsum(arr, axis=0) & 0xFF).astype(np.uint8)
        elif f == 2:
            up = dst[y - 1].astype(np.int32) if y > 0 else np.zeros((w, bpp_bytes), dtype=np.int32)
            dst[y] = ((up - row_p.astype(np.int32)) & 0xFF).astype(np.uint8)
        elif f == 4:
            up_row = dst[y - 1].tolist() if y > 0 else [[0] * bpp_bytes for _ in range(w)]
            p_list = row_p.tolist()
            d_row = [list(p_list[0])]
            for x in range(1, w):
                prev_px = d_row[x - 1]
                up_px = up_row[x]
                cur_px = p_list[x]
                d_row.append([(((prev_px[c] + up_px[c]) >> 1) - cur_px[c]) & 0xFF for c in range(bpp_bytes)])
            dst[y] = np.asarray(d_row, dtype=np.uint8)
        else:
            raise ValueError(f"Unknown PGD filter {f} at row {y}")

    raw_bytes = dst.tobytes()
    mode = "RGBA" if bpp == 32 else "RGB"
    raw_mode = "BGRA" if bpp == 32 else "BGR"
    im = Image.frombytes(mode, (w, h), raw_bytes, "raw", raw_mode)
    if im.mode == "RGBA":
        bg = Image.new("RGBA", im.size, (248, 246, 242, 255))
        bg.alpha_composite(im)
        return bg.convert("RGB")
    return im


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def extract_cgs(ev_pac: Path, out_dir: Path, max_width: int = 1280) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    cover_entry = next((a for a in old_manifest.get("assets") or [] if a.get("is_cover")), None)
    if not cover_entry:
        cover_path = out_dir / "cover.jpg"
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
        cover_entry = {
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        }

    arc = PacArchive(ev_pac)
    pgds = [e for e in arc.entries if e.name.upper().endswith(".PGD")]
    by_group: dict[str, list[str]] = {}
    for e in pgds:
        stem = Path(e.name).stem.lower()
        gid = _cg_group_id(stem)
        by_group.setdefault(gid, []).append(e.name)

    assets: list[dict[str, Any]] = [cover_entry]
    resample = getattr(Image, "Resampling", Image).LANCZOS

    for gid in sorted(by_group):
        members = sorted(by_group[gid], key=lambda n: (0 if Path(n).stem.lower().endswith("a") else 1, n.lower()))
        chosen = members[0]
        aid = Path(chosen).stem.lower()
        im = unpack_pgd_ge3(arc.read(chosen))
        if im.width > max_width:
            nh = max(1, round(im.height * (max_width / im.width)))
            im = im.resize((max_width, nh), resample)
        rel_path = f"data/cg_assets/{BOOK_ID}/cg/{aid}.jpg"
        im.save(REPO_ROOT / rel_path, "JPEG", quality=85, optimize=True)
        assets.append({
            "asset_id": aid,
            "group_id": gid,
            "variant_idx": 0,
            "rel_path": rel_path,
            "mime": "image/jpeg",
            "width": im.width,
            "height": im.height,
            "caption": f"魔女恋爱日记 · 事件插画（{aid}）",
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(pgds),
        "extracted_cgs": len(assets) - 1,
        "groups": len(by_group),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Event CGs for 099-Majo Koi Nikki")
    ap.add_argument("--ev-pac", type=Path, default=DEFAULT_EV_PAC)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = ap.parse_args()

    manifest = extract_cgs(args.ev_pac, args.out_dir)
    print(
        f"{BOOK_ID}: extracted {manifest['extracted_cgs']} CGs "
        f"({manifest['groups']} groups from {manifest['candidates_total']} candidates)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
