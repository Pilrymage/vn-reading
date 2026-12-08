#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""minori "PAZ" archive reader (Musica engine).

Format reverse-engineered by asmodean's exef2paz (ImKota's mod is what GARbro's
ArcFormats/Musica/ArcPAZ.cs is ported from).  Everything below is validated
against the shipped archives of 天使の日曜日, eden* and Trinoline.

Container layout
----------------
    +0x00  u8[32]  opaque tag      (project id + zero pad: "eden_main",
                                    "trinoline_en_AA", "ef_fd_cn", ...)
    +0x20  u32     toc_len         (XORed with simple_key, like everything else)
    +0x24  ...     toc             Blowfish-ECB, toc_len bytes, 8-byte blocks
    header = 0x24 bytes; simple_key = (toc_len >> 24) & 0xFF

Table of contents (plaintext after Blowfish):
    u32 entry_count
    repeat:
        char[]  name              NUL-terminated Shift-JIS, always lowercase
        u64     offset            relative to the first part of the archive
        u32     original_length   decompressed size
        u32     length            on-disk (compressed) size
        u32     padded_length     Blowfish padded, multiple of 8
        u32     compressed        1 => raw zlib deflate

Entry data:
    read padded_length bytes at `offset`, spilling into <name>.pazA/.pazB/...
    XOR every byte with simple_key
    Blowfish-ECB decrypt with the archive's data key
    compressed  -> zlib raw-deflate decompress
    otherwise   -> take `length` bytes; if the title uses per-file-type "crud"
                   strings, run the asmodean PRGA keyed by
                   "<lower name> %08X " % length  + crud[type]

Keys are per title *and* per archive prefix ("scr", "st", "bg", ...).  Chinese
patches replace whole archive files but keep the Japanese prefix inside, so
`scr_cn.paz` is read with the parent title's "scr" key.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from engine_paz_tables import BF_P, BF_S, KEYS_BLOB

HDR_SIZE = 0x24


# --------------------------------------------------------------------- blowfish
class Blowfish:
    """Stock Blowfish, ECB, little-endian blocks (Jim Conger's C++ class).

    That is the implementation bundled with exef2paz, so its endianness and the
    "swap halves on encipher" quirk match minori's build.
    """

    def __init__(self, key: bytes):
        self.p = list(BF_P)
        self.s = [list(box) for box in BF_S]
        self._init_key(key)

    def _init_key(self, key: bytes):
        kb = max(len(key), 1)
        j = 0
        for i in range(18):
            w = (key[j % kb] << 24) | (key[(j + 1) % kb] << 16) | \
                (key[(j + 2) % kb] << 8) | key[(j + 3) % kb]
            self.p[i] ^= w
            j = (j + 4) % kb
        datal = datar = 0
        for i in range(0, 18, 2):
            datal, datar = self._encipher(datal, datar)
            self.p[i], self.p[i + 1] = datal, datar
        for box in self.s:
            for j in range(0, 256, 2):
                datal, datar = self._encipher(datal, datar)
                box[j], box[j + 1] = datal, datar

    def _f(self, x: int) -> int:
        s = self.s
        a = (s[0][(x >> 24) & 0xFF] + s[1][(x >> 16) & 0xFF]) & 0xFFFFFFFF
        return ((a ^ s[2][(x >> 8) & 0xFF]) + s[3][x & 0xFF]) & 0xFFFFFFFF

    def _encipher(self, xl: int, xr: int) -> tuple[int, int]:
        p, f = self.p, self._f
        xl ^= p[0]
        for n in range(1, 17, 2):
            xr ^= f(xl) ^ p[n]
            xl ^= f(xr) ^ p[n + 1]
        xr ^= p[17]
        return xr, xl

    def _decipher(self, xl: int, xr: int) -> tuple[int, int]:
        p, f = self.p, self._f
        xl ^= p[17]
        for n in range(16, 0, -2):
            xr ^= f(xl) ^ p[n]
            xl ^= f(xr) ^ p[n - 1]
        xr ^= p[0]
        return xr, xl

    def decrypt(self, data: bytes) -> bytes:
        n = len(data) - (len(data) % 8)
        out = bytearray(data)
        for off in range(0, n, 8):
            xl, xr = struct.unpack_from("<II", data, off)
            xl, xr = self._decipher(xl, xr)
            struct.pack_into("<II", out, off, xl, xr)
        return bytes(out)


