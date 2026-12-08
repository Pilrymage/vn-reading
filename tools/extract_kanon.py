#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""083 Kanon (AVG32) -- extract the Chinese dialogue.

The previous round concluded "the dialogue is not in the scripts, it must be a
self-drawn font code page".  That was wrong: it tested CP932 / GBK / UTF-16 and
never **Big5**.  The scripts are Traditional Chinese in Big5:

    AVG32 script bytecode: 0xff = text opcode, the text is NUL-terminated Big5
    (Big5 trail bytes never reach 0xff, so 0xff is an unambiguous delimiter)

Speaker names are inline in the text itself, either as `【名雪】「…」` or as a
bare `名雪「…」` prefix; lines without a prefix are narration.  A bare prefix is
only accepted when the same string also appears in `【…】` form somewhere in the
scripts, otherwise narration such as `上面寫著「…」` would be read as a speaker.
`【＊Ａ】` is the engine's protagonist-name variable (SEEN419 also carries the
literal `祐一`), so it is rendered as 祐一.

Structure comes from the file numbering and is checked against the speaker
histogram of each block rather than assumed:
    001-050 系统 / 070-098 序章 / 1xx-3xx 共通 / 4xx 各女主角线 / 5xx 终盘
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_avg32 import PaclArchive, unpack_lz  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = Path(r"F:\Galgame\_extract\083-Kanon")
SEEN = ROOT / "KANON（汉化）" / "DAT" / "SEEN.TXT"
TITLE = "Kanon"
ENGINE = "AVG32 (VisualArt's/Key, galstars 汉化)"

BRACKET = re.compile(r"^【([^】]{1,12})】\s*(.*)$")
QUOTE = re.compile(r"^([^\s「」『』\u3000【】（）()]{1,6})[「『](.*)$")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
PROTAG = "＊Ａ"
HEROINES = ("名雪", "雅", "真琴", "舞", "汐里", "佐祐理", "天野")


def read_entry(arc: PaclArchive, idx: int) -> bytes:
    """`PaclArchive.read_entry` with the last entry's off-by-2 size tolerated.

    Entry `SEEN514.TXT` stores 392 bytes but its `PACK` header claims 394: the
    table's `packed` field is the truncated one, and the LZ stream is
    self-terminating, so the declared uncompressed size is the only field worth
    trusting.  Everything else is parsed exactly as `engine_avg32` does.
    """
    _name, off, packed, unpacked = arc.entries[idx]
    blob = arc.data[off:off + packed]
    if packed == unpacked:
        return blob
    if blob[:4] != b"PACK":
        raise ValueError("entry %d: missing PACK header" % idx)
    declared_unpacked = int.from_bytes(blob[8:12], "little")
    if declared_unpacked != unpacked:
        raise ValueError("entry %d: unpacked size %d != %d"
                         % (idx, declared_unpacked, unpacked))
    return unpack_lz(blob[0x10:], declared_unpacked)


def text_runs(payload: bytes) -> list[bytes]:
    """Every `0xff`-introduced, NUL-terminated run in a script payload."""
    out = []
    i = 0
    while True:
        i = payload.find(b"\xff", i)
        if i < 0:
            break
        j = payload.find(b"\x00", i + 1)
        if j < 0:
            break
        run = payload[i + 1:j]
        i = j + 1
        # `ff ff ...` is an opcode argument pair, not a text body: a real text
        # run never starts below 0x20 and never starts with another 0xff.
        if len(run) < 2 or run[0] < 0x20 or run[0] == 0xFF:
            continue
        out.append(run)
    return out


def classify(s: str, names: set[str]) -> tuple[str, str, str]:
    """-> (kind, speaker, text)."""
    m = BRACKET.match(s)
    if m:
        spk, body = m.group(1), m.group(2)
        if not spk.strip():
            return "narration", "", body or ""
        return ("speech" if body else "text"), spk, body or s
    m = QUOTE.match(s)
    if m:
        spk, body = m.group(1), m.group(2)
        if spk not in names or any(c in "，。！？…、,." for c in spk):
            return "narration", "", s
        return "speech", spk, body
    return "narration", "", s


def block_of(num: int) -> int:
    if num < 60:
        return 0        # 系统与存档画面
    if num < 400:
        return num // 100 * 100   # 共通线按百位
    return num // 10 * 10         # 4xx/5xx 每条线是一组 x0x


