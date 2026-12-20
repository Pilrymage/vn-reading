#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract real Event CGs from 106-Yume Miru Kusuri's `Chip.arc` (WIPF) into
`data/cg_assets/106-Yume Miru Kusuri/` and update `manifest.json`.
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
BOOK_ID = "106-Yume Miru Kusuri"
OUT_DIR = DATA_DIR / "cg_assets" / BOOK_ID
CHIP_ARC = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\Chip.arc")
RIO_ARC = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import engine_ruf as R  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300


def _wip_lzss(src: bytes, out_len: int) -> bytes:
    win = bytearray(4096)
    r = 1
    out = bytearray()
    i, n = 0, len(src)
    while i < n and len(out) < out_len:
        flags = src[i]
        i += 1
        for bit in range(8):
            if i >= n or len(out) >= out_len:
                break
            if flags & (1 << bit):
                c = src[i]
                i += 1
                out.append(c)
                win[r] = c
                r = (r + 1) & 0xFFF
            else:
                if i + 1 >= n:
                    break
                b0, b1 = src[i], src[i + 1]
                i += 2
                off = ((b0 << 4) | (b1 >> 4)) & 0xFFF
                ln = (b1 & 0x0F) + 2
                for _ in range(ln):
                    c = win[off]
                    out.append(c)
                    win[r] = c
                    r = (r + 1) & 0xFFF
                    off = (off + 1) & 0xFFF
                    if len(out) >= out_len:
                        break
    return bytes(out)


def decode_wip(raw: bytes) -> Image.Image | None:
    if len(raw) < 32 or raw[:4] != b"WIPF":
        return None
    _magic, frames, bpp = struct.unpack_from("<4sHH", raw, 0)
    if frames < 1:
        return None
    w, h, _x, _y, _unk, comp_len = struct.unpack_from("<IIiiII", raw, 8)
    if w < MIN_W or h < MIN_H:
        return None
    data_off = 8 + frames * 24
    if bpp == 24:
        planes = _wip_lzss(raw[data_off : data_off + comp_len], w * h * 3)
        if len(planes) < w * h * 3:
            return None
        n = w * h
        b, g, r = planes[:n], planes[n : 2 * n], planes[2 * n : 3 * n]
        rgb = bytearray(n * 3)
        rgb[0::3] = r
        rgb[1::3] = g
        rgb[2::3] = b
        return Image.frombytes("RGB", (w, h), bytes(rgb))
    if bpp == 8:
        pal = raw[data_off : data_off + 1024]
        idx = _wip_lzss(raw[data_off + 1024 : data_off + 1024 + comp_len], w * h)
        if len(idx) < w * h:
            return None
        im = Image.frombytes("P", (w, h), idx)
        pal_rgb: list[int] = []
        for k in range(256):
            pal_rgb.extend([pal[k * 4 + 2], pal[k * 4 + 1], pal[k * 4]])
        im.putpalette(pal_rgb)
        return im.convert("RGB")
    return None


def _cg_group_id(stem: str) -> str:
    s = stem.lower()
    m = re.match(r"^(ev\d+)", s)
    if m:
        return m.group(1)
    return s


def _referenced_evs() -> set[str]:
    data = RIO_ARC.read_bytes()
    entries, _ = R.read_index(data)
    refs: set[str] = set()
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        blob = R.unrot(data[off : off + size])
        for m in re.finditer(rb"(EV[0-9A-Za-z_]+)", blob):
            s = m.group(1).decode("ascii").upper()
            if s not in {"EVMODE", "EVPLAY", "EVREST", "EVRET", "EVCHAR", "EVCHK", "EVEXEC", "EVGRAY"}:
                refs.add(s)
    return refs


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    refs = _referenced_evs()

    with CHIP_ARC.open("rb") as f:
        ntypes = struct.unpack("<I", f.read(4))[0]
        hdr = f.read(ntypes * 12)
        wip_entries: list[tuple[str, int, int]] = []
        for i in range(ntypes):
            ext, cnt, off = struct.unpack_from("<4sII", hdr, i * 12)
            ext_s = ext.split(b"\0")[0].decode("ascii", "replace")
            if ext_s == "WIP":
                f.seek(off)
                idx = f.read(cnt * 17)
                for j in range(cnt):
                    name = idx[j * 17 : j * 17 + 9].split(b"\0")[0].decode("ascii", "replace")
                    sz, foff = struct.unpack_from("<II", idx, j * 17 + 9)
                    wip_entries.append((name, sz, foff))
                break

        ev_entries = [
            (name, sz, foff)
            for name, sz, foff in wip_entries
            if name.upper().startswith("EV") and (name.upper() in refs or re.match(r"^EV\d+", name, re.I))
        ]
        ev_entries.sort(key=lambda t: t[0].upper())

        assets: list[dict[str, Any]] = []
        manifest_path = OUT_DIR / "manifest.json"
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
        for name, sz, foff in ev_entries:
            aid = name.lower()
            dst = OUT_DIR / f"{aid}.jpg"
            if dst.is_file() and dst.stat().st_size > 0:
                with Image.open(dst) as ex:
                    w, h = ex.size
            else:
                f.seek(foff)
                im = decode_wip(f.read(sz))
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

    summary = {
        "book_id": BOOK_ID,
        "candidates_total": len(ev_entries),
        "extracted_cgs": extracted,
        "groups": len(group_counts),
        "has_cover": any(a["is_cover"] == 1 for a in assets),
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{BOOK_ID}] extracted={extracted}/{len(ev_entries)} groups={len(group_counts)} cover={summary['has_cover']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
