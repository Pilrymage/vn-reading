#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract all 223 Ever 17 Event CGs directly from `bg.dat` (`CPS\\0` -> `PRT\\0`).

Reads KID `LNK\\0` archive `bg.dat` and decodes all `EV_*.cps` entries directly
from lossless `CPS\\0` -> `PRT\\0` using the exact KID decryption + LZ/RLE
decompressor from `EVER17PC.exe`. (`wallpaper.dat` contains numerous silently
corrupted JPEGs that pass `PIL.Image.load()` with Huffman/DC color shifts, so
`bg.dat` is used as the authoritative source by default.)

Writes clean RGB JPEGs to `data/cg_assets/019-Ever 17/cg/<ASSET_ID>.jpg` and
updates `data/cg_assets/019-Ever 17/manifest.json` preserving the cover entry.
"""
from __future__ import annotations

import argparse
import array
import io
import json
import struct
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageFile

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WALLPAPER_DAT = Path(r"F:\Galgame\_extract\019-Ever 17\Ever17\wallpaper.dat")
DEFAULT_BG_DAT = Path(r"F:\Galgame\_extract\019-Ever 17\Ever17\bg.dat")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / "019-Ever 17"
BOOK_ID = "019-Ever 17"
MAX_DIM = 1024

PREFIX_LABELS: dict[str, str] = {
    "EV_CO": "可可",
    "EV_SO": "空",
    "EV_TU": "鸠",
    "EV_YU": "优",
    "EV_SA": "沙罗",
    "EV_ET": "共通/其他",
}


def unpack_lnk(dat_path: Path) -> dict[str, bytes]:
    """Unpack all entries from a standard 16-byte KID `LNK\\0` archive."""
    data = dat_path.read_bytes()
    magic, count = struct.unpack_from("<4sI", data, 0)
    if magic != b"LNK\x00":
        raise ValueError(f"{dat_path}: expected LNK\\0 magic, got {magic!r}")
    base = 16 + count * 32
    files: dict[str, bytes] = {}
    for i in range(count):
        off_entry = 16 + i * 32
        off, sz_raw = struct.unpack_from("<II", data, off_entry)
        raw_name = data[off_entry + 8 : off_entry + 32]
        name = raw_name.split(b"\x00", 1)[0].decode("ascii", "replace")
        sz = sz_raw >> 1
        files[name] = data[base + off : base + off + sz]
    return files


def decrypt_cps(raw: bytes) -> bytes:
    """Decrypt a KID `CPS\\0` payload in-place via `0x07534682` / `0x03786425` keystream."""
    if raw[:4] != b"CPS\x00":
        raise ValueError(f"Expected CPS\\0 magic, got {raw[:4]!r}")
    n = len(raw)
    if n < 24:
        raise ValueError(f"CPS buffer too small: {n}")
    offset = (struct.unpack_from("<I", raw, n - 4)[0] - 0x07534682) & 0xFFFFFFFF
    if offset == 0:
        return raw
    if offset >= n - 4 or offset % 4 != 0:
        raise ValueError(f"Invalid CPS key offset: {offset:#x} (len={n})")

    aligned = (n // 4) * 4
    arr = array.array("I")
    arr.frombytes(raw[:aligned])
    if len(arr) * 4 != aligned:
        raise RuntimeError("Array length mismatch")

    key_init = arr[offset // 4]
    key = (key_init + offset + 0x03786425) & 0xFFFFFFFF
    end_idx = (n - 4) // 4
    off_idx = offset // 4
    for idx in range(4, end_idx):
        if idx != off_idx:
            arr[idx] = (arr[idx] - (n + key)) & 0xFFFFFFFF
        key = (key * 0x41C64E6D + 0x9B06) & 0xFFFFFFFF
    arr[end_idx] = 0
    return arr.tobytes() + raw[aligned:]


def decompress_cps(raw: bytes) -> bytes:
    """Decrypt and decompress a KID `CPS\\0` file into raw `PRT\\0` bytes."""
    dec = decrypt_cps(raw)
    ver, comp_type, uncomp_sz = struct.unpack_from("<HHI", dec, 8)
    if ver != 0x0066:
        raise ValueError(f"Unexpected CPS version {ver:#x}")
    src = dec[20:]

    if comp_type & 1:
        out = bytearray()
        p = 0
        slen = len(src)
        while len(out) < uncomp_sz and p < slen:
            c = src[p]
            p += 1
            if c & 0x80:
                if c & 0x40:
                    cnt = (c & 0x1F) + 2
                    if c & 0x20:
                        cnt += src[p] << 5
                        p += 1
                    b = src[p]
                    p += 1
                    out.extend(bytes([b]) * cnt)
                else:
                    b = src[p]
                    p += 1
                    dist = ((c & 0x03) << 8) + b + 1
                    cnt = ((c >> 2) & 0x0F) + 2
                    for _ in range(cnt):
                        out.append(out[-dist])
            else:
                if c & 0x40:
                    cnt = (c & 0x3F) + 2
                    rep = src[p] + 1
                    p += 1
                    chunk = src[p : p + cnt]
                    p += cnt
                    out.extend(chunk * rep)
                else:
                    cnt = (c & 0x1F) + 1
                    if c & 0x20:
                        cnt += src[p] << 5
                        p += 1
                    out.extend(src[p : p + cnt])
                    p += cnt
        return bytes(out[:uncomp_sz])

    if comp_type & 2:
        out = bytearray()
        p = 0
        slen = len(src)
        while len(out) < uncomp_sz and p + 1 < slen:
            c = struct.unpack_from("<H", src, p)[0]
            p += 2
            if c & 0x8000:
                if c & 0x4000:
                    cnt = (c & 0x3FFF) + 2
                    w = src[p : p + 2]
                    p += 2
                    out.extend(w * cnt)
                else:
                    dist = ((c & 0x03FF) + 2) * 2
                    cnt = ((c >> 10) & 0x0F) + 2
                    for _ in range(cnt):
                        out.extend(out[-dist : -dist + 2])
            else:
                if c & 0x4000:
                    cnt = (c & 0x01FF) + 2
                    rep = ((c >> 9) & 0x1F) + 1
                    chunk = src[p : p + cnt * 2]
                    p += cnt * 2
                    out.extend(chunk * rep)
                else:
                    cnt = (c & 0x3FFF) + 1
                    out.extend(src[p : p + cnt * 2])
                    p += cnt * 2
        return bytes(out[:uncomp_sz])

    return src[:uncomp_sz]


def prt_to_image(prt: bytes) -> Image.Image:
    """Decode a KID `PRT\\0` image buffer into a RGB PIL Image."""
    if prt[:4] != b"PRT\x00":
        raise ValueError(f"Expected PRT\\0 magic, got {prt[:4]!r}")
    _ver, bpp, pal_off, data_off, w, h = struct.unpack_from("<HHHHHH", prt, 4)
    if bpp == 8:
        pal_raw = prt[pal_off : pal_off + 1024]
        pal: list[int] = []
        for i in range(256):
            b, g, r, _a = pal_raw[i * 4 : (i + 1) * 4]
            pal.extend((r, g, b))
        stride = (w + 3) & ~3
        px = prt[data_off : data_off + stride * h]
        im = Image.frombytes("P", (w, h), px, "raw", "P", stride, -1)
        im.putpalette(pal)
        return im.convert("RGB")
    if bpp == 24:
        stride = (w * 3 + 3) & ~3
        px = prt[data_off : data_off + stride * h]
        return Image.frombytes("RGB", (w, h), px, "raw", "BGR", stride, -1)
    if bpp == 32:
        stride = w * 4
        px = prt[data_off : data_off + stride * h]
        return Image.frombytes("RGBA", (w, h), px, "raw", "BGRA", stride, -1).convert("RGB")
    raise ValueError(f"Unsupported PRT bpp: {bpp}")


def _try_wallpaper_image(wp_ci: dict[str, bytes], stem: str) -> Image.Image | None:
    """Strictly load `_1.jpg` (or `_2.jpg`/`_3.jpg` resized) from `wallpaper.dat`."""
    prev_trunc = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    try:
        for suf in ("_1.jpg", "_2.jpg", "_3.jpg"):
            raw = wp_ci.get(stem + suf)
            if raw is None:
                continue
            try:
                im = Image.open(io.BytesIO(raw))
                im.load()
                rgb = im.convert("RGB")
                if max(rgb.size) > MAX_DIM:
                    rgb.thumbnail((MAX_DIM, MAX_DIM), Image.Resampling.LANCZOS)
                return rgb
            except Exception:
                continue
        return None
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = prev_trunc


def _caption_for(asset_id: str) -> str:
    prefix = asset_id[:5].upper()
    label = PREFIX_LABELS.get(prefix, "Event CG")
    return f"{label} Event CG · {asset_id}"


def extract_all(
    wallpaper_dat: Path = DEFAULT_WALLPAPER_DAT,
    bg_dat: Path = DEFAULT_BG_DAT,
    out_dir: Path = DEFAULT_OUT_DIR,
    prefer_bg: bool = True,
) -> dict[str, Any]:
    wp = unpack_lnk(wallpaper_dat) if wallpaper_dat.exists() and not prefer_bg else {}
    wp_ci = {k.lower(): v for k, v in wp.items()}
    bg = unpack_lnk(bg_dat)
    bg_ev = {
        k[:-4].lower(): v
        for k, v in bg.items()
        if k.lower().startswith("ev_") and k.lower().endswith(".cps")
    }

    stems = sorted(bg_ev.keys())
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    # Preserve existing cover entry
    manifest_path = out_dir / "manifest.json"
    cover_entry: dict[str, Any] | None = None
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover") or a.get("asset_id") == "cover":
                cover_entry = a
                break
    if cover_entry is None:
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

    from_wp = 0
    from_cps = 0
    group_counts: dict[str, int] = defaultdict(int)
    cg_assets: list[dict[str, Any]] = []

    for stem in stems:
        asset_id = stem.upper()
        group_id = stem[:-1].upper()
        v_idx = group_counts[group_id]
        group_counts[group_id] += 1

        im: Image.Image | None = None
        if not prefer_bg:
            im = _try_wallpaper_image(wp_ci, stem)
        if im is not None:
            from_wp += 1
        else:
            prt = decompress_cps(bg_ev[stem])
            im = prt_to_image(prt)
            from_cps += 1

        out_jpg = cg_dir / f"{asset_id}.jpg"
        im.save(out_jpg, format="JPEG", quality=85, optimize=True)

        # Verify saved JPEG cleanly
        with Image.open(out_jpg) as chk:
            chk.verify()
        with Image.open(out_jpg) as chk2:
            chk2.load()
            w, h = chk2.size
        if w <= 0 or h <= 0:
            raise RuntimeError(f"Invalid dimensions for {out_jpg}: {w}x{h}")

        cg_assets.append({
            "asset_id": asset_id,
            "group_id": group_id,
            "variant_idx": v_idx,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cg/{asset_id}.jpg",
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": _caption_for(asset_id),
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(stems),
        "extracted_cgs": len(cg_assets),
        "groups": len(group_counts),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "cgs": [],
        "assets": [cover_entry] + cg_assets,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "total": len(cg_assets),
        "groups": len(group_counts),
        "from_wallpaper": from_wp,
        "from_bg_cps": from_cps,
        "manifest": str(manifest_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract Ever 17 Event CGs")
    parser.add_argument("--wallpaper", type=Path, default=DEFAULT_WALLPAPER_DAT)
    parser.add_argument("--bg", type=Path, default=DEFAULT_BG_DAT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--prefer-bg",
        action="store_true",
        default=True,
        help="Decode all CGs directly from bg.dat CPS (default)",
    )
    parser.add_argument(
        "--prefer-wallpaper",
        action="store_true",
        help="Prefer wallpaper.dat JPEGs when they pass PIL load()",
    )
    args = parser.parse_args(argv)

    res = extract_all(
        args.wallpaper,
        args.bg,
        args.out_dir,
        prefer_bg=not args.prefer_wallpaper,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
