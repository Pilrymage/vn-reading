#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Shared CatSystem2 KIF, CatScene (.cst), and HG-3 image helpers."""
from __future__ import annotations

import array
import io
import json
import re
import struct
import time
import zlib
from pathlib import Path
from typing import Any

import numpy as np
from Crypto.Cipher import Blowfish as CBlowfish
from PIL import Image

from engine_misc_cs2_kif import MT19937CatSystem
from story_graph import StoryGraphDB

NAME_LEN = 64
ENTRY_SIZE = 72

FWD = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
REV = b"zyxwvutsrqponmlkjihgfedcbaZYXWVUTSRQPONMLKJIHGFEDCBA"

T_INPUT, T_PAGE, T_MSG, T_NAME, T_CMD, T_SCRIPT, T_LINE = (
    0x02, 0x03, 0x20, 0x21, 0x30, 0xF0, 0xF1,
)

CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
HALF_KANA = tuple(chr(c) for c in range(0xFF61, 0xFFA0))

# Precompute 2-bit-per-channel bit-spread lookup table for HG-3
_HG3_T = np.zeros(256, dtype=np.uint32)
for _i in range(256):
    _HG3_T[_i] = (
        ((_i & 0x03) << 0)
        | ((_i & 0x0C) << 6)
        | ((_i & 0x30) << 12)
        | ((_i & 0xC0) << 18)
    )


def fast_bf_decrypt(data: bytes, key_bytes: bytes) -> bytes:
    """Decrypt CatSystem2 Blowfish block (LE 32-bit words) via C Blowfish."""
    n = len(data) & ~7
    if not n:
        return data
    arr = array.array("I", data[:n])
    arr.byteswap()
    dec = CBlowfish.new(key_bytes, CBlowfish.MODE_ECB).decrypt(arr.tobytes())
    out = array.array("I", dec)
    out.byteswap()
    return out.tobytes() + data[n:]


def decode_kif_name_by_ext(raw_name: bytes, ext_hint: str = "hg3") -> str:
    """Deterministically unobfuscate a KIF filename using its known extension.

    CatSystem2 obfuscates letters [A-Za-z] via a rotating REV->FWD table shift
    that increments by 1 per byte. Knowing the lowercase extension (`.hg3` or
    `.cst`) uniquely determines `shift0` for that entry.
    """
    pos = len(raw_name) - len(ext_hint)
    if pos < 1:
        return raw_name.decode("latin1", "replace")
    first_char = ext_hint[0].lower()
    first_idx = ord(first_char) - ord("a")  # lowercase index in FWD
    c = raw_name[pos]
    ri = REV.find(bytes([c]))
    if ri < 0:
        return raw_name.decode("latin1", "replace")
    shift0 = (ri - pos - first_idx) % 52
    out = bytearray(raw_name)
    for i, b in enumerate(out):
        if 0x41 <= b <= 0x5A or 0x61 <= b <= 0x7A:
            r = REV.find(bytes([b]))
            out[i] = FWD[(r - (shift0 + i)) % 52]
    return out.decode("latin1")


