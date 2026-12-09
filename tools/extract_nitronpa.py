#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Nitro+ N2System `.nss` scripts out of `.npa` archives into `emit` records.

Three titles share this entry point:

  029-Totono    nss.npa  (676 .nss, zlib + Totono data-encryption, CP932)
  058-Demonbane nss.npa  (581 .nss, stored plain, GBK = the db_cn.exe 汉化版)
  033-Ciconia   NOT N2System — handled by extract_ciconia.py

The N2System text layer, as observed in both games
--------------------------------------------------
Story prose lives only inside `<PRE @boxNN> ... </PRE>` blocks; everything
outside is layout code.  Inside a block:

    <k>                       click-to-advance break inside one text page
    <RUBY text="読">本</RUBY>  ruby; the base text (`本`) is what gets printed
    <voice name="X" ...>      the following lines are voiced by X
    { Fw("nwX"); }            opens the name window showing X
    { DeleteFw(); }           closes the name window -> narration again
    [textNNNN]                page label, not prose
    //...                     comment

so the speaker is a *state machine*, not a per-line prefix.  `nw不明` / `nw??`
is the engine's "unknown speaker" and is rendered as narration.
"""
from __future__ import annotations

import re
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_npa as N  # noqa: E402
import engine_npa_keytbl as KEY  # noqa: E402
import engine_nitroplus as NP  # noqa: E402
from emit import write_book  # noqa: E402

PRE = re.compile(r"<PRE\b[^>]*>(.*?)</PRE>", re.S | re.I)
LABEL = re.compile(r"^\s*\[text\d+\]\s*$")
FW = re.compile(r'Fw\(\s*"nw([^"]*)"\s*\)')
FW_DEL = re.compile(r"DeleteFw\s*\(")
VOICE_TAG = re.compile(r"<voice\b[^>]*>", re.I)
VOICE_NAME = re.compile(r'name="([^"]*)"', re.I)
RUBY = re.compile(r'<RUBY\s+text="[^"]*"\s*>(.*?)</RUBY>', re.S | re.I)
KBRK = re.compile(r"<k>", re.I)
TAG = re.compile(r"<[^>]{1,400}>")
BRACE = re.compile(r"\{[^{}]*\}")
UNKNOWN_NAMES = {"不明", "？？", "??", "謎", ""}

# N2System statements that share the line with prose. A line shaped like
# `Ident(...)` / `$var = ...` / `if(...)` is engine code, never a sentence:
# real dialogue always carries CJK, and CJK is not an ASCII identifier.
CODE_CALL = re.compile(r"^\s*/?\s*[A-Za-z_][A-Za-z0-9_]*\s*\(.*\)\s*;?\s*(?://.*)?$", re.S)
CODE_KEYWORD = re.compile(
    r"^\s*(?:if|else|for|while|switch|case|default|return|break|continue|"
    r"goto|function|scene|chapter|select|call_scene|SetText|TypeBegin)\b"
)
CODE_ASSIGN = re.compile(r"^\s*[$#][^\s=]*\s*(?:=|\+=|-=|\*=|/=)")
CODE_STRAY = re.compile(r"^\s*[\w$#@*%.,;:\[\](){}<>/\\|&!+=~^`'\"-]*\s*$")

CJK = re.compile(r"[\u3000-\u30ff\u3400-\u9fff\uff01-\uff60\u2015\u2018-\u201d\u2026\u3010\u3011\u300a-\u300f]")


def is_code_line(line: str) -> bool:
    """True for a piece of engine code that leaked out of a `<PRE>` block."""
    if not line:
        return True
    if CODE_CALL.match(line) or CODE_KEYWORD.match(line) or CODE_ASSIGN.match(line):
        return True
    if "src=\"voice/" in line or line.startswith('class="'):
        return True
    # story text in these two titles is always CJK-bearing; a pure-ASCII line
    # inside a PRE block is a call, a variable or a sprite name.
    if not CJK.search(line) and CODE_STRAY.match(line):
        return True
    return False


def decode_nss(blob: bytes, codec: str) -> str:
    if codec == "gbk":
        return NP.decode_mixed_gbk(blob)
    return blob.decode("cp932", "replace")


def detect_codec(blobs: list[bytes]) -> str:
    """CP932 or GBK?  A GBK body read as CP932 turns into half-width katakana."""
    half = kana = total = 0
    for blob in blobs[:24]:
        text = blob.decode("cp932", "replace")
        total += len(text)
        half += sum(1 for c in text if "\uff61" <= c <= "\uff9f")
        kana += sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    if total and half / total > 0.02:
        return "gbk"
    return "cp932"


def clean_text(text: str) -> str:
    text = RUBY.sub(lambda m: m.group(1), text)
    text = TAG.sub("", text)
    # 0x81 0x40 (Shift-JIS ideographic space) decodes as '丂' (U+4E02) under GBK.
    text = text.replace("\u3000", " ").replace("丂", " ")
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def parse_pre(body: str, codec: str) -> list[dict]:
    """Turn one `<PRE>` block into records, tracking the name-window state."""
    out: list[dict] = []
    speaker = ""

    # `<k>` is the only intra-page break that matters; normalise the rest.
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    body = KBRK.sub("\n", body)

    for raw in body.split("\n"):
        line = raw.strip()
        # a page label and a comment can share one physical line:
        #   `[text0460]//【瑠璃】`
        line = re.sub(r"\[text\d+\]", "", line).strip()
        if not line or LABEL.match(line):
            continue
        if line.startswith("//"):
            continue
        # engine code `{ ... }` may sit on its own line, possibly several per line
        if "{" in line or "}" in line:
            m = FW.search(line)
            if m:
                name = NP._prefer_zh(m.group(1).encode("gbk", "replace"))
                speaker = "" if name.strip() in UNKNOWN_NAMES else name.strip()
            if FW_DEL.search(line):
                speaker = ""
            line = BRACE.sub("", line)
            line = line.replace("{", "").replace("}", "").strip()
            if not line or line.startswith("//"):
                continue
        vm = VOICE_TAG.search(line)
        if vm:
            nm = VOICE_NAME.search(vm.group(0))
            if nm:
                name = NP._prefer_zh(nm.group(1).encode("gbk", "replace"))
                name = NP.resolve_speaker(name, "cp932")
                speaker = "" if name.strip() in UNKNOWN_NAMES else name.strip()
            line = VOICE_TAG.sub("", line).strip()
            if not line or line.startswith("//"):
                continue
        body_text = clean_text(line)
        if not body_text or is_code_line(body_text):
            continue
        if speaker:
            out.append({"kind": "speech", "speaker": speaker, "text": body_text})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body_text})
    return out


def parse_nss(text: str, codec: str) -> list[dict]:
    out: list[dict] = []
    for m in PRE.finditer(text):
        out.extend(parse_pre(m.group(1), codec))
    return out


def decrypt_totono(raw: bytes, h, e: N.NpaEntry) -> bytes:
    """Totono's data encryption: 3x substitution table, invert, subtract key+x.

    Straight from nipa.c `extractnpa`; only the first 0x1000+len(name) bytes of
    each entry are scrambled.
    """
    tbl = KEY.table("Totono")
    buf = bytearray(raw)
    key1 = 0x12345678
    key2 = (h.key1 * h.key2) & 0xFFFFFFFF
    name = e.name.encode("cp932", "replace")
    for ch in name:
        key1 = (key1 - ch) & 0xFFFFFFFF
    key = (key1 * len(name)) & 0xFFFFFFFF
    key = (key + key2) & 0xFFFFFFFF
    key = (key * e.osize) & 0xFFFFFFFF
    k = key & 0xFF
    limit = min(len(buf), 0x1000 + len(name))
    for x in range(limit):
        r = buf[x]
        r = tbl[r]
        r = tbl[r]
        r = tbl[r]
        r = (~r) & 0xFF
        buf[x] = (r - k - x) & 0xFF
    return bytes(buf)


def load_archive(path: Path) -> tuple[list[tuple[str, bytes]], str]:
    raw, h, entries = N.open_npa(path)
    files = [e for e in entries if e.is_file]
    blobs: list[tuple[str, bytes]] = []
    for e in files:
        blob = N.read_entry(raw, h, e)
        if h.encrypted:
            blob = decrypt_totono(blob, h, e)
        if h.compressed:
            try:
                blob = zlib.decompress(blob)
            except zlib.error:
                continue
        elif h.encrypted:
            blob = blob[: e.osize]
        blobs.append((e.name, blob))
    codec = detect_codec([b for _n, b in blobs])
    return blobs, codec


def book(root: str, npa: str, *, engine: str, note: str) -> None:
    path = Path(npa)
    blobs, codec = load_archive(path)
    records: list[dict] = []
    for name, blob in blobs:
        stem = Path(name).stem
        text = decode_nss(blob, codec)
        recs = parse_nss(text, codec)
        if not recs:
            continue
        records.append({"kind": "part", "speaker": "", "text": stem})
        records.extend(recs)
    write_book(
        root=root,
        records=records,
        file=f"{path.name}",
        codec=codec,
        engine=engine,
        note=note,
    )
    return records


if __name__ == "__main__":
    base = Path(r"F:\Galgame\_extract")
    totono_v14 = Path(
        r"F:\Galgame\_extract_zh\029-Totono\你与彼女和彼女之恋╱君与彼女与彼女之恋(双版汉化步兵)"
        r"\补丁\汉化补丁\TOTONOCHSV1.4\nss-1.npa"
    )
    jobs = [
        (
            "029-Totono",
            totono_v14,
            "N2System (Nitro+)",
            "nss-1.npa: zlib + Totono table-cipher; Gallium Nitride V1.4 简体中文汉化补丁 (GBK)",
        ),
        (
            "058-Demonbane",
            base / "058-Demonbane" / "nss.npa",
            "N2System (Nitro+)",
            "nss.npa 明文 GBK = db_cn.exe 汉化版；voice/@class 属性仍为 CP932 已修复",
        ),
    ]
    for root, npa, eng, note in jobs:
        if not npa.exists():
            print(f"!! missing {npa}")
            continue
        print(f"== {root}  {npa.name}")
        book(root, str(npa), engine=eng, note=note)
