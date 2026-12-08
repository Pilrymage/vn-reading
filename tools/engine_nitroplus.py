#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Nitro+ dialogue extraction (containers + script language).

Containers
----------
`script.pak`      u32 version + 128-byte name, then zlib streams (one script each)
`SCRIPT.PK2`      ARCVE / INDX / DATA, one record per file, `<u24 size><0x5A>` + zlib
`script.chs`      same ARCVE family as `SCRIPT.PK2` (Chinese patch's script set)
`script/cn_*.nps` loose GBK scripts installed by a Chinese patch

ARCVE is read through its INDX chunk, not by guessing: the chunk lists every
record as `<u32 offset><u32 size>` and the sizes tile the DATA payload exactly,
so an index-driven read recovers all records while a resynchronising scan only
finds the ones whose neighbouring bytes happen to parse as a length.

Script language — the three rules that decide attribution
--------------------------------------------------------
1. **Speaker scope.** `<VOICE NAME="...">` credits the *following* text run only,
   and a `//【name】` comment does the same. Crucially a run of narration between
   two credits does NOT inherit the previous speaker.

2. **Narration vs speech.** A line starting with an ideographic space
   (`\u3000`) is a narration paragraph even when a voice credit precedes it —
   that is how the engine marks the narrator's asides inside a voiced block.
   Speech is what remains once those indented lines are removed.

3. **Status chatter.** Map-mode files contain engine messages such as
   `武田赤音从{勢力名}离开了！` sitting between `<MARKER>`/`<calc>` tags. They are
   game feedback, not story; they carry `{}` variables or match a known
   message pattern and are kept in a separate list so they never pollute prose.
"""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

# ---------------------------------------------------------------- containers
ARCVE_MAGIC = b"ARCVE"
STREAM_TAG = 0x5A       # byte between a stream's u24 raw size and its zlib data


def pk2_index(raw: bytes) -> list[tuple[int, int]]:
    """`(offset, size)` of every record the INDX chunk lists, in index order.

    Layout inside the chunk: `INDX` + u32 byte size, then
    `u32 first_record_offset` + `u32 flags`, then 12-byte rows of
    `<4 unknown bytes><u32 offset><u32 size>`.

    Those first four bytes must NOT be used as a magic: `script.chs` writes the
    constant `ZEAS` there, but the Japanese `SCRIPT.PK2` of the same game writes
    a different value in every row (`OS..`, `NS..`, ...). The reliable invariant
    is that the rows **tile** the DATA payload: each row's offset equals the
    previous row's end, starting from the chunk's declared first offset and
    ending at end-of-file. That is what this walks, so it works for both.
    """
    indx_at = raw.find(b"INDX")
    if indx_at < 0:
        raise ValueError("no INDX chunk")
    idx_size = struct.unpack_from("<I", raw, indx_at + 4)[0]
    if not 20 <= idx_size <= len(raw) - indx_at - 8:
        raise ValueError(f"INDX size {idx_size} out of range")
    payload = raw[indx_at + 8 : indx_at + 8 + idx_size]
    declared = struct.unpack_from("<I", payload, 0)[0]
    data_at = raw.find(b"DATA", indx_at)
    # a declared 0 means the offsets are relative to the DATA payload; a
    # declared value equal to that payload's start means they are absolute
    bias = data_at + 8 if (data_at >= 0 and declared == 0) else 0
    entries: list[tuple[int, int]] = []
    expect = declared
    pos = 8
    while pos + 12 <= len(payload):
        off, size = struct.unpack_from("<II", payload, pos + 4)
        if size == 0 or off != expect or off + bias + size > len(raw):
            break                              # sentinel row or a table we cannot tile
        entries.append((off + bias, size))
        expect = off + size
        pos += 12
    if not entries:
        raise ValueError("INDX lists no records")
    return entries


def pk2_names(raw: bytes) -> list[str]:
    """The container's name table: stream 0 lists every member, cp932, CR-delimited.

    The first name is the archive itself, so it carries no record of its own;
    the rest line up 1:1 with `pk2_index`.
    """
    if raw[:5] != ARCVE_MAGIC:
        raise ValueError("not an ARCVE container")
    table = _decode_record(raw[8:])
    if table is None:
        raise ValueError("name table is not a readable stream")
    return [n for n in table.decode("cp932", "replace").split("\r") if n]


def _decode_record(blob: bytes) -> bytes | None:
    """One ARCVE record: `<u24 raw size><0x5A>` followed by a zlib stream.

    `decompressobj` is used instead of `zlib.decompress` because a record slice
    may carry alignment padding after the stream, and `zlib.decompress` treats
    trailing bytes as a second (invalid) stream. `None` means "not this shape",
    which lets the caller fall back instead of throwing the archive away.
    """
    for head in (4, 0):
        if len(blob) <= head + 2:
            continue
        d = zlib.decompressobj()
        try:
            out = d.decompress(blob[head:])
        except zlib.error:
            continue
        if not d.eof:
            continue
        if head == 4 and blob[3] == STREAM_TAG and int.from_bytes(blob[:3], "little") not in (0, len(out)):
            continue                            # declared size disagrees: wrong framing
        return out
    return None


def parse_pk2(raw: bytes) -> list[bytes]:
    """Every record in an ARCVE container, boundaries taken from the INDX chunk.

    The index is authoritative: it names each record's offset and size, so no
    framing has to be inferred from the payload. The legacy path below — walk
    the DATA payload and resynchronise on length-prefixed zlib streams — is kept
    verbatim for containers whose INDX is missing or unreadable, where it may
    still recover a partial set (`_walk_records` is lossy by nature).
    """
    if raw[:5] != ARCVE_MAGIC:
        raise ValueError("not an ARCVE container")
    indx_at = raw.find(b"INDX")
    if indx_at < 0:
        raise ValueError("no INDX chunk")
    idx_size = struct.unpack_from("<I", raw, indx_at + 4)[0]
    data_at = indx_at + 8 + idx_size
    if raw[data_at : data_at + 4] != b"DATA":
        data_at = raw.find(b"DATA", indx_at)
    try:
        entries = pk2_index(raw)
    except (ValueError, struct.error):
        entries = []
    docs: list[bytes] = []
    for off, size in entries:
        blob = _decode_record(raw[off : off + size])
        if blob is not None:
            docs.append(blob)
    if entries and len(docs) == len(entries):
        return docs
    return _walk_records(raw[data_at + 8 :] if data_at > 0 else b"")


def _walk_records(body: bytes) -> list[bytes]:
    """Walk <len><zlib> records, resynchronising on any framing oddity."""
    out: list[bytes] = []
    pos = 0
    while pos + 4 <= len(body):
        moved = False
        for hdr, fmt in ((2, "<H"), (4, "<I")):
            if pos + hdr > len(body):
                continue
            clen = struct.unpack_from(fmt, body, pos)[0]
            if clen == 0 or pos + hdr + clen > len(body):
                continue
            try:
                out.append(zlib.decompress(body[pos + hdr : pos + hdr + clen]))
            except zlib.error:
                continue
            pos += hdr + clen
            moved = True
            break
        if not moved:
            pos += 1
    return out


def parse_pak(raw: bytes) -> list[bytes]:
    """Every zlib stream in the file is one document, but the FIRST is the index.

    `script.pak` layout: u32 version, a 128-byte archive name, then back-to-back
    zlib streams. Stream 0 is a table of (`u32 name_len`, name, obfuscated
    offset/length pairs) that lists every `script\\dkNNNN.nps`; the remaining
    streams are the documents themselves. Returning the index as a document
    would inject a screenful of `script\\dk0100.nps` garbage into the book, so
    it is detected and dropped.
    """
    out: list[bytes] = []
    pos = 0
    while pos + 2 < len(raw):
        if raw[pos] == 0x78 and raw[pos + 1] in (0x01, 0x9C, 0xDA):
            try:
                out.append(zlib.decompressobj().decompress(raw[pos:]))
                pos += 2
                continue
            except zlib.error:
                pass
        pos += 1
    if out and _looks_like_pak_index(out[0]):
        out = out[1:]
    return out


def _looks_like_pak_index(blob: bytes) -> bool:
    """True when the stream is the archive's file table rather than a script.

    The index is a run of length-prefixed `script\\*.nps` names with no tags;
    scripts always start with `<SYSTEM` or a comment banner.
    """
    head = blob[:200]
    if head.lstrip()[:1] in (b"<", b"/", b";"):
        return False
    names = head.count(b"script\\")
    return names >= 2


def load_scripts(path: Path) -> list[bytes]:
    raw = path.read_bytes()
    if path.suffix.lower() == ".pk2" or raw[:5] == b"ARCVE":
        return parse_pk2(raw)
    if path.suffix.lower() in (".nps", ".txt"):
        return [raw]
    return parse_pak(raw)


# ---------------------------------------------------------------- encodings
CP932_TAG = re.compile(rb"<[^<>]{0,400}>|//[^\r\n]{0,200}")
ATTR_VALUE = re.compile(rb'="([^"]*)"')


def _mojibake_score(text: str) -> float:
    """Higher means "more likely to be mojibake" (see _build_common_set)."""
    if not text:
        return 0.0
    rare = 0.0
    for c in text:
        o = ord(c)
        if 0xFF61 <= o <= 0xFF9F or o == 0xFFFD:
            rare += 2
        elif c.isascii():
            continue
        elif 0x4E00 <= o <= 0x9FFF:
            if not _is_common_kanji(c):
                rare += 1
        elif 0x3040 <= o <= 0x30FF:
            continue
        else:
            rare += 0.5
    return rare / len(text)


_COMMON_CACHE: set[str] | None = None


def _is_common_kanji(c: str) -> bool:
    global _COMMON_CACHE
    if _COMMON_CACHE is None:
        _COMMON_CACHE = _build_common_set()
    return c in _COMMON_CACHE


def _build_common_set() -> set[str]:
    """Characters shared by GB2312 level 1 and JIS level 1: prose vocabulary."""
    common: set[str] = set()
    for hi in range(0xB0, 0xD8):
        for lo in range(0xA1, 0xFF):
            try:
                common.add(bytes([hi, lo]).decode("gb2312"))
            except UnicodeDecodeError:
                continue
    for hi in range(0x88, 0x99):
        for lo in range(0x40, 0xFD):
            try:
                common.add(bytes([hi, lo]).decode("cp932"))
            except UnicodeDecodeError:
                continue
    return common


def _prefer_zh(span: bytes) -> str:
    """Decode one span as GBK or CP932, whichever is not mojibake."""
    gbk = span.decode("gbk", "replace")
    try:
        jp = span.decode("cp932", "strict")
    except UnicodeDecodeError:
        jp = span.decode("cp932", "replace")
    return gbk if _mojibake_score(gbk) <= _mojibake_score(jp) else jp


def _tag_structure(chunk: bytes) -> str:
    try:
        return chunk.decode("cp932", "strict")
    except UnicodeDecodeError:
        return chunk.decode("gbk", "replace")


def decode_mixed_gbk(raw: bytes) -> str:
    """Decode a GBK-patched script whose tags and sprite names stay CP932."""
    out, last = [], 0
    for m in CP932_TAG.finditer(raw):
        out.append(raw[last : m.start()].decode("gbk", "replace"))
        span = m.group(0)
        if span.startswith(b"//"):
            out.append(_prefer_zh(span))
        else:
            parts, pos = [], 0
            for am in ATTR_VALUE.finditer(span):
                start, end = am.start(1), am.end(1)
                parts.append(_tag_structure(span[pos:start]))
                parts.append(_prefer_zh(am.group(1)))
                pos = end
            parts.append(_tag_structure(span[pos:]))
            out.append("".join(parts))
        last = m.end()
    out.append(raw[last:].decode("gbk", "replace"))
    return "".join(out)


def detect_codec(blobs: list[bytes]) -> str:
    sample = blobs if len(blobs) <= 8 else blobs[:8]
    totals = {"cp932": [0, 0, 0], "gbk": [0, 0, 0]}
    for blob in sample:
        for codec in ("cp932", "gbk"):
            try:
                text = blob.decode(codec)
                bad = 0
            except UnicodeDecodeError:
                text = blob.decode(codec, "replace")
                bad = text.count("\ufffd")
            half = sum(1 for c in text if "\uff61" <= c <= "\uff9f")
            kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
            t = totals[codec]
            t[0] += len(text)
            t[1] += half + bad * 4
            t[2] += kana
    jp_len, jp_bad, jp_kana = totals["cp932"]
    zh_len, zh_bad, zh_kana = totals["gbk"]
    jp_kana_r = jp_kana / max(jp_len, 1)
    zh_kana_r = zh_kana / max(zh_len, 1)
    if jp_bad / max(jp_len, 1) < 0.002 and jp_kana_r >= 0.02:
        return "cp932"
    if zh_kana_r < 0.005 and zh_bad < jp_bad:
        return "gbk"
    return "cp932" if jp_kana_r >= zh_kana_r else "gbk"


def decode_text(blob: bytes, enc: str | None = None) -> str:
    codec = enc or "cp932"
    try:
        return blob.decode(codec)
    except UnicodeDecodeError:
        return blob.decode(codec, "replace")


# ---------------------------------------------------------------- text layer
RUBY = re.compile(r"<R ALT=\"([^\"]*)\">([^<]*)</R>", re.I)
BOX = re.compile(r"<BOX\s+TYPE=[\"']?(\d+)", re.I)
BUSTUP = re.compile(r"<bustup\s+name=\"([^\"]*)\"", re.I)
BUSTUP_OFF = re.compile(r"<bustup\s+name=\"[^\"]*\"[^>]*mode=\"off\"", re.I)
VOICE = re.compile(r"<VOICE\s+NAME=\"([^\"]{1,24})\"", re.I)
BREAK = re.compile(r"<k>|<\s*br\s*>", re.I)
TAG = re.compile(r"<[^>]{1,400}>")
NAME_TAG = re.compile(r"^\s*//\s*[【\[]([^】\]]{1,20})[】\]]", re.M)
NARRATION_BOX = {"0"}
SPEECH_BOX = {"2", "3"}
INDENT = "\u3000"

# Engine feedback from the strategy-map layer, never story prose. These lines
# are emitted by <calc>/<MARKER> logic and report simulation events; they belong
# in an appendix, not inline with the narrative.
STATUS_VERBS = (
    "离开了|投降了|被处刑了|被暗杀了|被抓获|入侵了|胜利了|减少了|增加了|"
    "发动了|失败了|成功|消灭了|灭亡了|占领了|撤退了|叛变了|加入了"
)
STATUS_PAT = re.compile(
    r"^[\u3000\s]*(?:"
    r"[^\s{}]{1,24}(?:" + STATUS_VERBS + r")"
    r"|敌人的破坏工作"
    r"|的HP"
    r"|没有了结一切"
    r"|由于没有支配势力"
    r")"
)
# a line that is nothing but a short bracketed name is a speaker header:
#   【府知事】   /   [会士Ａ]
# Anything longer (`【泷川ＥＤ 说起来好像梦见…】`) is a title card, not a speaker.
SPEAKER_LINE = re.compile(r"^[\u3000\s]*[【\[]([^】\]]{1,8})[】\]][\u3000\s]*$")
# an unreplaced engine variable left in the text, e.g. `{帺孯崙柤}`
VAR_TOKEN = re.compile(r"\{([^}]{1,24})\}")


def resolve_variables(text: str, known: dict[str, str] | None = None) -> str:
    """Replace engine variables with a readable placeholder.

    The strategy layer writes `{variable}` and substitutes the current value at
    run time; a static extract cannot know that value, so the honest rendering
    is a bracketed description rather than a mojibake token. Known mappings can
    be supplied and win over the placeholder.
    """
    known = known or {}

    def repl(m: re.Match[str]) -> str:
        raw = m.group(1)
        if raw in known:
            return known[raw]
        # the token is itself CP932-mojibake in GBK patches
        fixed = repair_tag(raw, "gbk")
        label = fixed if fixed != raw and _mojibake_score(fixed) < 0.3 else "势力名"
        return f"〈{label}〉"

    return VAR_TOKEN.sub(repl, text)
# A record that decodes with control bytes or U+FFFD is decompression debris
# (an interrupted zlib stream), not dialogue; it must not reach the book.
BINARY_DEBRIS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]")


def is_debris(text: str) -> bool:
    return bool(BINARY_DEBRIS.search(text))


# a stray tag remnant such as `10">` or `0">` from a broken attribute
TAG_REMNANT = re.compile(r"^[\s\d\"'\>/]*$")


def clean(text: str) -> str:
    text = RUBY.sub(lambda m: m.group(2), text)
    text = TAG.sub("", text)
    text = text.replace("\r", "").replace(INDENT, " ")
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


RULE = re.compile(r"^\s*(?:/|=|\*|-){4,}\s*$")
META = re.compile(r"^\s*(?:\[BOX\d\]|Box(?:Left|top|Width|Height|Margin))", re.I)
COMMENT_LINE = re.compile(r"^\s*//")


def strip_comments(text: str) -> str:
    kept = [l for l in text.splitlines() if not RULE.match(l) and not COMMENT_LINE.match(l)]
    return "\n".join(kept)


def is_noise(body: str) -> bool:
    """Layout banners and [BOX0] config rows are not story text."""
    return bool(RULE.match(body) or META.match(body))


def classify_line(body: str) -> str:
    """Return "status", "speaker", "junk" or "text" for one cleaned line.

    Status chatter is recognised by its verbs OR by carrying a `{variable}`
    placeholder, because the engine interpolates faction/character names there
    and the result is still engine feedback, not prose. A line consisting only
    of `【name】` is a speaker header for the lines that follow.
    """
    if not body or TAG_REMNANT.match(body):
        return "junk"
    if is_debris(body):
        return "junk"
    if SPEAKER_LINE.match(body):
        return "speaker"
    if STATUS_PAT.match(body) or VAR_TOKEN.search(body):
        return "status"
    return "text"


def _is_clean_cjk(text: str) -> bool:
    if not text:
        return False
    for c in text:
        o = ord(c)
        if not (0x3040 <= o <= 0x30FF or 0x4E00 <= o <= 0x9FFF):
            if not (c.isascii() and (c.isalnum() or c in " ・=＝~（）()")):
                return False
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    rare = sum(1 for c in text if ord(c) >= 0x9000)
    return not (kana == 0 and rare == len(text))


def sprite_name(raw: str) -> str:
    """`stリュウ通常` -> `リュウ`, `弓アップ` -> `弓`."""
    name = re.sub(r"^st", "", raw).strip()
    poses = (
        "通常|アップ|引き|寄り|半身|全身|バスト|立ち絵|"
        "笑い|怒り|悲しみ|無表情|照れ|驚き|残酷な笑い|"
        "刀抜き身下げ|刀抜き身突きつけ|刀無し|刀抜き身|"
        "戦闘|鞘込め|構え|鞭腕|裸|"
        "右肘切れ胴体|左目押さえ|両手胸|懐手|足閉じ"
    )
    trimmed = name
    for _ in range(3):
        nxt = re.sub(rf"(?:{poses})$", "", trimmed)
        if nxt == trimmed:
            break
        trimmed = nxt
    return trimmed.strip() or name


def repair_tag(raw_name: str, codec: str) -> str:
    """Recover a sprite name mis-decoded by the document's codec."""
    if not raw_name or codec == "cp932":
        return raw_name

    def enc_dec(text: str, out: str, into: str) -> str | None:
        try:
            return text.encode(out, "strict").decode(into, "strict")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return None

    best, best_score = raw_name, _mojibake_score(raw_name)
    has_halfwidth = any("\uff61" <= c <= "\uff9f" for c in raw_name)
    order = (
        [("cp932", "gbk"), (codec, "cp932"), (codec, "gbk")]
        if has_halfwidth
        else [(codec, "cp932"), ("cp932", "gbk"), (codec, "gbk")]
    )
    for enc_out, enc_in in order:
        cand = enc_dec(raw_name, enc_out, enc_in)
        if not cand or cand == raw_name:
            continue
        s = _mojibake_score(cand)
        if s < best_score:
            best, best_score = cand, s
    return best


def resolve_speaker(raw: str, codec: str) -> str:
    cur = raw.strip()
    for _ in range(4):
        nxt = sprite_name(repair_tag(cur, codec))
        if nxt == cur:
            break
        cur = nxt
    return cur


def merge_continuations(records: list[dict]) -> list[dict]:
    """Join records that are one sentence split by the engine's line wrapping.

    The engine emits a new `<k>`-delimited run for every display box, so a
    sentence that overflows the box arrives as two records. A record is
    continued when it does not end in a terminator and the next record has the
    same kind and speaker; those are stitched back together.
    """
    if not records:
        return records
    out: list[dict] = [records[0]]
    for rec in records[1:]:
        prev = out[-1]
        same_voice = prev.get("speaker") == rec.get("speaker") and prev["kind"] == rec["kind"]
        open_end = not re.search(
            r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", prev["text"].rstrip()
        )
        starts_new = rec["text"].startswith(("「", "『", "【"))
        if same_voice and open_end and not starts_new and rec["kind"] != "status":
            prev["text"] = prev["text"] + rec["text"]
        else:
            out.append(dict(rec))
    return out


def tidy_text(body: str) -> str:
    """Rejoin fixed-width wrapping into readable paragraphs.

    The engine hard-wraps at a fixed column, so a single sentence often spans
    two physical lines (`那人到底` / `得认真到什么地步`). A line break is kept
    only where it is a real paragraph boundary: after a sentence terminator or
    a closing quote, or when the next line opens a new quote.
    """
    body = re.sub(r"\n{2,}", "\n", body)

    def join(m: re.Match[str]) -> str:
        left, right = m.group(1), m.group(2)
        # keep the break at genuine boundaries
        if re.search(r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)]$", left):
            return left + "\n" + right
        if right.startswith(("「", "『", "【")):
            return left + "\n" + right
        return left + right          # mid-sentence wrap: rejoin

    for _ in range(3):
        body = re.sub(r"([^\n]*)\n([^\n]+)", join, body)
    return body.strip()


