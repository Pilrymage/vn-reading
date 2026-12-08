#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Text decoder for **106-Yume Miru Kusuri** (``ruf`` / Will-AdvHD "WSC" scripts).

Why the earlier rounds stalled
------------------------------
Rounds 1-2 treated the payload as a pure *encoding* problem: they tried
cp932/gbk/utf-16, 530 constant-XOR / bit-reverse transforms, and concluded
"6-bit packing with a class tag" because the first byte of almost every run is
``== 2 (mod 4)`` and a bijective byte substitution cannot map 63 first-byte
values into 64 slots.

The payload is not encoded at all - it is **bit-rotated**, exactly like the
sibling Will/AdvHD title 044-IO (``tools/extract_io.py``) and exactly like
GARbro's ``ArcFormats/Will/ArcWILL.cs`` ``DecodeScript`` (``RotByteR(x, 2)``)::

    plain[i] = (raw[i] >> 2) | (raw[i] << 6) & 0xFF

Byte-level proof (``A002_01`` at payload +0x30 of the un-rotated stream)::

    raw    32 00 00 00 04 10 8f 0c 00 00 44 00 00 00 00 04 0c 62 0c 18 ...
    rotr2  8c 00 00 00 01 04 e3 03 00 00 11 00 00 00 00 01 03 98 03 06 ...
                    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ ASCII appears:
    ... 21 00 00 00 | 62 67 6d 30 31 00 | ... = "bgm01"
    ... 0a 00 | 53 45 5f 30 35 35 2e 6f 67 67 00 = "SE_055.ogg"
    TITLE: 07 45 56 4d 4f 44 45 00 07 4d 41 49 4e 4d 45 4e 55 00
           = "EVMODE" / "MAINMENU"

Nothing but a 2-bit rotate turns those identifiers readable, and the rotation
also explains the ``mod 4`` artefact: rotating right by two shifts the *low*
two bits of every byte into the top two bits, so class bytes stay clustered.

Container (self-consistent by two independent checks)
-----------------------------------------------------
``rio.arc``::

    +0x00 u32 version = 1
    +0x04 char[4] "WSC\\0"
    +0x08 u32 count = 164
    +0x0C u32 index_offset = 16
    entry (17 bytes): name[9] NUL-padded | u32 size | u32 offset

    index_end = 16 + 164*17 = 2804 = first data offset
    max(offset + size)       = 1658736 = file size

Script layout after un-rotating
-------------------------------
The stream interleaves binary command bytes with NUL-terminated strings.  Only
two string commands matter for prose::

    41 <u16 id> 00                              + narration text + NUL
    42 <u16 id> 00 00                           + speaker name + NUL
                                                   + dialogue text + NUL

so a *message* is a NUL-terminated run whose preceding 6 bytes contain a
``0x42`` (speech, with the name being the run just before it) or a ``0x41``
(narration).  Everything else that is NUL-terminated is a resource name
(``bgm01``, ``SE_055.ogg``, ``BG_img3``, ``TEFMSK_07`` ...) and contains no CJK,
which is what the strict-decode + CJK filter removes.

Text is **Big5 / cp950**, i.e. the game ships with a Traditional Chinese
translation (``公平`` = protagonist, ``亞繪香`` / ``彌津紀`` / ``喵子`` = the three
heroines).  Only three escapes occur inside prose: ``\\n`` (line break, 5605
times) plus two stray artefacts.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

CJK_LO, CJK_HI = 0x3400, 0xA000
NAME_MAX_CHARS = 6          # 男人的聲音 / 店員＆客人 / 女學生Ｅ are the longest
NAME_LOOKBACK = 6           # bytes between the 0x42 opcode and the name run
OP_NARRATION = 0x41
OP_SPEECH = 0x42

# system / library scripts: pure opcode, no prose
SYSTEM_SCRIPTS = {
    "BGMARST", "BGMARST2", "BGMMODE", "BGM_INIT", "BGM_NUM", "BGM_ON",
    "BGM_PLAY", "BRAND", "CAUTION", "CGDISP", "CGGRAY", "CGMODE", "CG_WAIT",
    "EVCHAR", "EVCHK", "EVEXEC", "EVGRAY", "EVMODE", "EVPLAY", "EVREST",
    "EVRET", "EXTRA", "MAINMENU", "NOTICE", "RELEASE", "RESTBGM", "START",
    "TITLE",
}

