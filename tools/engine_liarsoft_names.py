#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Liar-soft speaker slots (`^gNNN`) -> the character names the game displays.

Where the names live (established 2026-11-29 from the 039/043 game data)
-----------------------------------------------------------------------
`^gNNN` inside a `.gsc` text chunk is the *speaker slot*, not a name.  Nothing
in the script packs, the executables or the save files stores a name string:

* all `.gsc` payloads of 039/043 -- zero standalone name strings (039 has no
  Japanese text outside the dialogue chunks at all);
* `赫炎のインガノック.exe` / `Forest.exe` -- no ギー/キーア/ルアハ/アティ/サラ/
  ケルカン in cp932 *or* UTF-16; the string table only has paths
  (`.\\grps\\%04d`, `.\\gf`, `%s\\%s%02d.wcg`, `%s\\%d\\%04d.wav`, ...);
* every `.xfl` index of both titles -- only `.gsc` / `.wcg` / `.lwg` / `.msk` /
  `.wav` entries, no char/cast/csv/dat table.

The name is a *picture*: `grps.xfl` holds `gfNNN.wcg`, one 200x30 (039) /
174x29 (043) bitmap per slot, and `gf001.wcg` literally renders `【ギー】`.
`gf996`/`gf997`/`gf999` are blank (no name shown) and `gf998` says `Error!`,
which is why those slots stay unmapped.

`decode_wcg` below decodes the WCG container: 16-byte header (`WGg?` + flags +
width + height) followed by two palette-RLE bitstreams that fill the low half
(R,A) and the high half (B,G) of a 32-bit surface.  It follows GARbro's
`ArcFormats/Liar/ImageWCG.cs` and arc_unpacker's `cg_decompress`
(msb-first bit reader, variable-length palette index, run flag + 4-bit count).

The `SLOTS` tables are the transcriptions of those plates.  Re-check one with:

    python engine_liarsoft_names.py --dump F:\\Galgame\\_extract\\039-Sekien no Inganock

which writes the plates as PNGs so the transcription can be re-read by eye.
"""
from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
import sys

sys.path.insert(0, str(HERE))
import engine_liarsoft as E  # noqa: E402

WCG_HEADER = 16


# --------------------------------------------------------------------------
# WCG image decoder
# --------------------------------------------------------------------------

class _Bits:
    """MSB-first bit reader over a byte buffer."""

    __slots__ = ("d", "pos", "cur", "byte")

    def __init__(self, d: bytes, pos: int):
        self.d, self.pos, self.cur, self.byte = d, pos, 0, 0

    def bit(self) -> int:
        if self.cur == 0:
            self.byte = self.d[self.pos]
            self.pos += 1
            self.cur = 8
        self.cur -= 1
        return (self.byte >> self.cur) & 1

    def get(self, n: int) -> int:
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v


def _get_index(bs: _Bits, count: int, limit: int) -> int:
    """Variable-length palette index (GARbro ImageWCG.Reader.GetIndex)."""
    if count == 1:
        return bs.bit()
    c = count - 1
    if c < limit:
        return (1 << c) | bs.get(c)
    while bs.bit():
        if c >= 0x10:
            raise ValueError("bad palette index length")
        c += 1
    return (1 << c) | bs.get(c)


def _unpack_block(d: bytes, ptr: int, dst: bytearray, offset: int, npix: int) -> int:
    """Decode one palette-RLE block into `dst` at byte offset 0 or 2 of each pixel."""
    unpacked, data_size, index_count = struct.unpack_from("<IiH", d, ptr)
    if unpacked != npix * 2:
        raise ValueError(f"WCG block at {ptr}: size {unpacked} != {npix * 2}")
    if index_count == 0:
        raise ValueError(f"WCG block at {ptr}: empty palette")
    palette = struct.unpack_from(f"<{index_count}H", d, ptr + 12)
    data_pos = ptr + 12 + index_count * 2
    small = index_count < 0x1002          # <=0x1000 entries use the short code
    limit = 6 if small else 14
    bit_len = 3 if small else 4
    bs = _Bits(d, data_pos)
    edi = offset
    left = npix
    while left > 0:
        run = 1
        ln = bs.get(bit_len)
        if ln == 0:                        # repeat flag: 4-bit run length - 2
            run = bs.get(4) + 2
            ln = bs.get(bit_len)
        if ln == 0:
            raise ValueError("bad index length in WCG stream")
        idx = _get_index(bs, ln, limit)
        if idx >= index_count:
            raise ValueError(f"WCG palette index {idx} >= {index_count}")
        if run > left:
            raise ValueError("WCG run overflows the image")
        left -= run
        word = palette[idx]
        lo, hi = word & 0xFF, word >> 8
        for _ in range(run):
            dst[edi] = lo
            dst[edi + 1] = hi
            edi += 4
    return data_pos + data_size


def decode_wcg(data: bytes) -> tuple[int, int, bytearray]:
    """`gfNNN.wcg` bytes -> (width, height, BGRA surface).

    Two bitstreams fill a 32-bit surface: the first carries (R, A) in bytes
    2..3, the second (B, G) in bytes 0..1; the stored alpha is inverted.
    """
    w, h = struct.unpack_from("<II", data, 8)
    npix = w * h
    dst = bytearray(npix * 4)
    nxt = _unpack_block(data, WCG_HEADER, dst, 2, npix)
    _unpack_block(data, nxt, dst, 0, npix)
    for i in range(3, len(dst), 4):
        dst[i] = (~dst[i]) & 0xFF
    return w, h, dst


def write_png(path: str | Path, w: int, h: int, bgra: bytearray,
              bg: tuple[int, int, int] = (0, 0, 0)) -> Path:
    """Save a decoded plate as RGB PNG composited over `bg` (for eyeballing)."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            i = (y * w + x) * 4
            a = bgra[i + 3]
            rgb = bytes((
                bgra[i + 2] * a // 255 + bg[0] * (255 - a) // 255,
                bgra[i + 1] * a // 255 + bg[1] * (255 - a) // 255,
                bgra[i] * a // 255 + bg[2] * (255 - a) // 255,
            ))
            raw += rgb

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    out = Path(path)
    out.write_bytes(png)
    return out


