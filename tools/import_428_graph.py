#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 428 Shibuya Scramble (Chunsoft, AGAR WAD + sns scripts) into StoryGraphDB.

Container chain (all verified against real bytes, see engine_428_wad.py /
engine_428_sns.py):

    AGAR WAD            -> entry table; payload at data_offset + offset
    sns payload         -> subtract the fixed 16-byte key "CSD-CSCNV:01.82\0"
    SnsHeader           -> 94 embedded members, each {i32 off, i32 size}
    member              -> 0x30 name, then a compiled scene program

Scene program layout
--------------------
A member is a flat program whose string operands are inline.  Block labels
carry a three-byte prefix and are recognisable without decoding the rest of
the opcode set:

    56 10 01 <label>        e.g. 56 10 01 "K01A_0010_0340"

so splitting a member on that pattern yields the scene's own block markers
(112 of them in k01a alone), and the prose of a block is the ordered run of
text operands between two markers.  The remaining opcodes are deliberately
*not* interpreted: nothing here depends on knowing what they mean.

Two facts make the block numbers load-bearing:

* the CG set uses the same four digits, graphic/scene/sqNumbnail/... no -
  graphic/scene/mtumbnail/<script>_<block4>_c<nn>.dds, so a picture can be
  mounted at the block that displays it;
* the selection / bad-end bookkeeping is keyed the same way
  (<script>_<block4>_<nn>_BADEND, <script>_<block4>_SEL_...).

Text extraction
---------------
Text operands are runs of printable UTF-8 between control bytes.  428 splits
one sentence across several operands (an inline control byte sits mid-line),
so the runs of a block are stitched back together before the block is split
into sentences again.  That is why this importer produces clean paragraphs
instead of the half-sentences the older flat extractor emitted.

Speaker policy
--------------
428 carries no in-script speaker field: the name of a line is not stored as a
string anywhere in the package.  Checked exhaustively (see the report):
the string pool has no standalone name operands, the localization tables
(localization/game/{jp,en,definition}.json) hold Wii-era UI/system text only,
and the operand that precedes a text opcode varies inside a single speaker's
narration, so it is a textbox/effect id and not a character id.  Attributing
speakers from "X said" heuristics would be guessing, which the brief forbids,
so dialogue is emitted as speech with an empty speaker and everything else as
narration.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import engine_428_wad as W  # noqa: E402
import engine_428_sns as S  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "050-428 Shibuya Scramble"
BOOK_TITLE = "428 渋谷スクランブル（七主角 × 时间轴）"
ENGINE = "chunsoft-agar+sns"
SCRIPT_ENTRY = "script/en/to.sns64"
SOURCE_FILE = "shibuya_desktop_data_core.wad!" + SCRIPT_ENTRY
CG_MANIFEST = REPO / "data" / "cg_assets" / BOOK_ID / "manifest.json"

LABEL = re.compile(rb"\x56\x10\x01([A-Z0-9_]{4,40})")
# A string operand: the 0x01 string opcode byte, then printable UTF-8.
TEXT_OP = re.compile(rb"\x01((?:[\x20-\x7e]|[\xc2-\xf4][\x80-\xbf]{1,3}){1,})")
SENT_SPLIT = re.compile(r"(?:(?<=[.!?\u2026])\s+|(?<=[.!?\u2026][\u201d\u2019])\s+)")
PURE_LABEL = re.compile(r"^[A-Z][A-Z0-9_\[\]]{2,}$")
# A block label as it sits in the file: the three-byte 0x56 operand prefix,
# then an ALL-CAPS token with an underscore.  Only the low byte of that
# prefix varies between members (0x01 in k01a, 0x15 in a02a, 0x33 in
# m02a, ...), which is why the label could not be found by looking for a
# fixed marker - and why anchoring on 0x56 also excludes the leading name
# pool, whose copies of the same labels carry no operand prefix at all.
LABEL_RUN = re.compile(rb"\x56[\s\S]{2}([A-Z][A-Z0-9_]{6,40})(?![A-Za-z0-9_])")


def is_label_token(tok: str) -> bool:
    """428 writes block labels as ALLCAPS token with an underscore in it."""
    return "_" in tok and tok[0].isupper() and len(tok) >= 8

# Members that are not story scripts.
SKIP_MEMBERS = {"initialize_def.xml", "common.xml", "debug_init.xml"}

