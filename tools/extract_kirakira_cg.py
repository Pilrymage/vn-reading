#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs for 080-Kira Kira (KIRA☆KIRA) from the BGI archives.

Container / image format (both verified against this title by byte probes):

* data02000.arc is a BGI "PackFile    " archive (see engine_arc_bgi.py):
  1243 entries, name[16] + u32 offset + u32 size in a 32-byte stride.
* every entry is a BGI "CompressedBG___" bitmap:
      +0x00  char[16]  "CompressedBG___\0"
      +0x10  u16 w, u16 h, u32 bpp, u32 a, u32 b, u32 data1_len,
             u32 key, u32 enc_len, u32 c
      +0x30  256-entry frequency table (enc_len bytes, decrypted with the
             same 20021/346 LCG the DSC scripts use)
      then a Huffman-coded stream -> zero-RLE -> average-delta unfilter
  (same decoder that was validated on 062-Chou Dengeki Stryker)

What gets extracted: only the "イベント_*" bitmaps that the story scripts
actually display as a background -- discovered by parsing data01000.arc at
opcode level (0x280 / 0x281 / 0x284 = set background), so the manifest is a
function of the scripts, not of the archive file list.  "カット_*" (cut-in
sprites), bg scenery and black/white fades are excluded.

Note the script strings are upper-case (イベント_A010) while the archive
entries are lower-case (イベント_a010); lookup is case-folded.

Usage::

    python tools/extract_kirakira_cg.py --probe --limit 3   # decode 3, print sizes
    python tools/extract_kirakira_cg.py                    # write jpgs + manifest.json
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_arc_bgi_code as CODE  # noqa: E402
import engine_arc_dsc as D  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402

BOOK_ID = "080-Kira Kira"
GAME_DIR = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")
SCRIPT_ARC = GAME_DIR / "data01000.arc"
IMAGE_ARC = GAME_DIR / "data02000.arc"
OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MAX_WIDTH = 1024
JPEG_QUALITY = 82
MIN_W, MIN_H = 400, 300


def decode_cbg(blob: bytes) -> Image.Image:
    """Decode one BGI "CompressedBG___" bitmap (24-bit BGR / 32-bit BGRA)."""
    if len(blob) < 48 or blob[:16] != b"CompressedBG___\x00":
        raise ValueError("not a CompressedBG: " + repr(blob[:16]))
    w, h, bpp, _a, _b, data1_len, key, enc_len, _c = struct.unpack_from(
        "<HHIIIIIII", blob, 16
    )

    # 1. decrypt the 256-entry frequency table
    hv = key
    dec = bytearray(enc_len)
    for i in range(enc_len):
        edx = (20021 * (hv & 0xFFFF)) & 0xFFFFFFFF
        eax = (
            20021 * ((hv >> 16) & 0xFFFF) + 346 * hv + ((edx >> 16) & 0xFFFF)
        ) & 0xFFFFFFFF
        hv = (((eax & 0xFFFF) << 16) + (edx & 0xFFFF) + 1) & 0xFFFFFFFF
        dec[i] = (blob[48 + i] - (eax & 0xFF)) & 0xFF

    # 2. 256 varint weights
    weights: list[int] = []
    pos = 0
    for _ in range(256):
        val = 0
        shift = 0
        while True:
            c = dec[pos]
            pos += 1
            val |= (c & 0x7F) << shift
            if not (c & 0x80):
                break
            shift += 7
        weights.append(val)

    # 3. Huffman tree (merge the two lowest weights; code lengths follow weights)
    nodes: list[list[Any]] = [[weights[i], True, -1, -1] for i in range(256)]
    used = [weights[i] == 0 for i in range(256)]
    root_sum = sum(weights)
    while True:
        cands = [(nodes[idx][0], idx) for idx in range(len(nodes)) if not used[idx]]
        if len(cands) < 2:
            break
        cands.sort()
        w1, i1 = cands[0]
        w2, i2 = cands[1]
        used[i1] = True
        used[i2] = True
        nodes.append([w1 + w2, False, i1, i2])
        used.append(False)
        if w1 + w2 >= root_sum:
            break
    root = len(nodes) - 1

    # 4. Huffman-decode the intermediate stream
    src = blob[48 + enc_len:]
    sp = 0
    bitbuf = 0
    nbits = 0
    out1 = bytearray(data1_len)
    for k in range(data1_len):
        cur = root
        while not nodes[cur][1]:
            if nbits == 0:
                bitbuf = src[sp]
                sp += 1
                nbits = 8
            nbits -= 1
            cur = nodes[cur][2 + ((bitbuf >> nbits) & 1)]
        out1[k] = cur

    # 5. zero-RLE: alternating (skip-count, literal-run) varints
    bpp_bytes = bpp // 8
    total = w * h * bpp_bytes
    raw = bytearray(total)
    op = 0
    ip = 0
    zero_flag = False
    while op < total and ip < len(out1):
        val = 0
        shift = 0
        while True:
            c = out1[ip]
            ip += 1
            val |= (c & 0x7F) << shift
            if not (c & 0x80):
                break
            shift += 7
        if zero_flag:
            op += val
        else:
            raw[op:op + val] = out1[ip:ip + val]
            ip += val
            op += val
        zero_flag = not zero_flag

    # 6. average-delta unfilter: pixel += (left + up) // 2
    # The row-local left edge must be resolved *before* the rest of its row,
    # so both cases have to live in the same left-to-right, top-to-bottom pass.
    stride = w * bpp_bytes
    for y in range(h):
        row = y * stride
        for x in range(stride):
            p = row + x
            if x >= bpp_bytes and y > 0:
                avg = (raw[p - bpp_bytes] + raw[p - stride]) >> 1
            elif x >= bpp_bytes:
                avg = raw[p - bpp_bytes]
            elif y > 0:
                avg = raw[p - stride]
            else:
                avg = 0
            raw[p] = (raw[p] + avg) & 0xFF

    if bpp == 24:
        return Image.frombytes("RGB", (w, h), bytes(raw), "raw", "BGR")
    if bpp == 32:
        return Image.frombytes("RGBA", (w, h), bytes(raw), "raw", "BGRA")
    raise ValueError("unsupported bpp=" + str(bpp))


