#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ef_fd PAZ: recover the index key from the unpacked image.

Established facts (`data/engine_trials/ef_iwai.json`, item [1]):

    header 0x24 = tag[32] + u32 toc_len; the whole file is XORed with
    simple_key = (raw_u32@0x20 >> 24) & 0xFF, i.e. 0xAA for ef_fd
    after that XOR the tag is "ef_fd" and toc_len = 0x198 (408)
    TOC lives at 0x24..0x1BC and is Blowfish-ECB'd with the 32-byte index_key

`ef_fd_cn.exe` is wrapped in minori's `Amano` LZMA shell.  `xp3brute pe-unpack`
only knows SteamStub, so `tools/engine_amano_unpack.py` emulates the stub with
unicorn and dumps the image; this tool then works on that plaintext image.

usage:  python tools/engine_paz_ef2.py toc
        python tools/engine_paz_ef2.py verify <keyhex32>
        python tools/engine_paz_ef2.py keyscan <image.bin> [--shift]
        python tools/engine_paz_ef2.py blobs <image.bin>
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402
from engine_paz_tables import KEYS_BLOB  # noqa: E402

ROOT = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two")
OUT = HERE.parent / "out" / "085_ef"


def paz_dir() -> Path:
    for p in ROOT.iterdir():
        if p.is_dir() and (p / "scr_sc.paz").exists():
            return p
    raise FileNotFoundError("scr_sc.paz not found")


def parse_paz(path: Path) -> tuple[str, bytes, bytes]:
    """Return (tag, toc, header) after undoing the simple_key XOR."""
    raw = path.read_bytes()[:0x1BC]
    simple_key = (struct.unpack_from("<I", raw, 0x20)[0] >> 24) & 0xFF
    dec = bytes(b ^ simple_key for b in raw)
    tag = dec[:32].split(b"\0")[0].decode("latin1")
    toc_len = struct.unpack_from("<I", dec, 0x20)[0]
    return tag, dec[0x24:0x24 + toc_len], dec[:0x24]


def toc_cmd() -> int:
    d = paz_dir()
    for name in ("scr_sc.paz", "bgm.paz", "se.paz", "st_sc.paz", "sys_sc.paz"):
        p = d / name
        if not p.exists():
            continue
        tag, toc, hdr = parse_paz(p)
        print("%-12s %10d tag=%-8r toc_len=%d simple_key=0x%02x"
              % (name, p.stat().st_size, tag, len(toc),
                 (struct.unpack_from("<I", hdr, 0x20)[0] >> 24)))
        if name == "scr_sc.paz":
            (OUT / "toc.bin").write_bytes(toc)
            print("  wrote", OUT / "toc.bin", len(toc))
    return 0


def plausible(pt: bytes) -> str | None:
    if len(pt) < 9:
        return None
    n = struct.unpack_from("<I", pt, 0)[0]
    if not 1 <= n <= 0x8000:
        return None
    name = pt[4:4 + 64].split(b"\0")[0]
    if len(name) < 5:
        return None
    if not all(0x21 <= c <= 0x7E for c in name):
        return None
    if not re.fullmatch(rb"[A-Za-z0-9_.\- ]+", name):
        return None
    return name.decode("latin1")


def verify(key: bytes) -> tuple[str | None, bytes]:
    _tag, toc, _h = parse_paz(paz_dir() / "scr_sc.paz")
    bf = Blowfish(key)
    pt = b""
    for o in range(0, len(toc) - 7, 8):
        pt += bf.decrypt(toc[o:o + 8])
    return plausible(pt), pt


def variants(win: bytes) -> list[tuple[str, bytes]]:
    out = [("raw", win)]
    out.append(("rev", win[::-1]))
    out.append(("u32rev", b"".join(win[i:i + 4][::-1] for i in range(0, 32, 4))))
    out.append(("dec1", bytes((b - 1) & 0xFF for b in win)))
    return out


def keyscan(path: Path) -> int:
    """Candidate 32-byte windows: raw / reversed / u32-reversed / each byte -1.

    The `dec1` variant undoes the binary's own string obfuscation: every ASCII
    literal in the image is stored shifted by +1 (`SfbeGjmf` = `ReadFile`), so a
    32-byte ASCII key would be stored shifted as well.
    """
    data = path.read_bytes()
    found = 0
    for off in range(0, len(data) - 32):
        win = data[off:off + 32]
        for tag, key in variants(win):
            try:
                name, pt = verify(key)
            except Exception:
                continue
            if name:
                found += 1
                print("HIT off=0x%x var=%s key=%s first=%r" % (off, tag, key.hex(), name))
                if found > 8:
                    return 0
    print("found", found, "windows", len(data) - 32)
    return 0


def blobs(path: Path) -> int:
    """Undo the +1 string shift and list the resulting ASCII literals."""
    data = path.read_bytes()
    out = []
    for m in re.finditer(rb"[\x21-\x7e]{6,}", data):
        s = bytes((b + 0x20 - 0x20) for b in m.group())
        dec = bytes((b - 1) & 0xFF for b in s)
        if all(0x20 <= c <= 0x7E for c in dec) and dec.isascii():
            out.append((m.start(), dec.decode()))
    seen = set()
    for off, s in out:
        if s in seen:
            continue
        seen.add(s)
        print("%06x  %s" % (off, s))
    print("literals:", len(seen))
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    if cmd == "toc":
        return toc_cmd()
    if cmd == "verify":
        key = bytes.fromhex(rest[0])
        name, pt = verify(key)
        print("plausible:", name)
        print("pt:", pt[:96].hex(" "))
        return 0
    if cmd == "keyscan":
        return keyscan(Path(rest[0]))
    if cmd == "blobs":
        return blobs(Path(rest[0]))
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
