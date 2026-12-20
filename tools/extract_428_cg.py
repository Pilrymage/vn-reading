#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract 428 Shibuya Scramble Event CGs from the game WAD.

Source of truth
---------------
`shibuya_desktop_data_core.wad` (AGAR container) carries the game's whole
graphic set.  Two layers matter here:

* `graphic/scene/mtumbnail/*.dds` - 871 images named
  `<script>_<block4>_c<nn>.dds`, i.e. exactly the entries the game itself
  registers in its CG gallery.  They cover 108 script prefixes, so every
  chapter of all seven protagonists has Event CGs.
* `graphic/scene/{a01a,a01b,k01a,k01b}/*.dds` - full-resolution scene art.
  The desktop build only ships these four scene folders; the rest of the
  game's art lives in the (absent) high-res asset set, so the gallery
  thumbnails are the only complete, genuine CG source.

Every image is decoded from the packed DDS (DXT1/DXT5) with Pillow and written
as JPEG.  Nothing is upscaled, cropped, retinted or otherwise invented: the
manifest maps asset_id to the original WAD entry name so a reader can trace
each picture back to the archive byte range it came from.

`<script>_<block4>_c<nn>` is also the key used by import_428_graph.py to
mount the picture inside the script block that displays it (428 numbers its
script blocks with the same four digits).
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_428_wad as W  # noqa: E402
from PIL import Image  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
BOOK_ID = "050-428 Shibuya Scramble"
OUT_DIR = REPO / "data" / "cg_assets" / BOOK_ID
CG_DIR_REL = "data/cg_assets/" + BOOK_ID + "/cg"

THUMB_RE = re.compile(r"^graphic/scene/mtumbnail/([a-z]\d+[a-z]?)_(\d{4})_(c\d+[a-z]?)\.dds$")
FULL_RE = re.compile(r"^graphic/scene/([a-z]\d+[a-z]?)/([a-z]\d+[a-z]?)_(\d{4})_(c\d+[a-z]?)\.dds$")
SKIP = {"black", "game_start"}


def decode_dds(raw: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(raw))
    im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        # 428 stores cut-out art with alpha; flatten onto black like the
        # in-game stage backdrop so the JPEG has no transparent holes.
        bg = Image.new("RGBA", im.size, (0, 0, 0, 255))
        bg.alpha_composite(im)
        im = bg.convert("RGB")
    else:
        im = im.convert("RGB")
    return im


def main() -> int:
    files, data_offset = W.read_wad(W.NEW)
    by_name = {f["name"]: f for f in files}

    picks: dict[str, dict] = {}
    for name in by_name:
        m = THUMB_RE.match(name)
        if not m:
            continue
        stem = Path(name).stem
        if stem in SKIP:
            continue
        picks[stem] = {"script": m.group(1), "block": m.group(2), "cut": m.group(3), "name": name}
    thumbs = len(picks)

    upgraded = 0
    for name in by_name:
        m = FULL_RE.match(name)
        if not m:
            continue
        stem = Path(name).stem
        ent = picks.get(stem)
        if ent is None:
            continue
        ent["name"] = name
        ent["full"] = True
        upgraded += 1

    (OUT_DIR / "cg").mkdir(parents=True, exist_ok=True)

    assets: list[dict] = []
    failed: list[str] = []
    for stem in sorted(picks):
        ent = picks[stem]
        try:
            raw = W.read_file(W.NEW, data_offset, by_name[ent["name"]])
            im = decode_dds(raw)
        except Exception as exc:  # noqa: BLE001
            failed.append(stem + ": " + type(exc).__name__ + ": " + str(exc))
            continue
        rel = CG_DIR_REL + "/" + stem + ".jpg"
        im.save(REPO / rel, "JPEG", quality=86, optimize=True)
        assets.append(
            {
                "asset_id": stem,
                "group_id": ent["script"] + "_" + ent["block"],
                "variant_idx": 0,
                "rel_path": rel,
                "mime": "image/jpeg",
                "width": im.width,
                "height": im.height,
                "caption": stem,
                "is_cover": 0,
                "script": ent["script"],
                "block": ent["block"],
                "source_entry": ent["name"],
            }
        )

    seen: dict[str, int] = {}
    for a in assets:
        g = a["group_id"]
        a["variant_idx"] = seen.get(g, 0)
        seen[g] = a["variant_idx"] + 1

    cover_rel = "data/cg_assets/" + BOOK_ID + "/cover.jpg"
    cover = {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": cover_rel,
        "mime": "image/jpeg",
        "width": 600,
        "height": 900,
        "caption": BOOK_ID + " 封面",
        "is_cover": 1,
    }
    if (REPO / cover_rel).is_file():
        try:
            with Image.open(REPO / cover_rel) as im:
                cover["width"], cover["height"] = im.size
        except Exception:  # noqa: BLE001
            pass
    all_assets = [cover] + assets

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": thumbs,
        "extracted_cgs": len(assets),
        "groups": len({a["group_id"] for a in assets}),
        "has_cover": True,
        "cover": cover_rel,
        "deferred_reason": "",
        "source": "shibuya_desktop_data_core.wad: graphic/scene/mtumbnail + graphic/scene/{a01a,a01b,k01a,k01b}",
        "cgs": [
            {
                "asset_id": a["asset_id"],
                "script": a["script"],
                "block": a["block"],
                "rel_path": a["rel_path"],
                "source_entry": a["source_entry"],
            }
            for a in assets
        ],
        "assets": all_assets,
    }
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    total_bytes = sum((REPO / a["rel_path"]).stat().st_size for a in all_assets)
    print("gallery entries :", thumbs)
    print("full-res upgrade:", upgraded)
    print("written         :", len(assets), "CGs,", len({a["group_id"] for a in assets}), "groups")
    print("cover           :", cover["width"], "x", cover["height"], "->", cover_rel)
    print("total bytes     :", format(total_bytes, ","), "(", round(total_bytes / 1048576, 1), "MiB )")
    if assets:
        sizes = sorted({(a["width"], a["height"]) for a in assets})
        print("distinct sizes  :", sizes[:6], "..." if len(sizes) > 6 else "")
    if failed:
        print("FAILED", len(failed))
        for f in failed[:10]:
            print("   ", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
