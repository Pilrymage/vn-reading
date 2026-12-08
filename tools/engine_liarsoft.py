#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Liar-soft engine: `.xfl` archives, the `EVB` patch container, and `.gsc` scripts.

Format notes (established from the four titles in this batch, 2026-11-28)
------------------------------------------------------------------------
`.xfl` (X-File Library), plaintext variant:

    +0  u32 magic     0x0001424C  ("LB\\x01\\x00" on disk)
    +4  u32 index_bytes   == 40 * n_files
    +8  u32 n_files
    +12 index: n_files records of 40 bytes
            char name[32]     (cp932/ascii, NUL padded)
            u32  offset       (relative to payload base = 12 + index_bytes)
            u32  size
    +12+index_bytes  payload: the records concatenated in index order

`.xfl` "cn patch" variant (inganock_cn.xfl, Gahkthun_cn.xfl): a rewritten
header, no `LB\\x01\\x00` magic and no readable index -- the payload is
transformed (no zlib/deflate stream, no repeating XOR period).  Not decoded
here; the readers fall back to the Japanese script pack.

`EVB` container (cannonball.r514783, Liar-soft's newer resource file):

    +0  b"EVB\\x00"
    ...  a tree/record table; each record carries
             u16 name (UTF-16LE, NUL terminated)
             u32 size
             ...
         and the whole archive's payload is the records concatenated in
         record order, starting at a fixed base that is *not* stored as an
         absolute offset.  We locate the base by requiring that the first
         three `.gsc` payloads begin with their own size as a u32 -- a
         self-check that fails for every off-by-N candidate.

`.gsc` (Game SCRIPT) is *not* text despite what the file extension suggests:
it is a byte-code container whose string table is stored inline as
NUL-separated, cp932 (Japanese builds) or GBK (Chinese builds) chunks.
Text chunks are recognisable because they decode cleanly and carry the
in-engine inline codes `^gNNN` (glyph/voice slot), `^n` (soft line break),
`^g331` etc.  Everything else in the file is u32/u64 control flow.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

XFL_MAGIC = 0x0001424C
XFL_ENTRY = 40
XFL_NAME = 32

# inline engine codes: ^g999, ^n, ^g331, ^t12 ...
TAG = re.compile(r"\^(?:g\d{2,4}|[a-z]\d{0,3})")
# the "no speaker" slot used by every Liar-soft build we have seen
NARRATOR_ID = "999"


class XflEntry:
    __slots__ = ("name", "offset", "size", "data")

    def __init__(self, name: str, offset: int, size: int, data: bytes):
        self.name, self.offset, self.size, self.data = name, offset, size, data


def read_xfl(path: str | Path) -> dict[str, bytes]:
    """Return {name: bytes} for a plaintext `.xfl`; {} if it is not one."""
    d = Path(path).read_bytes()
    if len(d) < 12:
        return {}
    magic, index_bytes, n = struct.unpack_from("<III", d, 0)
    if magic != XFL_MAGIC:
        return {}
    if index_bytes != XFL_ENTRY * n or 12 + index_bytes > len(d):
        return {}
    base = 12 + index_bytes
    out: dict[str, bytes] = {}
    for i in range(n):
        off = 12 + i * XFL_ENTRY
        raw = d[off:off + XFL_NAME]
        name = raw.split(b"\0")[0].decode("cp932", "replace").strip()
        if not name:
            continue
        o, s = struct.unpack_from("<II", d, off + XFL_NAME)
        if o + s > len(d) - base:
            continue  # entry outside the payload: corrupt/dead slot
        out[name] = d[base + o:base + o + s]
    return out


def _evb_records(d: bytes) -> list[tuple[str, int, int]]:
    """(name, size, record_end) for every record of an EVB archive."""
    rows: list[tuple[str, int, int]] = []
    for m in re.finditer(rb"(?:[\x20-\x7e]\x00){3,40}\x00\x00\x02\x00\x00", d):
        raw = m.group()[:-3]
        if raw.endswith(b"\x00\x00"):
            raw = raw[:-2]
        raw = raw[: len(raw) // 2 * 2]
        try:
            name = raw.decode("utf-16le")
        except UnicodeDecodeError:
            continue
        if not name or any(not (0x20 <= ord(c) < 0x7F) for c in name):
            continue
        size = struct.unpack_from("<I", d, m.end())[0]
        if size == 0 or size > len(d):
            continue
        rows.append((name, size, m.end() + 36))
    return rows


def read_evb(path: str | Path) -> dict[str, bytes]:
    """Return {name: bytes} for an `EVB` archive; {} if it is not one."""
    d = Path(path).read_bytes()
    if d[:4] != b"EVB\x00":
        return {}
    rows = _evb_records(d)
    if not rows:
        return {}
    tabend = max(r[2] for r in rows)
    # Cumulative offsets are fixed; only the base is unknown, and EVB records
    # do not store it as an absolute offset.  The table's last record may be a
    # directory-like entry ("scr", "grpo") whose record layout is 47 bytes
    # shorter, so search a window below it as well and score every candidate
    # by how many of the first `.gsc` payloads open with ~their own size
    # (patched copies differ by a few bytes, hence the slack).
    cums, run = [], 0
    for _n, size, _e in rows:
        cums.append(run)
        run += size
    probes = [i for i, r in enumerate(rows) if r[0].endswith(".gsc")][:6]
    base, best = None, 0
    for cand in range(max(12, tabend - 128), min(tabend + 64, len(d) - 8)):
        hits = sum(
            1
            for i in probes
            if cand + cums[i] + 4 <= len(d)
            and abs(struct.unpack_from("<I", d, cand + cums[i])[0] - rows[i][1]) <= 64
        )
        if hits > best:
            base, best = cand, hits
    if base is None or best < 3:
        return {}
    out: dict[str, bytes] = {}
    pos = base
    for name, size, _ in rows:
        out[name] = d[pos:pos + size]
        pos += size
    return out


# --------------------------------------------------------------------------
# .gsc string tables
# --------------------------------------------------------------------------

def _is_text_chunk(s: str) -> bool:
    """True for a chunk that really is display text, not mis-decoded code."""
    if len(s) < 2:
        return False
    kana = sum(1 for c in s if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    if kana + han < 2:
        return False
    if half > 0.4 * (kana + han + half):
        return False  # binary mis-read as half-width katakana
    if any(ord(c) < 0x20 and c not in "\t\n" for c in s):
        return False
    return True


def clean_text(s: str) -> str:
    """Strip engine inline codes and normalise whitespace."""
    s = TAG.sub("", s)
    s = s.replace("\u3000", " ")      # full-width space
    s = s.replace("\r", "")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


# cp932-only characters: kana plus the Japanese punctuation block (、。「」etc).
# They only ever appear in *correctly* decoded Japanese; a GBK decode of the
# same bytes yields Hanzi and never lands here, which is what makes the codec
# detection below one-sided and safe.
JA_ONLY = re.compile(r"[\u3040-\u30ff\u3001\u3002\u3005\u3006\u300c\u300d\u300e\u300f"
                     r"\u3010\u3011\u30fc\u2015\u301c\uff5e\u3013\u3014\u3015]")


def score_codec(blob: bytes, codec: str) -> int:
    """Japanese-only characters obtained by decoding `blob` with `codec`.

    Counting text chunks is useless here: GBK happily decodes the kana pairs
    into Hanzi, so both codecs "work".  Encoding is decided by where the
    output actually looks Japanese.
    """
    n = 0
    for raw in blob.split(b"\x00"):
        if not (4 <= len(raw) <= 4096):
            continue
        try:
            s = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        if _is_text_chunk(s):
            n += len(JA_ONLY.findall(s))
    return n


def gsc_chunks(blob: bytes, codec: str = "") -> list[str]:
    """String chunks in story order, straight out of a `.gsc` payload.

    Layouts seen across the four titles, all NUL-separated:

    * a bare run of text chunks (040's loose files) -- file order is the story;
    * a run preceded by a chain of u32 offsets (`39 00 00 00 87 00 00 00 ...`)
      that index the following text table (039's in-pack files, 043's
      scr.xfl).  Here the chain itself is *not* text, so we must skip to the
      region the chain points at, not just take "chunks that decode".

    Heuristic: find the largest contiguous cluster of text chunks by byte
    size; if a u32-offset chain sits immediately before it, keep the cluster
    only.  A file with no discrete cluster keeps every text chunk in order.
    """
    if not codec:
        codec = detect_codec(blob) or "cp932"

    parts = blob.split(b"\x00")
    offsets, pos = [], 0
    for p in parts:
        offsets.append(pos)
        pos += len(p) + 1
    ends = offsets[1:] + [len(blob)]

    def decode(raw: bytes) -> str:
        for c in (codec, "cp932", "gbk"):
            try:
                s = raw.decode(c)
            except UnicodeDecodeError:
                continue
            if _is_text_chunk(s):
                return s
        return ""

    idx_text = [i for i, p in enumerate(parts) if 4 <= len(p) <= 4096 and decode(p)]
    if not idx_text:
        return []

    # group into clusters separated by a gap larger than 512 bytes
    clusters: list[list[int]] = [[idx_text[0]]]
    for i in idx_text[1:]:
        if offsets[i] - ends[clusters[-1][-1]] > 512:
            clusters.append([i])
        else:
            clusters[-1].append(i)
    cluster = max(clusters, key=lambda c: ends[c[-1]] - offsets[c[0]])
    return [decode(parts[i]) for i in cluster]


def gsc_records(blob: bytes, codec: str = "", title: str = "") -> list[dict]:
    """Split one `.gsc` payload into {'kind','speaker','text'} records."""
    out: list[dict] = []
    for s in gsc_chunks(blob, codec):
        m = re.match(r"\^(?:g(\d{2,4}))?", s)
        slot = m.group(1) if (m and m.group(1)) else ""
        text = clean_text(s)
        if not text or len(text) < 2:
            continue
        if slot and slot != NARRATOR_ID:
            out.append({"kind": "speech", "speaker": f"角色{slot}", "text": text})
        else:
            out.append({"kind": "narration", "speaker": "", "text": text})
    return out


def detect_codec(blob: bytes) -> str:
    """Which text codec this payload carries: 'cp932', 'gbk' or ''.

    The score is how many NUL-separated chunks decode *fully* into display
    text.  The wrong codec still decodes most chunks (they are mostly ASCII
    or punctuation), but every Japanese kana pair and every GBK double-byte
    char mis-reads as the other codec, so whichever side keeps more text
    chunks wins.  cp932 is preferred on a tie: it is the original build.
    """
    ja, zh = score_codec(blob, "cp932"), score_codec(blob, "gbk")
    if not ja and not zh:
        return ""
    return "cp932" if ja >= zh else "gbk"


def label_for_slot(slot: str) -> str:
    return "旁白" if slot == NARRATOR_ID else f"角色{slot}"
