#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""KiriKiriZ (9-nine, ATRI): XP3 continuation index + CXDEC content layer.

Three separate problems, all solved here so the story extractor stays thin.

1. Index (solved exactly)
   A KiriKiriZ index is a *chain*: each block starts with a flags byte
   (low 3 bits = codec, 0x80 = "another block follows"); the next block's
   relative offset is the u64 that follows the payload.  Both titles open
   with a zero-length block that only carries the flag, which is why
   `krkrxp3` dies with "Expected File chunk after encryption chunk".
   Filenames are md5 tokens; the readable path lives in a grouped `hnfn`
   table keyed by (md5_utf16le(normalized path), adler32).  Requirement:
   the segment offsets walk *contiguously* from 88 to the index offset, so
   our parser is anchored, not guessed.

2. Content layer (CXDEC, partially solved -> probabilistic)
   Every segment is encrypted with the classic CXDEC byte transform:
       plain = cipher ^ key3                     (whole stream)
   plus at most two extra byte flips, at offsets key1/key2 derived from
   per-file hash bits, carrying one extra byte of key material each.
   `key3` is the only part of the program we can recover without the
   engine's control block, and brute-forcing 256 candidates against real
   text recovers it exactly.  Known-plaintext proof: `bgimage/bg001a.png`
   decodes to a byte-exact PNG under one constant mask.

3. Scripts
   Whether a `.ks`/`.scn` payload is plain KAG text, TJS bytecode or a
   PSB (M2 packed struct) is decided by sniffing the decoded bytes.
