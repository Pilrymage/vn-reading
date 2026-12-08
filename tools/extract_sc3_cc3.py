#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- the 汉化 charset, recovered from the font atlas itself.

Findings this tool is built on (all reproduced by the sub-commands below):

* `USRDIR\\script.mpk` stores message bodies as 2-byte codes: a byte >= 0x81
  opens a code, `code & 0x7FFF` is a **glyph slot**.  Page 0x80 is
  half-width ASCII (identity), pages 0x81..0x93 are the CJK pages.
* The glyphs live in `USRDIR\\system.mpk :: font1_1.dds` (DXT5 3072x4096 =
  64 x 85 cells of 48x48).  That atlas is **not** the Japanese charset any
  more: the 汉化 patch replaced it in place, so slot N now holds a *Chinese*
  glyph.  `Game.exe` still carries the original Japanese slot->Unicode tables
  (`+0x945300`, `+0x0B5D20`), which is why decoding with them yields
  "侃渾湲湲湃坂…" junk.
* From slot ~417 on the glyphs are ordered by **Unicode** (… 417 < 。438 <
  「444 < 」445 ; 不618 < 了673 < 我1882 < 是2172 < 来2245 < 的2828 < 这3773 <
  ，5010).  So the atlas is "the characters the translation uses, sorted by
  code point", which makes an OCR + monotone-DP recovery reliable.

    python extract_sc3_cc3.py ocr      # atlas -> slot->char, writes the charmap
    python extract_sc3_cc3.py probe    # decode samples, report readability
    python extract_sc3_cc3.py write    # build the book (data.xp3 style records)
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_mpk import read_mpk                 # noqa: E402
from extract_sc3_cc import GAME, sc3_strings    # noqa: E402

CHARMAP = Path(__file__).resolve().parent / "extract_sc3_cc_charmap.py"
DESC = 32
RSIZE = 44
FONTS = [p for p in (r"C:\Windows\Fonts\msjhbd.ttc",   # 微軟正黑體 Bold: best fit
                     r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
                     r"C:\Windows\Fonts\Dengb.ttf", r"C:\Windows\Fonts\Deng.ttf",
                     r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc",
                     r"C:\Windows\Fonts\msgothic.ttc", r"C:\Windows\Fonts\msjh.ttc",
                     r"C:\Windows\Fonts\STXIHEI.TTF")
         if Path(p).exists()]
SORTED_FROM = 0x1A1      # first slot of the Unicode-ordered region (… U+2026)
PAGES = (0x8100, 0x9400)


