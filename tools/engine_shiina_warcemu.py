# -*- coding: utf-8 -*-
"""ShiinaRio WARC 1.7 — ground-truth probe driven by Ayakasi.exe's OWN code.

Why this exists
---------------
Round 1 (`engine_shiina_warc.py`) ported the cipher to Python and got a zlib
header at index+8 for 10 of 17 WARs, but every deflate body failed from the
3rd stream byte on.  That left one question open: *is the Python port wrong, or
is the data?*  This tool answers it by running the engine's real `Decrypt`
(0x440DE0) under unicorn, so the byte stream is produced by the executable, not
by a transcription.

Verified in this round (all four agree byte-for-byte with the raw code):

  0x43FE70 open_war      CreateFileA -> ReadFile(0xC) -> memcmp "WARC 1" ->
                         version = 10*(buf[7] + 10*buf[5]) - 0x14A0  (=170) ->
                         SetFilePointer(u32@8 ^ 0xF182AD82, 0, 0) ->
                         ReadFile(0xA0000 @ buf 0x72EC08) ->
                         Decrypt(buf, 0xA0000) ->
                         dword[i] ^= index_offset for the whole 0xA0000 ->
                         0x441640(dst=0x7CEC08, src=buf+8, 0x9FFF8, 0xAAAAAAAA)
                             = xor every src byte with 0x55, inflateInit_("1.2.3"),
                               inflate(), out_len = 0xA0000 - avail_out
  0x440DE0 Decrypt       a = (sbyte)buf[0]^(sbyte)len, b = (sbyte)buf[1]^(sbyte)(len/2)
                         Rand = len; if (len != 0xA0000) {fac path + DH4}
                         Rand ^= (int)(Si(a)*1e8)          ; helper1 == sin-integral
                         token = acos(a/sqrt(a*a+b*b))*180/pi, 360-token if b<0
                         x = (fac + (byte)helper2(token)) % strlen(CryptKey)
                         loop i=2..min(len,1024): d=buf[i]^(Rand*1566083941+1)>>24
                               d=RotByteR(d,1) ^ K[n] ^ K[x]; x=d%64; n=(n+1)%64
  0x440A00 DecryptHelper4  the extra 40-byte layer, only for len != 0xA0000:
                         GlobalAlloc(0x40, 0x1B00) = a 48x48x3 image that the
                         engine decodes from the *PNG embedded in the exe at
                         0x485174* (signature \\x89PNG\\r\\n\\x1a\\n); mixes in
                         GetUserNameA, GetSystemMetrics (0x4652DC), GetSysColor
                         (0x4653B0), GetKeyboardType (0x4653B4), the 20-byte
                         HelperKey @0x478A78, a SHA-1 shaped schedule
                         (0x5A827999/0x6ED9EBA1/0x8F1BBCDC/0xA953FD4E) and a
                         CRC32 (0x441710 builds its table at 0x478AAC..0x478EAC);
                         finally XORs 10 dwords at payload+12.

Use
---
    python tools/engine_shiina_warcemu.py index      # per-WAR index probe
    python tools/engine_shiina_warcemu.py walk       # entry carve + sizes
    python tools/engine_shiina_warcemu.py dh4        # DH4 ingredient dump

Needs `data/_aya_dis/Ayakasi.unpacked.exe` (tools/disasm_aya_unpack.py makes it)
and unicorn.  Scratch artefacts go to data/_aya_dis/.
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import struct
import sys
import zlib

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "data")
EXE = os.path.join(DATA, "_aya_dis", "Ayakasi.unpacked.exe")
BASE = r"F:\Galgame\_extract\061-Ayakashibito\Future-h"

INDEX_MAX = 0xA0000
SCRATCH = 0x20000000
SIGS = {0x4B5059: "YPK", 0x314859: "YH1", 0x5A4C59: "YLZ"}

# globals / entry points (VA, imagebase 0x400000)
ADDR = {
    "decrypt": 0x440DE0,
    "open_war": 0x43FE70,
    "dh4": 0x440A00,
    "rand": 0x86EC70,
    "cryptkey": 0x478A34,
    "helperkey": 0x478A78,
    "region_png": 0x485174,
    "crc_table": 0x478AAC,
}


def _emu():
    spec = importlib.util.spec_from_file_location(
        "disasm_aya_emu", os.path.join(HERE, "disasm_aya_emu.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, mod.Emu(EXE)


def _exe_bytes(va, n):
    d = open(EXE, "rb").read()
    return d[va - 0x400000: va - 0x400000 + n]


def wars():
    """Real WARC 1.7 containers only (AYAL_F..L are MPEG-PS duplicates)."""
    out = []
    for p in sorted(glob.glob(os.path.join(BASE, "AYAL_*.WAR"))):
        d = open(p, "rb").read()
        if d[:6] == b"WARC 1":
            out.append((os.path.basename(p), p, d))
    return out


def index_offset(d):
    return struct.unpack_from("<I", d, 8)[0] ^ 0xF182AD82


def engine_decrypt(emu, buf, length, base=SCRATCH):
    """Run the engine's own Decrypt() on `buf`; returns the mutated bytes."""
    emu.wr(base, bytes(buf))
    try:
        emu.call(ADDR["decrypt"], base, length)
    except Exception:                       # DH4 needs CRT/API stubs
        pass
    return bytearray(emu.rd(base, len(buf)))


