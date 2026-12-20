#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract the 057-Dies Irae Event CG set from the encoded Malie resources.

Sources (both verified against the shipped package):
  * `data/picture.lib` is a LIBU archive whose four top-level entries are the
    groups `bg`, `chara`, `event`, `mask` (as.ini: `EVENT=picture.lib|event|`).
    The `event` group is itself a LIBU archive with 892 entries: 673 .mgf
    raster pictures, 120 .svg composites, 89 .mpg movies, 3 .svgb, 6 nested
    groups and one .db.  `extract_ikabey_cg`-style decoding:
      - every 16-byte block is un-tweaked by ROL/ROR/ROL/ROR of its four
        little-endian dwords with cl = (block_index & 0xF) + 0x10 and then
        Camellia-128-ECB decrypted with the all-zero key (see tools/dies_lib.py
        for the disassembly evidence);
      - an `.mgf` file is `MalieGF\\0` followed by a plain PNG chunk stream, so
        swapping the 8 magic bytes for the PNG signature yields a valid PNG
        (800x600 RGBA for every Event CG).
  * `data/extra.lib` entry `cg.csv` is the game's own CG gallery index: 213
    rows / 566 names.  466 of those have a `.mgf` raster in the event group;
    the other 100 exist only as `.svg` composites and are not raster CGs.

Usage:
    python extract_dies_cg.py [--dry-run] [--only NAME ...] [--quality 78]
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import dies_lib  # noqa: E402

BOOK_ID = "057-Dies Irae"
GAME_DIR = Path(r"F:\Galgame\_extract\057-Dies Irae\Dies irae ～Acta est Fabula～")
DATA_DIR = GAME_DIR / "data"
PICTURE_LIB = DATA_DIR / "picture.lib"
EXTRA_LIB = DATA_DIR / "extra.lib"
ASSETS_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
CG_DIR = ASSETS_DIR / "cg"
MANIFEST_PATH = ASSETS_DIR / "manifest.json"


def read_gallery(extra: "dies_lib.LibU") -> list:
    """Rows of the in-game CG gallery: [(group_id, [names...]), ...]."""
    for ent in extra.entries(0):
        if ent["name"] == "cg.csv":
            break
    else:
        raise SystemExit("cg.csv not found in extra.lib")
    text = extra.member(ent).decode("cp932", "replace")
    rows = []
    for raw in text.splitlines():
        cells = [c.strip() for c in raw.split(",")]
        names = [c for c in cells[1:] if c]
        if not names:
            continue
        rows.append((cells[0], names))
    return rows


def raster_entries(pic: "dies_lib.LibU") -> dict:
    """stem -> entry for every `.mgf` inside the `event` group."""
    top = pic.entries(0)
    ev = None
    for ent in top:
        if ent["name"] == "event":
            ev = ent
            break
    if ev is None:
        raise SystemExit("`event` group not found in picture.lib")
    out = {}
    for ent in pic.entries(ev["off"]):
        stem, ext = os.path.splitext(ent["name"])
        if ext.lower() == ".mgf":
            out[stem] = ent
    return out


def extract(dry_run: bool, only=None, quality: int = 78) -> dict:
    with dies_lib.LibU(EXTRA_LIB) as extra:
        rows = read_gallery(extra)
    with dies_lib.LibU(PICTURE_LIB) as pic:
        mgfs = raster_entries(pic)
        plan = []          # (asset dict, entry)
        for ri, (group, names) in enumerate(rows):
            for vi, name in enumerate(names):
                ent = mgfs.get(name)
                if ent is None:
                    continue
                plan.append(({
                    "asset_id": "cg_" + name,
                    "group_id": "g%03d_%s" % (ri, names[0]),
                    "variant_idx": vi,
                    "name": name,
                    "rel_path": "data/cg_assets/%s/cg/%s.jpg" % (BOOK_ID, name),
                    "caption": "Event CG %s（%s）" % (name, group),
                }, ent))
        if only:
            keys = {k.lower() for k in only}
            plan = [p for p in plan if p[0]["name"].lower() in keys]
        print("gallery rows=%d names=%d rasterisable=%d planned=%d"
              % (len(rows), sum(len(r[1]) for r in rows), len(mgfs), len(plan)))
        if dry_run:
            for a, ent in plan[:10]:
                print("   %-12s %8d bytes" % (a["name"], ent["size"]))
            return {"planned": len(plan), "written": 0}

        CG_DIR.mkdir(parents=True, exist_ok=True)
        assets = []
        written = 0
        for a, ent in plan:
            dst = REPO_ROOT / a["rel_path"]
            png = dies_lib.mgf_to_png(pic.member(ent))
            im = Image.open(io.BytesIO(png))
            w, h = im.size
            im = im.convert("RGB")
            if not dst.is_file():
                im.save(dst, "JPEG", quality=quality, optimize=True)
                written += 1
            a.update({"mime": "image/jpeg", "width": w, "height": h})
            assets.append(a)

    # keep the existing cover entry, write the full manifest
    cover = None
    if MANIFEST_PATH.is_file():
        old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover"):
                cover = a
                break
    out_assets = []
    if cover is not None:
        out_assets.append(cover)
    for a in assets:
        row = {
            "asset_id": a["asset_id"],
            "group_id": a["group_id"],
            "variant_idx": a["variant_idx"],
            "rel_path": a["rel_path"],
            "mime": a["mime"],
            "width": a["width"],
            "height": a["height"],
            "caption": a["caption"],
            "is_cover": 0,
        }
        out_assets.append(row)
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(plan),
        "extracted_cgs": len(assets),
        "groups": len({a["group_id"] for a in assets}),
        "has_cover": cover is not None,
        "cover": cover["rel_path"] if cover else "",
        "deferred_reason": "",
        "cgs": [a["asset_id"] for a in assets],
        "assets": out_assets,
        "source": {
            "archive": "data/picture.lib#event",
            "gallery": "data/extra.lib#cg.csv",
            "scheme": "LIBU / Camellia-128-ECB zero key / dword-rotate cl=(n&0xF)+0x10",
            "raster": "MalieGF -> PNG (800x600 RGBA) -> JPEG",
        },
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print("wrote %s: %d assets (%d new files)" % (MANIFEST_PATH, len(out_assets), written))
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract 057-Dies Irae Event CGs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", nargs="+", default=None)
    ap.add_argument("--quality", type=int, default=78)
    args = ap.parse_args(argv)
    extract(args.dry_run, args.only, args.quality)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
