#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Tier-2 Event CG & Cover extractor for SPB / WCG / PDT / C18 / G00 / deferred XP3 titles.

Extracts cover + Event CG images for the 18 Tier-2 titles into
`data/cg_assets/<book_id>/` as RGB JPEG (`quality=82, optimize=True`, max width
`1280px`), strictly filtering out `< 400x300`, blank/solid images, transparent
sprites/cutouts (>25% transparent), UI, and normal backgrounds; grouping variants
by base name (`group_id`, `variant_idx`), capping per-book CG count
(`MAX_CGS_PER_BOOK = 220`), and writing `manifest.json` for `migrate_books.py`.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
CG_ASSETS_DIR = DATA_DIR / "cg_assets"
EXTRACT_ROOT = Path("F:/Galgame/_extract")

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_moon_probe as moon_iso  # noqa: E402
import engine_avg32_pdt as avgpdt  # noqa: E402
import engine_liarsoft as liarsoft  # noqa: E402
import engine_liarsoft_names as liar_names  # noqa: E402
import engine_nsa  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300
MAX_CGS_PER_BOOK = 220
MAX_TRANSPARENT_RATIO = 0.25

IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")

EXCLUDE_NAME_RE = re.compile(
    r"(?:tachi|tati|chara|stand|sprite|face|icon|btn|button|sys|system|"
    r"menu|font|mask|thumb|tmb|debug|config|save|load|titlebtn|bg_|ima_|"
    r"cursor|waku|window|gauge|slider|scroll|check|radio|arrow|parts|"
    r"eyecatch|telop|credit|st_|bu_|_brow|_eye|_mouth|_mask|kuro|siro)",
    re.IGNORECASE,
)

C18_JPEG_PREFIX = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"


def _norm_rel(raw: str) -> str:
    return raw.replace("\\", "/").lstrip("/").lower()


def _cg_group_id(stem: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff\u3040-\u30ff]+", "_", stem.lower()).strip("_")
    if not s:
        return "cg"
    m = re.match(r"^([a-z]+_?[efh]?\d+)[_-]?[a-z0-9]*$", s)
    if m and any(ch.isdigit() for ch in m.group(1)):
        base = re.sub(r"^([a-z_]*\d+)[a-z]$", r"\1", m.group(1))
        return base
    m2 = re.match(r"^(.+?)[_-](\d+)[a-z]$", s)
    if m2:
        return f"{m2.group(1)}_{m2.group(2)}"
    m3 = re.match(r"^(.+?\d+)[_-]\d+$", s)
    if m3 and len(m3.group(1)) >= 3:
        return m3.group(1)
    m4 = re.match(r"^(.+?\d+)[a-z]+$", s)
    if m4 and len(m4.group(1)) >= 3:
        return m4.group(1)
    return s


def _safe_filename(raw_name: str, fallback: str) -> str:
    stem = Path(raw_name.replace("\\", "/")).stem
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("_.")
    if not safe:
        safe = fallback
    return f"{safe}.jpg"


def _is_blank_image(im: Image.Image) -> bool:
    small = im.resize((64, 64)) if (im.width > 64 or im.height > 64) else im
    stat = ImageStat.Stat(small)
    return max(stat.stddev) < 4.0


def _transparent_ratio(im: Image.Image) -> float:
    if im.mode not in ("RGBA", "LA") and not (im.mode == "P" and "transparency" in im.info):
        return 0.0
    rgba = im if im.mode == "RGBA" else im.convert("RGBA")
    small = rgba.resize((64, 64)) if (rgba.width > 64 or rgba.height > 64) else rgba
    alpha = small.getchannel("A")
    hist = alpha.histogram()
    trans = sum(hist[:128])
    return trans / max(1, small.width * small.height)


