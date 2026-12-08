#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SiglusEngine `Scene.pck` / `Scene.chs` / `SceneZH.pck` container decoder.

Layout reverse-engineered from xmoezzz/siglus_rs (MIT-ish, public source):
  crates/siglus_assets/src/scene_pck.rs   -> `S_tnm_pack_scn_header` (23 x i32)
  crates/siglus_assets/src/lzss.rs        -> Siglus LZSS
  crates/siglus_assets/src/keys.rs        -> SCENE_KEY (256 B, "easy angou")
  crates/siglus_ss_decompiler/src/scene.rs -> `S_tnm_scn_header` (33 x i32)

Pack header (all little-endian i32, 92 bytes):
   0 header_size                       (= 92)
   1 inc_prop_list_ofs            2 inc_prop_cnt
   3 inc_prop_name_index_list_ofs 4 inc_prop_name_index_cnt
   5 inc_prop_name_list_ofs       6 inc_prop_name_cnt
   7 inc_cmd_list_ofs             8 inc_cmd_cnt
   9 inc_cmd_name_index_list_ofs 10 inc_cmd_name_index_cnt
  11 inc_cmd_name_list_ofs       12 inc_cmd_name_cnt
  13 scn_name_index_list_ofs     14 scn_name_index_cnt
  15 scn_name_list_ofs           16 scn_name_cnt
  17 scn_data_index_list_ofs     18 scn_data_index_cnt
  19 scn_data_list_ofs           20 scn_data_cnt
  21 scn_data_exe_angou_mod      22 original_source_header_size

Every `*_index_list` is an array of 8-byte `(i32 offset, i32 size)` pairs; string
pools are UTF-16LE addressed in *character* units, so byte = base + offset*2.

Scene blob = raw ^ SCENE_KEY[i % 256] ( ^ exe_key16[i % 16] when a per-game
16-byte key is known), then Siglus LZSS: `[u32 arc_size][u32 org_size]` + flag
byte per up-to-8 tokens; flag bit 1 = literal, 0 = 16-bit token
`offset = token >> 4`, `length = (token & 0xF) + 2`.

Decompressed scene = `S_tnm_scn_header` (33 x i32, header_size == 132) holding a
UTF-16LE string pool. Strings are XORed per logical index with
`key = (28807 * index) & 0xFFFF` ("Xor" codec) or stored plain.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