def read_xfl_entry(path: str | Path, name: str) -> bytes:
    """Read one entry out of a plaintext `.xfl` without loading the whole pack.

    `grps.xfl` is 114 MB for 039, and only the ~50 `gfNNN.wcg` plates matter.
    """
    with open(path, "rb") as f:
        magic, index_bytes, n = struct.unpack("<III", f.read(12))
        if magic != E.XFL_MAGIC:
            raise ValueError(f"{path}: not a plaintext XFL")
        index = f.read(index_bytes)
        for i in range(n):
            off = i * E.XFL_ENTRY
            entry = index[off:off + E.XFL_NAME].split(b"\0")[0].decode("cp932", "replace").strip()
            if entry != name:
                continue
            o, s = struct.unpack_from("<II", index, off + E.XFL_NAME)
            f.seek(12 + index_bytes + o)
            return f.read(s)
    raise KeyError(f"{path}: no entry {name}")


PLATE_NAME = "gf{:03d}.wcg"


def xfl_index(path: str | Path) -> list[str]:
    """Entry names of a plaintext `.xfl`, header + index only."""
    with open(path, "rb") as f:
        magic, index_bytes, n = struct.unpack("<III", f.read(12))
        if magic != E.XFL_MAGIC:
            raise ValueError(f"{path}: not a plaintext XFL")
        index = f.read(index_bytes)
    names = []
    for i in range(n):
        off = i * E.XFL_ENTRY
        nm = index[off:off + E.XFL_NAME].split(b"\0")[0].decode("cp932", "replace").strip()
        if nm:
            names.append(nm)
    return names


def read_plates(root_dir: str | Path, slots: list[str] | None = None) -> dict[str, tuple[int, int, bytearray]]:
    """{slot: (w, h, bgra)} for every `gfNNN.wcg` plate of one extracted title."""
    grps = Path(root_dir) / "grps.xfl"
    rows = [n for n in xfl_index(grps) if n.startswith("gf") and n.endswith(".wcg")]
    if slots is not None:
        keep = set(slots)
        rows = [n for n in rows if n[2:5] in keep]
    out: dict[str, tuple[int, int, bytearray]] = {}
    for nm in sorted(rows):
        out[nm[2:5]] = decode_wcg(read_xfl_entry(grps, nm))
    return out


# --------------------------------------------------------------------------
# slot -> name, transcribed from the plates
# --------------------------------------------------------------------------

