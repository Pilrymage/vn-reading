#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs for 062-Chou Dengeki Stryker from BGI archives.

Decodes BGI `CompressedBG___` images (`24`-bit RGB / `32`-bit RGBA) from
`data02000.arc` and `data02001.arc` for `ev*` stems referenced by the 177
story scripts, filters out `< 400x300`, cut-ins (`_cut`), and transparent
overlays (`transparent_ratio > 0.25`), caps at 220 Event CGs (prioritizing
one primary variant per `ev\d+` group first), preserves `cover.jpg`, and
writes `data/cg_assets/062-Chou Dengeki Stryker/manifest.json`.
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

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_arc_bgi import read_bgi  # noqa: E402
import extract_stryker as XS  # noqa: E402

BOOK_ID = "062-Chou Dengeki Stryker"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract_zh\062-Chou Dengeki Stryker\超电激冲锋卫士")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MAX_WIDTH = 1280
JPEG_QUALITY = 82
MAX_CGS = 220
MAX_TRANSPARENT_RATIO = 0.25


def decode_cbg(blob: bytes) -> Image.Image:
    """Decode BGI `CompressedBG___` (24-bit BGR or 32-bit BGRA)."""
    if len(blob) < 48 or blob[:16] != b"CompressedBG___\x00":
        raise ValueError(f"Unsupported CBG magic: {blob[:16]!r}")
    w, h, bpp, _, _, data1_len, key, enc_len, _ = struct.unpack_from("<HHIIIIIII", blob, 16)

    # 1. Decrypt 256-entry frequency table
    hv = key
    dec = bytearray(enc_len)
    for i in range(enc_len):
        edx = (20021 * (hv & 0xFFFF)) & 0xFFFFFFFF
        eax = (20021 * ((hv >> 16) & 0xFFFF) + 346 * hv + ((edx >> 16) & 0xFFFF)) & 0xFFFFFFFF
        hv = (((eax & 0xFFFF) << 16) + (edx & 0xFFFF) + 1) & 0xFFFFFFFF
        dec[i] = (blob[48 + i] - (eax & 0xFF)) & 0xFF

    # 2. Parse 256 varint weights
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

    # 3. Build Huffman tree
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

    # 4. Huffman-decode intermediate stream
    src = blob[48 + enc_len :]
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

    # 5. Zero-RLE expand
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
            raw[op : op + val] = out1[ip : ip + val]
            ip += val
            op += val
        zero_flag = not zero_flag

    # 6. Average delta unfilter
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
    raise ValueError(f"Unsupported CBG bpp={bpp}")


def _transparent_ratio(im: Image.Image) -> float:
    if im.mode != "RGBA":
        return 0.0
    small = im.resize((64, 64))
    alpha = small.getchannel("A")
    hist = alpha.histogram()
    return sum(hist[:128]) / max(1, 64 * 64)


def _is_blank_or_text_card(im: Image.Image) -> bool:
    rgb = im.convert("RGB").resize((64, 64))
    stat = ImageStat.Stat(rgb)
    return max(stat.stddev) < 4.0


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    overwrite: bool = False,
) -> dict[str, Any]:
    # 1. Collect script-referenced ev* in story order
    scripts = XS.load_bgi_scripts(XS.EXE_PATH)
    ev_order: list[str] = []
    seen_ev: set[str] = set()
    for name in sorted(scripts, key=XS._script_sort_key):
        data = scripts[name]
        hs = 28 + struct.unpack_from("<I", data, 28)[0]
        for i in range(hs, len(data) - 8, 4):
            if struct.unpack_from("<I", data, i)[0] == 3:
                arg = struct.unpack_from("<I", data, i + 4)[0]
                if hs < hs + arg < len(data):
                    s = XS._read_cstr(data, hs + arg).lower()
                    if re.match(r"^ev[0-9a-z_]+$", s) and s not in seen_ev:
                        seen_ev.add(s)
                        ev_order.append(s)

    # 2. Load data02000.arc and data02001.arc
    raw_map: dict[str, bytes] = {}
    for arcname in ("data02000.arc", "data02001.arc"):
        tab = read_bgi(game_dir / arcname)
        for k, v in tab.items():
            kl = k.lower()
            if kl in seen_ev and kl not in raw_map:
                raw_map[kl] = v

    # 3. Prioritize base/primary variants first across all ev\d+ groups, excluding _cut overlays
    candidates: list[str] = []
    for st in ev_order:
        if st not in raw_map:
            continue
        if "_cut" in st or "_kamui" in st or "_retsu" in st:
            continue
        b = raw_map[st]
        if b[:16] != b"CompressedBG___\x00":
            continue
        w, h, _ = struct.unpack_from("<HHI", b, 16)
        if w < 400 or h < 300:
            continue
        candidates.append(st)

    # Round-robin pick across groups so every CG scene gets represented within MAX_CGS
    by_group: dict[str, list[str]] = defaultdict(list)
    group_order: list[str] = []
    for st in candidates:
        g = _cg_group_id(st)
        if g not in by_group:
            group_order.append(g)
        by_group[g].append(st)
    for g in group_order:
        by_group[g].sort(key=lambda x: (len(x), x))

    ordered_picks: list[str] = []
    layer = 0
    while len(ordered_picks) < MAX_CGS * 2:
        added = False
        for g in group_order:
            if layer < len(by_group[g]):
                ordered_picks.append(by_group[g][layer])
                added = True
        if not added:
            break
        layer += 1

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    cover_entry: dict[str, Any] | None = None
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover") or a.get("asset_id") == "cover":
                cover_entry = dict(a)
                break
    if cover_entry is None:
        cov_path = out_dir / "cover.jpg"
        cw, ch = (400, 560)
        if cov_path.is_file():
            with Image.open(cov_path) as cim:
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

    assets: list[dict[str, Any]] = [cover_entry]
    group_counts: dict[str, int] = defaultdict(int)
    skipped = 0

    for st in ordered_picks:
        if len(assets) - 1 >= MAX_CGS:
            break
        dst = cg_dir / f"{st}.jpg"
        if not overwrite and dst.is_file() and dst.stat().st_size > 0:
            with Image.open(dst) as vim:
                w, h = vim.size
        else:
            im = decode_cbg(raw_map[st])
            if _transparent_ratio(im) > MAX_TRANSPARENT_RATIO or _is_blank_or_text_card(im):
                skipped += 1
                continue
            rgb = im.convert("RGB")
            if rgb.width > MAX_WIDTH:
                nh = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
                rgb = rgb.resize((MAX_WIDTH, nh), Image.Resampling.LANCZOS)
            rgb.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            w, h = rgb.size
        gid = _cg_group_id(st)
        vidx = group_counts[gid]
        group_counts[gid] += 1
        assets.append({
            "asset_id": st,
            "group_id": gid,
            "variant_idx": vidx,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cg/{st}.jpg",
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": f"超电激冲锋卫士 · {st}",
            "is_cover": 0,
        })

    cg_count = len(assets) - 1
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(candidates),
        "extracted_cgs": cg_count,
        "groups": len(group_counts),
        "skipped": skipped,
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path}: {cg_count} CGs across {len(group_counts)} groups (skipped {skipped})")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract 062-Chou Dengeki Stryker Event CGs")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    extract_all(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
