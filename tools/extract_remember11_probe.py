# -*- coding: utf-8 -*-
"""Remember 11（020）剧本定位侦察。

上一轮结论是 `File/mac.afs` 0 字节（无 AFS 头）。本脚本做三件事：
1. 打印根目录每个文件的 magic 与大小（含 `R11_chs.exe`、`r11_sc_beta.exe`、
   `dfe`、`File/file.dir`、`File/init.bin`）；
2. 对两个 exe 做 PE 节表 + 容器签名扫描（`LNK\0` / `SDR\0` / `AFS` / `PACL`
   / `dl` 之类），看剧本是否被塞进 exe；
3. 对每个 `.afs` 打印 AFS 头与条目数，并在 `etc.afs` 里找带日文的长字符串。

只读，不写盘。
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

ROOT = Path(r"F:\Galgame\_extract\020-Remember 11")

MAGICS = {
    b"AFS\0": "AFS (Dreamcast/KID)",
    b"AFS2": "AFS2",
    b"LNK\0": "KID LNK",
    b"SDR\0": "KID SDR",
    b"PACL": "AVG32 PACL",
    b"PACK": "AVG32 PACK",
    b"MZ": "PE exe",
    b"PK\x03\x04": "zip",
    b"Rar!": "rar",
}

# SJIS 假名/汉字成段出现才可能是剧本；控制字节切断
SJIS_RUN = re.compile(rb"(?:[\x81-\x9f\xe0-\xfc][\x40-\xfc]){6,}")


def magic_of(head: bytes) -> str:
    for sig, name in MAGICS.items():
        if head.startswith(sig):
            return name
    return "?"


def pe_sections(b: bytes) -> list[tuple[str, int, int, int]]:
    if b[:2] != b"MZ":
        return []
    e_lfanew = struct.unpack_from("<I", b, 0x3C)[0]
    if b[e_lfanew:e_lfanew + 4] != b"PE\0\0":
        return []
    nsec = struct.unpack_from("<H", b, e_lfanew + 6)[0]
    opt = struct.unpack_from("<H", b, e_lfanew + 20)[0]
    tab = e_lfanew + 24 + opt
    out = []
    for i in range(nsec):
        o = tab + i * 40
        name = b[o:o + 8].rstrip(b"\0").decode("latin-1", "replace")
        vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", b, o + 8)
        out.append((name, vaddr, rawsize, rawptr))
    return out


def afs_info(b: bytes) -> str:
    """AFS: magic 'AFS\\0' + u32 count + count*(u32 off, u32 size)."""
    if len(b) < 8:
        return "too small"
    magic = b[:4]
    count = struct.unpack_from("<I", b, 4)[0]
    if magic not in (b"AFS\0", b"AFS2"):
        return f"magic={magic!r} count={count}"
    if count > 100000:
        return f"magic={magic!r} implausible count={count}"
    ents = []
    for i in range(min(count, 100000)):
        off, size = struct.unpack_from("<II", b, 8 + i * 8)
        ents.append((off, size))
    tot = sum(s for _o, s in ents)
    first = ents[:3]
    return (f"magic={magic!r} entries={count} sum_size={tot:,} "
            f"filesize={len(b):,} first3={first}")


def main() -> None:
    print("=== top-level files ===")
    for p in sorted(ROOT.iterdir()):
        if p.is_dir():
            print(f"DIR  {p.name}")
            continue
        b = p.read_bytes()[:256]
        full = p.stat().st_size
        print(f"{full:>12,}  {p.name:<24} {magic_of(b):<18} head={b[:16].hex(' ')}")

    print("\n=== File/file.dir ===")
    fd = ROOT / "File" / "file.dir"
    if fd.exists():
        d = fd.read_bytes()
        print(len(d), d.hex(" "))
        print("ascii:", d.decode("cp932", "replace"))

    print("\n=== File/*.afs ===")
    for p in sorted((ROOT / "File").glob("*.afs")):
        b = p.read_bytes()
        print(f"{p.name:<12} {len(b):>12,}  {afs_info(b)}")

    print("\n=== exe PE sections ===")
    for name in ("R11_chs.exe", "r11_sc_beta.exe"):
        p = ROOT / name
        if not p.exists():
            print(name, "MISSING")
            continue
        b = p.read_bytes()
        print(f"{name} {len(b):,}B sections:")
        for sec in pe_sections(b):
            print(f"    {sec[0]:<10} vaddr={sec[1]:#010x} raw={sec[2]:>10,} ptr={sec[3]:#010x}")

    print("\n=== container signatures inside exes ===")
    for name in ("R11_chs.exe", "r11_sc_beta.exe"):
        p = ROOT / name
        if not p.exists():
            continue
        b = p.read_bytes()
        hits = {}
        for sig in (b"LNK\0", b"SDR\0", b"AFS\0", b"AFS2", b"PACL", b"Reallive",
                    b"\x02\x03\x00\x0e\x05\x80\x00\x00", b".afs"):
            hits[sig] = b.count(sig)
        print(f"  {name}: " + "  ".join(f"{k!r}={v}" for k, v in hits.items()))
        runs = SJIS_RUN.findall(b)
        runs.sort(key=len, reverse=True)
        print(f"    sjis runs >=6 pairs: {len(runs)}; longest:")
        for r in runs[:5]:
            print(f"      {r.decode('cp932', 'replace')[:70]}")
        gbk = [m.group() for m in re.finditer(rb"(?:[\x81-\xfe][\x40-\xfe]){8,}", b)]
        print(f"    gbk-ish runs >=8 pairs: {len(gbk)}")

    print("\n=== etc.afs text probe (largest strings) ===")
    etc = ROOT / "File" / "etc.afs"
    if etc.exists():
        b = etc.read_bytes()
        runs = sorted(SJIS_RUN.findall(b), key=len, reverse=True)
        print(f"  sjis runs: {len(runs)}")
        for r in runs[:12]:
            print(f"    @len{len(r):>4} {r.decode('cp932', 'replace')[:70]}")


if __name__ == "__main__":
    sys.exit(main())