def split_run(chunk: str) -> list[tuple[str, str]]:
    """Split one <k>-delimited run into (kind, text) parts, in order.

    The engine marks narration two ways inside a voiced run, and both must be
    honoured or narration leaks into the previous line of dialogue:

        1. an indented line (`\u3000...`) is always narration
        2. once the quotation closes (`」`), following unindented lines are
           narration too — only a *new* `「` starts speech again

        「哎呀。有什么不行的？」        -> speech
        指尖淫靡地抚过……                 -> narration (quote already closed)
        　雄性的身体弯曲……               -> narration (indented)
    """
    parts: list[tuple[str, str]] = []
    buf: list[str] = []
    depth = 0  # unbalanced 「 」 so far

    def flush() -> None:
        nonlocal depth
        if buf:
            parts.append(("speech", "".join(buf)))
            buf.clear()
        depth = 0

    def is_narration(line: str) -> bool:
        return line.lstrip("\r").startswith(INDENT)

    for line in chunk.splitlines():
        body = clean(line)
        if not body:
            continue
        opens = body.count("「") + body.count("『")
        closes = body.count("」") + body.count("』")
        if is_narration(line):
            flush()
            parts.append(("narration", body))
            continue
        if depth > 0:
            # still inside an open quotation: keep appending
            buf.append(body)
            depth += opens - closes
            continue
        if opens > 0:
            # a new quotation begins
            flush()
            buf.append(body)
            depth = opens - closes
            continue
        # no open quote and none starting: this line is narration
        flush()
        parts.append(("narration", body))
    flush()
    return parts


