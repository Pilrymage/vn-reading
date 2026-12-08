#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""CatSystem2 / KIF reader specialised for 103-Newton And the Apple Tree.

The chain (three independent pieces, all verified below):

1. **File key** -- entry 0 is literally `__key__.dat`; its *length* field holds
   the MT19937 seed.  `MT.SRand(seed); Rand()` -> u32 -> 4 LE bytes is the
   Blowfish key that protects every other entry's `(offset, length)` pair.
   No external secret needed.  CatSystem2 uses the *original* 1998 MT19937
   seeding (69069 LCG), not init_genrand.
2. **Name key** -- `UnobfuscateFileName(raw, TocSeed + index)`; TocSeed is a
   CRC-32 variant over the `<v_code>` string that CatSystem2 stores **in
   clear** in `config/startup.xml`.  Newton's is `LAP-6P1EZE8H` (the copy in
   the exe's V_CODE resource is a decoy).
3. **Data** -- only the first `len & ~7` bytes of each entry are encrypted.

Scripts are `.cst` = `"CatScene" + u32 clen + u32 olen + zlib`, then
`u32 slen, u32 inputs, u32 offsetTab, u32 stringTab` and an offset table of
`(stringTab - offsetTab) / 4` u32s into the string block.  Each string is
`0x01 <type> <bytes> NUL`, type 0x20 message / 0x21 speaker name /
0x02 input / 0x03 page break / 0x30 command.

Blowfish / MT are imported from `engine_misc_cs2_kif` (GARbro-mirrored round
order, already verified on 025-Island).  Nothing shared is modified.
"""
from __future__ import annotations

import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_misc_cs2_kif import Blowfish, MT19937CatSystem  # noqa: E402

NAME_LEN, ENTRY = 64, 72
GAME = Path(
    r"F:\Galgame\_extract\103-Newton And the Apple Tree\Newton and the Apple Tree"
)

T_INPUT, T_PAGE, T_MSG, T_NAME, T_CMD, T_SCRIPT, T_LINE = (
    0x02, 0x03, 0x20, 0x21, 0x30, 0xF0, 0xF1,
)


# ------------------------------------------------------------------ name seed
def toc_seed(data: bytes, *, feed: int = 24, inv_loop: bool = False,
             inv_final: bool = True, magic: int = 0x04C11DB7) -> int:
    """CRC-32 variant; `feed`/`inv_loop`/`inv_final` are the degrees of freedom
    different CatSystem2 write-ups disagree about, so they stay parameterised
    and the right one is picked by decoding real names."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= (byte << feed) & 0xFFFFFFFF
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ magic) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
        if inv_loop:
            crc = (~crc) & 0xFFFFFFFF
    if inv_final:
        crc = (~crc) & 0xFFFFFFFF
    return crc & 0xFFFFFFFF


def vcode_strings(vcode: str) -> dict[str, bytes]:
    base = vcode.encode("ascii", "ignore")
    return {
        "raw": base,
        "nul": base + b"\x00",
        "lower": base.lower(),
    }


FWD = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
REV = b"zyxwvutsrqponmlkjihgfedcbaZYXWVUTSRQPONMLKJIHGFEDCBA"


def unobfuscate_name(raw: bytes, seed: int) -> bytes:
    key = MT19937CatSystem(seed & 0xFFFFFFFF).rand()
    shift = ((key >> 24) + (key >> 16) + (key >> 8) + key) & 0xFF
    out = bytearray(raw)
    length = 52
    for i in range(len(out)):
        c = out[i]
        if not (0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A):
            shift += 1
            continue
        idx = 0
        while idx < length and REV[(shift + idx) % length] != c:
            idx += 1
        if idx < length:
            out[i] = FWD[idx]
        shift += 1
    return bytes(out)


# ------------------------------------------------------------------ KIF index
def read_kif(path: Path) -> tuple[bytes, list[dict]]:
    with path.open("rb") as fh:
        head = fh.read(8)
        if head[:4] != b"KIF\x00":
            raise ValueError(f"{path.name}: not KIF {head[:8]!r}")
        count = struct.unpack_from("<I", head, 4)[0]
        blob = fh.read(count * ENTRY)
    ents = []
    for i in range(count):
        o = i * ENTRY
        if o + ENTRY > len(blob):
            break
        ents.append({
            "i": i,
            "name_raw": blob[o:o + NAME_LEN].split(b"\x00")[0],
            "offset": struct.unpack_from("<I", blob, o + NAME_LEN)[0],
            "length": struct.unpack_from("<I", blob, o + NAME_LEN + 4)[0],
        })
    return head + blob, ents


def is_encrypted(ents: list[dict]) -> bool:
    return bool(ents) and ents[0]["name_raw"] == b"__key__.dat"


def decrypt_table(path: Path, ents: list[dict]) -> tuple[list[dict], bytes, int]:
    """Decrypt every (offset, length) with the key derived from entry 0."""
    seed = ents[0]["length"]
    filekey = MT19937CatSystem(seed).rand()
    bf = Blowfish(struct.pack("<I", filekey))
    size = path.stat().st_size
    out = []
    for e in ents:
        if e["i"] == 0:
            out.append({**e, "off": 0, "len": 0, "ok": False})
            continue
        off, ln = bf.dec((e["offset"] + e["i"]) & 0xFFFFFFFF, e["length"])
        ok = 0 < off < size and ln and off + ln <= size
        out.append({**e, "off": off, "len": ln, "ok": bool(ok)})
    return out, struct.pack("<I", filekey), seed


def decrypt_data(data: bytes, filekey: bytes) -> bytes:
    n = len(data) & ~7
    if not n:
        return data
    return Blowfish(filekey).dec_bytes(data[:n]) + data[n:]