# route order follows the engine's own scenario index: T001 -> A002 -> N003 -> M004
ROUTES = [
    ("T001", "第一部　共通線"),
    ("A002", "第二部　亞繪香線"),
    ("N003", "第三部　喵子線"),
    ("M004", "第四部　彌津紀線"),
]


def unrot(raw: bytes, shift: int = 2) -> bytes:
    """Undo the per-byte rotate-right protection (GARbro RotByteR(x, 2))."""
    return bytes((((b >> shift) | (b << (8 - shift))) & 0xFF) for b in raw)


def read_index(data: bytes) -> tuple[list[tuple[str, int, int]], dict]:
    if data[4:8] != b"WSC\0":
        raise ValueError("not a WSC archive")
    count = struct.unpack_from("<I", data, 8)[0]
    index_off = struct.unpack_from("<I", data, 12)[0]
    entries = []
    for i in range(count):
        base = index_off + i * 17
        name = data[base:base + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, base + 9)
        entries.append((name, size, off))
    check = {
        "count": count,
        "index_off": index_off,
        "index_end": index_off + count * 17,
        "first_off": entries[0][2] if entries else 0,
        "max_end": max((o + s for _, s, o in entries), default=0),
        "size": len(data),
    }
    return entries, check


def split_runs(blob: bytes) -> list[tuple[int, bytes]]:
    """Split on NUL, keeping offsets."""
    out = []
    pos = 0
    n = len(blob)
    while pos < n:
        j = pos
        while j < n and blob[j] != 0:
            j += 1
        out.append((pos, blob[pos:j]))
        pos = j + 1
    return out


def decode_content(run: bytes) -> str | None:
    """Strict cp950, must carry at least one hanzi; else it is not prose."""
    if len(run) < 2:
        return None
    try:
        s = run.decode("cp950")
    except UnicodeDecodeError:
        return None
    if not any(CJK_LO <= ord(ch) < CJK_HI for ch in s):
        return None
    return s


def name_char_ok(ch: str) -> bool:
    """Characters a speaker label is made of in this build.

    Hanzi plus the full-width Latin used for unnamed extras (``女學生Ｅ``,
    ``店員＆客人``) and the middle dot.  Punctuation is deliberately excluded so
    that a short narration line such as ``唔……？`` can never be taken for a name.
    """
    o = ord(ch)
    if CJK_LO <= o < CJK_HI:
        return True
    if 0xFF01 <= o <= 0xFF60:       # full-width ！ .. ｀
        return True
    if ch == "\u30fb":              # ・
        return True
    return bool(ch.isascii() and (ch.isalnum() or ch in "-."))


def looks_like_name(s: str) -> bool:
    return 1 <= len(s) <= NAME_MAX_CHARS and all(name_char_ok(ch) for ch in s)


def clean(text: str) -> str:
    """Prose normaliser: join the text-box line breaks, drop residue."""
    text = text.replace("\\n\u3000", "").replace("\\n", "")
    text = text.replace("\u3000", " ")
    text = text.replace("\\", "")
    text = "".join(ch for ch in text if ch >= " " or ch == "\n")
    while "  " in text:
        text = text.replace("  ", " ")
    return text.strip()


def strip_quotes(text: str) -> str:
    """Drop the outer 「」 - the renderer already marks speech."""
    changed = True
    while changed and len(text) >= 2:
        changed = False
        if text[0] in "「『":
            text = text[1:]
            changed = True
        if text and text[-1] in "」』":
            text = text[:-1]
            changed = True
        text = text.strip()
    return text


OPTION_MARK = re.compile(r"[１-９][．.]\s*")


