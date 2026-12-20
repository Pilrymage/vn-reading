#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""105 Kana Imouto -- extract the Event CGs from the GGD (SM2MPX10) archive.

Every Ikura GDL graphic is a "GGPFAIKE" container (verified on all 793 entries of
the GGD archive):

    0x00  "GGPFAIKE"        magic (u32 "GGPF" + u32 "AIKE")
    0x08  u32 0             unused
    0x0C  8 bytes           per-file mask seed (differs per file, constant inside a file)
    0x14  u32 0x24          header size
    0x18  u32               payload size  (= file size - 0x24)
    0x20  8 bytes 0         unused
    0x24  PNG stream, XOR-masked with an 8-byte repeating key

The mask key is recoverable from the PNG signature: key[i] = body[i] ^ SIG[i].
Two of the four key words are always zero (phases 2,3,6,7), i.e. the mask only
touches bytes 0,1 and 4,5 of each 8-byte group.  The recipe is confirmed by
inflating the whole IDAT chain: zlib.decompress yields exactly h*(w*3+1) bytes
with valid filter bytes for every single entry, so the payload really is a plain
PNG (RGB 800x600 for CGs/backgrounds, RGBA 800x600 for character sprites).

Event CGs are the KE### family (KE001A .. KE062, 800x600 RGB); KED## are the
ending CGs, KBG## backgrounds, KS* character sprites, ST1_/ST2_ the staff roll,
TIT_/OP_/END_/LOAD_/SAVE_/SCE_/SL_/EXT_/KAK_/ME_ UI.  The P<n> suffixes are
partial-overlay差分 of the base CG and are therefore not mounted.

Output: data/cg_assets/105-Kana Imouto/cg/<NAME>.jpg + manifest.json
Usage:  python tools/extract_kana_cg.py
"""
from __future__ import annotations

import io
import json
import re
import struct
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
GAME = Path(r"F:\Galgame\_extract\105-Kana Imouto\加奈…欢迎回来!!")
BOOK_ID = "105-Kana Imouto"
OUT_DIR = REPO / "data" / "cg_assets" / BOOK_ID
SIG = b"\x89PNG\r\n\x1a\n"
GGP_MAGIC = b"GGPFAIKE"
HDR = 0x24

BASE_CG = re.compile(r"^KE(\d{3})[A-Z]?$")
ENDING_CG = re.compile(r"^KED(\d{2})[A-Z]?$")


def mpx_entries(data: bytes) -> list[tuple[str, int, int]]:
    if data[:8] != b"SM2MPX10":
        raise ValueError("not a SM2MPX10 archive")
    count = struct.unpack_from("<I", data, 8)[0]
    out: list[tuple[str, int, int]] = []
    off = 0x20
    for _ in range(count):
        name = data[off:off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", data, off + 12)
        out.append((name, noff, size))
        off += 20
    return out


def demask(blob: bytes) -> bytes | None:
    """GGPFAIKE container -> PNG bytes (None when the container is not GGPFAIKE)."""
    if blob[:8] != GGP_MAGIC:
        return None
    body = blob[HDR:]
    key = bytes(body[i] ^ SIG[i] for i in range(8))
    return bytes(c ^ key[i % 8] for i, c in enumerate(body))


def caption_for(stem: str) -> str:
    m = BASE_CG.match(stem)
    if m:
        return "事件 CG %s" % m.group(1)
    m = ENDING_CG.match(stem)
    if m:
        return "结局 CG %s" % m.group(1)
    return stem


def main() -> int:
    arc = GAME / "GGD"
    data = arc.read_bytes()
    entries = mpx_entries(data)
    OUT_DIR.joinpath("cg").mkdir(parents=True, exist_ok=True)

    manifest_path = OUT_DIR / "manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    cover = [a for a in old.get("assets") or [] if a.get("is_cover")]

    assets: list[dict] = []
    seen: set[str] = set()
    total = 0
    for name, off, size in entries:
        stem = Path(name).stem
        if not (BASE_CG.match(stem) or ENDING_CG.match(stem)):
            continue
        if stem in seen:
            continue
        seen.add(stem)
        png = demask(data[off:off + size])
        if png is None or png[:8] != SIG:
            print("  skip (not a masked PNG):", name)
            continue
        rel = Path("data") / "cg_assets" / BOOK_ID / "cg" / (stem + ".jpg")
        dst = REPO / rel
        try:
            with Image.open(io.BytesIO(png)) as im:
                im = im.convert("RGB")
                w, h = im.size
                if w > 960:
                    im = im.resize((960, round(h * 960 / w)), Image.LANCZOS)
                    w, h = im.size
                im.save(dst, "JPEG", quality=82, optimize=True)
        except Exception as exc:
            print("  skip (%s): %s" % (exc, name))
            continue
        total += dst.stat().st_size
        assets.append({
            "asset_id": stem.lower(),
            "group_id": stem.lower(),
            "variant_idx": 0,
            "rel_path": rel.as_posix(),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": caption_for(stem),
            "is_cover": 0,
        })

    all_assets = cover + sorted(assets, key=lambda a: a["asset_id"])
    manifest = {
        "book_id": BOOK_ID,
        "source": "GGD (SM2MPX10) / *.GGP (GGPFAIKE, PNG XOR-mask)",
        "assets": all_assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("cover=%d cg=%d files, %.1f MiB, total assets=%d"
          % (len(cover), len(assets), total / 1048576.0, len(all_assets)))
    print("wrote", manifest_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