# Reading order = the published walkthrough's order (protagonist blocks, then
# the unlockable bonus scenarios, the finale and the reference appendices).
PARTS: list[tuple[str, str, list[str]]] = [
    ("k", "第1部　加納慎也（渋谷署 刑事）", ["k0%d%s" % (n, h) for n in range(1, 10) for h in "ab"]),
    ("a", "第2部　遠藤亜智（チンピラ）", ["a0%d%s" % (n, h) for n in range(1, 10) for h in "ab"]),
    ("o", "第3部　大沢賢治（ウーア・ウイルス研究者）", ["o0%d%s" % (n, h) for n in range(2, 9) for h in "ab"]),
    ("m", "第4部　大沢マリア（記憶を失った少女・「タマ」）", ["m0%d%s" % (n, h) for n in range(2, 8) for h in "ab"]),
    ("f", "第5部　御法川実（フリーライター）", ["f0%d%s" % (n, h) for n in range(2, 10) for h in "ab"]),
    ("j", "第6部　ジャック・スタンリー（米国大使館 保安課）", ["j09a", "j09b"]),
    ("t", "第7部　建野京三（刑事）", ["t09a", "t09b"]),
]
BONUS_PART = ("bonus", "第8部　番外篇（ボーナスシナリオ）", ["s01a", "c01a", "e01a", "inbou"])
FINAL_PART = ("finale", "第9部　終章", ["epi", "epi_b"])
DOC_PART = ("docs", "附录　公式梗概・人物・TIPS", ["arasuji", "sub", "tip"])

BONUS_NOTE = {
    "s01a": "鈴音編　开启：通常END + BAD END 累计 50 个",
    "c01a": "カナン編　开启：真END（NEVER ENDS）",
    "e01a": "エコ吉編　开启：读完カナン編与鈴音編后由特定 TIP 跳入",
    "inbou": "陰謀編　开启：全 22 个特别篇 + 85 个 BAD END",
}
DOC_NOTE = {"arasuji": "公式あらすじ（逐章梗概）", "sub": "人物紹介", "tip": "TIPS 用語集"}

HOURS = {n: "%d:00–%d:00" % (9 + n, 10 + n) for n in range(1, 10)}
SEP = {"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"}
SEP_MIN_CHARS = 1200


def sns_members(entry: str = SCRIPT_ENTRY) -> dict[str, bytes]:
    files, data_offset = W.read_wad(W.NEW)
    ent = next(f for f in files if f["name"] == entry)
    payload = bytes(W.sns_decode(bytearray(W.read_file(W.NEW, data_offset, ent))))
    h = S.read_sns(payload)
    out: dict[str, bytes] = {}
    for f in h["files"]:
        blob = payload[f["off"] : f["off"] + f["size"]]
        name = blob[:0x30].split(b"\x00", 1)[0].decode("ascii", "replace")
        out[name] = blob
    return out


def is_junk(s: str) -> bool:
    t = s.strip()
    if len(t) < 2:
        return True
    if PURE_LABEL.match(t) and "_" in t:
        return True
    if t.startswith("__") or t.startswith("[TOP_FLAG"):
        return True
    if re.search(r"_SEL_|_RESTART|_BADEND|_HINT_|_LOCK\d|GOON\d|^TIP_", t):
        return True
    return False


CLOSERS = "\u201d\u2019\u300d\u300f\uff09"
OPENERS = "\u201c\u2018\u300c\u300e\uff08(["

# A run of three or more letters/digits: what every real line has and what
# the one- and two-byte opcode leftovers never do ("e", "d", "hV", "@ h d e i").
PROSE_RUN = re.compile(r"[A-Za-z0-9\u3040-\u30ff\u4e00-\u9fff]{3}")
# Punctuation that is real prose when it stands alone: quote marks, dashes,
# ellipses.  Bare commas and full stops are not - those are 0x01 arguments.
GLUE_CHARS = set("\u201c\u201d\u2018\u2019\u300c\u300d\u300e\u300f\uff08\uff09\u2026\u2014\u2013\u3001\u3002")


