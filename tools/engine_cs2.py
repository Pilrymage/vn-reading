#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Decrypt CatSystem2 `.int` (KIF) archives and pull out `.cst` scenes.

Algorithm transcribed from the TriggersTools.CatSystem2 wiki
(KIF-Archive / V_CODEs / Mersenne-Twister), which documents every step.

    "KIF\\0" + u32 entry_count
    entry: byte[64] obfuscated name + u32 offset + u32 length

Decryption pipeline
-------------------
1. KEY_CODE  XOR 0xCD  -> Blowfish key; decrypt V_CODE / V_CODE2 to get
   `DEV-XXXXXXXX` strings.
2. TocSeed = crc32_variant(V_CODE2). It seeds the *name* unobfuscator.
3. A `__key__.dat` entry means encrypted. Its **length field is a seed**;
   `GenRand(seed)` (one MT19937 draw) is the Blowfish FileKey.
4. For every other entry: `UnobfuscateFileName(raw, TocSeed + i)`, then
   `offset += i` **before** Blowfish-decrypting the 8-byte (offset, length).
5. Entry *data* is Blowfish-decrypted only on the first `len & ~7` bytes.

Scene files are `.cst`:
    "CatScene" + u32 compressed_len + u32 original_len + zlib payload
"""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

NAME_LEN = 64
ENTRY = NAME_LEN + 8

# --- MT19937 (CatSystem2's 1999/10/29 variant) -------------------------------
N, M = 624, 397
MATRIX_A = 0x9908B0DF
UPPER_MASK = 0x80000000
LOWER_MASK = 0x7FFFFFFF


class MT19937:
    def __init__(self, seed: int) -> None:
        self.mt = [0] * N
        self.mt[0] = seed & 0xFFFFFFFF
        for i in range(1, N):
            self.mt[i] = (
                1812433253 * (self.mt[i - 1] ^ (self.mt[i - 1] >> 30)) + i
            ) & 0xFFFFFFFF
        self.idx = N

    def _gen(self) -> None:
        for i in range(N):
            y = (self.mt[i] & UPPER_MASK) | (self.mt[(i + 1) % N] & LOWER_MASK)
            self.mt[i] = self.mt[(i + M) % N] ^ (y >> 1)
            if y & 1:
                self.mt[i] ^= MATRIX_A

    def gen_rand(self) -> int:
        """One draw, as CatSystem2's `MersenneTwister.GenRand(seed)`."""
        if self.idx >= N:
            self._gen()
            self.idx = 0
        y = self.mt[self.idx]
        self.idx += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return y & 0xFFFFFFFF


def gen_rand(seed: int) -> int:
    return MT19937(seed).gen_rand()


# --- V_CODE handling --------------------------------------------------------
def key_from_key_code(key_code: bytes) -> bytes:
    """KEY_CODE XOR 0xCD yields the Blowfish key (often ASCII like 'Frontwing')."""
    return bytes(b ^ 0xCD for b in key_code)


def decrypt_v_code(vcode: bytes, key_code: bytes) -> bytes:
    from Crypto.Cipher import Blowfish

    buf = bytearray(vcode)
    while len(buf) % 8:
        buf.append(0)
    cipher = Blowfish.new(key_from_key_code(key_code), Blowfish.MODE_ECB)
    out = cipher.decrypt(bytes(buf))
    nul = out.find(b"\x00")
    return out if nul < 0 else out[:nul]


def generate_toc_seed(vcode2: bytes) -> int:
    """Modified CRC-32 that converts V_CODE2 into the name-scramble seed."""
    magic = 0x04C11DB7
    seed = 0xFFFFFFFF
    for byte in vcode2:
        seed ^= byte << 24
        for _ in range(8):
            if seed & 0x80000000:
                seed = (seed * 2) & 0xFFFFFFFF
                seed ^= magic
            else:
                seed = (seed * 2) & 0xFFFFFFFF
        seed = (~seed) & 0xFFFFFFFF
    return seed


FWD = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
REV = b"zyxwvutsrqponmlkjihgfedcbaZYXWVUTSRQPONMLKJIHGFEDCBA"


def unobfuscate_name(raw: bytes, seed: int) -> bytes:
    """Rotate alphabetic bytes to undo CatSystem2's name scrambling."""
    key = gen_rand(seed & 0xFFFFFFFF)
    shift = ((key >> 24) + (key >> 16) + (key >> 8) + key) & 0xFF
    out = bytearray(raw)
    length = 52
    for i in range(len(out)):
        c = out[i]
        if not (0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A):
            shift += 1
            continue
        # find how far ahead `c` sits in the reversed alphabet
        idx = 0
        while idx < length and REV[(shift + idx) % length] != c:
            idx += 1
        if idx < length:
            out[i] = FWD[idx]
        shift += 1
    return bytes(out)


def read_index(path: Path) -> list[dict]:
    raw = path.read_bytes()
    if raw[:4] != b"KIF\x00":
        raise ValueError("not a KIF archive")
    count = struct.unpack_from("<I", raw, 4)[0]
    if count == 0 or count > 500_000:
        raise ValueError(f"implausible entry count {count}")
    out = []
    for i in range(count):
        off = 8 + i * ENTRY
        if off + ENTRY > len(raw):
            break
        name = raw[off : off + NAME_LEN]
        a, b = struct.unpack_from("<II", raw, off + NAME_LEN)
        out.append({"index": i, "name_raw": name, "offset": a, "length": b})
    return out