def split_choices(text: str) -> list[str]:
    """The one menu in this build is stored as ``１．…２．…３．…`` in a single run."""
    marks = list(OPTION_MARK.finditer(text))
    if len(marks) < 2:
        return []
    out = []
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        opt = text[m.end():end].strip(" ．。")
        if opt:
            out.append(strip_quotes(opt))
    return out


def parse_script(blob: bytes) -> tuple[list[dict], dict]:
    """Turn one un-rotated script into records."""
    runs = split_runs(blob)
    records: list[dict] = []
    st = {"runs": len(runs), "content": 0, "names": 0, "speech": 0,
          "narration": 0, "dropped": 0, "orphan_quote": 0, "speech_noname": 0}
    pending = ""          # speaker carried by the 0x42 record
    pending_for = -1      # run index that pending belongs to
    for i, (pos, run) in enumerate(runs):
        s = decode_content(run)
        if s is None:
            continue
        st["content"] += 1
        pre = blob[max(0, pos - NAME_LOOKBACK):pos]
        name_ctx = OP_SPEECH in pre
        if name_ctx and looks_like_name(s) and i + 1 < len(runs):
            pending = s
            pending_for = i + 1
            st["names"] += 1
            continue
        speaker = pending if pending_for == i else ""
        if pending and pending_for != i:
            pending = ""
        body = clean(s)
        if not body:
            st["dropped"] += 1
            continue
        # a lone hanzi with no speaker is a stray single-code run from binary,
        # never prose (real interjections always carry a speaker command)
        quoted = body.startswith("「") or body.startswith("『")
        if not quoted and not speaker and len(body) == 1:
            st["dropped"] += 1
            continue
        if quoted:
            body = strip_quotes(body)
            if not body:
                st["dropped"] += 1
                continue
            if speaker:
                records.append({"kind": "speech", "speaker": speaker, "text": body})
                st["speech"] += 1
            else:
                # a quote with no speaker command: still dialogue of the last voice
                records.append({"kind": "speech", "speaker": "", "text": body})
                st["speech_noname"] += 1
        elif body.startswith("（"):
            # （……） is the protagonist's inner voice even when a 0x42 carried a name
            records.append({"kind": "narration", "speaker": "", "text": body})
            st["narration"] += 1
        else:
            options = split_choices(body)
            if options:
                for opt in options:
                    records.append({"kind": "choice", "speaker": "", "text": opt})
                st["choice"] = st.get("choice", 0) + len(options)
                continue
            records.append({"kind": "narration", "speaker": "", "text": body})
            st["narration"] += 1
    return records, st


def chapter_key(name: str) -> tuple[int, str]:
    """'T001_02C' -> (2, 'C'); keeps the engine's chapter/scene ordering."""
    tail = name.split("_", 1)[1] if "_" in name else name
    digits = ""
    rest = ""
    for ch in tail:
        if ch.isdigit() and not rest:
            digits += ch
        else:
            rest += ch
    try:
        num = int(digits)
    except ValueError:
        num = 0
    return num, rest


def collect(rio: Path) -> tuple[list[dict], dict]:
    data = rio.read_bytes()
    entries, check = read_index(data)
    by_family: dict[str, list[tuple[str, int, int]]] = {}
    for name, size, off in entries:
        if name in SYSTEM_SCRIPTS:
            continue
        fam = name.split("_")[0] if "_" in name else name
        by_family.setdefault(fam, []).append((name, size, off))

    records: list[dict] = []
    stats = {"scripts": 0, "records": 0, "speech": 0, "narration": 0,
             "names": 0, "dropped": 0, "speech_noname": 0, "chars": 0,
             "families": {}}
    for fam, part_title in ROUTES:
        items = by_family.get(fam)
        if not items:
            continue
        records.append({"kind": "part", "speaker": "", "text": part_title})
        chapters: dict[int, list[tuple[str, int, int]]] = {}
        for name, size, off in items:
            num, _ = chapter_key(name)
            chapters.setdefault(num, []).append((name, size, off))
        fam_stats = {"scripts": 0, "records": 0, "chars": 0}
        for num in sorted(chapters):
            records.append({"kind": "section", "speaker": "",
                            "text": f"第{num}章"})
            files = sorted(chapters[num], key=lambda t: chapter_key(t[0]))
            for k, (name, size, off) in enumerate(files):
                if k:
                    records.append({"kind": "pagebreak", "speaker": "", "text": ""})
                blob = unrot(data[off:off + size])
                recs, st = parse_script(blob)
                records.extend(recs)
                for key in ("records", "speech", "narration", "names",
                            "dropped", "speech_noname"):
                    if key == "records":
                        stats[key] += len(recs)
                    else:
                        stats[key] += st[key]
                stats["scripts"] += 1
                stats["chars"] += sum(len(r["text"]) for r in recs)
                fam_stats["scripts"] += 1
                fam_stats["records"] += len(recs)
                fam_stats["chars"] += sum(len(r["text"]) for r in recs)
        stats["families"][fam] = fam_stats
    stats["archive"] = check
    return records, stats


