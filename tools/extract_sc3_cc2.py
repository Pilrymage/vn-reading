#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- round 2: 从「码表」换思路到「JIS 槽位」。

上一轮结论：`script.mpk` 的文本是 2 字节码（>=0x80 起头，code&0x7FFF 当槽号），
但 Game.exe 里那两张 8000/7251 槽的 u16 表解出来不成句。本轮先做字节侦察：

    python extract_sc3_cc2.py recon         # 原始串 + 码位直方图
    python extract_sc3_cc2.py jis           # 按 JIS X 0208 排字当码表试解
    python extract_sc3_cc2.py installer      # 7z / LZMA / bsdiff 侦察
    python extract_sc3_cc2.py launcher       # Launcher_ch.exe 的 u16 段核对
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract_sc3_cc import GAME, iter_mpkup, sc3_strings  # noqa: E402
from engine_mpk import read_mpk                            # noqa: E402

ZIPWORK = Path(r"F:\sc3work\022zip")


def mpk_entries(name: str = "script.mpk"):
    p = GAME / "USRDIR" / name
    raw = p.read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(p)}
    return raw, ent


def codes_of(blk: bytes):
    """Yield (code, is_2byte_pos) for a message body."""
    i, n = 0, len(blk)
    while i < n:
        if blk[i] >= 0x80 and i + 1 < n:
            yield (blk[i] << 8) | blk[i + 1]
            i += 2
        else:
            i += 1


# ---------------------------------------------------------------- recon ----
def cmd_recon() -> int:
    raw, ent = mpk_entries()
    name = "cc_01_01.scx"
    o, s = ent[name]
    blob = raw[o:o + s]
    idx_start, idx_end = struct.unpack_from("<II", blob, 4)
    offs = [struct.unpack_from("<I", blob, o_)[0]
            for o_ in range(idx_start, idx_end, 4)]
    print(f"{name}: {len(offs)} strings, heap {offs[0]:#x}..{len(blob):#x}")
    for k in range(8):
        b = blob[offs[k]:offs[k + 1] if k + 1 < len(offs) else len(blob)]
        print(f"  [{k}] {len(b):5d} B  {b[:48].hex(' ')}")
    hist = collections.Counter()
    hi = collections.Counter()
    total = 0
    for n_, (o_, s_) in ent.items():
        for b in sc3_strings(raw[o_:o_ + s_]):
            for c in codes_of(b):
                hist[c & 0x7FFF] += 1
                hi[c >> 8] += 1
                total += 1
    print(f"\nall 216 scx: {total} 2-byte codes, "
          f"{len(hist)} distinct (masked), {len(hi)} distinct high bytes")
    print("  high byte top20:",
          " ".join(f"{k:#04x}:{v}" for k, v in hi.most_common(20)))
    print("  masked top20:",
          " ".join(f"{k}:{v}" for k, v in hist.most_common(20)))
    print("  masked range:", min(hist), "..", max(hist))
    print("  masked < 96 share: %.1f%%"
          % (100 * sum(v for k, v in hist.items() if k < 96) / total))
    return 0


# ------------------------------------------------------------ jis table ----
def jis0208_table() -> list[str]:
    """Slot -> char for a JIS X 0208 layout (94 rows x 94 cells), row-major.

    Cell order is the kuten order used by the font atlas: index 0 = 0x2121.
    """
    out = []
    for row in range(1, 95):
        for cell in range(1, 95):
            b = bytes([row + 0x80, cell + 0x80])
            try:
                out.append(b.decode("euc_jp"))
            except UnicodeDecodeError:
                out.append("\ufffd")
    return out


def jis0208_flat() -> list[str]:
    """JIS X 0208 in the *font* order: level-1 kanji first, then level-2.

    The atlas at font1_1.dds starts 亜唖娃阿哀愛挨姶逢葵 = kuten 16-01 onward,
    i.e. rows 16..47 (level 1) then 48..84 (level 2) then the rest.
    """
    t = jis0208_table()
    order = list(range(16, 48)) + list(range(48, 85)) + \
        list(range(1, 9)) + list(range(9, 16)) + list(range(85, 95))
    out = []
    for row in order:
        base = (row - 1) * 94
        out.extend(t[base:base + 94])
    return out


def score(text: str) -> tuple[float, float, str]:
    """Fitness: common-Chinese-char share minus junk share."""
    common = set("的一是不了在人有我他这为之大来以个中上们到说国和地也子时"
                 "道出而要于就下得可你年生自会那后能对着事其里所去行过家十用"
                 "发天如然作方成者多日都三小军二无同么经法当起与好看学进种将"
                 "还分此心前面又定见只主没公从")
    tot = max(len(text), 1)
    hit = sum(1 for c in text if c in common)
    bad = sum(1 for c in text
              if c == "\ufffd" or 0x3040 <= ord(c) <= 0x30FF
              or 0xE000 <= ord(c) <= 0xF8FF or ord(c) < 0x20)
    return hit / tot, bad / tot, text[:40]