# ------------------------------------------------------------ per-file PRGA crud
def unobfuscate3(filename: str, buff: bytearray, version: int) -> bytearray:
    """asmodean `unobfuscate3` -- RC4-ish keystream seeded from the file name."""
    scramble = list(range(256))
    fb = filename.encode("latin-1", "replace")
    flen = max(len(fb), 1)
    index = 0
    for i in range(256):
        index = (index + scramble[i] + fb[i % flen]) & 0xFF
        scramble[i], scramble[index] = scramble[index], scramble[i]

    i1 = i2 = 0
    if version >= 2:
        skip = ((zlib.crc32(fb) & 0xFFFFFFFF) >> 12) & 0xFF
        for _ in range(skip):
            i1 = (i1 + 1) & 0xFF
            i2 = (i2 + scramble[i1]) & 0xFF
            scramble[i1], scramble[i2] = scramble[i2], scramble[i1]

    for i in range(len(buff)):
        i1 = (i1 + 1) & 0xFF
        i2 = (i2 + scramble[i1]) & 0xFF
        scramble[i1], scramble[i2] = scramble[i2], scramble[i1]
        buff[i] ^= scramble[(scramble[i1] + scramble[i2]) & 0xFF]
    return buff


# -------------------------------------------------------------------------- keys
@dataclass(frozen=True)
class PazKey:
    name: str
    version: int
    index_key: bytes
    data_key: bytes
    crud: tuple[tuple[str, str], ...] = ()


def _k(s: str) -> bytes:
    return bytes.fromhex(s)


def load_keys() -> dict[str, dict[str, PazKey]]:
    """Parse KEYS_BLOB (compact transcription of exef2paz's GAME_INFO table)."""
    table: dict[str, dict[str, PazKey]] = {}
    cur = None
    for line in KEYS_BLOB.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        kind, _, rest = line.partition(":")
        rest = rest.strip()
        if kind == "title":
            cur = rest
            table[cur] = {}
        elif kind == "arc" and cur is not None:
            prefix, ver, ikey, dkey, crud = rest.split("|")
            prefix = prefix.strip()
            if not prefix:
                continue
            pairs = []
            for part in crud.split(","):
                part = part.strip()
                if part and "=" in part:
                    k, _, v = part.partition("=")
                    pairs.append((k.strip(), v.strip()))
            table[cur][prefix.lower()] = PazKey(
                name=prefix, version=int(ver),
                index_key=_k(ikey), data_key=_k(dkey), crud=tuple(pairs),
            )
    return table


# ----------------------------------------------------------------------- archive
@dataclass
class PazEntry:
    name: str
    offset: int
    original_length: int
    length: int
    padded_length: int
    compressed: bool

    @property
    def suffix(self) -> str:
        n = self.name.lower()
        return n[n.rfind("."):] if "." in n else ""

    @property
    def is_script(self) -> bool:
        return self.suffix in (".sc", ".scn", ".txt", ".csv", ".tsv")


class PazError(RuntimeError):
    pass