SCENE_KEY = bytes([
    0x70, 0xF8, 0xA6, 0xB0, 0xA1, 0xA5, 0x28, 0x4F, 0xB5, 0x2F, 0x48, 0xFA, 0xE1, 0xE9, 0x4B, 0xDE,
    0xB7, 0x4F, 0x62, 0x95, 0x8B, 0xE0, 0x03, 0x80, 0xE7, 0xCF, 0x0F, 0x6B, 0x92, 0x01, 0xEB, 0xF8,
    0xA2, 0x88, 0xCE, 0x63, 0x04, 0x38, 0xD2, 0x6D, 0x8C, 0xD2, 0x88, 0x76, 0xA7, 0x92, 0x71, 0x8F,
    0x4E, 0xB6, 0x8D, 0x01, 0x79, 0x88, 0x83, 0x0A, 0xF9, 0xE9, 0x2C, 0xDB, 0x67, 0xDB, 0x91, 0x14,
    0xD5, 0x9A, 0x4E, 0x79, 0x17, 0x23, 0x08, 0x96, 0x0E, 0x1D, 0x15, 0xF9, 0xA5, 0xA0, 0x6F, 0x58,
    0x17, 0xC8, 0xA9, 0x46, 0xDA, 0x22, 0xFF, 0xFD, 0x87, 0x12, 0x42, 0xFB, 0xA9, 0xB8, 0x67, 0x6C,
    0x91, 0x67, 0x64, 0xF9, 0xD1, 0x1E, 0xE4, 0x50, 0x64, 0x6F, 0xF2, 0x0B, 0xDE, 0x40, 0xE7, 0x47,
    0xF1, 0x03, 0xCC, 0x2A, 0xAD, 0x7F, 0x34, 0x21, 0xA0, 0x64, 0x26, 0x98, 0x6C, 0xED, 0x69, 0xF4,
    0xB5, 0x23, 0x08, 0x6E, 0x7D, 0x92, 0xF6, 0xEB, 0x93, 0xF0, 0x7A, 0x89, 0x5E, 0xF9, 0xF8, 0x7A,
    0xAF, 0xE8, 0xA9, 0x48, 0xC2, 0xAC, 0x11, 0x6B, 0x2B, 0x33, 0xA7, 0x40, 0x0D, 0xDC, 0x7D, 0xA7,
    0x5B, 0xCF, 0xC8, 0x31, 0xD1, 0x77, 0x52, 0x8D, 0x82, 0xAC, 0x41, 0xB8, 0x73, 0xA5, 0x4F, 0x26,
    0x7C, 0x0F, 0x39, 0xDA, 0x5B, 0x37, 0x4A, 0xDE, 0xA4, 0x49, 0x0B, 0x7C, 0x17, 0xA3, 0x43, 0xAE,
    0x77, 0x06, 0x64, 0x73, 0xC0, 0x43, 0xA3, 0x18, 0x5A, 0x0F, 0x9F, 0x02, 0x4C, 0x7E, 0x8B, 0x01,
    0x9F, 0x2D, 0xAE, 0x72, 0x54, 0x13, 0xFF, 0x96, 0xAE, 0x0B, 0x34, 0x58, 0xCF, 0xE3, 0x00, 0x78,
    0xBE, 0xE3, 0xF5, 0x61, 0xE4, 0x87, 0x7C, 0xFC, 0x80, 0xAF, 0xC4, 0x8D, 0x46, 0x3A, 0x5D, 0xD0,
    0x36, 0xBC, 0xE5, 0x60, 0x77, 0x68, 0x08, 0x4F, 0xBB, 0xAB, 0xE2, 0x78, 0x07, 0xE8, 0x73, 0xBF,
])

PACK_HEADER_SIZE = 23 * 4
SCN_HEADER_SIZE = 33 * 4


class SiglusError(RuntimeError):
    pass


def xor_cycle_fast(data: bytes, key: bytes) -> bytes:
    n = len(key)
    if not n or not data:
        return bytes(data)
    reps = len(data) // n + 1
    stream = (key * reps)[: len(data)]
    return bytes(a ^ b for a, b in zip(data, stream))