def main(argv: list[str]) -> int:
    import random
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from emit import write_book

    rio = Path(argv[1]) if len(argv) > 1 and not argv[1].startswith("-") else Path(
        r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
    records, stats = collect(rio)
    body = [r for r in records if r["kind"] in ("speech", "narration")]
    print("archive check:", stats["archive"])
    print(f"scripts={stats['scripts']}  records={stats['records']} "
          f"speech={stats['speech']} narration={stats['narration']} "
          f"names={stats['names']} dropped={stats['dropped']} "
          f"speech_noname={stats['speech_noname']} chars={stats['chars']}")
    for fam, st in stats["families"].items():
        print(f"  {fam}: scripts={st['scripts']:3d} records={st['records']:6d} chars={st['chars']}")

    sample = random.Random(20261129).sample(body, min(24, len(body)))
    print("\n-- random sample --")
    for r in sample:
        who = f"<{r['speaker']}> " if r["speaker"] else ""
        print(f"  [{r['kind']:<9}] {who}{r['text'][:70]}")

    if "--dry" in argv:
        return 0

    note = (
        "Rio.arc = ruf/Will-AdvHD 的 WSC 脚本包（u32 ver=1 + 'WSC\\0' + u32 count=164 + "
        "u32 index_off=16；条目 17 字节 = name[9] + u32 size + u32 offset；"
        "index_end=2804=首个数据偏移，max(offset+size)=1658736=文件长度，双重自洽）。"
        "每个脚本载荷逐字节 ROTR2 保护（plain=(raw>>2)|(raw<<6)，即 GARbro ArcWILL.DecodeScript 的 "
        "RotByteR(x,2)，与同族 044-IO 完全一致）；解保护后 ASCII 资源名 bgm01/SE_055.ogg/EV31a/"
        "TEFMSK_07/EVMODE/MAINMENU 立刻可读，是旋转方向正确的字节级证据——这也解释了上一轮"
        "「首字节几乎都 ≡2 (mod 4)」的假象（右旋两位把低两位移到高位）。"
        "解保护后是 opcode + NUL 分隔字符串流：41 <u16 id> 00 + 旁白正文，42 <u16 id> 00 00 + 说话人名 + 正文；"
        "故只按「前 6 字节内有 0x42 的短纯汉字串 = 说话人」「前 6 字节内有 0x42 的正文 = 台词」两条规则切分，"
        "其余资源名（无 CJK）由严格 cp950 解码过滤掉。正文编码为 Big5/cp950，即本作自带繁体中文汉化"
        "（公平／亞繪香／彌津紀／喵子），故标熟肉。"
        "章节按引擎自己的脚本编号 T001（共通，13 章）→A002（亞繪香，15 章）→N003（喵子，15 章）→M004（彌津紀，13 章）"
        "排布，同章多場面按字母序接续、之间插分页。"
        "\\n 为文本框换行，已与后随全角空格一起并入段落。"
        "系统脚本（BGM/EV/CG/MENU/TITLE 等 27 个）无正文，跳过。"
    )
    write_book(root="106-Yume Miru Kusuri", records=records, file="rio.arc",
               codec="cp950 (Big5)", engine="ruf / Will-AdvHD WSC (ROTR2)",
               note=note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(__import__("sys").argv))
