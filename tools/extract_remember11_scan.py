# -*- coding: utf-8 -*-
"""Remember 11（020）剧本真身搜索：两个 exe 里到底有没有对白。

背景：原始 RAR 里 `File/mac.afs` 就是 0 字节（archive 条目 size=0），
`file.dir` 却列了它，所以要么发布物确实缺剧本，要么剧本被塞进中文补丁 exe。

判据：真有对白就会成片出现「包含常用虚词的中文句子」或「含助词的日文句子」，
而字体表/字符映射表只会出现按码位排序的单字堆（`、。」）＞】`）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(r"F:\Galgame\_extract\020-Remember 11")

CJK = "\u4e00-\u9fff"
HAN_RUN = re.compile(rf"(?:[{CJK}][\u3000-\u303f\uff01-\uff60{CJK}]{{5,}})")
KANA_RUN = re.compile(r"[\u3040-\u30ff\u3000-\u303f\uff01-\uff60"
                      rf"{CJK}]{{6,}}")

CN_HINTS = set("的了是我你他她在不这那有就都也很对吧呢吗啊个为什么怎么")
JP_HINTS = set("のはをにでたがしからまでないですますよねか")

# 排序字体表特征：大量相邻全角标点
FONT_HINT = re.compile(r"[、。」）＞】｝”]|ＡＢＣＤ|１２３４|ａｂｃｄ")


def runs(text: str, pat: re.Pattern) -> list[tuple[int, str]]:
    return [(m.start(), m.group()) for m in pat.finditer(text)]


def score(s: str, hints: set[str]) -> float:
    hit = sum(1 for c in s if c in hints)
    return hit / max(len(s), 1)


def scan_exe(p: Path) -> None:
    b = p.read_bytes()
    print(f"\n=== {p.name} {len(b):,} B ===")
    for probe in (b"mac.afs", b".afs", b"Seen", b"SEEN", b"Script", b"script",
                  b"SDR\0", b"LNK\0", b"init.bin", b"file.dir", b"KID",
                  b"Remember", b"\x02\x03\x00\x0e\x05\x80\x00\x00"):
        n = b.count(probe)
        if n:
            print(f"   {probe!r}: {n}")

    for enc, pat, hints, label in (
        ("gbk", HAN_RUN, CN_HINTS, "GBK 中文句子"),
        ("cp932", KANA_RUN, JP_HINTS, "CP932 日文句子"),
    ):
        text = b.decode(enc, "replace")
        cands = [(off, s) for off, s in runs(text, pat)
                 if len(s) >= 6 and not FONT_HINT.search(s) and score(s, hints) >= 0.15]
        cands.sort(key=lambda x: -len(x[1]))
        print(f"   {label}: {len(cands)} 条")
        for off, s in cands[:10]:
            print(f"     @{off:#08x} len={len(s):>3} {s[:60]}")


def scan_afs(p: Path) -> None:
    """看 AFS 条目里有没有文本型成员。"""
    import struct
    b = p.read_bytes()
    if b[:4] != b"AFS\0":
        print(f"\n=== {p.name} {len(b):,} B 非 AFS ===")
        return
    n = struct.unpack_from("<I", b, 4)[0]
    print(f"\n=== {p.name} {len(b):,} B entries={n} ===")
    texty = 0
    for i in range(min(n, 20000)):
        off, size = struct.unpack_from("<II", b, 8 + i * 8)
        if off + 8 > len(b):
            continue
        head = b[off:off + 16]
        if head[:4] in (b"LNK\0", b"AFS\0", b"SDR\0"):
            print(f"   [{i}] off={off} size={size} nested={head[:4]!r}")
        # SJIS 文本比例
        seg = b[off:off + min(size, 4096)]
        if size < 4096:
            continue
        txt = seg.decode("cp932", "replace")
        kana = sum(1 for c in txt if "\u3040" <= c <= "\u30ff")
        if kana > 40:
            texty += 1
            if texty <= 5:
                print(f"   [{i}] off={off} size={size} kana={kana} {txt[:40]!r}")
    print(f"   text-ish entries: {texty}")


def main() -> None:
    for name in ("R11_chs.exe", "r11_sc_beta.exe"):
        p = ROOT / name
        if p.exists():
            scan_exe(p)
    for name in ("etc.afs",):
        p = ROOT / "File" / name
        if p.exists():
            scan_afs(p)


if __name__ == "__main__":
    sys.exit(main())