def cmd_jis() -> int:
    raw, ent = mpk_entries()
    cands = []
    flat_lv = jis0208_flat()
    for lead in (0, 96, 128, 224, 256, 512):
        cands.append((f"level-order +{lead}", [""] * lead + flat_lv))
    for name, tab in cands:
        print(f"\n== {name} ({len(tab)} slots)")
        texts = []
        for nm in ("cc_01_01.scx", "cc_02_02.scx"):
            o, s = ent[nm]
            for b in sc3_strings(raw[o:o + s])[:6]:
                texts.append("".join(
                    tab[c & 0x7FFF] if (c & 0x7FFF) < len(tab) else "\ufffd"
                    for c in codes_of(b)))
        for t in texts[:6]:
            f, bad, head = score(t)
            print(f"   fit={f:.2f} junk={bad:.2f} {head!r}")
    return 0


# ----------------------------------------------------------- installer ----
MAGICS = {
    b"BSDIFF40": "bsdiff",
    b"BSDIFF4": "bsdiff",
    b"\xfd7zXZ\x00": "xz",
    b"5d\x00\x00": "lzma-5d",
    b"\x89LZO": "lzo",
    b"MSCF": "cab",
    b"nsis": "nsis-nullsoft",
    b"Inno": "inno",
    b"\x28\xb5\x2f\xfd": "zstd",
    b"7z\xbc\xaf\x27\x1c": "7z",
    b"\x1f\x8b\x08": "gzip",
    b"PK\x03\x04": "zip",
    b"Rar!": "rar",
}


def find_magics(blob: bytes, label: str) -> dict[str, list[int]]:
    hits: dict[str, list[int]] = {}
    for m, name in MAGICS.items():
        start, pos = 0, []
        while True:
            i = blob.find(m, start)
            if i < 0:
                break
            pos.append(i)
            start = i + 1
            if len(pos) > 40:
                break
        if pos:
            hits[name] = pos
    if hits:
        print(f"  {label:44s} {len(blob):>9d} B  " +
              " ".join(f"{k}x{len(v)}@{v[0]:#x}" for k, v in hits.items()))
    return hits


def cmd_installer() -> int:
    inst = GAME / "CC汉化补丁安装程序.exe"
    blob = inst.read_bytes()
    print(f"installer {inst.name}  {len(blob)} B")
    print("  magics:", find_magics(blob, inst.name))
    # PE section table
    pe = struct.unpack_from("<I", blob, 0x3C)[0]
    nsec = struct.unpack_from("<H", blob, pe + 6)[0]
    opt = struct.unpack_from("<H", blob, pe + 20)[0]
    print(f"  PE @{pe:#x} sections={nsec} optsize={opt}")
    sec = pe + 24 + opt
    for k in range(nsec):
        b = sec + 40 * k
        nm = blob[b:b + 8].rstrip(b"\0").decode("latin1")
        vsz, va, rsz, rp = struct.unpack_from("<IIII", blob, b + 8)
        print(f"    {nm:10s} va={va:#09x} vsz={vsz:#09x} raw={rp:#09x}+{rsz}")
    for z in sorted((GAME / "CC-PC汉化补丁").iterdir()):
        if z.suffix.lower() in {".zip", ".rar"}:
            try:
                b = z.read_bytes()
            except OSError as e:
                print(f"  {z.name}: {e}")
                continue
            find_magics(b, z.name)
            # zip directory: look at the name list
            if b[:4] == b"PK\x03\x04":
                import zipfile
                try:
                    names = zipfile.ZipFile(z).namelist()
                    print(f"    zip names: {names}")
                except Exception as e:  # noqa: BLE001
                    print(f"    zip error {e}")
    return 0


# ------------------------------------------------------------ launcher ----
def cmd_launcher() -> int:
    for p in (ZIPWORK / "Launcher_ch.exe", GAME / "Launcher.exe"):
        if not p.exists():
            print(f"  missing {p}")
            continue
        blob = p.read_bytes()
        print(f"\n{p.name} {len(blob)} B")
        best = []
        i, n = 0, len(blob) // 2
        while i < n:
            if 0x4E00 <= struct.unpack_from("<H", blob, 2 * i)[0] <= 0x9FFF:
                j = i
                while j < n and 0x4E00 <= struct.unpack_from(
                        "<H", blob, 2 * j)[0] <= 0x9FFF:
                    j += 1
                if j - i >= 200:
                    best.append((2 * i, j - i))
                i = max(j, i + 1)
            else:
                i += 1
        print(f"  CJK-u16LE runs >=200: {[(hex(o), l) for o, l in best[:6]]}")
        for off, ln in best[:3]:
            le = [struct.unpack_from("<H", blob, off + 2 * k)[0]
                  for k in range(min(ln, 20))]
            be = [(v >> 8) | ((v & 0xFF) << 8) for v in le]
            print(f"   @{off:#x} n={ln}")
            print(f"     LE: {''.join(chr(v) for v in le)!r}")
            print(f"     BE: {''.join(chr(v) for v in be)!r}")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "recon"
    return {"recon": cmd_recon, "jis": cmd_jis,
            "installer": cmd_installer, "launcher": cmd_launcher}[cmd]()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