def lzss_unpack(src: bytes, lenient: bool = True) -> bytes:
    """Siglus LZSS. `src` starts with [u32 arc_size][u32 org_size]."""
    if len(src) < 8:
        raise SiglusError("lzss: input too short")
    arc_size, org_size = struct.unpack_from("<II", src, 0)
    if org_size == 0:
        raise SiglusError("lzss: org_size=0")
    start, end = 8, (min(arc_size, len(src)) if lenient else arc_size)
    if end < start or (not lenient and end > len(src)):
        raise SiglusError(f"lzss: arc_size {arc_size} out of bounds (len={len(src)})")

    out = bytearray()
    pos = start
    while len(out) < org_size:
        if pos >= end:
            break
        flags = src[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= org_size or pos >= end:
                break
            if flags & 1:
                out.append(src[pos])
                pos += 1
            else:
                if pos + 2 > end:
                    break
                token = src[pos] | (src[pos + 1] << 8)
                pos += 2
                offset = token >> 4
                length = (token & 0x0F) + 2
                if offset == 0 or offset > len(out):
                    if lenient:
                        pos = end
                        break
                    raise SiglusError(f"lzss: bad backref offset={offset} out_len={len(out)}")
                si = len(out) - offset
                for _ in range(length):
                    if len(out) >= org_size:
                        break
                    out.append(out[si])
                    si += 1
            flags >>= 1
    if len(out) != org_size:
        raise SiglusError(f"lzss: size mismatch got={len(out)} want={org_size}")
    return bytes(out)


@dataclass
class PackHeader:
    raw: list[int]

    def __getattr__(self, item):
        idx = _PACK_FIELDS.get(item)
        if idx is None:
            raise AttributeError(item)
        return self.raw[idx]

    @property
    def ok(self) -> bool:
        return self.raw[0] == PACK_HEADER_SIZE


_PACK_FIELDS = {n: i for i, n in enumerate([
    "header_size", "inc_prop_list_ofs", "inc_prop_cnt",
    "inc_prop_name_index_list_ofs", "inc_prop_name_index_cnt",
    "inc_prop_name_list_ofs", "inc_prop_name_cnt",
    "inc_cmd_list_ofs", "inc_cmd_cnt",
    "inc_cmd_name_index_list_ofs", "inc_cmd_name_index_cnt",
    "inc_cmd_name_list_ofs", "inc_cmd_name_cnt",
    "scn_name_index_list_ofs", "scn_name_index_cnt",
    "scn_name_list_ofs", "scn_name_cnt",
    "scn_data_index_list_ofs", "scn_data_index_cnt",
    "scn_data_list_ofs", "scn_data_cnt",
    "scn_data_exe_angou_mod", "original_source_header_size",
])}


def parse_pack_header(buf: bytes, has_signature: bool = False) -> PackHeader:
    off = 8 if has_signature else 0
    if has_signature and buf[:8] != b"pack_scn":
        raise SiglusError("scene_pck: bad signature (expected pack_scn)")
    if off + PACK_HEADER_SIZE > len(buf):
        raise SiglusError("scene_pck: header truncated")
    return PackHeader([struct.unpack_from("<i", buf, off + i * 4)[0] for i in range(23)])


def read_index_list(buf: bytes, ofs: int, cnt: int) -> list[tuple[int, int]]:
    if cnt <= 0 or ofs <= 0:
        return []
    if ofs + cnt * 8 > len(buf):
        raise SiglusError(f"index list out of bounds (ofs={ofs} cnt={cnt})")
    return [struct.unpack_from("<ii", buf, ofs + i * 8) for i in range(cnt)]


def read_string_pool(buf: bytes, index_list_ofs: int, cnt: int, pool_ofs: int,
                     codec: str = "plain", xor_scale: int = 28807) -> list[str]:
    """Read a `(char_ofs, char_len)` indexed UTF-16LE pool."""
    out: list[str] = []
    for i in range(cnt):
        idx_ofs = index_list_ofs + i * 8
        if idx_ofs + 8 > len(buf):
            break
        off, size = struct.unpack_from("<ii", buf, idx_ofs)
        if off < 0 or size < 0:
            out.append("")
            continue
        start = pool_ofs + off * 2
        end = start + size * 2
        if end > len(buf) or size == 0:
            out.append("")
            continue
        raw = struct.unpack_from(f"<{size}H", buf, start)
        if codec == "xor":
            key = (xor_scale * i) & 0xFFFF
            if key:
                raw = tuple(w ^ key for w in raw)
        out.append(_u16_to_str(raw))
    return out


def _u16_to_str(words) -> str:
    buf = bytearray()
    for w in words:
        if w == 0:
            break
        buf += struct.pack("<H", w)
    return buf.decode("utf-16le", "replace")


@dataclass
class SceneHeader:
    raw: list[int]

    def __getattr__(self, item):
        idx = _SCN_FIELDS.get(item)
        if idx is None:
            raise AttributeError(item)
        return self.raw[idx]

    @property
    def ok(self) -> bool:
        return self.raw[0] == SCN_HEADER_SIZE


_SCN_FIELDS = {n: i for i, n in enumerate([
    "header_size", "scn_ofs", "scn_size",
    "str_index_list_ofs", "str_index_cnt", "str_list_ofs", "str_cnt",
    "label_list_ofs", "label_cnt",
    "z_label_list_ofs", "z_label_cnt",
    "cmd_label_list_ofs", "cmd_label_cnt",
    "scn_prop_list_ofs", "scn_prop_cnt",
    "scn_prop_name_index_list_ofs", "scn_prop_name_index_cnt",
    "scn_prop_name_list_ofs", "scn_prop_name_cnt",
    "scn_cmd_list_ofs", "scn_cmd_cnt",
    "scn_cmd_name_index_list_ofs", "scn_cmd_name_index_cnt",
    "scn_cmd_name_list_ofs", "scn_cmd_name_cnt",
    "call_prop_name_index_list_ofs", "call_prop_name_index_cnt",
    "call_prop_name_list_ofs", "call_prop_name_cnt",
    "namae_list_ofs", "namae_cnt",
    "read_flag_list_ofs", "read_flag_cnt",
])}


def parse_scene_header(data: bytes) -> SceneHeader:
    if len(data) < SCN_HEADER_SIZE:
        raise SiglusError("scene: shorter than S_tnm_scn_header")
    return SceneHeader([struct.unpack_from("<i", data, i * 4)[0] for i in range(33)])


@dataclass
class Pack:
    path: Path
    buf: bytes
    header: PackHeader
    scene_names: list[str] = field(default_factory=list)
    element: bytes | None = None      # per-title 16-byte angou element

    # ---- scene access -------------------------------------------------
    def _index(self) -> list[tuple[int, int]]:
        h = self.header
        return read_index_list(self.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)

    def blob(self, i: int) -> bytes:
        h = self.header
        idx = self._index()
        off, size = idx[i]
        if size <= 0:
            return b""
        start = h.scn_data_list_ofs + off
        return self.buf[start:start + size]

    def scene_bytes(self, i: int) -> bytes:
        """Decompress scene `i` to its `S_tnm_scn_header` + payload form.

        The chunk carries two XOR layers over the Siglus LZSS stream:
        `SCENE_KEY` (256-byte fixed table) then the per-title 16-byte *angou
        element*.  XOR is associative, so one pass over `SCENE_KEY[j] ^ el[j%16]`
        removes both.
        """
        if self.element is None:
            raise SiglusError(f"{self.path.name}: angou element not solved yet")
        chunk = self.blob(i)
        if not chunk:
            return b""
        stream = bytes(
            SCENE_KEY[j] ^ self.element[j % 16] for j in range(256)
        )
        plain = xor_cycle_fast(chunk, stream)
        try:
            return lzss_unpack(plain)
        except SiglusError:
            if chunk[:4] == struct.pack("<I", SCN_HEADER_SIZE):
                return chunk          # stored clear ("easy-link" mode)
            raise


def open_pack(path: str | Path) -> Pack:
    p = Path(path)
    buf = p.read_bytes()
    h = parse_pack_header(buf)
    if not h.ok:
        h2 = parse_pack_header(buf, has_signature=True)
        h = h2
    names: list[str] = []
    try:
        idx = read_index_list(buf, h.scn_name_index_list_ofs, h.scn_name_index_cnt)
        base = h.scn_name_list_ofs
        for off, size in idx:
            if off < 0 or size <= 0:
                names.append("")
                continue
            s = base + off * 2
            e = s + size * 2
            if e > len(buf):
                names.append("")
                continue
            names.append(_u16_to_str(struct.unpack_from(f"<{size}H", buf, s)))
    except SiglusError:
        names = []
    return Pack(path=p, buf=buf, header=h, scene_names=names)


# ---------------------------------------------------------------------------
# per-title angou element recovery
# ---------------------------------------------------------------------------
def _masked_blobs(pk: Pack) -> list[bytes]:
    """Every non-empty chunk with the fixed SCENE_KEY layer already removed."""
    return [xor_cycle_fast(b, SCENE_KEY) for b in (pk.blob(i) for i in range(pk.header.scn_data_cnt)) if b]


def solve_element(pk: Pack, probe: int = 256) -> bytes:
    """Recover the 16-byte per-title element (see probe notes).

    1. `arc_size == index size` for every scene, so `element[0:4]` is exact.
    2. Majority vote per source position: the scene header is full of zero bytes,
       so wherever the plaintext is 0 the majority `masked[j]` *is* `element[j%16]`.
       Positions whose dominant value differs by a constant expose a non-zero
       constant plaintext (j=9 is 0x84, j=11 is 0x10, ...) — the residue consensus
       over many positions still fixes the byte.
    3. `element[4]` (org-size low byte) and `element[8]` (LZSS flag byte) stay free;
       both are brute-forced and kept only if the scene header decodes with
       `header_size == 132` and `str_index_cnt == str_cnt`.
    """
    import collections

    blobs = _masked_blobs(pk)
    if not blobs:
        raise SiglusError(f"{pk.path.name}: no scene blobs")
    el: list[int | None] = [None] * 16

    prefixes = {bytes(a ^ b for a, b in zip(m[0:4], struct.pack("<I", len(m)))) for m in blobs}
    if len(prefixes) != 1:
        raise SiglusError(f"{pk.path.name}: arc_size is not unique across scenes")
    # `_masked_blobs` already removed SCENE_KEY, so `masked[0:4] ^ arc_size` *is*
    # the element, not the combined keystream.
    exact = prefixes.pop()
    el[0:4] = list(exact)

    for res in range(4, 16):
        votes: collections.Counter = collections.Counter()
        for j in range(res, probe, 16):
            cnt = collections.Counter(m[j] for m in blobs if len(m) > j)
            if not cnt:
                continue
            v, c = cnt.most_common(1)[0]
            if 100 * c / len(blobs) >= 15:
                votes[v] += 1
        if votes:
            el[res] = votes.most_common(1)[0][0]

    # element[4] + element[8]: keep the pair that turns real scenes into headers.
    # Only the first 132 output bytes are needed, which is a few hundred source
    # bytes, so the 256 x 256 scan is cheap.
    trials = [m[:4096] for m in _probe_scene_picks(blobs, 6)]
    best: tuple[int, int, int] | None = None
    for v8 in range(256):
        cand = list(el)
        cand[8] = v8
        for v4 in range(256):
            cand[4] = v4
            key = bytes(cand)
            ok = 0
            for m in trials:
                org = struct.unpack("<I", bytes(a ^ b for a, b in zip(m[4:8], key[4:8])))[0]
                if _header_ok(_decode_prefix(m, key), org):
                    ok += 1
            if ok and (best is None or ok > best[0]):
                best = (ok, v4, v8)
            if ok == len(trials):
                break
        if best and best[0] == len(trials):
            break
    if not best:
        raise SiglusError(f"{pk.path.name}: could not pin element[4]/element[8]")
    _, v4, v8 = best
    el[4] = v4
    el[8] = v8
    out = bytes(v for v in el)
    # final sanity: most scenes must decode to a valid header
    good = total = 0
    for i in range(pk.header.scn_data_cnt):
        raw = pk.blob(i)
        if not raw:
            continue
        total += 1
        if total > 40:
            break
        d = _try_decode(xor_cycle_fast(raw, SCENE_KEY), out)
        if d and _header_ok(d):
            good += 1
    if good < max(3, total - 2):
        raise SiglusError(
            f"{pk.path.name}: only {good}/{total} scenes validated with element {out.hex(' ')}")
    pk.element = out
    return out


def _probe_scene_picks(blobs: list[bytes], n: int) -> list[bytes]:
    """Spread the brute-force probes over the size range (big scenes carry the
    story, tiny ones carry menus and are laid out differently)."""
    order = sorted(range(len(blobs)), key=lambda i: len(blobs[i]))
    picks = [order[0], order[-1], order[len(order) // 2],
             order[min(1, len(order) - 1)], order[max(0, len(order) - 2)],
             order[len(order) // 3]]
    out: list[bytes] = []
    for i in picks:
        if blobs[i] not in out:
            out.append(blobs[i])
    return out[:n]


def _decode_prefix(masked: bytes, element: bytes, want: int = SCN_HEADER_SIZE) -> bytes:
    """LZSS-decode only the first `want` bytes — enough to read the scene header."""
    src = xor_cycle_fast(masked, element)
    if len(src) < 8:
        return b""
    arc_size, org_size = struct.unpack_from("<II", src, 0)
    end = min(arc_size, len(src))
    want = min(want, org_size) if org_size else want
    out = bytearray()
    pos = 8
    while len(out) < want and pos < end:
        flags = src[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= want or pos >= end:
                break
            if flags & 1:
                out.append(src[pos])
                pos += 1
            else:
                if pos + 2 > end:
                    return bytes(out)
                tok = src[pos] | (src[pos + 1] << 8)
                pos += 2
                off, ln = tok >> 4, (tok & 0xF) + 2
                if off == 0 or off > len(out):
                    return bytes(out)
                si = len(out) - off
                for _ in range(ln):
                    if len(out) >= want:
                        break
                    out.append(out[si])
                    si += 1
            flags >>= 1
    return bytes(out)


def _try_decode(masked: bytes, element: bytes) -> bytes:
    try:
        return lzss_unpack(xor_cycle_fast(masked, element))
    except SiglusError:
        return b""


def _header_ok(d: bytes, org: int | None = None) -> bool:
    if len(d) < SCN_HEADER_SIZE:
        return False
    h = parse_scene_header(d)
    if not h.ok:
        return False
    org = org or len(d)
    if h.str_index_cnt != h.str_cnt:
        return False
    for ofs, cnt, step in ((3, 4, 8), (5, 6, 2), (7, 8, 4), (9, 10, 4), (11, 12, 8),
                           (13, 14, 8), (15, 16, 4), (17, 18, 4), (19, 20, 4),
                           (21, 22, 8), (23, 24, 4), (25, 26, 8), (27, 28, 4),
                           (29, 30, 4), (31, 32, 4)):
        if h.raw[ofs] < 0 or h.raw[cnt] < 0 or h.raw[ofs] + h.raw[cnt] * step > org:
            return False
    return True


# ---------------------------------------------------------------------------
# scene payload: string pool
# ---------------------------------------------------------------------------
STRING_XOR_SCALE = 28807


def scene_strings(data: bytes, codec: str = "xor") -> list[str]:
    """Read the UTF-16LE string pool of one decompressed scene.

    Index entries are `(i32 char_offset, i32 char_len)` relative to
    `str_list_ofs`; every logical string is XORed word-wise with
    `(28807 * index) & 0xFFFF` when the pack uses the historical codec.
    """
    h = parse_scene_header(data)
    out: list[str] = []
    for i in range(h.str_index_cnt):
        p = h.str_index_list_ofs + i * 8
        if p + 8 > len(data):
            break
        off, size = struct.unpack_from("<ii", data, p)
        if off < 0 or size <= 0:
            out.append("")
            continue
        start = h.str_list_ofs + off * 2
        end = start + size * 2
        if end > len(data):
            out.append("")
            continue
        words = struct.unpack_from(f"<{size}H", data, start)
        if codec == "xor":
            key = (STRING_XOR_SCALE * i) & 0xFFFF
            if key:
                words = tuple(w ^ key for w in words)
        out.append(_u16_to_str(words))
    return out


def detect_codec(data: bytes) -> str:
    """Pick the string codec by counting how many words land in CJK/ASCII ranges."""
    best, best_score = "plain", float("-inf")
    for codec in ("xor", "plain"):
        try:
            ss = scene_strings(data, codec)
        except SiglusError:
            continue
        score = sum(_text_score(s) for s in ss)
        if score > best_score:
            best, best_score = codec, score
    return best


def _text_score(s: str) -> int:
    if not s:
        return 0
    good = sum(1 for c in s if 0x20 <= ord(c) < 0x7F or 0x3000 <= ord(c) <= 0x9FFF
               or 0xFF00 <= ord(c) <= 0xFFEF or ord(c) in (0x0A, 0x0D))
    bad = sum(1 for c in s if c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF
              or 0x0080 <= ord(c) < 0x0100)
    return good - 4 * bad