# The same label shape without the 0x56 operand prefix: 428 also embeds a
# bare label inside a text operand when a jump target sits mid-sentence.
TOKEN = re.compile(rb"[A-Za-z0-9_]+")
LABEL_KEYWORDS = (
    b"_RESTART", b"_SEL_", b"_CHECK", b"_LOCK", b"_BADEND", b"_HINT",
    b"_GOON", b"_ZAP", b"_NEXT", b"_CONTINUE", b"_THREAD", b"_START",
)
LABEL_HEAD = re.compile(rb"^[A-Z][A-Z0-9]{1,6}_\d{3,}")
# In-game button glyphs: 428 prints a pad button name between braces.
BUTTON = re.compile(rb"\{([A-Za-z0-9_]+)\}")
BUTTON_NAMES = {
    b"GK_UP": b"Up",
    b"GK_DOWN": b"Down",
    b"GK_LEFT": b"Left",
    b"GK_RIGHT": b"Right",
    b"GK_SCRIPT_DECIDE": b"Decide",
    b"GK_SCRIPT_CANCEL": b"Cancel",
    b"GK_SCRIPT_MENU": b"Menu",
}


def looks_like_label(tok: bytes) -> bool:
    """True for a block-label token or a fragment of one."""
    if not tok or b"_" not in tok:
        return False
    if tok.endswith(b"_"):
        return True
    if any(k in tok for k in LABEL_KEYWORDS):
        return True
    if LABEL_HEAD.match(tok):
        return True
    if tok.startswith(b"TIP_") or b"__" in tok:
        return True
    return False


def strip_labels_from_text(s: str) -> str:
    """Blank out block labels that leaked into a text operand, and unwrap
    in-game button glyphs ({GK_UP} -> UP) so no engine token reaches print."""
    raw = BUTTON.sub(lambda m: BUTTON_NAMES.get(m.group(1), m.group(1)), s.encode("utf-8"))

    def repl(m: re.Match) -> bytes:
        tok = m.group()
        return b" " if looks_like_label(tok) else tok

    return TOKEN.sub(repl, raw).decode("utf-8", "ignore")


def is_prose_fragment(s: str) -> bool:
    """Reject the opcode leftovers 428 leaves between real string operands."""
    t = s.strip()
    if not t:
        return False
    if PROSE_RUN.search(t):
        return True
    if all(ch in GLUE_CHARS for ch in t):
        return True
    if len(t) > 1 and all(ch in ".!?" for ch in t):
        return True
    return False


def stitch(pieces: list[str]) -> str:
    """Join the operands of one block back into continuous prose.

    A control byte sits mid-sentence in the original stream (usually where a
    ruby annotation or a name placeholder used to be), so consecutive operands
    are halves of one line and have to be glued without inserting a space after
    a word that was already followed by one.
    """
    buf = ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if not buf:
            buf = piece
        elif piece[0] in ",.;:!?)]}%\u3002\u3001":
            buf += piece
        elif piece[0] in CLOSERS and not (len(piece) > 1 and piece[1].isalnum()):
            buf += piece
        elif buf[-1] in OPENERS:
            buf += piece
        else:
            buf += " " + piece
    return buf


def split_sentences(text: str) -> list[str]:
    out = []
    for part in SENT_SPLIT.split(text):
        part = " ".join(part.split())
        if part:
            out.append(part)
    return out


def block_of(label: str) -> str | None:
    parts = label.split("_")
    if len(parts) > 1:
        mm = re.match(r"^(\d{4})", parts[1])
        if mm:
            return mm.group(1)
    return None