# 039-Sekien no Inganock, grps.xfl: gf001..gf052 + gf996..gf999
SLOTS_039 = {
    "001": "ギー",
    "002": "キーア",
    "003": "アティ",
    "004": "ルアハ",
    "005": "イル",
    "006": "アリサ",
    "007": "スタニスワフ",
    "008": "くろぎぬの子",
    "009": "ヴォネガット",
    "010": "老人",
    "011": "アグネス",
    "012": "フランシスカ",
    "013": "アグネス＆フランシスカ",
    "014": "ランドルフ",
    "015": "エラリィ",
    "016": "デビッド",
    "017": "大公爵",
    "018": "時計の男",
    "019": "レムル・レムル",
    "020": "ゴーレム",
    "021": "機関精霊",
    "022": "パル",
    "023": "ルポ",
    "024": "ポルン",
    "025": "子供たち",
    "026": "ミース",
    "027": "ケルカン",
    "028": "下層人",
    "029": "《蜥蜴》の男",
    "030": "《熊鬼》の男",
    "031": "都市職員",
    "032": "機関エモリモト",
    "034": "サレム",
    "035": "カラス",
    "036": "上層兵",
    "037": "女性貴族",
    "038": "男性貴族",
    "039": "サラ",
    "040": "ドロシー",
    "041": "ペトロヴナ",
    "042": "マグダル",
    "043": "少年",
    "044": "クルツ",
    "045": "《虫蟲》の子供",
    "046": "スミス",
    "047": "革の靴",
    "048": "下層民",
    "049": "缶詰",
    "050": "自動人形",
    "051": "バンダースナッチ",
    "052": "ヨシュア",
}

# 039-Sekien no Inganock FVR CN, inganock_FVR_cn.xfl grps\gfNNN.wcg
SLOTS_039_CN = {
    "001": "寂",
    "002": "琪雅",
    "003": "艾缇",
    "004": "露尔哈",
    "005": "尼亚诺",
    "006": "阿丽莎",
    "007": "斯坦尼斯夫",
    "008": "くろぎぬの子",
    "009": "冯古内特",
    "010": "老人",
    "011": "阿格尼丝",
    "012": "弗朗西斯卡",
    "013": "阿格尼丝&弗朗西斯卡",
    "014": "伦道夫",
    "015": "埃勒里",
    "016": "デビッド",
    "017": "大公爵",
    "018": "时计之男",
    "019": "珞姆·雷姆珞",
    "020": "魔像",
    "021": "机关精灵",
    "022": "帕尔",
    "023": "卢波",
    "024": "保伦",
    "025": "孩子们",
    "026": "密斯",
    "027": "凯尔",
    "028": "下层人",
    "029": "《蜥蜴》男性",
    "030": "《熊鬼》男性",
    "031": "都市职员",
    "032": "机关工森本",
    "033": "？？？",
    "034": "撒冷",
    "035": "鸦",
    "036": "上层兵",
    "037": "女性贵族",
    "038": "男性贵族",
    "039": "萨拉",
    "040": "多萝茜",
    "041": "佩特罗娜",
    "042": "玛格达鲁",
    "043": "少年",
    "044": "科鲁西",
    "045": "《虫蟲》的小孩",
    "046": "史密斯",
    "047": "皮靴",
    "048": "下层民",
    "049": "罐头",
    "050": "自动人偶",
    "051": "Bandersnatch",
    "052": "约西亚",
    "053": "女服务生",
    "061": "Oona",
}

# 041-Shikkoku no Sharnoth FVR CN, sharnoth_FVR_cn.xfl grps\gfNNN.wcg
SLOTS_041_CN = {
    "001": "玛丽",
    "002": "M",
    "003": "夏莉",
    "004": "安吉",
    "005": "莫兰",
    "006": "克劳迪娅",
    "007": "贝尔",
    "008": "恰佩克",
    "009": "唐娜",
    "010": "哈德逊夫人",
    "011": "霍华德",
    "012": "阿瑟",
    "013": "凯恩斯",
    "014": "亨利",
    "015": "扎克",
    "016": "海因茨",
    "017": "泪之少女",
    "018": "法涅尔",
    "019": "男",
    "020": "福尔摩斯",
    "021": "简",
    "022": "奥尼尔",
    "023": "雷斯瑞德",
    "024": "巴伦",
    "025": "影子人",
    "026": "教授",
    "027": "狮子",
    "028": "丘吉尔",
    "029": "瓦欧拉",
    "030": "？？？",
    "031": "电信声音",
    "032": "凯恩斯与亨利",
    "033": "伯爵",
    "034": "亨利·欧文",
    "035": "布拉姆",
    "036": "博士",
    "037": "面具",
    "038": "艾利",
    "039": "魔女",
    "040": "少女",
}

