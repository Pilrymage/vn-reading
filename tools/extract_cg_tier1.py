#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Tier-1 Event CG & Cover extractor for directly-readable VN engines.

Extracts cover + Event CG images for the 24 Tier-1 titles into
`data/cg_assets/<book_id>/` as RGB JPEG (`quality=82, optimize=True`, max width
`1280px`), strictly filtering out sprites/UI/backgrounds/blanks, grouping
variants by base name (`group_id`, `variant_idx`), capping per-book CG count
(`MAX_CGS_PER_BOOK = 220`), and writing `manifest.json` for `migrate_books.py`.

Engines whose images are encrypted/SPB-compressed (e.g. NScripter `comp=1` SPB)
are gracefully detected and recorded as deferred for Batch 2 without blocking.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
CG_ASSETS_DIR = DATA_DIR / "cg_assets"
EXTRACT_ROOT = Path("F:/Galgame/_extract")
XP3BRUTE_EXE = TOOLS_DIR / "rust" / "xp3-brute" / "target" / "release" / "xp3brute.exe"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_hy_pack  # noqa: E402
import engine_kirikiri_xp3z as xp3z  # noqa: E402
import engine_nitroplus as np_eng  # noqa: E402
import engine_npa  # noqa: E402
import engine_nsa  # noqa: E402
import engine_pfs  # noqa: E402
import engine_renpy  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300
MAX_CGS_PER_BOOK = 220

PNG_HEAD16 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
JPG_HEAD16 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H"

IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")

EXCLUDE_PATH_RE = re.compile(
    r"(?:^|/)(?:tachi|tati|chara|stand|sprite|face|icon|btn|button|sys|system|"
    r"ui|gui|menu|font|mask|evmask|thumb|tmb|debug|config|save|load|titlebtn|"
    r"jinbutu|anime|popup|cursor|effect|efe|anim|anim2|evthum|st|kw|fgimage|fg|"
    r"bgimage|background|bg|bgs|back|comic|rec_mode|mode|bu|data|kc|rule|"
    r"image_musicmode|bgm_mode|r_click|staff|playback|option|inst|others|"
    r"tl/english|en/)(?:/|$)"
)
EXCLUDE_NAME_RE = re.compile(
    r"(?:tachi|tati|chara|stand|sprite|face|icon|btn|button|sys|system|"
    r"menu|font|mask|thumb|tmb|debug|config|save|load|titlebtn|bg_|ima_|"
    r"cursor|waku|window|gauge|slider|scroll|check|radio|arrow|parts|"
    r"eyecatch|telop|credit|st_|bu_|_brow|_eye|_mouth|_mask)",
    re.IGNORECASE,
)
COVER_HINT_RE = re.compile(r"(?:title|cover|logo|package|p1_end)", re.IGNORECASE)
CG_HINT_RE = re.compile(
    r"(?:event|ivent|\bev\b|ev_|ev\d|\bcg\b|cg_|cg\d|still|scene|gallery|hcg|cmo|visual|ecg|ea\d|chr\d|ed\d|end\d)",
    re.IGNORECASE,
)


def _norm_rel(raw: str) -> str:
    return raw.replace("\\", "/").lstrip("/").lower()


def _cg_group_id(stem: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff\u3040-\u30ff]+", "_", stem.lower()).strip("_")
    if not s:
        return "cg"
    m_totono = re.match(r"^(ev[a-z]?\d+[^\x00-\x7f]+)[a-z]$", s)
    if m_totono:
        return m_totono.group(1)
    m = re.match(r"^([a-z]+_?[efh]?\d+)[_-]?[a-z0-9]*$", s)
    if m and any(ch.isdigit() for ch in m.group(1)):
        base = m.group(1)
        # Strip trailing single variant letter if preceded by digits, e.g. ea300a -> ea300
        base = re.sub(r"^([a-z_]*\d+)[a-z]$", r"\1", base)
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


def _save_rgb_jpeg(raw_bytes: bytes, dst_path: Path, *, min_w: int = MIN_W, min_h: int = MIN_H) -> tuple[int, int] | None:
    """Decode bytes, filter by dimensions and non-blank, save RGB JPEG at <=1280px width."""
    if dst_path.is_file() and dst_path.stat().st_size > 0:
        with Image.open(dst_path) as im:
            return im.size
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.load()
            if im.width < min_w or im.height < min_h:
                return None
            # Composite alpha onto white/black if RGBA/PA/LA
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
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
    except Exception:
        return None