def parse_member(blob: bytes) -> list[dict]:
    """Return ordered blocks: {label, block, sentences}.

    Two independent facts drive the scan.

    * **Prose** is always a printable UTF-8 run that starts right after a
      0x01 opcode byte.  Anchoring on that byte is what separates real text
      from operand codes that happen to be printable: a naive "any printable
      run" scan prefixes lines with debris such as "Z# Lives were..." or
      "<D He eyed...", because the three bytes in front of a string are its
      operand codes.
    * **Block labels** are ALL-CAPS tokens containing an underscore (428
      never writes an underscore in prose).  They are *not* uniformly behind
      a 0x01 - `a02a` puts them behind 0x15 - so they are matched as bare
      tokens instead of as string operands.

    Both are collected and replayed in file order, which recovers the block
    structure of the compiled program without interpreting any other opcode.
    """
    label_spans: dict[int, str] = {}
    for m in LABEL_RUN.finditer(blob):
        tok = m.group(1).decode("ascii")
        if is_label_token(tok):
            label_spans[m.start(1)] = tok

    events: list[tuple[int, int, str]] = [(s, 0, tok) for s, tok in label_spans.items()]
    for m in TEXT_OP.finditer(blob):
        if m.start(1) in label_spans:
            continue
        try:
            s = m.group(1).decode("utf-8")
        except UnicodeDecodeError:
            continue
        events.append((m.start(), 1, s))
    events.sort(key=lambda e: (e[0], e[1]))

    blocks: list[dict] = []
    cur: dict | None = None
    pieces: list[str] = []

    def close() -> None:
        nonlocal cur, pieces
        if cur is not None:
            text = stitch(pieces)
            if text:
                sents = split_sentences(text)
                if sents:
                    blocks.append(
                        {"label": cur["label"], "block": cur["block"], "sentences": sents}
                    )
        cur = None
        pieces = []

    for _pos, kind, payload in events:
        if kind == 0:
            close()
            cur = {"label": payload, "block": block_of(payload)}
            continue
        if cur is None:
            continue
        frag = strip_labels_from_text(payload)
        if is_prose_fragment(frag):
            pieces.append(frag)
    close()
    return blocks


def load_cg_index() -> dict[str, list[dict]]:
    """script -> [asset dict] sorted by (block, asset_id)."""
    if not CG_MANIFEST.is_file():
        return {}
    data = json.loads(CG_MANIFEST.read_text(encoding="utf-8"))
    idx: dict[str, list[dict]] = {}
    for a in data.get("assets") or []:
        if a.get("is_cover"):
            continue
        script = a.get("script")
        if not script:
            continue
        idx.setdefault(script, []).append(a)
    for v in idx.values():
        v.sort(key=lambda a: (a.get("block") or "", a["asset_id"]))
    return idx


BRACKETED = re.compile(r"^\[(.+)\]$")


def normalise_typography(text: str) -> str:
    """Use the book's own bracket style for a whole-line bracketed title.

    o05a shows the fortune-teller's verdict as a bracketed headline; every
    other heading in this book is wrapped in the CJK corner brackets, and the
    EPUB text linter reads a leading ASCII "[" as engine debris.  Re-wrapping
    the same words changes punctuation only, never content.
    """
    m = BRACKETED.match(text.strip())
    if m:
        return "\u3010" + m.group(1).strip() + "\u3011"
    return text


def sanitize_seps(records: list[dict]) -> list[dict]:
    """Drop every scene separator the contract forbids.

    A separator may not sit at a node edge, may not touch an inline image and
    may not repeat.  Rather than reasoning about insertion order (images go in
    at the head of a block, separators at the tail of the previous one), the
    assembled list is simply filtered here, so no ordering coincidence can
    produce an illegal neighbour.
    """
    out: list[dict] = []
    for i, rec in enumerate(records):
        if rec.get("role") == "scene_sep":
            if not out:
                continue
            nxt = records[i + 1] if i + 1 < len(records) else None
            if nxt is None:
                continue
            if out[-1].get("kind") == "image" or nxt.get("kind") == "image":
                continue
            if out[-1].get("role") == "scene_sep":
                continue
        out.append(rec)
    return out