def parse_document(text: str, tag_codec: str = "cp932") -> tuple[list[dict], list[dict]]:
    """Return (story records, status records).

    Status records are kept in their own ordered list rather than interleaved
    with prose: they belong to the strategy-map layer, and mixing them into the
    narrative is what made the first EPUB unreadable.
    """
    records: list[dict] = []
    status: list[dict] = []
    preamble = re.search(r"^\s*\[BOX0\][^\n]*(?:\n[^\n<]*)*", text)
    if preamble:
        text = text[preamble.end():]
    has_box = bool(BOX.search(text))
    box_speech = has_box and set(BOX.findall(text)) <= {"0", "1", "2", "3"}
    box = "0"
    speaker = ""
    doc_codec = "gbk" if tag_codec == "gbk" else "cp932"

    for chunk in BREAK.split(text):
        cue_names = [nm.group(1).strip() for nm in NAME_TAG.finditer(chunk)]
        voices = [vm.group(1).strip() for vm in VOICE.finditer(chunk)]
        chunk = strip_comments(chunk)
        cfg = re.search(r"Box(?:Left|top|Width|Height|Margin)", chunk, re.I)
        if cfg and "[BOX" in chunk:
            continue
        for m in BOX.finditer(chunk):
            box = m.group(1)

        # --- speaker for THIS run only; narration never inherits it ---------
        run_speaker = speaker
        if voices:
            run_speaker = resolve_speaker(voices[-1], doc_codec)
        else:
            ons = [m for m in BUSTUP.finditer(chunk) if not BUSTUP_OFF.match(chunk, m.start())]
            offs = list(BUSTUP_OFF.finditer(chunk))
            if ons and (not offs or ons[-1].start() > offs[-1].start()):
                run_speaker = resolve_speaker(ons[-1].group(1), doc_codec)
            elif cue_names:
                run_speaker = resolve_speaker(cue_names[-1], doc_codec)

        parts = split_run(chunk)

        for kind_hint, body in parts:
            if is_noise(body):
                continue
            verdict = classify_line(body)
            if verdict == "junk":
                continue
            if verdict == "status":
                status.append(
                    {"kind": "status", "speaker": "", "text": tidy_text(resolve_variables(body))}
                )
                continue
            if verdict == "speaker":
                # a bare 【name】 line sets the speaker for what follows
                m = SPEAKER_LINE.match(body)
                speaker = resolve_speaker(m.group(1), doc_codec) if m else speaker
                continue
            if kind_hint == "narration":
                records.append({"kind": "narration", "speaker": "", "text": tidy_text(body)})
                continue
            if box_speech:
                kind = "speech" if box in SPEECH_BOX else "narration"
            else:
                kind = "speech" if "「" in body or "『" in body else "narration"
            use = run_speaker if kind == "speech" else ""
            records.append({"kind": kind, "speaker": use, "text": tidy_text(body)})

    return records, status


def extract_file(path: Path) -> dict:
    docs = load_scripts(path)
    codec = detect_codec(docs)
    all_records: list[dict] = []
    all_status: list[dict] = []
    for blob in docs:
        text = decode_text(blob, codec)
        recs, st = parse_document(text, codec)
        all_records.extend(recs)
        all_status.extend(st)
    all_records = merge_continuations(all_records)
    speech = [r for r in all_records if r["kind"] == "speech" and r["text"]]
    narr = [r for r in all_records if r["kind"] == "narration" and r["text"]]
    return {
        "path": str(path),
        "codec": codec,
        "documents": len(docs),
        "records": all_records,
        "status": all_status,
        "speech": len(speech),
        "narration": len(narr),
        "chars": sum(len(r["text"]) for r in speech + narr),
        "speakers": sorted({r["speaker"] for r in speech if r["speaker"]}),
    }
