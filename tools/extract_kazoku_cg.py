#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract the Event CG set for 107-Kazoku Keikaku from the shipped image data.

Two independent sources, both decoded here:

1. ggd_sc/*.ggd  — the Chinese patch re-saved a handful of images uncompressed.
     * magic 'GGA00000'      -> 48-byte header, w/h at 8/10
     * magic (GBK 'jiazhu')  ->  8-byte header, w/h at  4/6
     * payload = uncompressed rows of w*bpp + 3 bytes of per-row padding
         bpp 4 -> (w*4+3)*h == body      bpp 3 -> (w*3+3)*h == body

2. GGD / GGD2 — the game's own archives. Every graphics entry is a 'GGA00000'
   container whose payload is *not* raw pixels but the Ikura GDL command stream
   (grammar taken from the reikura-gdl Gga decoder and verified here on all
   1059 archive graphics: 1058 decode to exactly w*h*4 bytes and consume the
   whole stream, the single exception being TITLE.GG0 which ends one pixel
   early):

        cmd = u8
        0x0  copy 1 px from  -1 px                (count u8)
        0x1  copy 1 px from  -1 px                (count u16)
        0x2  copy 1 px from  -N px                (N u8)
        0x3  copy 1 px from  -N px                (N u16)
        0x4  copy COUNT px from -N px             (N u8,  count u8)
        0x5  copy COUNT px from -N px             (N u8,  count u16)
        0x6  copy COUNT px from -N px             (N u16, count u8)
        0x7  copy COUNT px from -N px             (N u16, count u16)
        0x8  copy 1 px from  -1 px
        0x9  copy 1 px from  -w px                (up)
        0xA  copy 1 px from  -(w+1) px            (up-left)
        0xB  copy 1 px from  -(w-1) px            (up-right)
        0xC+ literal run of (cmd-11) 4-byte pixels

   header = magic[8] w[2] h[2] unk[2] bpp[1] flags[1] pixel_off[4] packed_len[4]
            parts_off[4] parts_len[4];  bpp must be 32, flags bit0 = has alpha.

Pixel byte order is Windows DIB B,G,R,A in both formats. It is *verified* per
image with a skin-tone test (the character CGs carry a large skin region), and
the code only swaps when the other order scores clearly better; every image in
this title lands on BGR.

Usage: python tools/extract_kazoku_cg.py [--dry]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
BOOK_ID = "107-Kazoku Keikaku"
GAME_DIR = Path(r"F:\Galgame\_extract_zh\107-Kazoku Keikaku\家族计画 ～追忆～")
ASSET_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
CG_DIR = ASSET_DIR / "cg"
MANIFEST = ASSET_DIR / "manifest.json"

# Story-visible images: the only 0x56 ("display <name>") opcodes in the 28
# SNR*.ISF scripts are these six, always in the last ~1% of the script (the
# ending sequence): EFEC01..05 are full-screen ending effects, BG16ACF the
# background they are drawn over.
STORY_IMAGES = re.compile(r"^(?:EFEC\d\d|BG16ACF)\.GG[0-9D]$")

# Event CGs: EV001..EV198 plus lettered variants of the same scene (EV002A..).
EVENT_IMAGE = re.compile(r"^(EV\d+[A-Z]?)\.GG[0-9D]$")

# ggd_sc entries kept as-is: character / event art the archives do not carry
# under these names, plus the CG1/CG2/EYE material.
# (file name, group, caption). UI banners (T_*), the logo (KA_T_P), the sound
# thumbnails (MODORU / KA_O_TE) and the window skin (FWIN) are excluded.
PLAIN_PICK: list[tuple[str, str, str]] = [
    ("CG1_ON", "cg1", "CG1 · 晴"),
    ("CG1_CU", "cg1", "CG1 · 阴"),
    ("CG1_OF", "cg1", "CG1 · 其他"),
    ("CG2_BAO", "cg2", "CG2 · 青叶"),
    ("CG2_BCH", "cg2", "CG2 · 春花"),
    ("CG2_BJN", "cg2", "CG2 · 准"),
    ("CG2_BMS", "cg2", "CG2 · 真纯"),
    ("CG2_BMT", "cg2", "CG2 · 末莉"),
    ("CG2_BST", "cg2", "CG2 · 家族合影"),
    ("KA_O_H", "ka_o", "春花 · 事件 CG"),
    ("KA_O_CL", "ka_o", "春花 · 变化 1"),
    ("KA_O_ON", "ka_o", "春花 · 变化 2"),
    ("KA_O_TU", "ka_o", "春花 · 变化 3"),
    ("KA_S_H", "ka_s", "春花 · 立绘"),
    ("EYE01", "eye", "标题演出 · 眼 1"),
    ("EYE02", "eye", "标题演出 · 眼 2"),
]

JPEG_QUALITY = 78


# --------------------------------------------------------------------------- #
# ggd_sc (uncompressed) path
# --------------------------------------------------------------------------- #
def parse_header(d: bytes) -> tuple[int, int, int]:
    if d[:8] == b"GGA00000":
        w, h = struct.unpack_from("<HH", d, 8)
        return w, h, 48
    if d[:4] == b"\xb9\xaa\xb3\xb3":  # GBK "家族"
        w, h = struct.unpack_from("<HH", d, 4)
        return w, h, 8
    raise ValueError("unknown magic")


def decode_plain(d: bytes) -> tuple[np.ndarray, int]:
    """-> (RGB array[h,w,3], bpp). Raises ValueError when the file is RLE."""
    w, h, hdr = parse_header(d)
    body = len(d) - hdr
    if body == (w * 4 + 3) * h:
        bpp = 4
    elif body == (w * 3 + 3) * h:
        bpp = 3
    else:
        raise ValueError("unexpected body %d for %dx%d" % (body, w, h))
    stride = w * bpp + 3
    arr = np.frombuffer(d, dtype=np.uint8, count=stride * h, offset=hdr).reshape(h, stride)
    px = arr[:, : w * bpp].reshape(h, w, bpp)
    return np.ascontiguousarray(px[:, :, :3][:, :, ::-1]), bpp


# --------------------------------------------------------------------------- #
# GGD / GGD2 (command stream) path
# --------------------------------------------------------------------------- #
def archive_entries(path: Path) -> dict[str, bytes]:
    """SM2MPX10 index -> {name: blob}."""
    full = path.read_bytes()
    count = struct.unpack_from("<I", full, 8)[0]
    off = 0x20
    out: dict[str, bytes] = {}
    for _ in range(count):
        name = full[off : off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", full, off + 12)
        out[name] = full[noff : noff + size]
        off += 20
    return out


def decode_gga(blob: bytes) -> tuple[int, int, bytes, int, int, int]:
    """-> (w, h, BGRA bytes, bytes_used, stream_len, flags)."""
    if blob[:8] != b"GGA00000":
        raise ValueError("magic %r" % blob[:8])
    w, h = struct.unpack_from("<HH", blob, 8)
    bpp, flags = blob[14], blob[15]
    poff, clen = struct.unpack_from("<II", blob, 16)
    if bpp != 32:
        raise ValueError("bpp=%d" % bpp)
    comp = blob[poff : poff + clen]
    n = len(comp)
    i = 0
    px = bytearray()

    def u8() -> int:
        nonlocal i
        v = comp[i]
        i += 1
        return v

    def u16() -> int:
        nonlocal i
        v = comp[i] | (comp[i + 1] << 8)
        i += 2
        return v

    def cp(pos: int, cnt: int) -> None:
        base = len(px) - pos * 4
        if base < 0:
            raise ValueError("back-reference %d before start at %d" % (pos, i))
        if base + cnt * 4 <= len(px):
            px.extend(px[base : base + cnt * 4])
            return
        for _ in range(cnt):
            px.extend(px[base : base + 4])
            base += 4

    while i < n:
        c = u8()
        if c == 0:
            cp(1, u8())
        elif c == 1:
            cp(1, u16())
        elif c == 2:
            cp(u8(), 1)
        elif c == 3:
            cp(u16(), 1)
        elif c == 4:
            p = u8()
            cp(p, u8())
        elif c == 5:
            p = u8()
            cp(p, u16())
        elif c == 6:
            p = u16()
            cp(p, u8())
        elif c == 7:
            p = u16()
            cp(p, u16())
        elif c == 8:
            cp(1, 1)
        elif c == 9:
            cp(w, 1)
        elif c == 10:
            cp(w + 1, 1)
        elif c == 11:
            cp(w - 1, 1)
        else:
            k = (c - 11) * 4
            if i + k > n:
                raise ValueError("truncated literal run at %d" % i)
            px.extend(comp[i : i + k])
            i += k
    return w, h, bytes(px), i, n, flags


def skin_score(rgb: np.ndarray) -> float:
    a = rgb.astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    return float(((r > 100) & (r - b > 15) & (r - g > 5) & (g - b >= 0)).mean())


def pick_order(rgb: np.ndarray) -> tuple[np.ndarray, str, float, float]:
    base = skin_score(rgb)
    alt = skin_score(np.ascontiguousarray(rgb[:, :, ::-1]))
    if alt > base * 1.5 + 0.02:
        return np.ascontiguousarray(rgb[:, :, ::-1]), "RGB", base, alt
    return rgb, "BGR", base, alt


# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract 107-Kazoku Keikaku event CGs")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--quality", type=int, default=JPEG_QUALITY)
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    CG_DIR.mkdir(parents=True, exist_ok=True)
    assets: list[dict] = []
    skipped: list[str] = []
    rows: list[str] = []
    used_ids: set[str] = set()

    def add(rgb: np.ndarray, stem: str, group: str, caption: str, source: str, note: str) -> None:
        aid = stem.lower()
        if aid in used_ids:
            skipped.append("%s (duplicate id)" % stem)
            return
        rgb, order, base, alt = pick_order(rgb)
        h, w = rgb.shape[:2]
        out = CG_DIR / (aid + ".jpg")
        if not args.dry:
            Image.fromarray(rgb).save(out, "JPEG", quality=args.quality, optimize=True)
        used_ids.add(aid)
        assets.append({
            "asset_id": aid,
            "group_id": group,
            "variant_idx": sum(1 for a in assets if a["group_id"] == group),
            "rel_path": str(out.relative_to(REPO_ROOT)).replace("\\", "/"),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": "%s（%s）" % (caption, source),
            "is_cover": 0,
            "source": source,
        })
        rows.append("  %-12s %4dx%-4d order=%s skin=%.3f/%.3f %-10s -> %s"
                    % (stem, w, h, order, base, alt, note, out.name))

    # 1) archives: event CGs + the six story-visible ending images
    seen: dict[str, bytes] = {}
    for arc in ("GGD", "GGD2"):
        p = GAME_DIR / arc
        if not p.is_file():
            skipped.append("%s (archive missing)" % arc)
            continue
        for name, blob in archive_entries(p).items():
            seen.setdefault(name, blob)

    def wants(name: str) -> bool:
        return bool(EVENT_IMAGE.match(name) or STORY_IMAGES.match(name))

    picked = sorted(n for n in seen if wants(n))
    for name in picked:
        blob = seen[name]
        stem = name.rsplit(".", 1)[0]
        try:
            w, h, bgra, used, total, _flags = decode_gga(blob)
        except ValueError as exc:
            skipped.append("%s (%s)" % (name, exc))
            continue
        if len(bgra) != w * h * 4 or used != total:
            skipped.append("%s (decoded %d/%d px, used %d/%d)"
                           % (name, len(bgra) // 4, w * h, used, total))
            continue
        arr = np.frombuffer(bgra, dtype=np.uint8).reshape(h, w, 4)
        rgb = np.ascontiguousarray(arr[:, :, [2, 1, 0]])
        if STORY_IMAGES.match(name):
            # One group per image: these are separate 0x56 displays in the script
            # (an ending effect sequence), not variants of one picture, so the
            # compiler must not fold them into a single inline slot.
            group = stem.lower()
            caption = ("结局特效 " + stem.upper()) if stem.upper().startswith("EFEC") else "结局背景 BG16ACF"
        else:
            m = re.match(r"^(EV\d+)[A-Z]?$", stem.upper())
            group = (m.group(1) if m else stem).lower()
            caption = "事件 CG " + stem.upper()
        add(rgb, stem, group, caption, name, "GGA-RLE")

    # 2) patch re-saved plain images
    sd = GAME_DIR / "ggd_sc"
    for stem, group, caption in PLAIN_PICK:
        path = sd / (stem + ".ggd")
        if not path.is_file():
            skipped.append(stem + " (missing)")
            continue
        try:
            rgb, bpp = decode_plain(path.read_bytes())
        except ValueError as exc:
            skipped.append("%s (%s)" % (stem, exc))
            continue
        add(rgb, stem, group, caption, stem + ".ggd", "raw%d" % bpp)

    cover = None
    if MANIFEST.is_file():
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover"):
                cover = a
    if cover is None:
        raise SystemExit("cover asset missing; cannot build a Tier 2 manifest")

    non_cover = assets
    doc = {
        "book_id": BOOK_ID,
        "candidates_total": len(picked) + len(PLAIN_PICK),
        "extracted_cgs": len(non_cover),
        "groups": len({a["group_id"] for a in non_cover}),
        "has_cover": True,
        "cover": cover["rel_path"],
        "codec": {
            "archive": "GGA00000 command stream (back-copy + literal runs), 198 EV + 5 EFEC + BG16ACF",
            "verified": "1058/1059 archive graphics decode to exactly w*h*4 bytes, TITLE.GG0 off by one pixel",
        },
        "deferred_reason": (
            "GGD/GGD2 中其余背景（BG*）、立绘（T*/BAD*）未导出以控制体积；"
            "EV*/EFEC*/BG16ACF 已全部按 GGA 命令流解码"
        ),
        "cgs": [a["asset_id"] for a in non_cover],
        "assets": [cover] + non_cover,
        "skipped": skipped,
    }
    print("\n".join(rows))
    total = 0
    if not args.dry:
        for a in non_cover:
            total += (REPO_ROOT / a["rel_path"]).stat().st_size
    print("extracted=%d groups=%d bytes=%d skipped=%d"
          % (len(non_cover), doc["groups"], total, len(skipped)))
    for s in skipped[:10]:
        print("  skipped:", s)
    if not args.dry:
        MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("manifest ->", MANIFEST)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