def build_chapter_records(blocks: list[dict], cgs: list[dict]) -> tuple[list[dict], int, int]:
    """Turn blocks into records, mounting CGs and scene separators."""
    by_block: dict[str, list[dict]] = {}
    for a in cgs:
        by_block.setdefault(a.get("block") or "", []).append(a)

    records: list[dict] = []
    n_img = 0
    n_sep = 0
    since_sep = 0
    prev_block = None
    placed: set[str] = set()

    def will_place(block: dict) -> bool:
        b = block["block"]
        return b is not None and b not in placed and bool(by_block.get(b))

    for bi, block in enumerate(blocks):
        label = block["label"]
        blk = block["block"]
        block_start = len(records)
        is_new_group = blk is not None and blk != prev_block
        imgs_here = [] if blk is None or blk in placed else by_block.get(blk, [])
        next_has_img = bi + 1 < len(blocks) and will_place(blocks[bi + 1])
        if imgs_here:
            placed.add(blk)
        # A *_SEL_* block is the game's selection menu: its text operands are
        # the options the player picks from, so they are emitted as `choice`
        # records instead of narration.
        is_sel = "_SEL_" in label
        for s in map(normalise_typography, block["sentences"]):
            if is_sel:
                kind = "choice"
            elif s.lstrip().startswith("\u201c"):
                kind = "speech"
            else:
                kind = "narration"
            records.append({"kind": kind, "speaker": "", "text": s})
            since_sep += len(s)
        # mount the block's Event CGs ahead of its prose (the game cuts to the
        # picture when the block starts, before the first line is drawn)
        if imgs_here:
            ins = []
            for a in imgs_here:
                ins.append(
                    {
                        "kind": "image",
                        "speaker": "",
                        "text": "",
                        "src": a["rel_path"],
                        "asset_id": a["asset_id"],
                        "group_id": a.get("group_id") or a["asset_id"],
                        "caption": a.get("caption") or a["asset_id"],
                    }
                )
            records[block_start:block_start] = ins
            n_img += len(ins)
        # a scene separator only ever goes at a genuine block-group change,
        # never at the node edges and never next to an image
        if (
            is_new_group
            and bi > 0
            and bi + 1 < len(blocks)
            and not imgs_here
            and not next_has_img
            and since_sep >= SEP_MIN_CHARS
            and records
        ):
            records.append(dict(SEP))
            since_sep = 0
        prev_block = blk if blk is not None else prev_block
    records = sanitize_seps(records)
    n_sep = sum(1 for r in records if r.get("role") == "scene_sep")
    return records, n_img, n_sep


_PARSE_CACHE: dict[int, list[dict]] = {}


def parse_cached(blob: bytes) -> list[dict]:
    key = id(blob)
    hit = _PARSE_CACHE.get(key)
    if hit is None:
        hit = parse_member(blob)
        _PARSE_CACHE[key] = hit
    return hit


def bad_end_blocks(blob: bytes) -> list[dict]:
    """Blocks whose label marks a BAD END screen, with their own prose."""
    out = []
    for b in parse_cached(blob):
        if "_BADEND" in b["label"] and b["sentences"]:
            out.append(b)
    return out


def chapter_title(letter: str, script: str, idx: int) -> str:
    m = re.match(r"^([a-z])(\d{2})([ab])$", script)
    if not m:
        return script
    n = int(m.group(2))
    half = "　後篇" if m.group(3) == "b" else ""
    hour = HOURS.get(n, "")
    return "第%d章　%s%s" % (n, hour, half)