def _save_image_as_rgb_jpeg(
    data_or_im: bytes | Image.Image,
    dst_path: Path,
    *,
    min_w: int = MIN_W,
    min_h: int = MIN_H,
    check_alpha: bool = True,
) -> tuple[int, int] | None:
    if dst_path.is_file() and dst_path.stat().st_size > 0:
        with Image.open(dst_path) as existing:
            return existing.size
    try:
        if isinstance(data_or_im, Image.Image):
            im = data_or_im
            close_im = False
        else:
            im = Image.open(io.BytesIO(data_or_im))
            im.load()
            close_im = True
        try:
            if im.width < min_w or im.height < min_h:
                return None
            if check_alpha and _transparent_ratio(im) > MAX_TRANSPARENT_RATIO:
                return None
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im if im.mode == "RGBA" else im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (16, 16, 16))
                bg.paste(rgba, mask=rgba.split()[3])
                rgb = bg
            elif im.mode != "RGB":
                rgb = im.convert("RGB")
            else:
                rgb = im
            if _is_blank_image(rgb):
                return None
            if rgb.width > MAX_WIDTH:
                new_h = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
                resample = getattr(Image, "Resampling", Image).LANCZOS
                rgb = rgb.resize((MAX_WIDTH, new_h), resample)
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            rgb.save(dst_path, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return rgb.size
        finally:
            if close_im:
                im.close()
    except Exception:
        return None


def _select_capped_candidates(
    candidates: list[tuple[str, Callable[[], bytes | Image.Image | None]]],
    max_cgs: int = MAX_CGS_PER_BOOK,
) -> list[tuple[str, str, int, Callable[[], bytes | Image.Image | None]]]:
    groups: dict[str, list[tuple[str, Callable[[], bytes | Image.Image | None]]]] = defaultdict(list)
    seen_names: set[str] = set()
    for name, loader in candidates:
        norm = _norm_rel(name)
        if norm in seen_names:
            continue
        seen_names.add(norm)
        gid = _cg_group_id(Path(norm).stem)
        groups[gid].append((name, loader))

    for gid in groups:
        groups[gid].sort(key=lambda x: _norm_rel(x[0]))

    ordered_gids = sorted(groups.keys())
    selected: list[tuple[str, str, int, Callable[[], bytes | Image.Image | None]]] = []
    max_depth = max((len(v) for v in groups.values()), default=0)
    for v_idx in range(max_depth):
        for gid in ordered_gids:
            if v_idx < len(groups[gid]):
                name, loader = groups[gid][v_idx]
                selected.append((name, gid, v_idx, loader))
                if len(selected) >= max_cgs:
                    return selected
    return selected


# ---------------------------------------------------------------------------
# Pure-Python G00 Decoder (Type 0 / Type 1 / Type 2)
# ---------------------------------------------------------------------------

def _lzss_byte_unpack(src: bytes, pos0: int) -> bytes:
    arc_size, org_size = struct.unpack_from("<II", src, pos0)
    pos = pos0 + 8
    end = min(len(src), pos0 + arc_size)
    out = bytearray()
    while len(out) < org_size and pos < end:
        flags = src[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= org_size or pos >= end:
                break
            if flags & 1:
                out.append(src[pos])
                pos += 1
            else:
                if pos + 2 > end:
                    break
                tok = src[pos] | (src[pos + 1] << 8)
                pos += 2
                off = tok >> 4
                ln = (tok & 0x0F) + 2
                s = len(out) - off
                for _ in range(ln):
                    if len(out) >= org_size:
                        break
                    out.append(out[s])
                    s += 1
            flags >>= 1
    return bytes(out)


def _lzss_bgr24_to_bgra32(src: bytes, pos0: int) -> bytes:
    arc_size, org_size = struct.unpack_from("<II", src, pos0)
    pos = pos0 + 8
    end = min(len(src), pos0 + arc_size)
    out = bytearray()
    while len(out) < org_size and pos < end:
        flags = src[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= org_size or pos >= end:
                break
            if flags & 1:
                if pos + 3 > end:
                    break
                out.extend(src[pos : pos + 3])
                out.append(255)
                pos += 3
            else:
                if pos + 2 > end:
                    break
                tok = src[pos] | (src[pos + 1] << 8)
                pos += 2
                off = (tok >> 4) * 4
                ln = ((tok & 0x0F) + 1) * 4
                s = len(out) - off
                for _ in range(ln):
                    if len(out) >= org_size:
                        break
                    out.append(out[s])
                    s += 1
            flags >>= 1
    return bytes(out)


def decode_g00(raw: bytes) -> Image.Image:
    """Decode VisualArt's RealLive / Siglus `.g00` (type 0, 1, or 2) into PIL Image."""
    if len(raw) < 13:
        raise ValueError("Truncated G00 file")
    gtype = raw[0]
    w, h = struct.unpack_from("<HH", raw, 1)
    if w == 0 or h == 0:
        raise ValueError(f"Invalid G00 dimensions {w}x{h}")

    if gtype == 0:
        bgra = _lzss_bgr24_to_bgra32(raw, 5)
        if len(bgra) < w * h * 4:
            raise ValueError(f"G00 type 0 short output: {len(bgra)} < {w * h * 4}")
        return Image.frombytes("RGBA", (w, h), bgra[: w * h * 4], "raw", "BGRA")

    if gtype == 1:
        dec = _lzss_byte_unpack(raw, 5)
        n_pal = struct.unpack_from("<H", dec, 0)[0]
        pal_end = 2 + n_pal * 4
        pal_bytes = dec[2:pal_end]
        idx_bytes = dec[pal_end : pal_end + w * h]
        rgba = bytearray(w * h * 4)
        for i, p in enumerate(idx_bytes):
            po = p * 4
            if po + 4 <= len(pal_bytes):
                rgba[i * 4] = pal_bytes[po + 2]
                rgba[i * 4 + 1] = pal_bytes[po + 1]
                rgba[i * 4 + 2] = pal_bytes[po]
                rgba[i * 4 + 3] = pal_bytes[po + 3]
        return Image.frombytes("RGBA", (w, h), bytes(rgba))

    if gtype == 2:
        cnt = struct.unpack_from("<I", raw, 5)[0]
        dec = _lzss_byte_unpack(raw, 9 + cnt * 24)
        n_sub = struct.unpack_from("<I", dec, 0)[0]
        if n_sub == 0:
            raise ValueError("G00 type 2 has 0 sub-cuts")
        o0, _s0 = struct.unpack_from("<II", dec, 4)
        _pt, n_tiles = struct.unpack_from("<HH", dec, o0)
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        cur = o0 + 116
        for _ in range(n_tiles):
            tx, ty, _unk, tw, th = struct.unpack_from("<5H", dec, cur)
            px_start = cur + 92
            px_end = px_start + tw * th * 4
            tile = Image.frombytes("RGBA", (tw, th), dec[px_start:px_end], "raw", "BGRA")
            canvas.paste(tile, (tx, ty), tile)
            cur = px_end
        return canvas

    raise ValueError(f"Unsupported G00 type {gtype}")


# ---------------------------------------------------------------------------
# Engine Collectors
# ---------------------------------------------------------------------------

def _collect_nsa_tier2(book_id: str, rel_nsas: list[str]) -> dict[str, Any]:
    game_dir = EXTRACT_ROOT / book_id
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []

    for rel in rel_nsas:
        p = game_dir / rel
        if not p.is_file():
            continue
        nsa = engine_nsa.StandardNsa(p)
        for e in nsa.entries:
            norm = _norm_rel(e.name)
            if not norm.endswith(IMG_EXTS) or e.comp not in (0, 1, 2):
                continue
            loader = (lambda _nsa=nsa, _e=e: _nsa.read_entry(_e))
            if norm in ("bmp/title/title.bmp", "bmp/title/title2.bmp", "bmp/title/title_c.bmp"):
                covers.append((norm, loader))
            elif "title" in norm and not EXCLUDE_NAME_RE.search(norm) and "btn" not in norm:
                covers.append((norm, loader))
            if book_id == "054-Killer Queen":
                if norm.startswith("cg/") and not EXCLUDE_NAME_RE.search(norm):
                    cgs.append((norm, loader))
            # 051-Rose Guns Days, 052-Higanbana, 52001-Higanbana 2 have no CG gallery (only BGs/sprites/UI + title cover)

    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _decode_wcg_to_pil(wcg_bytes: bytes) -> Image.Image | None:
    w, h, bgra = liar_names.decode_wcg(wcg_bytes)
    if w < MIN_W or h < MIN_H:
        return None
    return Image.frombytes("RGBA", (w, h), bytes(bgra), "raw", "BGRA")


def _collect_liarsoft(book_id: str) -> dict[str, Any]:
    game_dir = EXTRACT_ROOT / book_id
    cgs: list[tuple[str, Callable[[], Image.Image | None]]] = []
    covers: list[tuple[str, Callable[[], Image.Image | None]]] = []

    if book_id == "042-Cannonball":
        grpe_dir = game_dir / "grpe"
        if grpe_dir.is_dir():
            for f in sorted(grpe_dir.glob("*.wcg")):
                cgs.append((f.name, (lambda _f=f: _decode_wcg_to_pil(_f.read_bytes()))))
        evb_path = game_dir / "cannonball.r514783"
        if evb_path.is_file():
            evb = liarsoft.read_evb(evb_path)
            for name, blob in sorted(evb.items()):
                low = name.lower()
                if not low.endswith(".wcg") or len(blob) < 16:
                    continue
                if low.startswith(("dat_", "con_")):
                    continue
                w, h = struct.unpack_from("<II", blob, 8)
                if w >= MIN_W and h >= MIN_H:
                    cgs.append((name, (lambda _b=blob: _decode_wcg_to_pil(_b))))
        return {"cgs": cgs, "covers": covers, "deferred": ""}

    base_dir = game_dir / "黄雷的伽克苏恩" if book_id == "040-Ourai no Gahkthun" else game_dir
    grpe = base_dir / "grpe.xfl"
    if grpe.is_file():
        for nm in sorted(liar_names.xfl_index(grpe)):
            if not nm.lower().endswith(".wcg"):
                continue
            cgs.append((nm, (lambda _x=grpe, _n=nm: _decode_wcg_to_pil(liar_names.read_xfl_entry(_x, _n)))))

    # Check grpo.xfl / grps.xfl only for explicit title image if any
    for xname in ("grpo.xfl", "grps.xfl"):
        xp = base_dir / xname
        if xp.is_file():
            for nm in sorted(liar_names.xfl_index(xp)):
                low = nm.lower()
                if low.endswith(".wcg") and "title" in low and not EXCLUDE_NAME_RE.search(low):
                    covers.append((nm, (lambda _x=xp, _n=nm: _decode_wcg_to_pil(liar_names.read_xfl_entry(_x, _n)))))

    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _decode_pdt_to_pil(raw: bytes) -> Image.Image | None:
    pdt = avgpdt.Pdt(raw)
    if pdt.width < MIN_W or pdt.height < MIN_H:
        return None
    rgba, _ = pdt.decode()
    return Image.frombytes("RGBA", (pdt.width, pdt.height), bytes(rgba))


def _collect_kanon() -> dict[str, Any]:
    pdt_dir = EXTRACT_ROOT / "083-Kanon" / "KANON（汉化）" / "PDT"
    cgs: list[tuple[str, Callable[[], Image.Image | None]]] = []
    covers: list[tuple[str, Callable[[], Image.Image | None]]] = []
    skip_prefixes = ("BG", "CG", "S", "TAT", "ROL", "CONF", "KAN", "KEY", "KURO", "GRD", "TITLE")

    for f in sorted(pdt_dir.glob("*.PDT")):
        up = f.stem.upper()
        if up == "TITLE_BG":
            covers.append((f.name, (lambda _f=f: _decode_pdt_to_pil(_f.read_bytes()))))
            continue
        if up.startswith(skip_prefixes):
            continue
        raw = f.read_bytes()
        try:
            p = avgpdt.Pdt(raw)
        except Exception:
            continue
        if p.mask_at == 0 and p.width >= MIN_W and p.height >= MIN_H:
            cgs.append((f.name, (lambda _r=raw: _decode_pdt_to_pil(_r))))

    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _decode_c18_to_jpeg_bytes(raw: bytes) -> bytes | None:
    if len(raw) < 32 or raw[:2] != b"BM":
        return None
    return C18_JPEG_PREFIX + raw[11:]


def _collect_moon() -> dict[str, Any]:
    cdi_path = EXTRACT_ROOT / "047-Moon." / "MOON..cdi"
    iso = moon_iso.Iso(cdi_path)
    c18_hits = iso.find("C18")
    cgs: list[tuple[str, Callable[[], bytes | None]]] = []
    covers: list[tuple[str, Callable[[], bytes | None]]] = []
    if c18_hits:
        c18_dir = c18_hits[0]
        for ent in sorted(iso.dirs(c18_dir["lba"], c18_dir["size"]), key=lambda d: d["name"].lower()):
            if ent["dir"]:
                continue
            up = ent["name"].upper()
            if not up.endswith(".C18"):
                continue
            if up.startswith("TITLE"):
                covers.append((ent["name"], (lambda _iso=iso, _e=ent: _decode_c18_to_jpeg_bytes(_iso.read(_e["lba"], _e["size"])))))
            elif up.startswith("FG"):
                cgs.append((ent["name"], (lambda _iso=iso, _e=ent: _decode_c18_to_jpeg_bytes(_iso.read(_e["lba"], _e["size"])))))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_g00_book(book_id: str, rel_dir: str) -> dict[str, Any]:
    gdir = EXTRACT_ROOT / book_id / rel_dir
    cgs: list[tuple[str, Callable[[], Image.Image | None]]] = []
    covers: list[tuple[str, Callable[[], Image.Image | None]]] = []

    for f in sorted(gdir.glob("*.g00")):
        low = f.stem.lower()
        if book_id == "087-Angel Beats! First Beat":
            if low in ("sys_ex_record_title_bg",):
                covers.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
            elif low.startswith("ev") and not EXCLUDE_NAME_RE.search(low):
                cgs.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
        elif book_id == "091-Summer Pockets":
            if low.startswith(("cg_", "ev_")) and not EXCLUDE_NAME_RE.search(low):
                cgs.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
        elif book_id == "078-Little Busters":
            if low == "tt_tta_bg00":
                covers.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
            elif low.startswith("fg") and not EXCLUDE_NAME_RE.search(low):
                cgs.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
        elif book_id == "096-One To the Radiant Season":
            if low == "title_bg":
                covers.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))
            elif low.startswith("fg") and not EXCLUDE_NAME_RE.search(low):
                cgs.append((f.name, (lambda _f=f: decode_g00(_f.read_bytes()))))

    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_for_book(book_id: str) -> dict[str, Any]:
    if book_id == "054-Killer Queen":
        return _collect_nsa_tier2(book_id, ["Secret Game -KILLER QUEEN-/arc.nsa", "Secret Game -KILLER QUEEN-/arc1.nsa"])
    if book_id == "051-Rose Guns Days":
        return _collect_nsa_tier2(book_id, ["Rose Guns Days/arc.nsa", "Rose Guns Days/arc1.nsa"])
    if book_id == "052-Higanbana no Saku Yoru ni":
        return _collect_nsa_tier2(book_id, ["彼岸花盛开之夜 第一夜/arc.nsa", "彼岸花盛开之夜 第一夜/arc1.nsa"])
    if book_id == "52001-Higanbana no Saku Yoru ni - Dai Ni Ya":
        return _collect_nsa_tier2(book_id, ["彼岸花盛开之夜 第二夜/arc.nsa"])
    if book_id in ("042-Cannonball", "039-Sekien no Inganock", "040-Ourai no Gahkthun", "043-Forest"):
        return _collect_liarsoft(book_id)
    if book_id == "083-Kanon":
        return _collect_kanon()
    if book_id == "047-Moon.":
        return _collect_moon()
    if book_id == "087-Angel Beats! First Beat":
        return _collect_g00_book(book_id, "Angel Beats! -1st beat- v1.03/g00")
    if book_id == "091-Summer Pockets":
        return _collect_g00_book(book_id, "Summer Pockets/g00")
    if book_id == "078-Little Busters":
        return _collect_g00_book(book_id, "Little Busters! EX/G00")
    if book_id == "096-One To the Radiant Season":
        return _collect_g00_book(book_id, "[980626][Tactics] ONE ～輝く季節へ～ 通常版/g00")
    if book_id in ("068-11 Eyes", "092-Swan Song", "094-Atri My Dear Moments", "069-9 Nine"):
        return {
            "cgs": [],
            "covers": [],
            "deferred": "KiriKiri CXDEC per-file key1/key2 required (CG/cover deferred to Step 5 VNDB)",
        }
    raise KeyError(f"Unsupported Tier-2 book_id: {book_id}")


TIER2_BOOKS = [
    "054-Killer Queen",
    "051-Rose Guns Days",
    "052-Higanbana no Saku Yoru ni",
    "52001-Higanbana no Saku Yoru ni - Dai Ni Ya",
    "042-Cannonball",
    "039-Sekien no Inganock",
    "040-Ourai no Gahkthun",
    "043-Forest",
    "083-Kanon",
    "047-Moon.",
    "087-Angel Beats! First Beat",
    "091-Summer Pockets",
    "078-Little Busters",
    "096-One To the Radiant Season",
    "068-11 Eyes",
    "092-Swan Song",
    "094-Atri My Dear Moments",
    "069-9 Nine",
]


def extract_book(book_id: str, *, out_root: Path = CG_ASSETS_DIR, max_cgs: int = MAX_CGS_PER_BOOK) -> dict[str, Any]:
    out_dir = out_root / book_id
    collected = _collect_for_book(book_id)
    deferred = collected.get("deferred") or ""
    raw_cgs = collected.get("cgs") or []
    raw_covers = collected.get("covers") or []

    assets: list[dict[str, Any]] = []
    cover_rel = ""

    for _cname, cloader in raw_covers:
        cover_path = out_dir / "cover.jpg"
        try:
            cobj = cloader()
        except Exception:
            continue
        if cobj is None:
            continue
        dims = _save_image_as_rgb_jpeg(cobj, cover_path, min_w=MIN_W, min_h=MIN_H)
        if dims is not None:
            cover_rel = cover_path.relative_to(REPO_ROOT).as_posix()
            assets.append({
                "asset_id": "cover",
                "group_id": "cover",
                "variant_idx": 0,
                "rel_path": cover_rel,
                "mime": "image/jpeg",
                "width": dims[0],
                "height": dims[1],
                "caption": f"{book_id} 封面",
                "is_cover": 1,
            })
            break

    selected = _select_capped_candidates(raw_cgs, max_cgs=max_cgs)
    used_filenames: set[str] = {"cover.jpg"}
    group_var_counts: dict[str, int] = defaultdict(int)
    extracted_cgs = 0

    for idx, (orig_name, gid, _v_hint, loader) in enumerate(selected, 1):
        fname = _safe_filename(orig_name, f"cg_{idx:04d}")
        if fname.lower() in used_filenames:
            stem = Path(fname).stem
            fname = f"{stem}_{idx:04d}.jpg"
        used_filenames.add(fname.lower())
        dst_path = out_dir / fname
        try:
            obj = loader()
        except Exception:
            continue
        if obj is None:
            continue
        dims = _save_image_as_rgb_jpeg(obj, dst_path, min_w=MIN_W, min_h=MIN_H)
        if dims is None:
            continue
        v_idx = group_var_counts[gid]
        group_var_counts[gid] += 1
        rel_path = dst_path.relative_to(REPO_ROOT).as_posix()
        assets.append({
            "asset_id": Path(fname).stem,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": rel_path,
            "mime": "image/jpeg",
            "width": dims[0],
            "height": dims[1],
            "caption": Path(orig_name.replace("\\", "/")).stem,
            "is_cover": 0,
        })
        extracted_cgs += 1

    if not extracted_cgs and not cover_rel and not deferred:
        deferred = "No Event CG or cover matched strict filter"

    summary = {
        "book_id": book_id,
        "candidates_total": len(raw_cgs),
        "extracted_cgs": extracted_cgs,
        "groups": len(group_var_counts),
        "has_cover": bool(cover_rel),
        "cover": cover_rel,
        "deferred_reason": deferred,
        "assets": assets,
    }
    if assets or deferred:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract Tier-2 Event CGs and covers")
    parser.add_argument("books", nargs="*", help="Book IDs (default: all 18 Tier-2 targets)")
    parser.add_argument("--out-root", type=Path, default=CG_ASSETS_DIR)
    parser.add_argument("--max-cgs", type=int, default=MAX_CGS_PER_BOOK)
    args = parser.parse_args(argv)

    targets = args.books or TIER2_BOOKS
    for bid in targets:
        try:
            res = extract_book(bid, out_root=args.out_root, max_cgs=args.max_cgs)
            if res["deferred_reason"] and res["extracted_cgs"] == 0 and not res["has_cover"]:
                status = f"DEFERRED ({res['deferred_reason']})"
            else:
                status = (
                    f"OK cgs={res['extracted_cgs']}/{res['candidates_total']} "
                    f"groups={res['groups']} cover={'yes' if res['has_cover'] else 'no'}"
                )
            print(f"[{bid}] {status}")
        except Exception as exc:
            print(f"[{bid}] ERROR: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
