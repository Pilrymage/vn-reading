#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- SC3 `.scx` text probe (包内第二部，止步于字符表).

这台机器上的 022 是「日文原盘 + 科学社简中汉化补丁」：补丁自带
`patch_cc/script.mpkup`，而这份 mpkup 的 **216 条载荷与 `USRDIR\\script.mpk`
逐字节相同**（本脚本 `--diff` 可复现），汉化组文档也写明「提取导入文本」。
因此 `script.mpk` 里已经是中文，但它是**按码点写进 SC3 字符串堆**的，需要一张
「槽号 → 汉字」的表才能读出来。包里能找到的两张表都是日文字集：

    Game.exe +0x945300  8000 × u16  （空格/半角数字开头，0x20 起）
    Game.exe +0x0B5D20  7251 × u16  （全角空格/全角数字开头，0x3000 起）
    backup 与 crack 版 Game.exe 里同样是这两张（偏移略有不同）

拿它们按 `code & 0x7FFF` 解，得到的是「侃渾湲湲湃坂湟湟…」这种偏门汉字，
假名占比只有 **3.4%**（日文散文正常 ≈45–55%），所以既不是日文也不是可读中文：
属于**汉化另外换过的一张字集表**，而这张表不在本机解包产物里
（补丁的 `system.mpkup` 里 `font1_1.dds / font1_2.dds / font2_1.dds /
font2_2.dds` 与 `system.mpk` **MD5 完全相同**，即没有换字库位图；
`Game.exe` / `Launcher.exe` / `Launcher_ch.exe` / 安装程序 / 所有 mpk 里
也都没有第三张 CJK 稠密 u16 表）。

一旦拿到汉化后真正在跑的 Game.exe，把它喂给 `--charset-exe`，本脚本就能直接出书。

用法::

    python extract_sc3_cc.py probe                      # 打字节级证据
    python extract_sc3_cc.py diff                       # 比对 mpkup 与 mpk
    python extract_sc3_cc.py decode <exe> <table-off>   # 换一张表再试
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_mpk import read_mpk                     # noqa: E402

GAME = Path(r"F:\Galgame\_extract\022-Chaos;Child")
WORK = Path(r"F:\sc3work\022")
MPKUP_TAG = 0x033E0F0D


# ----------------------------------------------------------------- mpkup ----
def iter_mpkup(path: str | Path):
    """Yield (name, payload) for an MPKUP patch archive.

    Layout: ``MUP\\0`` | u32 header_size | u32 count | u32 total |
    ``\\USRDIR\\x.mpk\\0`` | u64 | count × NUL name | then per entry
    ``u32 pad, u32 packed_size, u32 0x033E0F0D, u32 unpacked_size`` + zlib.
    """
    blob = Path(path).read_bytes()
    header, count, _total = struct.unpack_from("<III", blob, 4)
    pos = 16
    end = blob.index(b"\0", pos)
    target = blob[pos:end].decode("ascii", "replace")
    pos = end + 1 + 8
    names: list[str] = []
    for _ in range(count):
        end = blob.index(b"\0", pos)
        names.append(blob[pos:end].decode("ascii", "replace"))
        pos = end + 1
    for name in names:
        z = blob.find(b"\x78\x9c", pos, pos + 48)
        if z < 0:
            raise ValueError(f"{path}: zlib stream for {name} not found")
        pad, packed, tag, unpacked = struct.unpack_from("<IIII", blob, z - 16)
        if tag != MPKUP_TAG:
            raise ValueError(f"{path}: bad record tag {tag:#010x} before {name}")
        dec = zlib.decompressobj()
        data = dec.decompress(blob[z:])
        consumed = len(blob) - z - len(dec.unused_data)
        if len(data) != unpacked:
            raise ValueError(f"{path}: {name} size {len(data)} != {unpacked}")
        pos = z + consumed
        yield name, data
    _ = header


# ------------------------------------------------------------------- sc3 ----
def sc3_strings(blob: bytes) -> list[bytes]:
    """Raw string blobs of one `.scx` (header table holds absolute offsets)."""
    if blob[:4] != b"SC3\0":
        raise ValueError("not SC3")
    idx_start, idx_end = struct.unpack_from("<II", blob, 4)
    offs = [struct.unpack_from("<I", blob, o)[0]
            for o in range(idx_start, idx_end, 4)]
    out = []
    for i, start in enumerate(offs):
        end = offs[i + 1] if i + 1 < len(offs) else len(blob)
        out.append(blob[start:end])
    return out