def _select_capped_candidates(
    candidates: list[tuple[str, Callable[[], bytes]]],
    max_cgs: int = MAX_CGS_PER_BOOK,
) -> list[tuple[str, str, int, Callable[[], bytes]]]:
    """Group `(name, loader)` by `group_id` and select up to `max_cgs` round-robin by variant_idx."""
    groups: dict[str, list[tuple[str, Callable[[], bytes]]]] = defaultdict(list)
    seen_names: set[str] = set()
    for name, loader in candidates:
        norm = _norm_rel(name)
        if norm in seen_names:
            continue
        seen_names.add(norm)
        stem = Path(norm).stem
        gid = _cg_group_id(stem)
        groups[gid].append((name, loader))

    for gid in groups:
        groups[gid].sort(key=lambda x: _norm_rel(x[0]))

    ordered_gids = sorted(groups.keys())
    selected: list[tuple[str, str, int, Callable[[], bytes]]] = []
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
# Archive / Engine Readers
# ---------------------------------------------------------------------------

def _rpa_read_index_streamed(rpa_path: Path) -> tuple[dict[str, list[tuple[int, int]]], int]:
    """Read RPA-3.x index without loading the full archive into RAM."""
    with rpa_path.open("rb") as fh:
        line = fh.readline(128)
        m = engine_renpy.HDR.match(line)
        if not m:
            raise ValueError(f"Not an RPA archive: {rpa_path}")
        major, minor = int(m.group(1)), int(m.group(2))
        offset = int(m.group(3), 16)
        key = int(m.group(4), 16)
        key2 = int(m.group(5), 16) if m.group(5) else 0
        if major == 3 and minor >= 2:
            offset ^= key2
        fh.seek(offset)
        blob = fh.read()
    data = zlib.decompress(blob)
    index = engine_renpy._unpickle(data)
    out: dict[str, list[tuple[int, int]]] = {}
    for name, entries in index.items():
        segs = []
        for ent in entries:
            off, length = ent[0] ^ key, ent[1] ^ key
            if key2:
                off ^= key2
            segs.append((off, length))
        out[name] = segs
    return out, 0


def _rpa_read_entry(rpa_path: Path, segs: list[tuple[int, int]]) -> bytes:
    out = bytearray()
    with rpa_path.open("rb") as fh:
        for off, length in segs:
            fh.seek(off)
            out.extend(fh.read(length))
    return bytes(out)


def _xp3_read_entry_streamed(xp3_path: Path, entry: dict[str, Any]) -> bytes:
    """Read one XP3 entry by seeking segments instead of reading whole multi-GB archive."""
    out = bytearray()
    with xp3_path.open("rb") as fh:
        for off, size, packed in entry["segments"]:
            fh.seek(off)
            blob = fh.read(size)
            if packed:
                try:
                    blob = zlib.decompress(blob)
                except zlib.error:
                    pass
            out.extend(blob)
    return bytes(out)


