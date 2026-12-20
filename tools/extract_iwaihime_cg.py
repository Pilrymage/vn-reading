#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""037-Iwaihime / 祝姬 -- extract Event CGs from the CRI `bg.cpk` archive.

Why this rule
-------------
Iwaihime/data/bg.cpk (CPKMC2.49.32 / DLL3.24.00) holds 2210 CRI XTX textures,
every one CRILAYLA-packed.  The ITOC ExtractSize column splits them into a few
exact buckets (verified against the decompressed XTX headers):

    9,961,520 B = 0x30 + 2048x1216x4   1652 entries   <- scrolling backgrounds
    8,355,888 B = 0x30 + 1920x1088x4    248 entries   <- Event CGs
    2,621,488 / 2,211,888 / 7,864,368 / 54,526,000   <- masks, phone UI, 4K art

2048x1216 is larger than the 1920x1080 screen because scrolling backgrounds are
stored oversized for camera panning; 1920x1088 is exactly the screen size (1080
rounded up to the 8-pixel alignment), which is the Event CG bucket.  This script
takes every ExtractSize == 8,355,888 entry, drops near-uniform / mostly
transparent frames, and writes cg_<id:04d>.jpg.

Pixel layout: the XTX payload starts at 0x10 + 0x20 and is A,B,G,R byte order
(alpha first).  The scratch probes probe_ch.py / probe_perm.py confirmed it:
channel 0 is 255 almost everywhere (alpha) while channels 1-3 behave like B,G,R,
so PIL raw mode ABGR reproduces the picture.

The existing cover.jpg from the store page is preserved as is_cover=1.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_cpk import UtfTable, crilayla_decompress  # noqa: E402
from extract_iwaihime import BASE  # noqa: E402

BOOK_ID = "037-Iwaihime"
CPK = Path(BASE) / "data" / "bg.cpk"
OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

CG_EXTRACT_SIZE = 0x30 + 1920 * 1088 * 4        # 8,355,888
MAX_WIDTH = 1152
JPEG_QUALITY = 78
MIN_DETAIL = 3.0
MIN_SAT = 0.03
MIN_OPAQUE = 0.50
XTX_MAGIC = bytes([0x78, 0x74, 0x78, 0x00])     # b'xtx' + NUL

OFF = {}
FH = None


def build_offsets(path: Path):
    """Return {file_id: (offset, file_size, extract_size)} for a CRI CPK."""
    f = open(path, "rb")
    head = f.read(16)
    flag, size = struct.unpack_from("<IQ", head, 4)
    hdr = UtfTable(f.read(size), decrypt=(flag == 0)).rows[0]
    content = hdr["ContentOffset"]
    align = hdr["Align"] or 1
    itoc = hdr["ItocOffset"]
    f.seek(itoc)
    ih = f.read(16)
    fl, sz = struct.unpack_from("<IQ", ih, 4)
    it = UtfTable(f.read(sz), decrypt=(fl == 0)).rows[0]
    data_h = UtfTable(bytes(it["DataH"]))
    cur = content
    off = {}
    for row in data_h.rows:
        fid = int(row["ID"])
        fs = int(row["FileSize"])
        ex = int(row["ExtractSize"])
        off[fid] = (cur, fs, ex)
        cur += fs
        if cur % align:
            cur += align - cur % align
    f.close()
    return off


def init_worker():
    global OFF, FH
    OFF = build_offsets(CPK)
    FH = open(CPK, "rb")


def decode_xtx(out: bytes):
    xi = out.find(XTX_MAGIC, 0, 0x80)
    if xi < 0:
        return None
    w = struct.unpack_from(">I", out, xi + 8)[0]
    h = struct.unpack_from(">I", out, xi + 12)[0]
    px = out[xi + 0x20:]
    if w * h * 4 != len(px):
        return None
    return w, h, px