def decode_codes(blk: bytes, charset: list[int]) -> str:
    """Bytes >= 0x80 open a big-endian u16 code; low 15 bits index the charset."""
    out: list[str] = []
    i, n = 0, len(blk)
    while i < n:
        if blk[i] >= 0x80 and i + 1 < n:
            k = ((blk[i] << 8) | blk[i + 1]) & 0x7FFF
            i += 2
            out.append(chr(charset[k]) if k < len(charset) else "")
        else:
            i += 1
    return "".join(out)


def load_charset_exe(exe: str | Path, offset: int, count: int) -> list[int]:
    raw = Path(exe).read_bytes()
    return [struct.unpack_from("<H", raw, offset + 2 * i)[0] for i in range(count)]


def kana_han(texts: list[str]) -> tuple[int, int, int]:
    kana = han = other = 0
    for t in texts:
        for ch in t:
            cp = ord(ch)
            if 0x3040 <= cp <= 0x30FF:
                kana += 1
            elif 0x3400 <= cp <= 0x9FFF:
                han += 1
            else:
                other += 1
    return kana, han, other


# ------------------------------------------------------------------ main ----
def cmd_probe() -> int:
    mpk = GAME / "USRDIR" / "script.mpk"
    entries = read_mpk(mpk)
    raw = mpk.read_bytes()
    print(f"script.mpk  {len(entries)} entries  {len(raw)} B")
    name = "cc_01_01.scx"
    off, size = next((o, s) for n, o, s in entries if n == name)
    blob = raw[off:off + size]
    idx_start, idx_end = struct.unpack_from("<II", blob, 4)
    offs = [struct.unpack_from("<I", blob, o)[0] for o in range(idx_start, idx_end, 4)]
    print(f"{name}: 'SC3\\0' idx_table={idx_start:#x}..{idx_end:#x} "
          f"({(idx_end - idx_start) // 4} strings) heap={offs[0]:#x}..{len(blob):#x}")
    print(f"  raw[0]  {blob[offs[0]:offs[1]].hex(' ')}")
    for exe, off_, cnt, note in (
        (GAME / "Game.exe", 0x945300, 8000, "half-width table"),
        (GAME / "Game.exe", 0x0B5D20, 7251, "full-width table"),
    ):
        cs = load_charset_exe(exe, off_, cnt)
        texts = [decode_codes(b, cs) for b in sc3_strings(blob)]
        k, h, o = kana_han(texts)
        print(f"  {exe.name}+{off_:#x} ({note}, {cnt} slots): "
              f"kana={k} han={h} other={o} kana%={100 * k / max(k + h + o, 1):.1f}")
        for t in texts[:3]:
            print(f"     {t[:60]!r}")
    print("  expected JP prose kana share ~45-55% -> the text is not in this charset")
    return 0


def cmd_diff() -> int:
    mpk = GAME / "USRDIR" / "script.mpk"
    entries = {n: (o, s) for n, o, s in read_mpk(mpk)}
    raw = mpk.read_bytes()
    same = diff = 0
    for name, data in iter_mpkup(GAME / "patch_cc" / "script.mpkup"):
        o, s = entries[name]
        if raw[o:o + s] == data:
            same += 1
        else:
            diff += 1
            print(f"  DIFF {name} {s} -> {len(data)}")
    print(f"script.mpkup vs script.mpk: {same} identical / {diff} different "
          f"of {len(entries)}")
    return 0


def cmd_decode(exe: str, offset: str) -> int:
    cs = load_charset_exe(exe, int(offset, 0), 8000)
    entries = read_mpk(GAME / "USRDIR" / "script.mpk")
    raw = (GAME / "USRDIR" / "script.mpk").read_bytes()
    o, s = next((o, s) for n, o, s in entries if n == "cc_01_01.scx")
    for t in sc3_strings(raw[o:o + s])[:8]:
        print(repr(decode_codes(t, cs)))
    return 0