def _decode_tlg_to_png_bytes(tlg_bytes: bytes) -> bytes:
    if not XP3BRUTE_EXE.is_file():
        raise RuntimeError(f"xp3brute.exe not found at {XP3BRUTE_EXE}")
    with tempfile.TemporaryDirectory() as tmp:
        t_in = Path(tmp) / "in.tlg"
        t_out = Path(tmp) / "out.png"
        t_in.write_bytes(tlg_bytes)
        proc = subprocess.run(
            [str(XP3BRUTE_EXE), "decode-tlg", str(t_in), str(t_out), "--format", "png"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or not t_out.is_file():
            raise RuntimeError(f"xp3brute decode-tlg failed: {proc.stderr.strip()}")
        return t_out.read_bytes()


def _parse_nitro_pak3(pak_path: Path) -> list[tuple[str, int, int]]:
    """Parse Nitro+ PAK v3 (`hanachirasu`, `DraKoI`) index returning (name, abs_off, size)."""
    raw = pak_path.read_bytes()
    dobj = zlib.decompressobj()
    idx_bytes = dobj.decompress(raw[276:])
    data_start = len(raw) - len(dobj.unused_data)
    out: list[tuple[str, int, int]] = []
    pos = 0
    while pos + 4 <= len(idx_bytes):
        nlen = struct.unpack_from("<I", idx_bytes, pos)[0]
        if nlen == 0 or pos + 4 + nlen + 20 > len(idx_bytes):
            break
        name = idx_bytes[pos + 4 : pos + 4 + nlen].decode("cp932", "replace")
        u = struct.unpack_from("<5I", idx_bytes, pos + 4 + nlen)
        k = u[4]
        off, sz = u[0] ^ k, u[1] ^ k
        pos += 4 + nlen + 20
        out.append((name, data_start + off, sz))
    return out


def _patch_nitro_pak3_image(name: str, blob: bytes) -> bytes | None:
    low = name.lower()
    if low.endswith(".png"):
        return PNG_HEAD16 + blob[16:]
    if low.endswith((".jpg", ".jpeg")):
        return JPG_HEAD16 + blob[16:]
    return None


def _collect_nsa(book_id: str, rel_nsas: list[str], *, allow_cmo: bool = False) -> dict[str, Any]:
    game_dir = EXTRACT_ROOT / book_id
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    spb_count = 0
    total_img = 0

    for rel in rel_nsas:
        p = game_dir / rel
        if not p.is_file():
            continue
        nsa = engine_nsa.StandardNsa(p)
        for e in nsa.entries:
            norm = _norm_rel(e.name)
            if not norm.endswith(IMG_EXTS):
                continue
            total_img += 1
            if e.comp == 1:
                spb_count += 1
                continue
            if e.comp not in (0, 2):
                continue

            loader = (lambda _nsa=nsa, _e=e: _nsa.read_entry(_e))
            if COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm) and "btn" not in norm:
                covers.append((norm, loader))
            if EXCLUDE_NAME_RE.search(norm):
                continue
            # Special allowances for NScripter layouts
            if allow_cmo and Path(norm).name.startswith("cmo_"):
                cgs.append((norm, loader))
                continue
            if EXCLUDE_PATH_RE.search(norm):
                continue
            if book_id == "060-Kagetsu Tohya":
                if norm.startswith("image/event/") or Path(norm).name.startswith("cmo_"):
                    cgs.append((norm, loader))
            elif book_id == "98001-narcissu":
                if norm.startswith("e/") and "title" not in norm:
                    cgs.append((norm, loader))
            elif book_id == "033-Ciconia":
                if "event" in norm or "/cg" in norm or "still" in norm:
                    cgs.append((norm, loader))
            else:
                if CG_HINT_RE.search(norm):
                    cgs.append((norm, loader))

    deferred = ""
    if not cgs and spb_count > 0:
        deferred = f"NScripter SPB compressed images ({spb_count}/{total_img} entries comp=1)"
    return {"cgs": cgs, "covers": covers, "deferred": deferred}


def _collect_rpa(book_id: str, rel_rpa: str) -> dict[str, Any]:
    rpa_path = EXTRACT_ROOT / book_id / rel_rpa
    idx, _ = _rpa_read_index_streamed(rpa_path)
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []

    for name, segs in sorted(idx.items()):
        norm = _norm_rel(name)
        if not norm.endswith(IMG_EXTS):
            continue
        loader = (lambda _p=rpa_path, _s=segs: _rpa_read_entry(_p, _s))
        if COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm) and "mask" not in norm and "check" not in norm and "btn" not in norm:
            covers.append((norm, loader))
        if EXCLUDE_NAME_RE.search(norm):
            continue
        if book_id == "021-Chaos;Head":
            if Path(norm).name.startswith(("ex_ev_", "ev_")):
                cgs.append((norm, loader))
        elif book_id == "048-Myth":
            if norm.startswith("tl/"):
                continue
            if norm.startswith(("image/ivent/", "image/mode_cg/")) or "/cg" in norm:
                cgs.append((norm, loader))
        elif book_id == "075-Fatal Twelve":
            if norm.startswith("images/ecg/"):
                cgs.append((norm, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_pfs(book_id: str, rel_pfs_list: list[str]) -> dict[str, Any]:
    game_dir = EXTRACT_ROOT / book_id
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []

    for rel in rel_pfs_list:
        p = game_dir / rel
        if not p.is_file():
            continue
        arc = engine_pfs.open_pfs(p)
        for e in arc.entries:
            norm = _norm_rel(e.name)
            if not norm.endswith(IMG_EXTS):
                continue
            loader = (lambda _arc=arc, _e=e: _arc.read_entry(_e))
            if COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm) and "warning" not in norm and "artemis" not in norm:
                covers.append((norm, loader))
            if EXCLUDE_NAME_RE.search(norm):
                continue
            if EXCLUDE_PATH_RE.search(norm):
                continue
            if book_id == "035-Meteor World Actor":
                if norm.startswith("image/ev/") or norm.startswith("image/cg/"):
                    cgs.append((norm, loader))
            elif book_id == "073-Ne no Kami":
                if "/ev/" in norm:
                    cgs.append((norm, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_npa_totono() -> dict[str, Any]:
    import extract_nitronpa as EN

    npa_path = Path(
        r"F:\Galgame\_extract_zh\029-Totono\你与彼女和彼女之恋╱君与彼女与彼女之恋(双版汉化步兵)\cg.npa"
    )
    raw, h, entries = engine_npa.open_npa(npa_path)
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []

    existing_cover = CG_ASSETS_DIR / "029-Totono" / "cover.jpg"
    if existing_cover.is_file() and existing_cover.stat().st_size > 0:
        covers.append(("cover.jpg", lambda _p=existing_cover: _p.read_bytes()))

    for e in entries:
        if not e.is_file:
            continue
        norm = _norm_rel(e.name)
        # Keep only full-size top-level ev/*.jpg (exclude ev/l/, ev/m/, _背景.jpg, and .png cutout layers)
        if not norm.startswith("ev/") or norm.count("/") != 1:
            continue
        if not norm.endswith(".jpg") or "_背景" in norm:
            continue

        def _make_loader(_r: bytes = raw, _h=h, _e=e) -> Callable[[], bytes]:
            def _load() -> bytes:
                blob = engine_npa.read_entry(_r, _h, _e)
                if _h.encrypted:
                    blob = EN.decrypt_totono(blob, _h, _e)
                if _h.compressed:
                    blob = zlib.decompress(blob)
                elif _h.encrypted:
                    blob = blob[: _e.osize]
                return blob
            return _load

        cgs.append((norm, _make_loader()))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_npa_demonbane() -> dict[str, Any]:
    npa_path = EXTRACT_ROOT / "058-Demonbane" / "cg.npa"
    raw, h, entries = engine_npa.open_npa(npa_path)
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    for e in entries:
        if not e.is_file:
            continue
        norm = _norm_rel(e.name)
        if not norm.endswith(IMG_EXTS):
            continue
        loader = (lambda _r=raw, _h=h, _e=e: engine_npa.read_entry_plain(_r, _h, _e))
        if COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm) and "config" not in norm:
            covers.append((norm, loader))
        if norm.startswith("ev/") and not EXCLUDE_NAME_RE.search(norm):
            cgs.append((norm, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_pk2_kikokugai() -> dict[str, Any]:
    pk2_path = EXTRACT_ROOT / "063-Kikokugai" / "IMAGE.PK2"
    raw = pk2_path.read_bytes()
    table = np_eng._decode_record(raw[8:])
    assert table is not None
    names = [n for n in table.decode("cp932", "replace").split("\r") if n][1:]
    idx = np_eng.pk2_index(raw)
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    for name, (off, sz) in zip(names, idx):
        norm = _norm_rel(name)
        if not norm.endswith(IMG_EXTS):
            continue
        loader = (lambda _r=raw, _o=off, _s=sz: _r[_o : _o + _s])
        if norm.startswith("title_cg") or norm.startswith("title"):
            covers.append((norm, loader))
        if norm.startswith(("ev", "cg_")) and not EXCLUDE_NAME_RE.search(norm):
            cgs.append((norm, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_pak3(book_id: str) -> dict[str, Any]:
    pak_path = EXTRACT_ROOT / book_id / "cg.pak"
    raw = pak_path.read_bytes()
    entries = _parse_nitro_pak3(pak_path)
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    for name, off, sz in entries:
        norm = _norm_rel(name)
        sub = norm[3:] if norm.startswith("cg/") else norm
        if not sub.endswith(IMG_EXTS):
            continue
        loader = (
            lambda _n=name, _r=raw, _o=off, _s=sz: _patch_nitro_pak3_image(_n, _r[_o : _o + _s]) or b""
        )
        if sub.startswith("title/") and not EXCLUDE_NAME_RE.search(sub):
            covers.append((sub, loader))
        if EXCLUDE_PATH_RE.search(sub) or EXCLUDE_NAME_RE.search(sub):
            continue
        if book_id == "064-Hanachirasu":
            if sub.startswith(("ev", "ed", "end")):
                cgs.append((sub, loader))
        elif book_id == "071-Dra+Koi":
            if sub.startswith("ev/"):
                cgs.append((sub, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_xp3(book_id: str, rel_xp3s: list[str]) -> dict[str, Any]:
    game_dir = EXTRACT_ROOT / book_id
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    for rel in rel_xp3s:
        p = game_dir / rel
        if not p.is_file():
            continue
        ents = xp3z.read_index(p)
        for e in ents:
            norm = _norm_rel(e["name"])
            is_tlg = norm.endswith(".tlg")
            if not (norm.endswith(IMG_EXTS) or is_tlg):
                continue

            def _make_loader(_p: Path = p, _e: dict = e, _tlg: bool = is_tlg) -> Callable[[], bytes]:
                def _load() -> bytes:
                    raw_b = xp3z.read_entry(_p, _e)
                    if _tlg:
                        return _decode_tlg_to_png_bytes(raw_b)
                    return raw_b
                return _load

            loader = _make_loader()
            if COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm) and "dialog" not in norm:
                covers.append((norm, loader))
            if EXCLUDE_NAME_RE.search(norm):
                continue
            if book_id.startswith("4500"):
                if norm.startswith("evimage/"):
                    cgs.append((norm, loader))
            elif book_id == "095-Seven Days":
                if norm.startswith("image/cg/") and "logo" not in norm:
                    cgs.append((norm, loader))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_hypack_symphonic() -> dict[str, Any]:
    sr_dir = EXTRACT_ROOT / "093-Symphonic Rain" / "Symphonic Rain"
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    for pak_name in ("EvCG.pak", "EvCG_Cn.pak"):
        p = sr_dir / pak_name
        if not p.is_file():
            continue
        hp = engine_hy_pack.HyPack(p)
        for e in hp.entries:
            norm = _norm_rel(e.name)
            if norm.endswith(IMG_EXTS):
                cgs.append((norm, (lambda _hp=hp, _e=e: _hp.read(_e))))
    gp = sr_dir / "Game.pak"
    if gp.is_file():
        hp = engine_hy_pack.HyPack(gp)
        for e in hp.entries:
            norm = _norm_rel(e.name)
            if norm.endswith(IMG_EXTS) and COVER_HINT_RE.search(norm) and not EXCLUDE_NAME_RE.search(norm):
                covers.append((norm, (lambda _hp=hp, _e=e: _hp.read(_e))))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_unity_aoishiro() -> dict[str, Any]:
    import UnityPy

    sa_dir = EXTRACT_ROOT / "077-Aoishiro" / "AOISHIRO HD" / "AOISHIRO_HD_REMASTER_Data" / "StreamingAssets"
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []

    def _load_ab_tex(ab_path: Path) -> bytes:
        env = UnityPy.load(str(ab_path))
        for obj in env.objects:
            if obj.type.name == "Texture2D":
                data = obj.read()
                buf = io.BytesIO()
                data.image.save(buf, format="PNG")
                return buf.getvalue()
        return b""

    ev_dir = sa_dir / "EV"
    if ev_dir.is_dir():
        for ab in sorted(ev_dir.glob("*.ab")):
            cgs.append((f"ev/{ab.stem}.png", (lambda _p=ab: _load_ab_tex(_p))))

    # Check localizedasset_zh_cn bundle for title/cover
    aa_dir = sa_dir / "aa" / "StandaloneWindows64"
    for b in sorted(aa_dir.glob("localizedasset_zh_cn*.bundle")):
        env = UnityPy.load(str(b))
        for obj in env.objects:
            if obj.type.name == "Texture2D":
                tex = obj.read()
                nm = (tex.m_Name or "").lower()
                if COVER_HINT_RE.search(nm) and tex.m_Width >= MIN_W and tex.m_Height >= MIN_H:
                    def _save_tex(_t=tex) -> bytes:
                        buf = io.BytesIO()
                        _t.image.save(buf, format="PNG")
                        return buf.getvalue()
                    covers.append((f"{nm}.png", _save_tex))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_loose_raging_loop() -> dict[str, Any]:
    sa = EXTRACT_ROOT / "030-Raging Loop" / "レイジングループ" / "天邈" / "Raging Loop" / "ragingloop_Data" / "StreamingAssets"
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    covers: list[tuple[str, Callable[[], bytes]]] = []
    bg_dir = sa / "background"
    if bg_dir.is_dir():
        for f in sorted(bg_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in IMG_EXTS and f.name.lower().startswith("event_"):
                cgs.append((f.name, (lambda _f=f: _f.read_bytes())))
    for cand_name in ("PS4SessionImage.jpg", "PSP2SessionImage.jpg"):
        cp = sa / cand_name
        if cp.is_file():
            covers.append((cand_name, (lambda _f=cp: _f.read_bytes())))
    return {"cgs": cgs, "covers": covers, "deferred": ""}


def _collect_loose_maggot_baits() -> dict[str, Any]:
    ev_dir = EXTRACT_ROOT / "101-Maggot Baits" / "Maggotbaits" / "cg" / "ev"
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    if ev_dir.is_dir():
        for f in sorted(ev_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in IMG_EXTS:
                cgs.append((f.name, (lambda _f=f: _f.read_bytes())))
    return {"cgs": cgs, "covers": [], "deferred": ""}


def _collect_loose_newton() -> dict[str, Any]:
    plugin_dir = EXTRACT_ROOT / "103-Newton And the Apple Tree" / "Newton and the Apple Tree" / "plugin"
    cgs: list[tuple[str, Callable[[], bytes]]] = []
    if plugin_dir.is_dir():
        for f in sorted(plugin_dir.rglob("*.bmp")):
            try:
                with Image.open(f) as im:
                    if im.width >= MIN_W and im.height >= MIN_H:
                        rel = f.relative_to(plugin_dir).as_posix()
                        cgs.append((rel, (lambda _f=f: _f.read_bytes())))
            except Exception:
                continue
    return {"cgs": cgs, "covers": [], "deferred": ""}


def _collect_for_book(book_id: str) -> dict[str, Any]:
    if book_id == "060-Kagetsu Tohya":
        return _collect_nsa(book_id, ["月姬 歌月十夜/arc.nsa", "月姬 歌月十夜/arc1.nsa"], allow_cmo=True)
    if book_id == "054-Killer Queen":
        return _collect_nsa(book_id, ["Secret Game -KILLER QUEEN-/arc.nsa", "Secret Game -KILLER QUEEN-/arc1.nsa"])
    if book_id == "033-Ciconia":
        return _collect_nsa(book_id, [
            "Ciconia When They Cry Phase 1/arc.nsa",
            "Ciconia When They Cry Phase 1/arc1.nsa",
            "Ciconia When They Cry Phase 1/arc2.nsa",
        ])
    if book_id == "98001-narcissu":
        return _collect_nsa(book_id, ["ナルキッソス/arc.nsa"])
    if book_id == "051-Rose Guns Days":
        return _collect_nsa(book_id, ["Rose Guns Days/arc.nsa", "Rose Guns Days/arc1.nsa"])
    if book_id == "052-Higanbana no Saku Yoru ni":
        return _collect_nsa(book_id, ["彼岸花盛开之夜 第一夜/arc.nsa", "彼岸花盛开之夜 第一夜/arc1.nsa"])
    if book_id == "52001-Higanbana no Saku Yoru ni - Dai Ni Ya":
        return _collect_nsa(book_id, ["彼岸花盛开之夜 第二夜/arc.nsa"])
    if book_id == "021-Chaos;Head":
        return _collect_rpa(book_id, "game/image.rpa")
    if book_id == "048-Myth":
        return _collect_rpa(book_id, "MYTH/game/images.rpa")
    if book_id == "075-Fatal Twelve":
        return _collect_rpa(book_id, "Fatal Twelve/game/images.rpa")
    if book_id == "035-Meteor World Actor":
        return _collect_pfs(book_id, ["流星·世界演绎者/root.pfs.001", "流星·世界演绎者/root.pfs"])
    if book_id == "073-Ne no Kami":
        return _collect_pfs(book_id, [
            "Ne no Kami - The Two Princess Knights of Kyoto Part 1/root.pfs",
            "Ne no Kami - The Two Princess Knights of Kyoto Part 1/root.pfs.000",
        ])
    if book_id == "029-Totono":
        return _collect_npa_totono()
    if book_id == "058-Demonbane":
        return _collect_npa_demonbane()
    if book_id == "063-Kikokugai":
        return _collect_pk2_kikokugai()
    if book_id in ("064-Hanachirasu", "071-Dra+Koi"):
        return _collect_pak3(book_id)
    if book_id == "45001-WEE1":
        return _collect_xp3(book_id, ["WORLD END ECONOMiCA EP 1/data.xp3"])
    if book_id == "45002-WORLD END ECONOMiCA EP.02":
        return _collect_xp3(book_id, ["WORLD END ECONOMiCA EP.02/data.xp3"])
    if book_id == "45003-WORLD END ECONOMiCA EP.03":
        return _collect_xp3(book_id, ["WORLD END ECONOMiCA ep3/data.xp3"])
    if book_id == "095-Seven Days":
        return _collect_xp3(book_id, ["Seven Days/data.xp3", "Seven Days/patch2.xp3"])
    if book_id == "093-Symphonic Rain":
        return _collect_hypack_symphonic()
    if book_id == "077-Aoishiro":
        return _collect_unity_aoishiro()
    if book_id == "030-Raging Loop":
        return _collect_loose_raging_loop()
    if book_id == "101-Maggot Baits":
        return _collect_loose_maggot_baits()
    if book_id == "103-Newton And the Apple Tree":
        return _collect_loose_newton()
    raise KeyError(f"Unsupported Tier-1 book_id: {book_id}")


TIER1_BOOKS = [
    "060-Kagetsu Tohya",
    "054-Killer Queen",
    "033-Ciconia",
    "98001-narcissu",
    "051-Rose Guns Days",
    "052-Higanbana no Saku Yoru ni",
    "52001-Higanbana no Saku Yoru ni - Dai Ni Ya",
    "021-Chaos;Head",
    "048-Myth",
    "075-Fatal Twelve",
    "035-Meteor World Actor",
    "073-Ne no Kami",
    "058-Demonbane",
    "063-Kikokugai",
    "064-Hanachirasu",
    "071-Dra+Koi",
    "45001-WEE1",
    "45002-WORLD END ECONOMiCA EP.02",
    "45003-WORLD END ECONOMiCA EP.03",
    "095-Seven Days",
    "093-Symphonic Rain",
    "077-Aoishiro",
    "030-Raging Loop",
    "101-Maggot Baits",
    "103-Newton And the Apple Tree",
]


def extract_book(book_id: str, *, out_root: Path = CG_ASSETS_DIR, max_cgs: int = MAX_CGS_PER_BOOK) -> dict[str, Any]:
    out_dir = out_root / book_id
    collected = _collect_for_book(book_id)
    deferred = collected.get("deferred") or ""
    raw_cgs = collected.get("cgs") or []
    raw_covers = collected.get("covers") or []

    assets: list[dict[str, Any]] = []
    cover_rel = ""

    # Pick 1 valid cover if available
    for idx, (cname, cloader) in enumerate(raw_covers):
        cover_path = out_dir / "cover.jpg"
        try:
            cbytes = cloader()
        except Exception:
            continue
        dims = _save_rgb_jpeg(cbytes, cover_path, min_w=MIN_W, min_h=MIN_H)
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
            img_bytes = loader()
        except Exception:
            continue
        dims = _save_rgb_jpeg(img_bytes, dst_path, min_w=MIN_W, min_h=MIN_H)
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
        deferred = "No Event CG candidates matched strict filter"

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
    parser = argparse.ArgumentParser(description="Extract Tier-1 Event CGs and covers")
    parser.add_argument("books", nargs="*", help="Book IDs (default: all 25 Tier-1 targets)")
    parser.add_argument("--out-root", type=Path, default=CG_ASSETS_DIR)
    parser.add_argument("--max-cgs", type=int, default=MAX_CGS_PER_BOOK)
    args = parser.parse_args(argv)

    targets = args.books or TIER1_BOOKS
    results = []
    for bid in targets:
        try:
            res = extract_book(bid, out_root=args.out_root, max_cgs=args.max_cgs)
            results.append(res)
            status = (
                f"DEFERRED ({res['deferred_reason']})"
                if res["deferred_reason"] and res["extracted_cgs"] == 0 and not res["has_cover"]
                else f"OK cgs={res['extracted_cgs']}/{res['candidates_total']} groups={res['groups']} cover={'yes' if res['has_cover'] else 'no'}"
            )
            print(f"[{bid}] {status}")
        except Exception as exc:
            print(f"[{bid}] ERROR: {exc}", file=sys.stderr)
            results.append({"book_id": bid, "error": str(exc)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
