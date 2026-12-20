#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract real Event CGs from 044-IO's `CHIP.arc` & `CHIP_S.arc` (WIPF) into
`data/cg_assets/044-IO/` and update `manifest.json`.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
BOOK_ID = "044-IO"
OUT_DIR = DATA_DIR / "cg_assets" / BOOK_ID
GAME_DIR = Path(r"F:\Galgame\_extract\044-IO\Ｉ／Ｏ‐revisionⅡ")
CHIP_ARCS = [GAME_DIR / "CHIP.arc", GAME_DIR / "CHIP_S.arc"]
RIO_ARC = GAME_DIR / "Rio.arc"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
from extract_io import read_index, unrot  # noqa: E402
from extract_yumemiru_cg import decode_wip  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 82


def _cg_group_id(stem: str) -> str:
    s = stem.lower()
    m = re.match(r"^((?:ev[a-z]?|ilst)\d+)", s)
    if m:
        return m.group(1)
    return s


def _referenced_cgs() -> set[str]:
    data = RIO_ARC.read_bytes()
    refs: set[str] = set()
    for _name, size, off in read_index(data):
        blob = unrot(data[off : off + size])
        for m in re.finditer(rb"((?:EV|ILST)[A-Z0-9_]+)\x00", blob, re.I):
            refs.add(m.group(1).decode("ascii", "ignore").upper())
    return refs


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    refs = _referenced_cgs()

    seen: set[str] = set()
    candidates: list[tuple[str, Path, int, int]] = []
    for arc_path in CHIP_ARCS:
        with arc_path.open("rb") as f:
            ntypes = struct.unpack("<I", f.read(4))[0]
            hdr = f.read(ntypes * 12)
            for i in range(ntypes):
                ext, cnt, off = struct.unpack_from("<4sII", hdr, i * 12)
                if ext.split(b"\0")[0].decode("ascii", "replace") != "WIP":
                    continue
                f.seek(off)
                idx = f.read(cnt * 17)
                for j in range(cnt):
                    name = idx[j * 17 : j * 17 + 9].split(b"\0")[0].decode("ascii", "replace")
                    up = name.upper()
                    if not up.startswith(("EV", "ILST")):
                        continue
                    if up not in refs:
                        continue
                    if up in seen:
                        continue
                    seen.add(up)
                    sz, foff = struct.unpack_from("<II", idx, j * 17 + 9)
                    candidates.append((name, arc_path, sz, foff))

    candidates.sort(key=lambda t: t[0].upper())

    assets: list[dict[str, Any]] = []
    cover_path = OUT_DIR / "cover.jpg"
    if cover_path.is_file() and cover_path.stat().st_size > 0:
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
        assets.append({
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        })

    group_counts: dict[str, int] = defaultdict(int)
    extracted = 0
    open_files: dict[Path, Any] = {p: p.open("rb") for p in CHIP_ARCS}
    try:
        for name, arc_path, sz, foff in candidates:
            aid = name.lower()
            dst = OUT_DIR / f"{aid}.jpg"
            if dst.is_file() and dst.stat().st_size > 0:
                with Image.open(dst) as ex:
                    w, h = ex.size
            else:
                fh = open_files[arc_path]
                fh.seek(foff)
                im = decode_wip(fh.read(sz))
                if im is None:
                    continue
                stat = ImageStat.Stat(im.resize((64, 64)))
                if max(stat.stddev) < 4.0:
                    continue
                if im.width > MAX_WIDTH:
                    nh = max(1, round(im.height * (MAX_WIDTH / im.width)))
                    im = im.resize((MAX_WIDTH, nh), getattr(Image, "Resampling", Image).LANCZOS)
                im.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
                w, h = im.size
            gid = _cg_group_id(aid)
            v_idx = group_counts[gid]
            group_counts[gid] += 1
            assets.append({
                "asset_id": aid,
                "group_id": gid,
                "variant_idx": v_idx,
                "rel_path": f"data/cg_assets/{BOOK_ID}/{aid}.jpg",
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": f"事件插画 {name.upper()}",
                "is_cover": 0,
            })
            extracted += 1
    finally:
        for fh in open_files.values():
            fh.close()

    summary = {
        "book_id": BOOK_ID,
        "candidates_total": len(candidates),
        "extracted_cgs": extracted,
        "groups": len(group_counts),
        "has_cover": any(a["is_cover"] == 1 for a in assets),
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{BOOK_ID}] extracted={extracted}/{len(candidates)} groups={len(group_counts)} cover={summary['has_cover']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