def _sanitize(name: str) -> str:
    stem = name[len("イベント_"):] if name.startswith("イベント_") else name
    stem = re.sub(r"[^0-9A-Za-z_]+", "_", stem).strip("_")
    return "ev_" + (stem.lower() or "x")


def story_cg_names(script_arc: Path = SCRIPT_ARC) -> list[str]:
    """イベント_* background names, in first-reference order, from the scripts."""
    tab = read_bgi(script_arc)
    seen: dict[str, None] = {}
    for name in sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n)):
        try:
            data = D.decompress(tab[name])
        except D.DscError:
            continue
        for ev in CODE.parse_events(data):
            if ev["kind"] == "bg" and ev["name"].startswith("イベント_"):
                seen.setdefault(ev["name"], None)
    return list(seen)


def _transparent_ratio(im: Image.Image) -> float:
    if im.mode != "RGBA":
        return 0.0
    alpha = im.resize((64, 64)).getchannel("A")
    hist = alpha.histogram()
    return sum(hist[:128]) / max(1, 64 * 64)


def _flat(im: Image.Image) -> bool:
    return max(ImageStat.Stat(im.convert("RGB").resize((64, 64))).stddev) < 4.0


def _load_cover(out_dir: Path) -> dict[str, Any]:
    cov = out_dir / "cover.jpg"
    cw, ch = 320, 466
    if cov.is_file():
        with Image.open(cov) as im:
            cw, ch = im.size
    return {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": "data/cg_assets/" + BOOK_ID + "/cover.jpg",
        "mime": "image/jpeg",
        "width": cw,
        "height": ch,
        "caption": "KIRA☆KIRA 煌煌舞台 封面",
        "is_cover": 1,
    }


def extract_all(overwrite: bool = False, probe: bool = False, limit: int = 0) -> dict[str, Any]:
    names = story_cg_names()
    if limit:
        names = names[:limit]
    tab = read_bgi(IMAGE_ARC)
    fold = {k.casefold(): k for k in tab}
    cg_dir = OUT_DIR / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    cover = _load_cover(OUT_DIR)
    assets: list[dict[str, Any]] = [cover]
    missing: list[str] = []
    skipped: list[str] = []
    for name in names:
        key = fold.get(name.casefold())
        if key is None:
            missing.append(name)
            continue
        dst = cg_dir / (_sanitize(name) + ".jpg")
        try:
            if dst.is_file() and not overwrite:
                with Image.open(dst) as im:
                    w, h = im.size
            else:
                im = decode_cbg(tab[key])
                if im.width < MIN_W or im.height < MIN_H:
                    skipped.append(name + " too small")
                    continue
                if _transparent_ratio(im) > 0.25 or _flat(im):
                    skipped.append(name + " transparent/flat")
                    continue
                rgb = im.convert("RGB")
                if rgb.width > MAX_WIDTH:
                    nh = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
                    rgb = rgb.resize((MAX_WIDTH, nh), Image.Resampling.LANCZOS)
                rgb.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
                w, h = rgb.size
        except Exception as exc:  # noqa: BLE001 - report and continue
            skipped.append(name + " decode error: " + str(exc)[:70])
            continue
        if probe:
            continue
        assets.append({
            "asset_id": name,
            "group_id": name,
            "variant_idx": 0,
            "rel_path": "data/cg_assets/" + BOOK_ID + "/cg/" + dst.name,
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": "KIRA☆KIRA · " + name,
            "is_cover": 0,
            "source": name,
        })

    if probe:
        print("referenced:", len(names), "missing:", missing[:6], "skipped:", len(skipped), skipped[:6])
        for p in sorted(cg_dir.glob("*.jpg"))[:6]:
            with Image.open(p) as im:
                print("  ", p.name, im.size)
        return {"assets": assets}

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(names),
        "extracted_cgs": len(assets) - 1,
        "groups": len(assets) - 1,
        "skipped": len(skipped),
        "missing": missing,
        "has_cover": True,
        "cover": cover["rel_path"],
        "deferred_reason": "",
        "note": (
            "CG 集 = 剧本字节码里以 0x280/0x281/0x284（设置背景）真正显示过的 イベント_* "
            "位图，从 data02000.arc 解 CompressedBG___（800x600, 24/32bpp）得到；"
            "カット_* 为演出切片、未计入。"
        ),
        "assets": assets,
    }
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("wrote manifest:", len(assets) - 1, "cgs;", "skipped", len(skipped), "missing", len(missing))
    if skipped:
        print("  skipped:", skipped[:10])
    if missing:
        print("  missing:", missing[:10])
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract 080-Kira Kira Event CGs")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    extract_all(overwrite=args.overwrite, probe=args.probe, limit=args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