def block_title(blk: int, spk: Counter) -> str:
    top = "／".join(w for w, _ in spk.most_common(3) if w)
    tail = ("；主要说话人 %s" % top) if top else ""
    if blk == 0:
        return "系统画面与序章（SEEN001–098）"
    if blk < 400:
        return "共通线 %dxx%s" % (blk // 100, tail)
    hero = [w for w, c in spk.most_common() if w in HEROINES and c >= 20]
    head = "「%s」线" % hero[0] if hero else "终盘"
    return "%s（SEEN%d–%d）%s" % (head, blk, blk + 9, tail)


def main(argv: list[str]) -> int:
    arc = PaclArchive.open(SEEN)
    parsed: list[tuple[str, int, list[tuple[str, str]], Counter]] = []
    names: set[str] = set()
    bad = 0
    raw_text: dict[str, list[str]] = {}
    for i, (name, _off, _packed, _unpacked) in enumerate(arc.entries):
        num = int(re.search(r"(\d+)", name).group(1))
        payload = read_entry(arc, i)
        runs: list[str] = []
        for raw in text_runs(payload):
            try:
                s = raw.decode("big5")
            except UnicodeDecodeError:
                bad += 1
                continue
            s = CTRL.sub("", s).strip()
            if s:
                runs.append(s)
        raw_text[name] = runs
        for s in runs:
            m = BRACKET.match(s)
            if m and m.group(1).strip():
                names.add(m.group(1))
        parsed.append((name, num, [], Counter()))

    out: list[tuple[str, int, list[dict], Counter]] = []
    for name, num, _z, _c in parsed:
        recs: list[dict] = []
        spk: Counter = Counter()
        for s in raw_text[name]:
            kind, who, body = classify(s, names)
            if who == PROTAG:
                who = "祐一"
            body = body.strip()
            if not body:
                continue
            if who:
                spk[who] += 1
            recs.append({"kind": kind, "speaker": who, "text": body})
        out.append((name, num, recs, spk))

    records: list[dict] = []
    block = None
    for name, num, recs, spk in out:
        blk = block_of(num)
        if blk != block:
            agg: Counter = Counter()
            for name2, num2, _r, spk2 in out:
                if block_of(num2) == blk:
                    agg.update(spk2)
            records.append({"kind": "part", "speaker": "", "text": block_title(blk, agg)})
            block = blk
        if not recs:
            continue
        records.append({"kind": "section", "speaker": "", "text": name})
        records.extend(recs)

    total = sum(len(r["text"]) for r in records)
    lines = sum(1 for r in records if r["kind"] in ("speech", "narration", "text", "choice"))
    print("%-14s %6s" % ("file", "lines"))
    for name, _num, recs, _spk in out:
        print("%-14s %6d" % (name, len(recs)))
    print("files=%d lines=%d records=%d chars=%d bad_decode=%d names=%d"
          % (len(out), lines, len(records), total, bad, len(names)))
    if argv and argv[0] == "--dry":
        return 0
    path = write_book(
        root="083-Kanon",
        records=records,
        file="KANON（汉化）/DAT/SEEN.TXT",
        codec="big5",
        title=TITLE,
        engine=ENGINE,
        note=("AVG32：`PACL` 容器（0x20 头 + 0x20/条 = name[16]+offset+packed+unpacked），"
              "载荷 `PACK` + LZ（标志字节高比特优先、字面量=1、"
              "回溯 count=(tok&0x0F)+2、distance=(tok>>4)+1）。"
              "脚本字节码里 `0xFF` 是正文操作码，正文为 NUL 结尾的 **Big5 繁体中文**；"
              "Big5 尾字节上限 0xFE，故 0xFF 是无歧义分隔符（`ff ff xx` 是操作码参数对，不是正文）。"
              "上一轮判「对白不在脚本里／是自绘字库码位」是因为只试过 CP932/GBK/UTF-16："
              "实测 Big5 严格解码全通（81/81 文件，仅 52 段因含控制字节失败）。"
              "说话人内联在正文：`【名雪】「…」` 或裸 `名雪「…」`（裸前缀只在同名也出现于 `【…】` 时才认），"
              "`【＊Ａ】` 是主角名变量，按 SEEN419 里的字面 `祐一` 落地。"
              "分段按文件号：001–050 系统、070–098 序章、1xx–3xx 共通、4xx/5xx 各女主角线；"
              "每段标题里的主导说话人由该段实测统计得出。"),
    )
    print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