class PazArchive:
    def __init__(self, path: str | Path, key: PazKey):
        self.path = Path(path)
        self.key = key
        self.blob = self.path.read_bytes()
        self.parts: list[bytes] = []
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            p = Path(str(self.path) + ch)
            if not p.exists():
                break
            self.parts.append(p.read_bytes())
        self.entries: list[PazEntry] = []
        self._parse()

    def _read_at(self, offset: int, size: int) -> bytes:
        if offset + size <= len(self.blob):
            return self.blob[offset:offset + size]
        rel = offset - len(self.blob)
        for part in self.parts:
            if rel + size <= len(part):
                return part[rel:rel + size]
            rel -= len(part)
        raise PazError(f"offset {offset}+{size} outside every part")

    def _parse(self):
        if len(self.blob) < HDR_SIZE:
            raise PazError("shorter than the 36-byte PAZ header")
        simple_key = self.blob[0x23]
        hdr = bytearray(b ^ simple_key for b in self.blob[:HDR_SIZE])
        toc_len = struct.unpack_from("<I", hdr, 0x20)[0]
        max_off = len(self.blob) + sum(len(p) for p in self.parts)
        if toc_len == 0 or 0x24 + toc_len > max_off:
            raise PazError(f"toc_len {toc_len} implausible (archive {max_off} B)")
        self.simple_key = simple_key
        self.toc_len = toc_len

        toc = bytearray(b ^ simple_key for b in self._read_at(HDR_SIZE, toc_len))
        # the TOC is keyed with `index_key`; `data_key` is for the entries
        toc = Blowfish(self.key.index_key).decrypt(bytes(toc))

        count = struct.unpack_from("<I", toc, 0)[0]
        if not 0 < count < 0x20000:
            raise PazError(f"entry_count {count} implausible -- wrong index key")
        pos = 4
        entries = []
        for _ in range(count):
            end = toc.index(0, pos)
            name = toc[pos:end].decode("cp932", "replace")
            pos = end + 1
            off, orig, ln, padded, comp = struct.unpack_from("<QIIII", toc, pos)
            pos += 24
            if off + padded > max_off:
                raise PazError(f"entry {name!r} at {off}+{padded} outside archive")
            entries.append(PazEntry(name, off, orig, ln, padded, bool(comp)))
        self.entries = entries

    def read(self, e: PazEntry) -> bytes:
        sk = self.simple_key
        data = bytearray(b ^ sk for b in self._read_at(e.offset, e.padded_length))
        data = bytearray(Blowfish(self.key.data_key).decrypt(bytes(data)))
        if e.compressed:
            try:
                return zlib.decompress(bytes(data), -15)[:e.original_length]
            except zlib.error as exc:
                raise PazError(f"{e.name}: raw deflate failed ({exc})") from exc
        buff = bytearray(data[:e.length])
        crud = self._crud_for(e.name)
        if crud:
            seed = f"{e.name.lower()} {e.length:08X} {crud}"
            buff = unobfuscate3(seed, buff, self.key.version)
        return bytes(buff[:e.original_length])

    def _crud_for(self, name: str) -> str:
        if not self.key.crud:
            return ""
        low = name.lower()
        ext = low[low.rfind("."):] if "." in low else ""
        table = dict(self.key.crud)
        if ext == ".png":
            return table.get("png", "")
        if ext == ".ogg":
            return table.get("ogg", "")
        if ext == ".sc":
            return table.get("sc", "")
        if ext in (".avi", ".mpg", ".mpeg"):
            return table.get("avi", "")
        return ""

    def __len__(self) -> int:
        return len(self.entries)


# ------------------------------------------------------------------- key lookup
def guess_prefixes(stem: str) -> list[str]:
    """`scr_cn` -> ['scr_cn', 'scr']; `st_sca` -> ['st_sca', 'st_sc', 'st_sc']."""
    low = stem.lower()
    out = [low]
    cur = low
    while True:
        if "_" in cur:
            cur = cur.rsplit("_", 1)[0]
        elif len(cur) > 2 and cur[-1].isalpha():
            cur = cur[:-1]
        else:
            break
        if cur and cur not in out:
            out.append(cur)
        if len(cur) <= 2:
            break
    return out


def open_paz(path: str | Path, title: str, keys=None) -> PazArchive:
    """Open `path` with `title`'s key set, matching the archive prefix.

    Every attempt is recorded so a wrong guess surfaces as evidence instead of a
    bare exception.
    """
    keys = keys or load_keys()
    if title not in keys:
        raise PazError(f"unknown title {title!r}; have {sorted(keys)}")
    stem = Path(path).name.split(".")[0]
    tried = []
    for prefix in guess_prefixes(stem):
        key = keys[title].get(prefix)
        if key is None:
            tried.append(f"{prefix}(no key)")
            continue
        try:
            return PazArchive(path, key)
        except PazError as exc:
            tried.append(f"{prefix}({exc})")
    raise PazError(f"{Path(path).name}: no usable key -- " + "; ".join(tried))


def guess_title(path: str | Path, keys=None) -> str:
    """Pick the title whose keys actually open the archive (try-by-decrypt)."""
    keys = keys or load_keys()
    stem = Path(path).name.split(".")[0].lower()
    order = []
    for t in keys:
        tl = t.lower()
        if "trinoline" in stem and "trinoline" in tl:
            order.append(t)
        elif stem.startswith(("scr", "st", "bg", "sys", "mov", "se", "voice", "pm")):
            order.extend(keys)
            break
    seen = []
    for t in order or list(keys):
        if t in seen:
            continue
        seen.append(t)
        try:
            open_paz(path, t, keys)
        except PazError:
            continue
        return t
    raise PazError(f"{Path(path).name}: no title in the key table opens it")


if __name__ == "__main__":
    import sys

    table = load_keys()
    print("titles:", *table, sep="\n  ")
    for arg in sys.argv[1:]:
        try:
            title = guess_title(arg, table)
            arc = open_paz(arg, title, table)
        except PazError as exc:
            print(f"!! {exc}")
            continue
        print(f"\n{arg}  title={title!r}  {len(arc)} entries  "
              f"key={arc.key.name} v{arc.key.version}")
        for e in arc.entries[:40]:
            print(f"   {e.name:34s} {e.original_length:>9d} comp={int(e.compressed)}")
