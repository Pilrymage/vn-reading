#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs for 098-Narcissu (Narcissu 3rd) from Majiro archives.

Reads `update.arc`, `data1.arc`, and `data2.arc` in
`F:\Galgame\_extract\098-Narcissu\Narcissu 3rd`, decodes Majiro `TC00` (.rct)
and `8_00` (.rc8) images referenced by the 82 story scripts, filters out text
cards / UI / scenery backgrounds, saves RGB JPEGs to
`data/cg_assets/098-Narcissu/cg/<stem>.jpg`, preserves `cover.jpg`, and writes
`data/cg_assets/098-Narcissu/manifest.json`.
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

import engine_misc_majiro as mj  # noqa: E402

BOOK_ID = "098-Narcissu"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\098-Narcissu\Narcissu 3rd")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
BG_LOAD_HASH = 0xA4EB1E4C
MAX_WIDTH = 1280
JPEG_QUALITY = 82

_EXCLUDE_RE = re.compile(
    r"^(?:c00[1-4]|cat|nar01|st0|t00|te0|tep|n01|h00[0-9]|h010f2|hime05|bt|"
    r"na03_[ct]|na3_st|nar2_st|narall_st|narb_c0[1-5]|narb_t|"
    r"n3d_cc|n3d_ck|n3d_op|n3d_ed|n3d_title|n3d_ep)"
)
_CG_INCLUDE_RE = re.compile(
    r"^(?:c0|c\d|a00[2-467]|at0|chi01|e_setu|h01|hime0[0-46]|imege|image|"
    r"narcissu_|setsumi_|setu0|tv_hana|carkey|car_run|"
    r"n3a\d|nab_|netu_nab|na03_\d|n3d0\d)"
)


