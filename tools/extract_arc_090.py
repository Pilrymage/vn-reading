#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""090-Nanairo Reincarnation -> Chinese book from the patch `chs.pck`.

What is established (see `data/engine_trials/arc.json` for the byte evidence):

* `chs.pck` is an `EVB\\0` container (NanaPatch).  Its node table parses --
  125 nodes named `MAIN.MES`, `NANAIRO_01.MES` ... -- but the node record
  carries no offset field, so the payload base cannot be derived from it.
* The payload *is* however **plaintext GBK**: strict scans (Hanzi + Chinese
  punctuation, no half-width kana, no U+FFFD) find tens of thousands of real
  sentences, e.g. `…是这个想法传递到了吗，她握住性器的手也更加激烈地上下撸动。`

So the extractor reads the runs directly and keeps file order, which is story
order because the payload is stored in node order.  No fabricated text: every
record comes from a decode that passed the strict filter.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book  # noqa: E402

ROOT = "090-Nanairo Reincarnation"
GAME = Path(r"F:\Galgame\_extract") / ROOT / "ないろリンカネーション"
CACHE = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "arcwork"

CN_PUNCT = re.compile(r"[\u3002\uff0c\uff01\uff1f\u201c\u201d\u3001\uff1b\uff1a\u2026\u2014"
                      r"\u300c\u300d\u300e\u300f]")
QUOTE_START = re.compile(r"^[\u300c\u201c\u300e\uff08(]")
# a record that ends here is a finished line; anything else continues.
# `…` and `―` are deliberately excluded: they end a clause, not a line.
TERMINAL = re.compile(r"[。！？」』”\u300d]$")
HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
BAN = re.compile(r"[\uff61-\uff9f\u0080-\u00ff\ufffd]")
SPLIT = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]+")
# the 1-2 junk bytes a record carries before its own newline
LEAD = re.compile(r"^[^\u4e00-\u9fff\u300c\u201c]*[\r\n]+")


def read_blob() -> bytes:
    """Read the whole patch, preferring a complete local copy.

    A partial cache is worse than no cache: an earlier copy stopped at 10 MiB
    (F: was saturated by concurrent jobs) and silently truncated the book to
    62% of the archive, so the copy is only used when its size matches the
    source exactly.
    """
    src = GAME / "chs.pck"
    full = src.stat().st_size
    p = CACHE / "090__chs.pck"
    if p.exists() and p.stat().st_size == full:
        print(f"  using complete cache copy ({full} B)")
        return p.read_bytes()
    buf = bytearray()
    with src.open("rb", buffering=0) as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            buf += chunk
    if len(buf) != full:
        raise SystemExit(f"short read: {len(buf)} of {full} B")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(buf)
    print(f"  read {len(buf)} B from source, cached")
    return bytes(buf)


def clean(s: str) -> str:
    s = LEAD.sub("", s)
    s = s.replace("\r", "\n")
    s = s.split("\n")[0] if "\n" in s else s
    return s.replace("\u3000", " ").strip()


# Every record in the code stream is preceded by a couple of opcode/flag bytes,
# so a run usually arrives as `37\x0e3伊予` -- the name itself is the trailing
# CJK part.  `伊予` is stored exactly like that (bytes d2 c1 d3 e8 00).
JUNK_PREFIX = re.compile(r"^[^\u4e00-\u9fff\u300c\u300e\u201c\uff08]*")
ASCII_RUN = re.compile(r"[A-Za-z0-9]+")
NAME_ONLY = re.compile(r"^[\u4e00-\u9fff]{2,4}$")


def strip_prefix(s: str) -> str:
    return JUNK_PREFIX.sub("", s)


def is_name(s: str) -> bool:
    """A bare 2-4 Han name sitting in its own record."""
    return bool(NAME_ONLY.match(s)) and not QUOTE_START.match(s)


def is_prose(s: str) -> bool:
    if len(s) < 6 or BAN.search(s):
        return False
    # a GBK decode of binary often lands in the same rare-character block; real
    # prose either carries Chinese punctuation or is long and Hanzi-dense, and
    # never strings ascii letters/digits through the middle of a sentence.
    if len(ASCII_RUN.findall(s)) >= 3:
        return False
    han = len(HAN.findall(s))
    if han < 4 or len(KANA.findall(s)) > max(1, han * 0.2):
        return False
    return bool(CN_PUNCT.search(s)) or han >= 8