# ------------------------------------------------------------------ scan ----
def monotonic_u16_runs(blob: bytes, align: int, minlen: int = 300):
    """Strictly increasing u16 runs -- the signature of a charset table.

    A charset is "slot -> codepoint" *sorted by codepoint*, so it shows up as a
    long strictly increasing u16 sequence.  Scanned at both byte alignments
    because a table can start at an odd offset.
    """
    n = (len(blob) - align) // 2
    runs = []
    i = 0
    while i < n - 1:
        v = struct.unpack_from("<H", blob, align + 2 * i)[0]
        if 0x20 <= v <= 0xFFE5:
            j, cjk = i, 0
            prev = 0
            while j < n:
                w = struct.unpack_from("<H", blob, align + 2 * j)[0]
                if not (0x20 <= w <= 0xFFE5) or w <= prev:
                    break
                if 0x3000 <= w <= 0x9FFF:
                    cjk += 1
                prev = w
                j += 1
            if j - i >= minlen and cjk > (j - i) * 0.9:
                runs.append((align + 2 * i, j - i, cjk))
            i = max(j, i + 1)
        else:
            i += 1
    return runs


def dense_u16_runs(blob: bytes, align: int, minlen: int = 2000):
    """Long runs of CJK-heavy u16 -- catches tables that are not monotonic."""
    n = (len(blob) - align) // 2
    runs = []
    i = 0
    while i < n:
        v = struct.unpack_from("<H", blob, align + 2 * i)[0]
        if 0x20 <= v <= 0xFFE5:
            j, cjk = i, 0
            while j < n:
                w = struct.unpack_from("<H", blob, align + 2 * j)[0]
                if not (0x20 <= w <= 0xFFE5):
                    break
                if 0x3000 <= w <= 0x9FFF:
                    cjk += 1
                j += 1
            if j - i >= minlen and cjk > (j - i) * 0.85:
                runs.append((align + 2 * i, j - i, cjk))
            i = max(j, i + 1)
        else:
            i += 1
    return runs