# ------------------------------------------------------------------ atlas ---
def decode_dds(dds: bytes) -> np.ndarray:
    h, w = struct.unpack_from("<II", dds, 12)
    nblk = (w // 4) * (h // 4)
    blk = np.frombuffer(dds[128:128 + nblk * 16], dtype=np.uint8).reshape(nblk, 16)
    a0 = blk[:, 0].astype(np.float32)
    a1 = blk[:, 1].astype(np.float32)
    bits = np.zeros(nblk, dtype=np.uint64)
    for k in range(6):
        bits |= blk[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
    idx = np.stack([((bits >> np.uint64(3 * t)) & np.uint64(7)).astype(np.int64)
                    for t in range(16)])
    big = a0 > a1
    tab = np.zeros((8, nblk), dtype=np.float32)
    tab[0] = a0
    tab[1] = a1
    for k in range(2, 8):
        wgt = np.where(big, (7 - k) / 7.0, np.maximum(5 - k, 0) / 5.0)
        tab[k] = wgt * a0 + (1 - wgt) * a1
    tab[6] = np.where(big, tab[6], 0.0)
    tab[7] = np.where(big, tab[7], 255.0)
    alpha = np.take_along_axis(tab, idx, axis=0).astype(np.uint8)
    bw = w // 4
    # NB: alpha is the ink coverage, i.e. glyph pixels are *bright* here.
    return alpha.T.reshape(h // 4, bw, 4, 4).transpose(0, 2, 1, 3).reshape(h, w)


def load_atlas() -> tuple[np.ndarray, int, int]:
    raw = (GAME / "USRDIR" / "system.mpk").read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(GAME / "USRDIR" / "system.mpk")}
    o, s = ent["font1_1.dds"]
    a = decode_dds(raw[o:o + s])
    cell = 48
    return a, a.shape[1] // cell, a.shape[0] // cell


def descriptor(img: np.ndarray, thresh: int = 96) -> np.ndarray | None:
    m = img > thresh
    if m.sum() < 5:
        return None
    ys, xs = np.where(m)
    sub = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    a = np.asarray(Image.fromarray(sub).resize((DESC, DESC), Image.LANCZOS), np.float32)
    v = a.ravel()
    n = np.linalg.norm(v)
    return (v / n).astype(np.float32) if n else None


def candidates() -> list[str]:
    """GB2312 (the translation is simplified) + punctuation + kana + Latin."""
    cs: set[str] = set()
    for hi in range(0xA1, 0xF8):
        for lo in range(0xA1, 0xFF):
            try:
                c = bytes([hi, lo]).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(c) == 1:
                cs.add(c)
    for lo, hi in ((0x20, 0x7E), (0xA0, 0x24F), (0x2000, 0x206F), (0x2190, 0x22FF),
                   (0x2460, 0x27FF), (0x3000, 0x303F), (0x3040, 0x30FF),
                   (0xFE30, 0xFE4F), (0xFF00, 0xFF65)):
        cs.update(chr(c) for c in range(lo, hi + 1))
    # a few traditional forms the translation may still use
    cs.update("與這來說個們為時會發現實學國點麼樣經過還開關")
    return sorted(cs, key=ord)


def render(ch: str, fp: str) -> np.ndarray:
    img = Image.new("L", (RSIZE * 2, RSIZE * 2), 0)
    try:
        f = ImageFont.truetype(fp, RSIZE)
    except OSError:
        return np.zeros((RSIZE * 2, RSIZE * 2), np.uint8)
    ImageDraw.Draw(img).text((RSIZE, RSIZE), ch, font=f, fill=255, anchor="mm")
    return np.asarray(img)


# -------------------------------------------------------------------- ocr ---
def cmd_ocr() -> int:
    atlas, cols, rows = load_atlas()
    print(f"atlas {atlas.shape}, grid {cols}x{rows}")
    chars = candidates()
    print(f"{len(chars)} candidate chars")
    tmpl = []
    for fp in FONTS:
        rows_, keep = [], []
        for ch in chars:
            d = descriptor(render(ch, fp))
            if d is not None:
                rows_.append(d)
                keep.append(ch)
        M = np.asarray(rows_, np.float32)
        print(f"  template {Path(fp).name}: {M.shape}")
        tmpl.append((keep, M))
    allc = sorted({c for keep, _ in tmpl for c in keep}, key=ord)
    idxof = {c: i for i, c in enumerate(allc)}

    sl, D = [], []
    for s in range(0x100, PAGES[1] - 0x8000):
        r, c = divmod(s, cols)
        d = descriptor(atlas[r * 48:(r + 1) * 48, c * 48:(c + 1) * 48])
        if d is not None:
            D.append(d)
            sl.append(s)
    D = np.asarray(D, np.float32)
    print(f"{len(sl)} ink cells")

    S = np.full((len(allc), len(sl)), -1.0, np.float32)
    for keep, M in tmpl:
        sel = np.array([idxof[c] for c in keep])
        S[sel] = np.maximum(S[sel], M @ D.T)
    print("scores", S.shape)

    ANC = {0x01A1: "…", 0x0B0C: "的", 0x01B6: "。", 0x1392: "，", 0x01BC: "「",
           0x01BD: "」", 0x087C: "是", 0x02A1: "了", 0x075A: "我", 0x026A: "不",
           0x0EBD: "这", 0x08C5: "来"}
    print("independent top-1 on the known anchors:")
    for slot, want in ANC.items():
        k = sl.index(slot)
        i = int(np.argmax(S[:, k]))
        print(f"   {slot:#06x} {allc[i]!r} ({S[i, k]:.2f}) want {want!r}")

    start = next(i for i, s in enumerate(sl) if s >= SORTED_FROM)
    cells = len(sl) - start
    print(f"monotone region: {cells} cells from slot {sl[start]:#x}")

    Sr = S[:, start:]
    # sharpen: softmax over candidates so the DP follows the best shape match
    T = 0.010
    Sr = np.exp((Sr - Sr.max(axis=0, keepdims=True)) / T)
    Sr /= Sr.max(axis=0, keepdims=True)
    neg = -1e9
    M2 = len(allc)
    dp = Sr[:, 0].copy()
    bps = np.empty((cells - 1, M2), np.int16)
    for k in range(1, cells):
        runmax = np.maximum.accumulate(dp)
        runarg = np.maximum.accumulate(np.where(dp >= runmax, np.arange(M2), -1))
        prev = np.r_[neg, runmax[:-1]]
        prei = np.r_[-1, runarg[:-1]]
        bps[k - 1] = prei.astype(np.int16)
        dp = Sr[:, k] + prev
    j = int(np.argmax(dp))
    print(f"final dp={dp[j]:.1f} at cand {j} {allc[j]!r}")
    seq = [j]
    for b in reversed(bps):
        j = int(b[j])
        seq.append(j)
    seq.reverse()

    m: dict[int, str] = {}
    for k in range(start):
        i = int(np.argmax(S[:, k]))
        if S[i, k] > 0.30:
            m[sl[k]] = allc[i]
    for k, ci in enumerate(seq):
        m[sl[start + k]] = allc[ci]
    vals = [ord(v) for k, v in sorted(m.items()) if k >= SORTED_FROM]
    bad = sum(1 for a, b in zip(vals, vals[1:]) if b <= a)
    print(f"charmap {len(m)} slots, monotone violations {bad}")
    print("anchors after DP: " + " ".join(
        f"{s:#05x}={(m.get(s) or '?')}" for s in ANC))
    dump_charmap(m)
    for s in (0x1A1, 0x1B6, 0x1BC, 0x1BD, 0x26A, 0x2A1, 0x75A, 0x87C, 0x8C5,
              0xB0C, 0xEBD, 0x1392):
        print(f"   slot {s:#06x} = {m.get(s)!r}")
    return 0


def dump_charmap(m: dict[int, str]) -> Path:
    """Persist the map as `extract_sc3_cc_charmap.py` (a dense string)."""
    lo, hi = min(m), max(m)
    buf = [m.get(s, "\0") for s in range(lo, hi + 1)]
    src = ['#!/usr/bin/env python', '# -*- coding: utf-8 -*-',
           '"""022-Chaos;Child -- slot -> char, recovered from font1_1.dds (OCR).',
           '',
           f'Generated by extract_sc3_cc3.py ocr; slots {lo:#x}..{hi:#x}.',
           'The atlas is the \u6c49\u5316 font: slot == code & 0x7FFF, glyphs ordered by',
           'Unicode.  A NUL means "no glyph in the atlas".',
           '"""',
           '',
           f'BASE = {lo:#x}',
           'GLYPHS = (']
    line = ''
    for ch in buf:
        piece = '\\0' if ch == '\0' else ('\\' + ch if ch in '\\\'' else ch)
        line += piece
        if len(line) >= 96:
            src.append(f'    "{line}"')
            line = ''
    if line:
        src.append(f'    "{line}"')
    src += [')', '', '', 'def charmap() -> dict[int, str]:',
            '    return {BASE + i: c for i, c in enumerate(GLYPHS) if c != "\\0"}', '']
    CHARMAP.write_text('\n'.join(src), encoding='utf-8')
    print(f'-> {CHARMAP}')
    return CHARMAP


# ----------------------------------------------------------------- decode ---
def load_char_map() -> dict[int, str]:
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    mod = importlib.import_module("extract_sc3_cc_charmap")
    return mod.charmap()


def decode_body(blk: bytes, cmap: dict[int, str]) -> str:
    out: list[str] = []
    i, n = 0, len(blk)
    while i < n:
        c = blk[i]
        if c == 0x80 and i + 1 < n:
            out.append(chr(blk[i + 1]))
            i += 2
        elif c >= 0x81 and i + 1 < n:
            slot = ((c << 8) | blk[i + 1]) & 0x7FFF
            out.append(cmap.get(slot, ""))
            i += 2
        elif c == 0x03:
            break
        else:
            i += 1
    return "".join(out)


def cmd_probe() -> int:
    cmap = load_char_map()
    raw = (GAME / "USRDIR" / "script.mpk").read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(GAME / "USRDIR" / "script.mpk")}
    for name in ("cc_01_01.scx", "cc_02_02.scx", "cc_01_07.scx", "_system.scx"):
        if name not in ent:
            continue
        o, s = ent[name]
        ss = sc3_strings(raw[o:o + s])
        print(f"\n== {name} ({len(ss)} strings)")
        shown = 0
        for b in ss:
            t = decode_body(b, cmap)
            if len(t) >= 6:
                print(f"   {t[:70]}")
                shown += 1
            if shown >= 6:
                break
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "ocr"
    if cmd == "ocr":
        return cmd_ocr()
    if cmd == "probe":
        return cmd_probe()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