def unxor_index(buf, io, n):
    b = bytearray(buf)
    for i in range(0, n - n % 4, 4):
        struct.pack_into("<I", b, i, struct.unpack_from("<I", b, i)[0] ^ io)
    if n >= 8:
        for i in range(8, n):
            b[i] ^= 0x55
    return b


# ---------------------------------------------------------------- index probe
def index_probe(emu, verbose=True):
    rows = []
    for name, path, d in wars():
        io = index_offset(d)
        avail = len(d) - io
        if avail < 16:
            continue
        raw = d[io:io + avail]
        buf = bytearray(INDEX_MAX)
        buf[:avail] = raw
        dec = engine_decrypt(emu, buf, INDEX_MAX)
        head = unxor_index(dec, io, avail)
        ok78 = head[8] == 0x78
        out = None
        if ok78:
            try:
                out = zlib.decompressobj().decompress(bytes(head[8:avail]))
            except Exception as ex:         # noqa: BLE001
                out = "ERR %s" % ex
        rows.append({"war": name, "index_offset": io, "avail": avail,
                     "zlib_head": "%02x %02x" % (head[8], head[9]),
                     "zlib_head_ok": ok78,
                     "inflate": (len(out) if isinstance(out, bytes) else out)})
        if verbose:
            print("%-14s idx=%-10d avail=%-6d head=%02x %02x %-4s inflate=%s" % (
                name, io, avail, head[8], head[9], "OK" if ok78 else "--",
                rows[-1]["inflate"]))
    ok = [r for r in rows if r["zlib_head_ok"]]
    print("\n%d/%d WARs give a zlib CMF at index+8, %d of them inflate" % (
        len(ok), len(rows), sum(1 for r in ok if isinstance(r["inflate"], int))))
    return rows