def cmd_atlas(outdir: str, cell: str = "24", slots: str = "0,768,5014") -> int:
    """Decode a `font*_.dds` DXT5 atlas to PNG (the glyphs live in alpha).

    The colour half of every block is constant RGB565 0x0001, i.e. black; the
    coverage is DXT5's alpha.  Header: ``DDS `` + u32 124 + u32 flags +
    u32 height + u32 width ... + 'DXT5' at +0x54.
    """
    import struct

    import numpy as np
    from PIL import Image

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    raw = (GAME / "USRDIR" / "system.mpk").read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(GAME / "USRDIR" / "system.mpk")}
    o, s = ent["font1_1.dds"]
    dds = raw[o:o + s]
    h, w = struct.unpack_from("<II", dds, 12)
    fourcc = dds[84:88]
    print(f"atlas {w}x{h} {fourcc!r} {len(dds)} B")
    if fourcc != b"DXT5":
        return 1
    nblk = (w // 4) * (h // 4)
    blk = np.frombuffer(dds[128:128 + nblk * 16], dtype=np.uint8).reshape(nblk, 16)
    a0 = blk[:, 0].astype(np.float32)
    a1 = blk[:, 1].astype(np.float32)
    bits = np.zeros(nblk, dtype=np.uint64)
    for k in range(6):
        bits |= blk[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
    idx = np.stack([((bits >> np.uint64(3 * t)) & np.uint64(7)).astype(np.int64)
                    for t in range(16)])
    big = (a0 > a1)
    tab = np.zeros((8, nblk), dtype=np.float32)
    tab[0] = a0
    tab[1] = a1
    for k in range(2, 8):
        w_a = np.where(big, (7 - k) / 7.0, np.maximum(5 - k, 0) / 5.0)
        tab[k] = np.where(big, w_a * a0 + (1 - w_a) * a1,
                          w_a * a0 + (1 - w_a) * a1)
    tab[6] = np.where(big, tab[6], 0.0)
    tab[7] = np.where(big, tab[7], 255.0)
    alpha = np.take_along_axis(tab, idx, axis=0).astype(np.uint8)
    bw, bh = w // 4, h // 4
    img = alpha.T.reshape(bh, bw, 4, 4).transpose(0, 2, 1, 3).reshape(h, w)
    Image.fromarray(255 - img).save(out / "atlas.png")
    print(f"  -> {out / 'atlas.png'}  (ink={int((img > 32).mean() * 1000) / 10}%)")

    c = int(cell)
    canon = np.asarray(Image.fromarray(255 - img))
    for sl in [int(x) for x in slots.split(",")]:
        cols = w // c
        cx, cy = (sl % cols) * c, (sl // cols) * c
        if cy + c * 3 > h:
            continue
        crop = Image.fromarray(canon[cy:cy + c * 3, cx:cx + c * 4])
        crop = crop.resize((crop.width * 3, crop.height * 3), Image.NEAREST)
        name = out / f"slot_{sl:05d}.png"
        crop.save(name)
        print(f"  slot {sl} -> {name} (cell {c}px, col={sl % cols} row={sl // cols})")
    return 0

def _first_script() -> bytes:
    raw = (GAME / "USRDIR" / "script.mpk").read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(GAME / "USRDIR" / "script.mpk")}
    o, s = ent["cc_01_01.scx"]
    return sc3_strings(raw[o:o + s])[0]


def _pairs(blk: bytes):
    i = 0
    while i < len(blk) - 1:
        if blk[i] >= 0x80:
            yield blk[i], blk[i + 1]
            i += 2
        else:
            i += 1


def cmd_scan(extra: list[str]) -> int:
    """Rank every CJK-dense / sorted u16 region, with a sample decode each."""
    targets: list[tuple[str, bytes]] = []
    tmp = WORK.parent / "022zip"
    for cand in (tmp / "Launcher_ch.exe", tmp / "installer.exe",
                 tmp / "Game_crack.exe", GAME / "Launcher.exe", GAME / "Game.exe"):
        if cand.exists():
            targets.append((cand.name, cand.read_bytes()))
    for mpkup in sorted((GAME / "patch_cc").glob("*.mpkup")):
        n = 0
        for name, data in iter_mpkup(mpkup):
            targets.append((f"{mpkup.name}:{name}", data))
            n += 1
        print(f"  {mpkup.name}: {n} payloads")
    for p in extra:
        targets.append((Path(p).name, Path(p).read_bytes()))

    rows = []
    total = 0
    for name, blob in targets:
        total += len(blob)
        cands = []
        for align in (0, 1):
            cands += [(name, *r, "mono") for r in monotonic_u16_runs(blob, align)]
            cands += [(name, *r, "dense") for r in dense_u16_runs(blob, align)]
        rows += cands
        if cands:
            best = max(cands, key=lambda r: r[2])
            print(f"  {name:46s} {len(blob):>10d} B  best={best[2]:>6d} slots "
                  f"@{best[1]:#x} ({best[4]})")
    rows.sort(key=lambda r: -r[2])
    print(f"\nscanned {total} B over {len(targets)} blobs; "
          f"{len(rows)} candidate regions")

    blob = _first_script()
    tbl = dict(targets)
    print("\ntop 12 by slot count, each used as a charset to decode "
          "cc_01_01 string 0:")
    for name, off, ln, cjk, kind in rows[:12]:
        raw = tbl[name]
        tab = [struct.unpack_from("<H", raw, off + 2 * i)[0]
               for i in range(min(ln, 8000))]
        cs = [chr(v) if 0 < v < 0x110000 else "\ufffd" for v in tab]
        text = "".join(cs[((b0 << 8) | b1) & 0x7FFF]
                       if (((b0 << 8) | b1) & 0x7FFF) < len(cs) else ""
                       for b0, b1 in _pairs(blob))
        kana = sum(1 for ch in text if 0x3040 <= ord(ch) <= 0x30FF)
        print(f"  {ln:>6d} slots cjk={cjk:>6d} {kind:5s} {name} @{off:#x}")
        print(f"         kana%={100 * kana / max(len(text), 1):5.1f}  {text[:34]!r}")
    return 0




def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "probe"
    if cmd == "probe":
        return cmd_probe()
    if cmd == "diff":
        return cmd_diff()
    if cmd == "decode":
        return cmd_decode(argv[2], argv[3])
    if cmd == "scan":
        return cmd_scan(argv[2:])
    if cmd == "atlas":
        return cmd_atlas(argv[2] if len(argv) > 2 else r"F:\sc3work\022atlas",
                         argv[3] if len(argv) > 3 else "24",
                         argv[4] if len(argv) > 4 else "0,768,5014")
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