# --------------------------------------------------------------------- CatScene
def split_cst(data: bytes) -> bytes | None:
    if not data.startswith(b"CatScene") or len(data) < 16:
        return None
    clen, olen = struct.unpack_from("<II", data, 8)
    payload = data[16:16 + (clen or olen)]
    if not clen:
        return payload
    try:
        return zlib.decompress(payload)
    except zlib.error:
        return None


def parse_cst(body: bytes) -> list[tuple[int, bytes]]:
    if len(body) < 16:
        return []
    _slen, _inputs, off_tab, str_tab = struct.unpack_from("<IIII", body, 0)
    if not (16 <= off_tab < str_tab <= len(body)):
        return []
    n = (str_tab - off_tab) // 4
    if n <= 0 or 16 + str_tab + 4 > len(body):
        return []
    offsets = struct.unpack_from(f"<{n}I", body, 16 + off_tab)
    base = 16 + str_tab
    out = []
    for o in offsets:
        pos = base + o
        if pos + 2 > len(body) or body[pos] != 0x01:
            continue
        end = body.find(b"\x00", pos + 2)
        if end < 0:
            continue
        out.append((body[pos + 1], body[pos + 2:end]))
    return out


HALF_KANA = [chr(c) for c in range(0xFF61, 0xFFA0)]


def junk(text: str) -> int:
    bad = text.count("\ufffd")
    for ch in HALF_KANA:
        bad += text.count(ch)
    return bad


def pick_enc(msg: bytes) -> str:
    if not msg:
        return "cp932"
    a = junk(msg.decode("gbk", "replace"))
    b = junk(msg.decode("cp932", "replace"))
    return "gbk" if a <= b else "cp932"


JUNK = re.compile(r"\{\$[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*\$?|\\[a-zA-Z]+\[[^\]]*\]")


def clean(text: str) -> str:
    text = text.replace("\ufffd", "")
    text = JUNK.sub("", text)
    text = text.replace("\u3000", " ")
    return re.sub(r"\s{2,}", " ", text).strip()


def scene_text(body: bytes, enc: str) -> list[dict]:
    recs, speaker = [], ""
    for t, raw in parse_cst(body):
        if t in (T_SCRIPT, T_LINE, T_CMD):
            continue
        s = clean(raw.decode(enc, "replace"))
        if not s:
            continue
        if t == T_NAME:
            speaker = s
            continue
        if t in (T_MSG, T_INPUT, T_PAGE):
            recs.append({
                "kind": "speech" if speaker else "narration",
                "speaker": speaker,
                "text": s,
            })
            speaker = ""
    return recs


# ------------------------------------------------------------------ v_code
def read_vcode(startup: Path = GAME / "config" / "startup.xml") -> str:
    xml = startup.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"<v_code>\s*([^<\s]+)\s*</v_code>", xml)
    if not m:
        raise ValueError("no <v_code> in startup.xml")
    return m.group(1)


def best_name_seed(ents: list[dict], vcode: str) -> tuple[int, str, int]:
    """Pick the TocSeed variant that turns the most entries into `*.cst`."""
    best = (-1, 0, "")
    for sname, sbytes in vcode_strings(vcode).items():
        for feed in (24, 16, 8, 0):
            for inv_loop in (False, True):
                for inv_final in (False, True):
                    toc = toc_seed(sbytes, feed=feed, inv_loop=inv_loop,
                                   inv_final=inv_final)
                    hits = 0
                    for e in ents[1:200]:
                        nm = unobfuscate_name(e["name_raw"], (toc + e["i"]) & 0xFFFFFFFF)
                        if nm.lower().endswith(b".cst"):
                            hits += 1
                    if hits > best[0]:
                        best = (hits, toc, f"{sname}/feed{feed}/loop{inv_loop}/fin{inv_final}")
    return best[1], best[2], best[0]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = Path(sys.argv[1]) if len(sys.argv) > 1 else GAME / "scene.int"
    _raw, ents = read_kif(p)
    print(f"{p.name}: {len(ents)} entries encrypted={is_encrypted(ents)}")
    if not is_encrypted(ents):
        for e in ents[:10]:
            print("  ", e["name_raw"], e["offset"], e["length"])
        raise SystemExit
    dec, filekey, seed = decrypt_table(p, ents)
    good = sum(1 for e in dec if e["ok"])
    asc = sum(1 for a, b in zip(dec[1:], dec[2:]) if b["off"] >= a["off"])
    print(f"  __key__.dat seed={seed:#010x} filekey={filekey.hex()}")
    print(f"  offset/length valid: {good}/{len(dec)-1}  monotonic {asc}/{len(dec)-2}")
    for e in dec[1:6]:
        print(f"   {e['off']:>10,} {e['len']:>9,} ok={e['ok']}")
    vc = read_vcode()
    print(f"  v_code={vc!r}")
    toc, how, hits = best_name_seed(ents, vc)
    print(f"  TocSeed={toc:#010x} ({how}) -- {hits} of first 199 names end .cst")
    magics = {}
    with p.open("rb") as fh:
        for e in dec[1:]:
            fh.seek(e["off"])
            blob = fh.read(min(e["len"], 16))
            d = decrypt_data(blob[:8], filekey)[:4]
            magics[d] = magics.get(d, 0) + 1
    print("  decrypted first-4-byte magics:", {k: v for k, v in
                                               sorted(magics.items(), key=lambda x: -x[1])[:8]})
    for e in dec[1:12]:
        nm = unobfuscate_name(e["name_raw"], (toc + e["i"]) & 0xFFFFFFFF)
        print(f"   {nm.decode('latin1'):24s} {e['off']:>10,} {e['len']:>9,}")