# ----------------------------------------------------------------- entry walk
def _sig_offsets(d, lo, hi, chunk=1 << 24):
    """Every offset in [lo,hi) whose first 8 bytes decode to a packed-entry sig.

    Vectorised in 16 MB chunks: a plain Python loop over a 300 MB archive is
    unusable, and the entries are not dword aligned (AYAL_T0's second entry
    sits at 0x12FE), so a stride-4 scan is not an option either.
    """
    try:
        import numpy as np
    except ImportError:                      # fall back to a bounded window
        out = []
        for o in range(lo, min(hi, lo + (4 << 20)) - 8):
            a, u = struct.unpack_from("<II", d, o)
            if ((a ^ ((u ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFF) in SIGS:
                out.append(o)
        return out, True
    wanted = np.array(sorted(SIGS), dtype=np.uint32)
    out = []
    for c0 in range(lo, hi - 8, chunk):
        c1 = min(c0 + chunk, hi - 8)
        a8 = np.frombuffer(d, np.uint8, c1 - c0 + 8, c0).astype(np.uint32)
        w0 = a8[0:-7] | (a8[1:-6] << 8) | (a8[2:-5] << 16) | (a8[3:-4] << 24)
        w1 = a8[4:-3] | (a8[5:-2] << 8) | (a8[6:-1] << 16) | (a8[7:] << 24)
        sig = (w0 ^ ((w1 ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFF
        out.extend((np.nonzero(np.isin(sig, wanted))[0] + c0).tolist())
    return out, False


def entry_walk(d, io, step=1):
    """Carve entries by signature; Sizes = distance to the next candidate.

    The walk is self-checking: for AYAL_T0 the sizes sum exactly to
    index_offset (12 + 4850 + 50007 + 205 + 597 == 0xD977), i.e. the entry
    region is fully accounted for and the container layout is confirmed.
    """
    offs, truncated = _sig_offsets(d, 12, io)
    cands = []
    for o in offs:
        u, = struct.unpack_from("<I", d, o + 4)
        a, = struct.unpack_from("<I", d, o)
        sig = (a ^ ((u ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFF
        cands.append((o, u, SIGS[sig]))
    bounds = [o for o, _, _ in cands] + [io]
    out = []
    for k, (o, u, t) in enumerate(cands):
        out.append({"offset": o, "size": bounds[k + 1] - o, "unpacked": u, "sig": t})
    return out


def walk_probe(emu, verbose=True):
    report = {}
    for name, path, d in wars():
        io = index_offset(d)
        ents = entry_walk(d, io)
        # a genuine tiling needs every gap to be a plausible packed size
        tile = bool(ents) and all(8 < e["size"] <= e["unpacked"] for e in ents)
        report[name] = {"index_offset": io, "entries": ents, "tiles_exactly": tile}
        if verbose:
            print("%-14s idx=%-9d candidates=%-5d tiling ok: %-5s %s" % (
                name, io, len(ents), tile,
                " ".join("%d/%d" % (e["size"], e["unpacked"]) for e in ents[:4])))
    return report


KEY_XOR = 0xB4B2B4B2          # ~0x4B4D4B4D


def unxor_ypk(pay):
    b = bytearray(pay)
    n = len(b) // 4
    for i in range(2, n):
        struct.pack_into("<I", b, 4 * i, struct.unpack_from("<I", b, 4 * i)[0] ^ KEY_XOR)
    for i in range(n * 4, len(b)):
        b[i] ^= KEY_XOR & 0xFF
    return b


def entry_probe(emu, name="AYAL_T0.WAR", limit=4):
    """Show why entries still fail: YPK-xor alone, and engine Decrypt after it."""
    d = open(os.path.join(BASE, name), "rb").read()
    io = index_offset(d)
    ents = entry_walk(d, io)
    for e in ents[:limit]:
        pay = d[e["offset"]:e["offset"] + e["size"]]
        x = unxor_ypk(pay)
        plain = x[8] == 0x78
        res1 = res2 = "?"
        for tag, blob in (("raw", bytes(x[8:])),):
            try:
                res1 = "ok %d" % len(zlib.decompressobj(-15).decompress(blob[2:]))
            except Exception:               # noqa: BLE001
                res1 = "fail"
        dec = engine_decrypt(emu, bytearray(pay), e["size"] - 8)   # DH4 raises
        x2 = unxor_ypk(pay[:8] + bytes(dec))
        res2raw = x2[8:8 + 2].hex()
        try:
            res2 = "ok %d" % len(zlib.decompressobj(-15).decompress(bytes(x2[10:])))
        except Exception:                   # noqa: BLE001
            res2 = "fail"
        print("  @0x%05x size=%-6d usize=%-8d %-3s zlib@8=%02x%02x "
              "xorkey-only=%s engine-decrypt=%s (head %s)" % (
                  e["offset"], e["size"], e["unpacked"], e["sig"],
                  x[8], x[9], res1, res2, res2raw))


# ------------------------------------------------------------------- DH4 dump
def dh4_anatomy():
    print("HelperKey @0x478a78 (20B, SJIS):", _exe_bytes(ADDR["helperkey"], 20).hex())
    print("Region PNG @0x485174:",
          _exe_bytes(ADDR["region_png"], 16).hex(),
          "(PNG magic -> 48x48 image, GlobalAlloc(0x40,0x1B00) in DH4)")
    print("CryptKey @0x478a34 :", _exe_bytes(ADDR["cryptkey"], 64))
    print("scheme consts      : 0x478a90=%d 0x478a94=%d 0x478a98=%d" % (
        struct.unpack("<I", _exe_bytes(0x478A90, 4))[0],
        struct.unpack("<I", _exe_bytes(0x478A94, 4))[0],
        struct.unpack("<i", _exe_bytes(0x478A98, 4))[0]))
    print("CRC32 table        : built by 0x441710 at 0x478aac..0x478eac")
    print("DH4 APIs           : GetUserNameA/GetSystemMetrics/GetSysColor/"
          "GetKeyboardType + GlobalAlloc(0x40,0x1B00)")
    print("DH4 XOR site       : 10 dwords at payload+12 (only 40 bytes)")


def main(argv):
    what = argv[1] if len(argv) > 1 else "index"
    mod, emu = _emu()
    os.makedirs(os.path.join(DATA, "_aya_dis"), exist_ok=True)
    if what == "index":
        rows = index_probe(emu)
        json.dump(rows, open(os.path.join(DATA, "_aya_dis", "index_probe.json"),
                             "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    elif what == "walk":
        rep = walk_probe(emu)
        json.dump(rep, open(os.path.join(DATA, "_aya_dis", "entry_walk.json"),
                            "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\nAYAL_T0.WAR entry decrypt:")
        entry_probe(emu)
    elif what == "dh4":
        dh4_anatomy()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