def read_kif_index(path: Path) -> tuple[bool, bytes, list[dict[str, Any]]]:
    """Read KIF header and decrypt index table if `__key__.dat` is present."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(8)
        if head[:4] != b"KIF\x00":
            raise ValueError(f"{path.name}: not a KIF archive ({head[:8]!r})")
        count = struct.unpack_from("<I", head, 4)[0]
        blob = fh.read(count * ENTRY_SIZE)

    ents: list[dict[str, Any]] = []
    for i in range(count):
        o = i * ENTRY_SIZE
        if o + ENTRY_SIZE > len(blob):
            break
        name_raw = blob[o : o + NAME_LEN].split(b"\x00")[0]
        off, ln = struct.unpack_from("<II", blob, o + NAME_LEN)
        ents.append({"i": i, "name_raw": name_raw, "off": off, "len": ln, "ok": True})

    encrypted = bool(ents) and ents[0]["name_raw"] == b"__key__.dat"
    if not encrypted:
        return False, b"", ents

    seed = ents[0]["len"]
    filekey = struct.pack("<I", MT19937CatSystem(seed).rand())
    # Use pure-python single-block Blowfish for small entry table
    from engine_misc_cs2_kif import Blowfish

    bf = Blowfish(filekey)
    for e in ents:
        if e["i"] == 0:
            e["off"], e["len"], e["ok"] = 0, 0, False
            continue
        off, ln = bf.dec((e["off"] + e["i"]) & 0xFFFFFFFF, e["len"])
        ok = 0 < off < size and ln > 0 and off + ln <= size
        e["off"], e["len"], e["ok"] = off, ln, ok
    return True, filekey, ents


def split_cst(data: bytes) -> bytes | None:
    if not data.startswith(b"CatScene") or len(data) < 16:
        return None
    clen, olen = struct.unpack_from("<II", data, 8)
    payload = data[16 : 16 + (clen or olen)]
    if not clen:
        return payload
    try:
        return zlib.decompress(payload)
    except zlib.error:
        return None


def scan_cst_records(body: bytes) -> list[tuple[int, bytes]]:
    """Parse `0x01 <type> <payload> NUL` records via the CatScene offset table.

    Using `off_tab` (when valid, with `0 <= off_tab <= str_tab <= len(body)`)
    yields records in exact script execution order and avoids unreferenced
    original Japanese strings left in patched string pools. Falls back to
    linear scanning only when the offset table is absent or malformed.
    """
    valid_types = (T_INPUT, T_PAGE, T_MSG, T_NAME, T_CMD, T_SCRIPT, T_LINE)
    n = len(body)
    if n >= 16:
        _slen, _inp, off_tab, str_tab = struct.unpack_from("<IIII", body, 0)
        if 0 <= off_tab <= str_tab <= n and 16 + str_tab <= n:
            count = (str_tab - off_tab) // 4
            if count > 0 and 16 + off_tab + count * 4 <= n:
                offsets = struct.unpack_from(f"<{count}I", body, 16 + off_tab)
                base = 16 + str_tab
                out_tab: list[tuple[int, bytes]] = []
                for o in offsets:
                    pos = base + o
                    if pos + 2 > n or body[pos] != 0x01:
                        continue
                    z = body.find(b"\x00", pos + 2)
                    out_tab.append((body[pos + 1], body[pos + 2 : z if z >= 0 else n]))
                if out_tab:
                    return out_tab

    out: list[tuple[int, bytes]] = []
    i = 16 if n >= 16 else 0
    while i + 2 < n:
        if body[i] == 1 and body[i + 1] in valid_types:
            z = body.find(b"\x00", i + 2)
            if z < 0:
                break
            out.append((body[i + 1], body[i + 2 : z]))
            i = z + 1
        else:
            i += 1
    return out


def _uncompress_hg3_rle(data: bytes, cmd: bytes) -> bytes:
    bit_pos = 0
    cmd_bits = len(cmd) * 8

    def get_bit() -> int:
        nonlocal bit_pos
        if bit_pos >= cmd_bits:
            return 0
        b = (cmd[bit_pos >> 3] >> (bit_pos & 7)) & 1
        bit_pos += 1
        return b

    def get_gamma() -> int:
        zeros = 0
        while bit_pos < cmd_bits and get_bit() == 0:
            zeros += 1
        val = 1
        for _ in range(zeros):
            val = (val << 1) | get_bit()
        return val

    copy_flag = get_bit()
    out_len = get_gamma()
    out = bytearray(out_len)
    src_i = dst_i = 0
    while dst_i < out_len:
        n = get_gamma()
        if copy_flag:
            chunk = min(n, len(data) - src_i, out_len - dst_i)
            out[dst_i : dst_i + chunk] = data[src_i : src_i + chunk]
            src_i += n
        dst_i += n
        copy_flag ^= 1
    return bytes(out)


def decode_hg3(raw_hg3: bytes) -> tuple[Image.Image, dict[str, int]]:
    """Decode an HG-3 image blob into (RGBA Image, metadata dict)."""
    if not raw_hg3.startswith(b"HG-3"):
        raise ValueError("Not an HG-3 blob")
    pos = 20
    w = h = bpp = x = y = tw = th = 0
    img_im: Image.Image | None = None

    while pos + 16 <= len(raw_hg3):
        tag = raw_hg3[pos : pos + 8].split(b"\x00")[0].decode("latin1", "replace")
        off_next, _size = struct.unpack_from("<II", raw_hg3, pos + 8)
        if tag == "stdinfo":
            w, h, bpp, x, y, tw, th = struct.unpack_from("<IIIIIII", raw_hg3, pos + 16)
        elif tag == "img0000" and img_im is None:
            _unk, img_h, cdlen, _odlen, cclen, _oclen = struct.unpack_from(
                "<IIIIII", raw_hg3, pos + 16
            )
            p0 = pos + 40
            data = zlib.decompress(raw_hg3[p0 : p0 + cdlen])
            cmd = zlib.decompress(raw_hg3[p0 + cdlen : p0 + cdlen + cclen])
            unrle = _uncompress_hg3_rle(data, cmd)
            sect = len(unrle) // 4
            arr = np.frombuffer(unrle, dtype=np.uint8).reshape(4, sect)
            packed = (
                (_HG3_T[arr[0]] << 6)
                | (_HG3_T[arr[1]] << 4)
                | (_HG3_T[arr[2]] << 2)
                | _HG3_T[arr[3]]
            )
            buf = packed.view(np.uint8).reshape(img_h, w, 4)
            deltas = ((buf >> 1) ^ np.where(buf & 1, np.uint8(0xFF), np.uint8(0))).astype(np.uint8)
            deltas[0] = np.cumsum(deltas[0], axis=0, dtype=np.uint8)
            full = np.cumsum(deltas, axis=0, dtype=np.uint8)
            rgba = full[::-1, :, [2, 1, 0, 3]]
            img_im = Image.fromarray(rgba, "RGBA")
        elif tag == "img_jpg" and img_im is None:
            img_im = Image.open(io.BytesIO(raw_hg3[pos + 16 : pos + 16 + _size])).convert("RGBA")

        if off_next == 0:
            break
        pos += off_next

    if img_im is None:
        raise ValueError("No img0000/img_jpg found in HG-3")
    meta = {"w": w, "h": h, "bpp": bpp, "x": x, "y": y, "tw": tw or w, "th": th or h}
    return img_im, meta


def save_rgb_jpeg(im: Image.Image, dst: Path, *, max_width: int = 1280, quality: int = 85) -> tuple[int, int]:
    """Composite alpha on dark background if needed, resize if > max_width, save RGB JPEG."""
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, (16, 16, 16))
        bg.paste(im, mask=im.split()[3])
        rgb = bg
    elif im.mode != "RGB":
        rgb = im.convert("RGB")
    else:
        rgb = im.copy()

    if rgb.width > max_width:
        new_h = max(1, round(rgb.height * (max_width / rgb.width)))
        resample = getattr(Image, "Resampling", Image).LANCZOS
        rgb = rgb.resize((max_width, new_h), resample)

    dst.parent.mkdir(parents=True, exist_ok=True)
    rgb.save(dst, format="JPEG", quality=quality, optimize=True)
    return rgb.size


def load_cover_asset(out_dir: Path, book_id: str, repo_root: Path) -> dict[str, Any]:
    """Load existing cover asset entry from manifest.json or cover.jpg."""
    manifest_path = out_dir / "manifest.json"
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover") or a.get("asset_id") == "cover":
                return dict(a)
    cover_path = out_dir / "cover.jpg"
    cw, ch = (600, 900)
    if cover_path.is_file():
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
    rel = cover_path.resolve().relative_to(repo_root.resolve()).as_posix()
    return {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": rel,
        "mime": "image/jpeg",
        "width": cw,
        "height": ch,
        "caption": f"{book_id} 封面",
        "is_cover": 1,
    }


def sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce prose hygiene and scene_sep placement rules."""
    cleaned: list[dict[str, Any]] = []
    for r in raw_recs:
        rec = dict(r)
        kind = rec.get("kind")
        if kind == "section" and rec.get("role") == "scene_sep":
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            cleaned.append(rec)
            continue
        if kind == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
            cleaned.append(rec)
            continue
        # Text / speech / narration
        txt = CTRL_RE.sub("", str(rec.get("text") or "")).strip()
        spk = CTRL_RE.sub("", str(rec.get("speaker") or "")).strip()
        if not txt:
            continue
        rec["text"] = txt
        rec["speaker"] = spk
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def replace_book_with_retry(book: dict[str, Any], db_path: Path) -> None:
    db = StoryGraphDB(db_path)
    for attempt in range(5):
        try:
            db.replace_book(
                book_id=book["book_id"],
                title=book["title"],
                engine=book["engine"],
                entry_node=book["entry_node"],
                config=book["config"],
                nodes=book["nodes"],
                edges=book["edges"],
                assets=book["assets"],
            )
            return
        except Exception as exc:
            if attempt < 4 and "locked" in str(exc).lower():
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