def work(fid: int):
    off, fs, ex = OFF[fid]
    FH.seek(off)
    blob = FH.read(fs)
    out = crilayla_decompress(blob)
    if out is None:
        return {"id": fid, "skip": "not-crilayla"}
    got = decode_xtx(out)
    if got is None:
        return {"id": fid, "skip": "bad-xtx"}
    w, h, px = got
    a = np.frombuffer(px, dtype=np.uint8).reshape(h, w, 4)
    alpha = a[:, :, 0]
    bb = a[:, :, 1].astype(np.int16)
    gg = a[:, :, 2].astype(np.int16)
    rr = a[:, :, 3].astype(np.int16)
    y = 0.299 * rr + 0.587 * gg + 0.114 * bb
    yy = y[::3, ::3]
    detail = float(abs(np.diff(yy, axis=1)).mean() + abs(np.diff(yy, axis=0)).mean())
    mx = np.maximum(np.maximum(rr, gg), bb)
    mn = np.minimum(np.minimum(rr, gg), bb)
    sat = float(((mx - mn) / np.maximum(mx, 1)).mean())
    opaque = float((alpha > 200).mean())
    if detail < MIN_DETAIL:
        return {"id": fid, "skip": "flat(detail=%.2f)" % detail}
    if sat < MIN_SAT:
        return {"id": fid, "skip": "gray(sat=%.3f)" % sat}
    if opaque < MIN_OPAQUE:
        return {"id": fid, "skip": "transparent(%.2f)" % opaque}
    img = Image.frombuffer("RGBA", (w, h), px, "raw", "ABGR", 0, 1).convert("RGB")
    if img.width > MAX_WIDTH:
        nh = max(1, round(img.height * MAX_WIDTH / img.width))
        img = img.resize((MAX_WIDTH, nh), Image.LANCZOS)
    name = "cg_%04d.jpg" % fid
    img.save(OUT_DIR / name, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return {
        "asset_id": "cg_%04d" % fid,
        "group_id": "cg_%04d" % fid,
        "variant_idx": 0,
        "rel_path": "data/cg_assets/%s/%s" % (BOOK_ID, name),
        "mime": "image/jpeg",
        "width": img.width,
        "height": img.height,
        "caption": "Event CG #%04d" % fid,
        "is_cover": 0,
        "source_index": fid,
        "_detail": round(detail, 2),
    }


def main() -> int:
    global CPK, OUT_DIR
    ap = argparse.ArgumentParser(description="Extract 037-Iwaihime Event CGs from bg.cpk")
    ap.add_argument("--cpk", type=Path, default=CPK)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    CPK, OUT_DIR = args.cpk, args.out_dir
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    off = build_offsets(CPK)
    ids = sorted(fid for fid, (_, _, ex) in off.items() if ex == CG_EXTRACT_SIZE)
    if args.limit:
        ids = ids[: args.limit]
    print("%s: %d entries, %d in the 1920x1088 Event CG bucket" % (CPK.name, len(off), len(ids)))

    import multiprocessing as mp
    results = []
    with mp.Pool(max(1, args.jobs), initializer=init_worker) as pool:
        for i, res in enumerate(pool.imap_unordered(work, ids, chunksize=1), 1):
            results.append(res)
            if i % 20 == 0:
                print("  %d/%d" % (i, len(ids)), flush=True)

    assets = [r for r in results if "asset_id" in r]
    skipped = [r for r in results if "skip" in r]
    assets.sort(key=lambda a: a["source_index"])
    for k, a in enumerate(assets, 1):
        a["caption"] = "Event CG #%03d" % k
    print("extracted %d CGs, skipped %d" % (len(assets), len(skipped)))
    for s in skipped[:10]:
        print("   skip", s)

    manifest_path = OUT_DIR / "manifest.json"
    old = {}
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
    cover = [a for a in (old.get("assets") or []) if a.get("is_cover")]
    if not cover:
        raise SystemExit("existing manifest has no is_cover=1 entry -- refusing to drop the cover")
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(ids),
        "extracted_cgs": len(assets),
        "groups": len({a["group_id"] for a in assets}),
        "has_cover": True,
        "cover": cover[0]["rel_path"],
        "deferred_reason": "",
        "note": (
            "Event CG = bg.cpk 中 ExtractSize == 8355888 的一组"
            "（0x30 头 + 1920x1088x4，正好等于 1920x1080 屏幕按 8 像素对齐后的尺寸）。"
            "2048x1216 的 1652 张是滚动背景（比屏幕大，供镜头平移），不是 CG。"
            "像素为 XTX A,B,G,R 字节序，按 PIL raw ABGR 还原；已剔除近纯色/近透明帧。"
        ),
        "cgs": [a["asset_id"] for a in assets],
        "assets": cover + assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote %s (assets=%d)" % (manifest_path, len(manifest["assets"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