# 043-Forest, grps.xfl: gf001..gf043 + gf051..gf055 + gf999
SLOTS_043 = {
    "001": "灰流",
    "002": "アリス",
    "003": "伽子",
    "004": "雨森",
    "005": "黛",
    "006": "刈谷",
    "007": "九月",
    "008": "アマモリ",
    "010": "被告A",
    "011": "インの黒ウサギ",
    "012": "ウサギ",
    "013": "エル・アライラー",
    "014": "オベロン",
    "015": "クマ",
    "016": "グリザベラ",
    "017": "グロリアーナ",
    "018": "ソロモン",
    "019": "ダイナ",
    "020": "ダイナ？",
    "021": "チェシャ猫",
    "022": "トラー",
    "023": "トライポッド",
    "024": "トルンガ",
    "025": "ピーター",
    "026": "フリント",
    "027": "ヘイゼル",
    "028": "ベンジャミン",
    "029": "ママ",
    "030": "ミス・メアリー",
    "031": "ユニコーン",
    "032": "ライオン",
    "033": "リーピチープ",
    "034": "ロビン",
    "035": "教授",
    "036": "黒の乗り手",
    "037": "子豚",
    "038": "少年",
    "039": "白の女王",
    "040": "巣",
    "041": "驢馬",
    "042": "スキンブル",
    "043": "ガス",
    "051": "都知事",
    "052": "プレーン",
    "053": "客引き",
    "054": "店主",
    "055": "参与",
}

# slots whose plate is not a name: the engine draws nothing (996/997/999) or
# the literal placeholder / debug text below.  They are deliberately *not*
# mapped: `角色996` stays `角色996`.
UNNAMED = {
    "039-Sekien no Inganock": {
        "033": "？　？　？",     # "unknown person" placeholder on the plate
        "996": "",               # blank plate (clock/SFX lines)
        "997": "",               # blank plate
        "998": "Error!",         # debug plate, never used by the scripts
        "999": "",               # no name: narration
    },
    "043-Forest": {
        "009": "？　？　？",     # "unknown person" placeholder on the plate
        "999": "",               # no name: narration
    },
}

SLOTS = {
    "039-Sekien no Inganock": SLOTS_039,
    "043-Forest": SLOTS_043,
}

# plates are read from these extracted trees; only used by --dump
TREES = {
    "039-Sekien no Inganock": Path(r"F:\Galgame\_extract\039-Sekien no Inganock"),
    "043-Forest": Path(r"F:\Galgame\_extract\043-Forest"),
}


def slot_of(speaker: str) -> str | None:
    """`角色027` -> `027`.

    The extractor's `^g(\\d{2,4})` tag also eats one *full-width* digit that
    belongs to the text (`^g001` + `１年後` becomes `角色001１`, and the `１` is
    lost from the line), so a trailing run of full-width digits is stripped to
    recover the real slot.  The text itself is left untouched here.
    """
    if not speaker or not speaker.startswith("角色"):
        return None
    rest = speaker[2:]
    while rest and "\uff10" <= rest[-1] <= "\uff19":
        rest = rest[:-1]
    if len(rest) == 3 and rest.isdigit():
        return rest
    return None


def name_for(root: str, speaker: str) -> str | None:
    """The displayed character name for a slot speaker, or None if none exists."""
    table = SLOTS.get(root)
    if not table:
        return None
    slot = slot_of(speaker)
    if slot is None:
        return None
    return table.get(slot)


def main() -> int:
    ap = argparse.ArgumentParser(description="decode Liar-soft gfNNN.wcg name plates")
    ap.add_argument("--dump", metavar="EXTRACT_DIR", default="",
                    help="extracted title dir containing grps.xfl")
    ap.add_argument("--root", default="", help="record root, e.g. 039-Sekien no Inganock")
    ap.add_argument("--out", default="", help="output dir for the PNGs (default: cwd)")
    args = ap.parse_args()

    tree = Path(args.dump or TREES.get(args.root, ""))
    if not tree or not (tree / "grps.xfl").exists():
        ap.error("need --dump <dir with grps.xfl> or --root with a known tree")
    out = Path(args.out) if args.out else Path.cwd()
    out.mkdir(parents=True, exist_ok=True)
    plates = read_plates(tree)
    for slot in sorted(plates):
        w, h, bgra = plates[slot]
        p = write_png(out / f"gf{slot}.png", w, h, bgra)
        print(f"  {slot}  {w}x{h}  {p}")
    print(f"{len(plates)} plates -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