def decrypt_entries(entries: list[dict], vcode2: bytes) -> tuple[list[dict], bytes | None]:
    """Apply the documented KIF decryption in place; return (entries, filekey)."""
    from Crypto.Cipher import Blowfish

    toc = generate_toc_seed(vcode2)
    key_index = -1
    filekey = None
    for i, e in enumerate(entries):
        if e["name_raw"].split(b"\x00", 1)[0] == b"__key__.dat":
            key_index = i
            filekey = gen_rand(e["length"])
            break
    for e in entries:
        raw_name = e["name_raw"].split(b"\x00", 1)[0]
        if raw_name == b"__key__.dat":
            e["name"] = "__key__.dat"
            continue
        e["name"] = unobfuscate_name(e["name_raw"], (toc + e["index"]) & 0xFFFFFFFF).split(
            b"\x00", 1
        )[0].decode("cp932", "replace")
    if key_index < 0 or filekey is None:
        return entries, None

    cipher = Blowfish.new(struct.pack("<I", filekey), Blowfish.MODE_ECB)
    for e in entries:
        if e["index"] == key_index:
            continue
        blob = struct.pack("<II", (e["offset"] + e["index"]) & 0xFFFFFFFF, e["length"])
        dec = cipher.decrypt(blob)
        e["offset"], e["length"] = struct.unpack_from("<II", dec, 0)
    return entries, struct.pack("<I", filekey)


def decrypt_entry_data(data: bytes, filekey: bytes) -> bytes:
    """Only the first len & ~7 bytes are encrypted."""
    from Crypto.Cipher import Blowfish

    n = len(data) & ~7
    if n == 0:
        return data
    cipher = Blowfish.new(filekey, Blowfish.MODE_ECB)
    return cipher.decrypt(data[:n]) + data[n:]


def decode_cst(data: bytes) -> list[dict]:
    """Read a CatScene payload.

    Layout after the `CatScene` header + zlib:
        u32 total, u32 version, u32 count, u32 string_table_offset
        u32[count]  offsets into the string table
        ... rows: 0x01 + type + text + 0x00
    Type 0x20 is dialogue, 0x21 a speaker name; the rest is engine command.
    """
    if not data.startswith(b"CatScene"):
        return []
    clen, olen = struct.unpack_from("<II", data, 8)
    body = data[16 : 16 + (clen or olen)]
    if clen:
        try:
            body = zlib.decompress(body)
        except zlib.error:
            return []
    if len(body) < 16:
        return []
    _total, _ver, count, str_off = struct.unpack_from("<IIII", body, 0)
    if not (0 < count < 100_000 and 16 + count * 4 <= len(body)):
        return []
    offsets = struct.unpack_from(f"<{count}I", body, 16)
    out: list[dict] = []
    speaker = ""
    for off in offsets:
        pos = str_off + off
        if pos + 2 > len(body) or body[pos] != 0x01:
            continue
        kind = body[pos + 1]
        end = body.find(b"\x00", pos + 2)
        if end < 0:
            continue
        try:
            text = body[pos + 2 : end].decode("cp932").strip()
        except UnicodeDecodeError:
            text = body[pos + 2 : end].decode("cp932", "replace").strip()
        if not text:
            continue
        if kind == 0x21:
            speaker = text
            continue
        if kind == 0x20:
            out.append(
                {
                    "kind": "speech" if speaker else "narration",
                    "speaker": speaker,
                    "text": text,
                }
            )
            speaker = ""
    return out


def extract(path: Path, vcode2: bytes, key_code: bytes) -> dict:
    entries = read_index(path)
    entries, filekey = decrypt_entries(entries, vcode2)
    records: list[dict] = []
    names: list[str] = []
    for e in entries:
        name = e.get("name", "")
        names.append(name)
        if not name.lower().endswith(".cst"):
            continue
        try:
            with path.open("rb") as fh:
                fh.seek(e["offset"])
                blob = fh.read(e["length"])
        except OSError:
            continue
        if filekey:
            blob = decrypt_entry_data(blob, filekey)
        records.extend(decode_cst(blob))
    return {
        "archive": str(path),
        "entries": len(entries),
        "encrypted": filekey is not None,
        "cst": sum(1 for n in names if n.lower().endswith(".cst")),
        "names": names[:8],
        "records": records,
    }


if __name__ == "__main__":
    import sys

    from cs2_resources import iter_resources

    for arg in sys.argv[1:]:
        p = Path(arg)
        exe = p.parent / (p.stem.split(".")[0] + ".exe")
        codes = {}
        for cand in exe.parent.rglob("*.exe"):
            try:
                for r in iter_resources(cand.read_bytes()):
                    if r["type_name"] in ("KEY_CODE", "V_CODE", "V_CODE2"):
                        codes.setdefault(r["type_name"], r["data"])
            except OSError:
                continue
        if not {"KEY_CODE", "V_CODE2"} <= set(codes):
            print(f"{p.name}: 缺 V_CODE 资源")
            continue
        info = extract(p, codes["V_CODE2"], codes["KEY_CODE"])
        print(f"{p.name}: {info['entries']} 条目 cst={info['cst']} name={info['names'][:3]}")
        if info["records"]:
            print(f"   对白 {len(info['records'])} 段 {[r['text'][:30] for r in info['records'][:2]]}")