def runs(blob: bytes) -> list[tuple[str, str]]:
    """('name'|'text', s) records in payload order.

    Names are their own record (`…33 d2 c1 d3 e8 00` = `伊予`), so they are
    kept here even though they are short: the length filter that used to drop
    them is what made 99% of the dialogue nameless.
    """
    out: list[tuple[str, str]] = []
    pos = 0
    for m in SPLIT.finditer(blob):
        if m.start() > pos:
            raw = blob[pos:m.start()]
            if 4 <= len(raw) <= 20000:
                try:
                    s = raw.decode("gbk")
                except UnicodeDecodeError:
                    s = None
                if s:
                    s = clean(strip_prefix(s) if not QUOTE_START.match(
                        clean(s)) else s)
                    if is_name(s):
                        out.append(("name", s))
                    elif is_prose(s):
                        out.append(("text", s))
        pos = m.end()
    return out


def build(items: list[tuple[str, str]]) -> list[dict]:
    raw: list[dict] = []
    pending: str = ""
    for kind, s in items:
        if kind == "name":
            pending = s
            continue
        if pending and QUOTE_START.match(s):
            raw.append({"kind": "speech", "speaker": pending, "text": s})
            pending = ""
            continue
        # a name that is not followed by a quoted line was a stage label
        pending = ""
        k = "speech" if QUOTE_START.match(s) else "narration"
        raw.append({"kind": k, "speaker": "", "text": s})
    # The payload is split at control bytes, so one displayed line often
    # arrives as two or three runs.  Re-join a run that stopped mid-sentence
    # with the next one -- the marker of a real line break here is a terminal
    # punctuation mark, not the byte boundary.
    out: list[dict] = []
    for rec in raw:
        prev = out[-1] if out else None
        joinable = bool(
            prev
            and not TERMINAL.search(prev["text"])
            and not QUOTE_START.match(rec["text"])
            and (prev["speaker"] == rec["speaker"] == "")
            and (prev["kind"] == rec["kind"]
                 # an unclosed 「…」 arrived as speech + narration: keep it one
                 # speech record rather than tearing the sentence in two
                 or (prev["kind"] == "speech" and rec["kind"] == "narration"
                     and "\u300d" not in prev["text"])))
        if joinable and prev is not None:
            out[-1] = {"kind": prev["kind"], "speaker": prev["speaker"],
                       "text": prev["text"] + rec["text"]}
        else:
            out.append(rec)
    # The engine writes a name record when the speaker *changes*, so quoted
    # lines that follow a named one with no narration in between belong to that
    # same speaker.  Deliberately conservative: an intervening narration clears
    # the name rather than lending it forward.
    for i, rec in enumerate(out):
        if (rec["kind"] == "speech" and not rec["speaker"] and i
                and out[i - 1]["kind"] == "speech" and out[i - 1]["speaker"]):
            rec["speaker"] = out[i - 1]["speaker"]
    return out


def main() -> None:
    blob = read_blob()
    print(f"blob {len(blob)} bytes")
    items = runs(blob)
    n_txt = sum(1 for k, _s in items if k == "text")
    n_nm = sum(1 for k, _s in items if k == "name")
    n_chr = sum(len(s) for k, s in items if k == "text")
    print(f"records: text={n_txt} name={n_nm} chars={n_chr}")
    recs = build(items)
    write_book(
        root=ROOT,
        records=recs,
        file="chs.pck",
        codec="gbk",
        engine="gsiwin-silkys-plus (EVB patch container)",
        note=("汉化补丁 chs.pck（EVB 容器，节点名 125 个 .MES）内的明文 GBK 正文；"
              "容器节点记录不含偏移字段，故按文件字节序抽取，与打包顺序一致。"
              "说话人：.MES 里名字是独立记录（如 `…33 d2 c1 d3 e8 00` = 伊予），"
              "取“名字记录紧邻引号台词”并沿连续台词继承；中间夹旁白即清空。"),
    )


if __name__ == "__main__":
    main()