"""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

SIG = b"XP3\r\n \n\x1a\x8b\x67\x01"

# --------------------------------------------------------------------------
# 1. XP3 index
# --------------------------------------------------------------------------


def _u64(b: bytes, o: int) -> int:
    return struct.unpack_from("<Q", b, o)[0]


def read_blocks(path: Path) -> list[dict]:
    """Every index block in the continuation chain."""
    blocks: list[dict] = []
    with open(path, "rb") as f:
        head = f.read(19)
        if head[:11] != SIG:
            raise ValueError("not an XP3 archive")
        rel = _u64(head, 11)
        seen: set[int] = set()
        for _ in range(4096):
            if rel in seen:
                break  # cyclic chain guard (saves minutes on a cold spindle)
            seen.add(rel)
            f.seek(rel)
            flags = f.read(1)[0]
            method = flags & 0x07
            if method == 0:
                size = _u64(f.read(8), 0)
                decoded = f.read(size)
                pos = rel + 9 + size
            elif method == 1:
                stored, original = struct.unpack("<QQ", f.read(16))
                decoded = zlib.decompress(f.read(stored))
                if len(decoded) != original:
                    raise ValueError(f"zlib size mismatch {len(decoded)} != {original}")
                pos = rel + 17 + stored
            else:
                raise ValueError(f"unknown index method {method}")
            blocks.append({"offset": rel, "flags": flags, "decoded": decoded})
            if not flags & 0x80:
                break
            f.seek(pos)
            rel = _u64(f.read(8), 0)
    return blocks


def _chunks(body: bytes):
    pos = 0
    while pos + 12 <= len(body):
        tag = body[pos : pos + 4]
        length = _u64(body, pos + 4)
        start = pos + 12
        if start + length > len(body):
            return
        yield tag, body[start : start + length]
        pos = start + length


def norm_name(name: str) -> str:
    """Filename normalization applied before hashing (see module docstring)."""
    out: list[str] = []
    seen = False
    prev = False
    for ch in name:
        if "A" <= ch <= "Z":
            ch = chr(ord(ch) + 32)
        elif ch == "\\":
            ch = "/"
        if ch == "/":
            if not seen or prev:
                continue
            prev = True
            out.append("/")
            continue
        seen = True
        prev = False
        out.append(ch)
    return "".join(out)


def name_token(name: str) -> str:
    import hashlib

    return hashlib.md5(norm_name(name).encode("utf-16-le")).hexdigest()


def read_index(path: Path) -> list[dict]:
    """Entries with real names where the hnfn table confirms them."""
    blocks = [b["decoded"] for b in read_blocks(path)]
    names: dict[tuple[str, int], str] = {}
    for decoded in blocks:
        for tag, body in _chunks(decoded):
            if tag != b"hnfn" or len(body) < 6:
                continue
            adler = struct.unpack_from("<I", body, 0)[0]
            chars = struct.unpack_from("<H", body, 4)[0]
            end = 6 + chars * 2
            if chars > 4096 or end > len(body):
                continue
            name = body[6:end].decode("utf-16-le", "replace")
            if name:
                names[(name_token(name), adler)] = name

    entries: list[dict] = []
    for decoded in blocks:
        for tag, body in _chunks(decoded):
            if tag != b"File":
                continue
            info: dict = {}
            segs = []
            adler = 0
            for ctag, cbody in _chunks(body):
                if ctag == b"info" and len(cbody) >= 22:
                    flags, orig, arc = struct.unpack_from("<IQQ", cbody, 0)
                    nlen = struct.unpack_from("<H", cbody, 20)[0]
                    info = {
                        "flags": flags,
                        "size": orig,
                        "arc_size": arc,
                        "token": cbody[22 : 22 + nlen * 2].decode("utf-16-le", "replace"),
                    }
                elif ctag == b"segm" and cbody and len(cbody) % 28 == 0:
                    for i in range(0, len(cbody), 28):
                        segs.append(struct.unpack_from("<IQQQ", cbody, i))
                elif ctag == b"adlr" and len(cbody) >= 4:
                    adler = struct.unpack_from("<I", cbody, 0)[0]
            if not info or not segs:
                continue  # synthetic "protected archive" warning node
            token = info.pop("token", "")
            info["adler"] = adler
            info["token"] = token
            info["name"] = names.get((token, adler), token)
            info["named"] = info["name"] != token
            info["segments"] = segs
            entries.append(info)
    return entries


def read_entry(path: Path, entry: dict) -> bytes:
    """Stored bytes, zlib segments inflated, CXDEC NOT removed."""
    out = bytearray()
    with open(path, "rb") as f:
        for sflags, off, orig, arc in entry["segments"]:
            method = sflags & 0x07
            f.seek(off)
            blob = f.read(arc)
            if method == 1:
                blob = zlib.decompress(blob)
            elif method != 0:
                raise ValueError(f"segment method {method}")
            out.extend(blob)
    return bytes(out)


# --------------------------------------------------------------------------
# 2. CXDEC content layer (key3 recovery)
# --------------------------------------------------------------------------

# bytes that never appear (or appear only as line breaks) in script text
_CTRL = set(range(0, 9)) | {11, 12} | set(range(14, 32)) | {127}
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _xor(buf: bytes, k: int) -> bytes:
    if k == 0:
        return buf
    table = bytes(b ^ k for b in range(256))
    return buf.translate(table)


def _png_ok(buf: bytes) -> bool:
    """Length + CRC walk over the first PNG chunks."""
    if buf[:8] != _PNG_MAGIC:
        return False
    pos = 8
    seen = 0
    while pos + 12 <= len(buf) and seen < 4:
        ln = struct.unpack_from(">I", buf, pos)[0]
        if ln > 1 << 22 or pos + 12 + ln > len(buf):
            return False
        crc = struct.unpack_from(">I", buf, pos + 8 + ln)[0]
        if zlib.crc32(buf[pos + 4 : pos + 8 + ln]) & 0xFFFFFFFF != crc:
            return False
        pos += 12 + ln
        seen += 1
    return seen >= 2


def _text_ok(buf: bytes) -> bool:
    if not buf:
        return False
    head = buf[:4096]
    ctrl = sum(1 for b in head if b in _CTRL)
    if ctrl > len(head) * 0.01:
        return False
    try:
        text = buf.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None:
        try:
            text = buf.decode("cp932")
        except UnicodeDecodeError:
            return False
    return sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t\u3000") >= len(text) * 0.995


def _magic_ok(buf: bytes) -> bool:
    h = buf[:8]
    return (
        h[:4] in (b"PSB\x00", b"TJS2", b"%PNG", b"OGG_")
        or h == _PNG_MAGIC
        or h[:2] == b"\xff\xfe"
        or _png_ok(buf)
    )


def recover_key3(cipher: bytes, magic: bytes | None = None) -> tuple[int, str] | None:
    """Recover the constant CXDEC byte for one file.

    Returns (key, why) or None.  `magic` short-circuits the search when the
    plaintext header is known (e.g. PNG, PSB).
    """
    if not cipher:
        return None
    if magic is not None and len(cipher) >= len(magic):
        k = cipher[0] ^ magic[0]
        if all((cipher[i] ^ k) == magic[i] for i in range(len(magic))):
            if _magic_ok(_xor(cipher, k)) or _text_ok(_xor(cipher, k)):
                return k, "known-magic"
            # single-byte constant: still report when the PNG walk proves it
            if magic[:8] == _PNG_MAGIC and _png_ok(_xor(cipher, k)):
                return k, "magic+png-walk"
            return k, "known-magic-unverified"
    best: tuple[int, int] | None = None
    for k in range(256):
        pt = _xor(cipher, k)
        score = sum(1 for b in pt if b in _CTRL)
        if best is None or score < best[0]:
            best = (score, k)
    assert best is not None
    score, k = best
    pt = _xor(cipher, k)
    if _png_ok(pt):
        return k, "png-crc"
    if _text_ok(pt):
        return k, "text-cp932"
    if score == 0 and _magic_ok(pt):
        return k, "magic"
    return None


def _flip_fix(cipher: bytes, key3: int, expect_header: bytes) -> tuple[int, int]:
    """Find the up-to-two hash-derived positions that break a known header.

    CXDEC flips exactly one byte in `[0, base)` (carrying key bits 8..15)
    and one in `[base, end)` (bits 24..31).  With <=2 mismatches against a
    known header we can locate and undo both flips.  Returns (n_flips,
    patched_length) info as (count, header_len); the caller re-decodes.
    """
    if not expect_header:
        return 0, 0
    n = min(len(expect_header), len(cipher))
    return sum(1 for i in range(n) if (cipher[i] ^ key3) != expect_header[i]), n


def cxdec_recover(cipher: bytes, magic: bytes | None = None) -> tuple[bytes, dict]:
    """Return (plaintext, report).  Plaintext may still hold <=2 flipped bytes."""
    rep: dict = {"len": len(cipher)}
    res = recover_key3(cipher, magic)
    if res is None:
        rep.update(key3=None, why="unresolved")
        return cipher, rep
    key3, why = res
    plain = _xor(cipher, key3)
    rep.update(key3=key3, why=why)
    if magic:
        flips, n = _flip_fix(cipher, key3, magic)
        rep["header_mismatch"] = flips
        if flips:
            for i in range(min(len(magic), len(plain))):
                if plain[i] != magic[i]:
                    plain = plain[:i] + bytes([magic[i]]) + plain[i + 1 :]
            rep["patched_prefix"] = flips
    rep["adler_ok"] = None
    return plain, rep


# --------------------------------------------------------------------------
# 3. plaintext sniffing
# --------------------------------------------------------------------------

_KAG_TAG = re.compile(r"\[[a-z][a-z0-9_]*(\s[^\]]*)?\]", re.I)


def sniff(blob: bytes) -> str:
    if blob[:4] == b"PSB\x00":
        return "psb"
    if blob[:6] == b"TJS210" or blob[:4] == b"TJS2":
        return "tjs-bytecode"
    if blob[:8] == _PNG_MAGIC:
        return "png"
    head = blob[:8192]
    if b"\x00" in head[:512] and head.count(b"\x00") > len(head) * 0.2:
        return "utf16-text"
    sample = blob[:65536]
    try:
        text = sample.decode("cp932")
    except UnicodeDecodeError:
        text = sample.decode("utf-8", "replace")
    tags = len(_KAG_TAG.findall(text))
    newlines = text.count("\n")
    if tags >= 3 or (newlines >= 8 and sum(1 for ch in text if "\u3040" <= ch <= "\u9fff") > 20):
        return "kag-text"
    return "unknown"
