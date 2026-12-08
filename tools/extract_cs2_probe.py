#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Cheap probes: (1) list a KIF's entry names without decrypting data,
(2) try V_CODE-derived keys against encrypted archives' entry tables.
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from Crypto.Cipher import Blowfish  # noqa: E402
from extract_cs2_crack import MT19937, gen_toc_seed  # noqa: E402

NAME_LEN, ENTRY = 64, 72


def names_only(path: Path) -> None:
    with path.open("rb") as fh:
        head = fh.read(8)
        if head[:4] != b"KIF\x00":
            print(f"{path.name}: not KIF ({head.hex()})")
            return
        count = struct.unpack_from("<I", head, 4)[0]
        tbl = fh.read(count * ENTRY)
    ext = collections.Counter()
    print(f"{path.name}: count={count}")
    for i in range(min(count, len(tbl) // ENTRY)):
        nm = tbl[i * ENTRY:(i + 1) * ENTRY][:NAME_LEN].split(b"\x00")[0]
        e = nm.split(b".")[-1].decode("latin1").lower() if b"." in nm else ""
        ext[e] += 1
    print(f"  ext={ext.most_common(12)}")
    for i in range(min(count, 5)):
        nm = tbl[i * ENTRY:(i + 1) * ENTRY][:NAME_LEN].split(b"\x00")[0]
        a, b = struct.unpack_from("<II", tbl, i * ENTRY + NAME_LEN)
        print(f"   [{i}] {nm.decode('latin1')!r} {a:#010x} {b:#010x}")


def entry_key_candidates(vcode: str, a0: int, b0: int) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    toc = gen_toc_seed(vcode)
    out["ascii(vcode)"] = vcode.encode()
    out["le4(toc)"] = struct.pack("<I", toc)
    # the two dwords of the `__key__.dat` slot, used directly as a 4-byte key
    out["le4(off)"] = struct.pack("<I", a0)
    out["le4(len)"] = struct.pack("<I", b0)
    out["be4(off)"] = struct.pack(">I", a0)
    out["be4(len)"] = struct.pack(">I", b0)
    # ... and the same slot as ASCII hex, the way V_CODE2 is stored
    out["hex(off)"] = b"%08x" % a0
    out["hex(len)"] = b"%08x" % b0
    for mtv in ("991029", "980409", "modern"):
        mt = MT19937(mtv)
        mt.set_seed(toc)
        d0 = mt.gen()
        out[f"le4(MT{toc:#x}){mtv}"] = struct.pack("<I", d0)
    for name, seed in (("len", b0), ("off", a0)):
        for mtv in ("991029", "980409", "modern"):
            mt = MT19937(mtv)
            mt.set_seed(seed)
            out[f"le4(MT-{name}{mtv})"] = struct.pack("<I", mt.gen())
    return out


def probe_archive(path: Path, vcode: str) -> None:
    raw = path.read_bytes()
    count = struct.unpack_from("<I", raw, 4)[0]
    ents = []
    for i in range(count):
        o = 8 + i * ENTRY
        nm = raw[o:o + NAME_LEN].split(b"\x00")[0]
        a, b = struct.unpack_from("<II", raw, o + NAME_LEN)
        ents.append((nm, a, b))
    size = len(raw)
    print(f"\n{path.name}: count={count} size={size} entry0={ents[0][0]!r} "
          f"want_entry1_off={8 + count * ENTRY:#x}")
    for name, key in entry_key_candidates(vcode, ents[0][1], ents[0][2]).items():
        try:
            bf = Blowfish.new(key, Blowfish.MODE_ECB)
        except ValueError:
            continue
        good = 0
        n = 0
        for i in range(1, count):
            nm, a, b = ents[i]
            pt = bf.decrypt(struct.pack("<II", (a + i) & 0xFFFFFFFF, b))
            o, l = struct.unpack("<II", pt)
            n += 1
            if 0 < o < size and 0 < l <= size and o + l <= size:
                good += 1
        if good > 0:
            print(f"  {name:26s} key={key.hex():20s} good={good}/{n}  <<<")
        else:
            print(f"  {name:26s} key={key.hex():20s} good=0")


def main() -> None:
    if sys.argv[1] == "names":
        for a in sys.argv[2:]:
            names_only(Path(a))
        return
    vcode = sys.argv[2]
    for a in sys.argv[3:]:
        probe_archive(Path(a), vcode)


if __name__ == "__main__":
    main()