def decode_rct(blob: bytes) -> Image.Image:
    """Decode Majiro `TC00` 24-bit BGR image."""
    magic = blob[:8]
    if magic != b"\x98Z\x92\x9aTC00":
        raise ValueError(f"Unsupported RCT magic: {magic!r}")
    w, h, dlen = struct.unpack_from("<III", blob, 8)
    data = blob[20 : 20 + dlen]
    shifts = (
        [-dx for dx in range(1, 7)]
        + [-dy * w + dx for dy in (1, 2, 3) for dx in range(3, -4, -1)]
        + [-4 * w + dx for dx in range(2, -3, -1)]
    )
    out = bytearray(w * h * 3)
    out[0:3] = data[0:3]
    op, ip, total = 3, 3, w * h * 3
    while op < total and ip < len(data):
        flag = data[ip]
        ip += 1
        if flag < 0x80:
            if flag == 0x7F:
                cnt = struct.unpack_from("<H", data, ip)[0] + 0x80
                ip += 2
            else:
                cnt = flag + 1
            n = cnt * 3
            out[op : op + n] = data[ip : ip + n]
            ip += n
            op += n
        else:
            code = flag & 0x7F
            idx = code >> 2
            cnt = (code & 3) + 1
            if cnt == 4:
                cnt = struct.unpack_from("<H", data, ip)[0] + 4
                ip += 2
            sh = shifts[idx] * 3
            n = cnt * 3
            src = op + sh
            dist = -sh
            if n <= dist:
                out[op : op + n] = out[src : src + n]
            else:
                pat = out[src:op]
                out[op : op + n] = (pat * ((n // dist) + 1))[:n]
            op += n
    if op != total and not (ip == len(data) and 0 < total - op <= 16):
        raise ValueError(f"RCT size mismatch: {op} != {total} (ip={ip}/{len(data)})")
    return Image.frombytes("RGB", (w, h), bytes(out), "raw", "BGR")


def decode_rc8(blob: bytes) -> Image.Image:
    """Decode Majiro `8_00` 8-bit paletted image."""
    magic = blob[:8]
    if magic != b"\x98Z\x92\x9a8_00":
        raise ValueError(f"Unsupported RC8 magic: {magic!r}")
    w, h, dlen = struct.unpack_from("<III", blob, 8)
    pal_raw = blob[20 : 20 + 768]
    pal: list[int] = []
    for i in range(0, 768, 3):
        pal.extend((pal_raw[i + 2], pal_raw[i + 1], pal_raw[i]))
    data = blob[20 + 768 : 20 + 768 + dlen]
    shifts = (
        [-1, -2, -3, -4]
        + [-w + dx for dx in range(2, -3, -1)]
        + [-2 * w + dx for dx in range(2, -3, -1)]
        + [-3 * w + 1, -3 * w]
    )
    out = bytearray(w * h)
    out[0] = data[0]
    op, ip, total = 1, 1, w * h
    while op < total and ip < len(data):
        flag = data[ip]
        ip += 1
        if flag < 0x80:
            if flag == 0x7F:
                cnt = struct.unpack_from("<H", data, ip)[0] + 0x80
                ip += 2
            else:
                cnt = flag + 1
            out[op : op + cnt] = data[ip : ip + cnt]
            ip += cnt
            op += cnt
        else:
            code = flag & 0x7F
            idx = code >> 3
            cnt = (code & 7) + 3
            if cnt == 10:
                cnt = struct.unpack_from("<H", data, ip)[0] + 10
                ip += 2
            sh = shifts[idx]
            src = op + sh
            dist = -sh
            if cnt <= dist:
                out[op : op + cnt] = out[src : src + cnt]
            else:
                pat = out[src:op]
                out[op : op + cnt] = (pat * ((cnt // dist) + 1))[:cnt]
            op += cnt
    if op != total:
        raise ValueError(f"RC8 size mismatch: {op} != {total}")
    im = Image.frombytes("P", (w, h), bytes(out))
    im.putpalette(pal)
    return im.convert("RGB")


def _cg_group_id(stem: str) -> str:
    s = stem.lower()
    # Special Narcissu 3rd groupings
    for pat in (
        r"^(na03_\d+)",
        r"^(n3a\d+)",
        r"^(n3d\d+)",
        r"^(nab_\d+)",
        r"^(hime\d+)",
        r"^(a\d+)",
        r"^(h\d+)",
        r"^(c\d+)",
        r"^(at\d+)",
        r"^(setu\d+)",
        r"^(e_setu\d+)",
        r"^(imege\d+)",
        r"^(car_run\d+)",
    ):
        m = re.match(pat, s)
        if m:
            return m.group(1)
    return re.sub(r"[a-z]+$", "", s) if re.search(r"\d+[a-z]+$", s) else s


def is_event_cg_stem(stem: str) -> bool:
    s = stem.lower()
    if _EXCLUDE_RE.match(s):
        return False
    return bool(_CG_INCLUDE_RE.match(s))


def _is_text_card(im: Image.Image) -> bool:
    """Filter monochrome white/black title/dateline cards with tiny text."""
    small = im.resize((96, 72))
    pxs = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    sat = sum(1 for r, g, b in pxs if max(r, g, b) - min(r, g, b) > 15) / len(pxs)
    w_pct = sum(1 for r, g, b in pxs if r > 245 and g > 245 and b > 245) / len(pxs)
    k_pct = sum(1 for r, g, b in pxs if r < 10 and g < 10 and b < 10) / len(pxs)
    std = max(ImageStat.Stat(small).stddev)
    if std < 4.0:
        return True
    if sat < 0.02 and (w_pct > 0.85 or k_pct > 0.55) and std < 40.0:
        return True
    return False


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    overwrite: bool = False,
) -> dict[str, Any]:
    # 1. Index story-referenced stems from update.arc
    ublob = (game_dir / "update.arc").read_bytes()
    uentries = mj.read_arc(ublob)
    story = [
        e for e in uentries
        if re.match(r"^(nar[123abd]|hime|product)", e.name.lower()) and e.name.lower().endswith(".mjo")
    ]
    wanted: set[str] = set()
    for e in story:
        sc = mj.Mjo(ublob[e.offset : e.offset + e.size])
        sc.decrypt()
        insns = mj.disassemble(sc.bytecode())
        for k, ins in enumerate(insns):
            if ins.op in (0x80F, 0x810) and ins.hash_ == BG_LOAD_HASH:
                for j in range(k - 1, max(-1, k - 5), -1):
                    if insns[j].op == 0x801 and insns[j].string:
                        st = insns[j].string.strip().lower()
                        if is_event_cg_stem(st):
                            wanted.add(st)
                        break

    # 2. Locate image blobs across update.arc -> data2.arc -> data1.arc
    img_sources: dict[str, tuple[str, bytes]] = {}
    for arcname in ("update.arc", "data2.arc", "data1.arc"):
        ab = ublob if arcname == "update.arc" else (game_dir / arcname).read_bytes()
        for e in mj.read_arc(ab):
            low = e.name.lower()
            if not low.endswith((".rct", ".rc8")):
                continue
            st, ext = low.rsplit(".", 1)
            if st in wanted and st not in img_sources:
                img_sources[st] = (ext, ab[e.offset : e.offset + e.size])

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    # Preserve existing cover.jpg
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
    skipped_cards = 0

    for st in sorted(img_sources):
        ext, raw = img_sources[st]
        im = decode_rct(raw) if ext == "rct" else decode_rc8(raw)
        if im.width < 400 or im.height < 300 or _is_text_card(im):
            skipped_cards += 1
            continue
        dst = cg_dir / f"{st}.jpg"
        if overwrite or not dst.is_file() or dst.stat().st_size == 0:
            if im.width > MAX_WIDTH:
                nh = max(1, round(im.height * (MAX_WIDTH / im.width)))
                im = im.resize((MAX_WIDTH, nh), Image.Resampling.LANCZOS)
            im.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        else:
            with Image.open(dst) as vim:
                im = vim.copy()
        w, h = im.size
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
            "caption": f"Narcissu 3rd · {st}",
            "is_cover": 0,
        })

    cg_count = len(assets) - 1
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(wanted),
        "extracted_cgs": cg_count,
        "groups": len(group_counts),
        "skipped_cards": skipped_cards,
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path}: {cg_count} CGs across {len(group_counts)} groups (skipped {skipped_cards} cards)")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Narcissu 3rd Event CGs")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    extract_all(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