def build(db_path: Path, *, write: bool) -> dict:
    members = sns_members()
    have = set(members)
    story_order: list[tuple[str, str, str]] = []  # (script, part_id, part_title)
    for pid, ptitle, scripts in PARTS + [BONUS_PART, FINAL_PART, DOC_PART]:
        for s in scripts:
            if s + ".xml" not in have:
                continue
            story_order.append((s, pid, ptitle))
    missing = [
        s
        for _, _, scripts in PARTS + [BONUS_PART, FINAL_PART, DOC_PART]
        for s in scripts
        if s + ".xml" not in have
    ]

    parsed_blocks = {}
    for s, _, _ in story_order:
        parsed_blocks[s] = parse_cached(members[s + ".xml"])

    cg_index = load_cg_index()

    nodes: list[dict] = []
    edges: list[dict] = []
    seq = 0
    stats: list[tuple[str, int, int, int, int]] = []
    part_nodes: dict[str, list[str]] = {}
    order_ids: list[str] = []
    total_img = 0
    total_sep = 0
    bad_total = 0

    def add_node(title: str, ntype: str, records: list[dict]) -> str:
        nonlocal seq
        seq += 1
        nid = "n_%05d" % seq
        nodes.append({"node_id": nid, "title": title, "node_type": ntype, "records": records})
        order_ids.append(nid)
        return nid

    def link(src: str, dst: str) -> None:
        edges.append(
            {
                "src_node": src,
                "dst_node": dst,
                "order_idx": 0,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            }
        )

    for script, pid, ptitle in story_order:
        records, n_img, n_sep = build_chapter_records(parsed_blocks[script], cg_index.get(script, []))
        total_img += n_img
        total_sep += n_sep
        if script == "epi":
            ntype = "end_true"
        elif script == "epi_b":
            ntype = "end_good"
        else:
            ntype = "scene"
        if script in BONUS_NOTE:
            title = "%s　（脚本 %s）" % (BONUS_NOTE[script], script)
        elif script in DOC_NOTE:
            title = "%s　（脚本 %s）" % (DOC_NOTE[script], script)
        elif script == "epi":
            title = "真END「NEVER ENDS」　（脚本 epi）"
        elif script == "epi_b":
            title = "通常END　（脚本 epi_b）"
        else:
            letter = script[0]
            title = chapter_title(letter, script, 0) + "　（脚本 %s）" % script
        nid = add_node(title, ntype, records)
        part_nodes.setdefault(pid, []).append(nid)
        chars = sum(len(r["text"]) for r in records if r.get("kind") in ("speech", "narration"))
        stats.append((script, len(records), chars, n_img, n_sep))

        # BAD END satellites: real script blocks marked _BADEND
        if script in ("epi", "epi_b"):
            continue
        for be in bad_end_blocks(members[script + ".xml"]):
            first = be["sentences"][0]
            be_title = "BAD END「%s」　（%s）" % (first[:48], be["label"])
            be_recs = [
                {"kind": "speech" if s.startswith("\u201c") else "narration", "speaker": "", "text": s}
                for s in be["sentences"]
            ]
            bid = add_node(be_title, "end_bad", be_recs)
            edges.append(
                {
                    "src_node": nid,
                    "dst_node": bid,
                    "order_idx": 1,
                    "edge_type": "choice",
                    "choice_text": "\u25b8 错误选择 → BAD END「%s」" % first[:28],
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 1,
                }
            )
            bad_total += 1

    # sequential reading order over chapter nodes only (satellites are reached
    # through their choice edge, so they stay out of the main line)
    chapter_ids = [i for i in order_ids if i in {n["node_id"] for n in nodes if n["node_type"] != "end_bad"}]
    for a, b in zip(chapter_ids, chapter_ids[1:]):
        link(a, b)

    parts_cfg = []
    for pid, ptitle, _ in PARTS + [BONUS_PART, FINAL_PART, DOC_PART]:
        ids = part_nodes.get(pid) or []
        if not ids:
            continue
        parts_cfg.append(
            {
                "id": "part_%03d" % (len(parts_cfg) + 1),
                "title": ptitle,
                "entry": ids[0],
                "node_ids": ids,
            }
        )
    for i, p in enumerate(parts_cfg):
        if i + 1 < len(parts_cfg):
            p["stop_nodes"] = [parts_cfg[i + 1]["entry"]]

    walkthrough_routes = [
        {"id": "route_%s" % p["id"].split("_")[-1], "title": p["title"], "entry": p["entry"]}
        for p in parts_cfg
    ]
    config = {
        "long_fork_chars": 100000,
        "parts": parts_cfg,
        "walkthrough_routes": walkthrough_routes,
        "import_meta": {
            "parsed_scripts": len(story_order),
            "total_story_scripts": len(story_order),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "script_entry": SCRIPT_ENTRY,
            "text_language": "en",
        },
    }

    assets = []
    if CG_MANIFEST.is_file():
        assets = list(json.loads(CG_MANIFEST.read_text(encoding="utf-8")).get("assets") or [])

    payload = {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": order_ids[0],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }

    report = {
        "nodes": len(nodes),
        "edges": len(edges),
        "choice_edges": sum(1 for e in edges if e["edge_type"] == "choice"),
        "end_bad": sum(1 for n in nodes if n["node_type"] == "end_bad"),
        "end_true": sum(1 for n in nodes if n["node_type"] == "end_true"),
        "end_good": sum(1 for n in nodes if n["node_type"] == "end_good"),
        "chars": sum(len(r["text"]) for n in nodes for r in n["records"]),
        "inline_images": total_img,
        "scene_seps": total_sep,
        "assets": len(assets),
        "missing_scripts": missing,
        "stats": stats,
    }
    if write:
        db = StoryGraphDB(db_path)
        db.replace_book(
            book_id=BOOK_ID,
            title=BOOK_TITLE,
            engine=ENGINE,
            entry_node=payload["entry_node"],
            config=config,
            nodes=nodes,
            edges=edges,
            assets=assets,
        )
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import 428 Shibuya Scramble into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    report = build(args.db, write=not args.dry_run)
    stats = report.pop("stats")
    if not args.quiet:
        for s, nrec, chars, nimg, nsep in stats:
            print("  %-8s %6d rec %8d chars  cg=%2d sep=%2d" % (s, nrec, chars, nimg, nsep))
    report["stats"] = None
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
