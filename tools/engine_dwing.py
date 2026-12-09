#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""dwing external translation dictionary reader & decryptor (`*.bin`).

Observed across `AI5CHS.DLL` (014-YU-NO) and `lbex_sc.dll` (078-Little Busters! EX):
  * File layout (sorted by little-endian 32-bit words of `fold`, no file header):
      [16B fold] [4B plain_len (u32 LE)] [((plain_len + 3) & ~3)B AES-128-CFB ciphertext]
  * Hash (`dwing` SHA-256 omits the final 32-bit word byte-swap):
      h = sha256_le(jp_bytes)   # 8 x u32 little-endian words of standard SHA-256 state
      fold = h[:16] ^ h[16:]
      AES-128-CFB: Key = h[16:], IV = h[:16], segment_size = 128 (fallback 8)
  * Context-disambiguated lookup:
      dwing first queries `jp_bytes + b"//" + hex_upper(tail_32_bytes)` (32 bytes
      following the source string in the script buffer, NUL-padded if shorter),
      and falls back to bare `jp_bytes`.
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path
from typing import Iterable

from Crypto.Cipher import AES


def sha256_le(data: bytes) -> bytes:
    """SHA-256 with each 32-bit digest word stored little-endian (dwing variant)."""
    h = hashlib.sha256(data).digest()
    return b"".join(h[i : i + 4][::-1] for i in range(0, 32, 4))


def fold_digest(digest: bytes) -> bytes:
    """XOR the first 16 bytes and last 16 bytes of a 32-byte digest."""
    return bytes(a ^ b for a, b in zip(digest[:16], digest[16:]))


def _looks_clean(text: str) -> bool:
    if not text or "\ufffd" in text:
        return False
    # Reject strings flooded with C0 control characters (other than \r, \n, \t)
    ctrl = sum(1 for c in text if ord(c) < 0x20 and c not in "\r\n\t")
    return ctrl == 0


def _decrypt_aes_cfb(key: bytes, iv: bytes, ct: bytes, plain_len: int, segment_size: int) -> bytes:
    return AES.new(key, AES.MODE_CFB, iv=iv, segment_size=segment_size).decrypt(ct)[:plain_len]


class DwingDict:
    """In-memory index of a `dwing` encrypted translation dictionary (`*.bin`)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.entries: dict[bytes, list[tuple[int, bytes]]] = {}
        self.total_entries = 0
        self._load()

    def _load(self) -> None:
        data = self.path.read_bytes()
        pos = 0
        size = len(data)
        entries = self.entries
        count = 0
        while pos + 20 <= size:
            fold = data[pos : pos + 16]
            plain_len = struct.unpack_from("<I", data, pos + 16)[0]
            ct_len = (plain_len + 3) & ~3
            end = pos + 20 + ct_len
            if end > size:
                raise ValueError(f"{self.path}: truncated entry at offset {pos} (plain_len={plain_len})")
            ct = data[pos + 20 : end]
            entries.setdefault(fold, []).append((plain_len, ct))
            pos = end
            count += 1
        if pos != size:
            raise ValueError(f"{self.path}: trailing {size - pos} bytes after {count} entries")
        self.total_entries = count

    def decrypt_candidates(
        self,
        digest: bytes,
        fold: bytes,
        encoding: str = "utf-8",
        segment_sizes: Iterable[int] = (128, 8),
    ) -> str | None:
        bucket = self.entries.get(fold)
        if not bucket:
            return None
        iv = digest[:16]
        key = digest[16:]
        for seg in segment_sizes:
            for plain_len, ct in bucket:
                if plain_len == 0:
                    return ""
                pt = _decrypt_aes_cfb(key, iv, ct, plain_len, seg)
                try:
                    text = pt.decode(encoding)
                except UnicodeDecodeError:
                    continue
                if _looks_clean(text):
                    return text
        return None

    def try_decrypt(
        self,
        jp_bytes: bytes,
        encoding: str = "utf-8",
        sha256_mode: str = "le",
        segment_sizes: Iterable[int] = (128, 8),
    ) -> str | None:
        """Look up `jp_bytes` and decrypt on hit; returns None on miss."""
        digest = sha256_le(jp_bytes) if sha256_mode == "le" else hashlib.sha256(jp_bytes).digest()
        fold = fold_digest(digest)
        return self.decrypt_candidates(digest, fold, encoding=encoding, segment_sizes=segment_sizes)

    def try_decrypt_with_tail(
        self,
        jp_bytes: bytes,
        tail: bytes | None = None,
        encoding: str = "utf-8",
        sha256_mode: str = "le",
        segment_sizes: Iterable[int] = (128, 8),
    ) -> tuple[str | None, str]:
        """Try `jp_bytes + //<64-hex-tail>` first, then bare `jp_bytes`.

        Returns `(decrypted_text_or_None, match_mode)` where `match_mode` is
        `"ctx"`, `"plain"`, or `"miss"`.
        """
        if tail is not None:
            tail32 = tail[:32].ljust(32, b"\x00")
            ctx_bytes = jp_bytes + b"//" + tail32.hex().upper().encode("ascii")
            got = self.try_decrypt(ctx_bytes, encoding=encoding, sha256_mode=sha256_mode, segment_sizes=segment_sizes)
            if got is not None:
                return got, "ctx"
        got = self.try_decrypt(jp_bytes, encoding=encoding, sha256_mode=sha256_mode, segment_sizes=segment_sizes)
        if got is not None:
            return got, "plain"
        return None, "miss"
