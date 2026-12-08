#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Text extraction entry for the AdvHD / Artemis / SoftPal(Pal) package.

Three engines live in this package:

  035 Meteor World Actor  Artemis `.pfs` (pf8, sha1-keyed XOR) + `.ast`
  073 Ne no Kami          Artemis `.pfs` (pf6, plaintext) + scenario `.txt`
  031 Leyline             SoftPal `PAC ` + SCRIPT.SRC/TEXT.DAT
  099 Majo Koi Nikki      SoftPal `PAC ` + SCRIPT.SRC/TEXT.DAT (CHS patch)
  026 Hapymaher           Purple `CPZ5`                      (see engine_cpz.py)

Each `cmd_*` function returns list[dict] in the `emit.write_book` record shape.
Run with `python extract_advhd.py <slug>` to rebuild one book.
"""
from __future__ import annotations

import re
import struct
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book           # noqa: E402
from engine_pac import (PacArchive, pal_decrypt, load_chs_table,
                         decode_sjis_to_gbk)  # noqa: E402
from engine_pfs import open_pfs       # noqa: E402

EXTRACT = Path(r"F:\Galgame\_extract")

# ---------------------------------------------------------------------------
# Artemis `.ast` — a brace/`=` script language
# ---------------------------------------------------------------------------
# A text block looks like:
#   text={
#   [12]={
#   vo={...},
#   name={name="ルカ",ja="琉火"},
#   ja={
#   {
#   "「你终于出来了吗。又有人报案了，我们现在去查证情报」",
#   },
#   },
#   },
# `{"rt2"}` / `{"text"}` style entries are inline tokens to strip.
AST_TOKEN = re.compile(r'\{"([a-zA-Z0-9_]+)"[^}]*\}')
AST_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


def parse_ast(blob: str) -> list[dict]:
    """Pull `text={...}` blocks out of one `.ast` chunk."""
    records: list[dict] = []
    m = re.search(r"\btext=\{", blob)
    if not m:
        return records
    start = m.end()
    # brace-match to find the end of the text block
    depth = 1
    i = start
    while i < len(blob) and depth:
        ch = blob[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    body = blob[start:i - 1]

    # split into [n]={ ... } entries
    for em in re.finditer(r"\[(\d+)\]=\{", body):
        bstart = em.end()
        depth = 1
        j = bstart
        while j < len(body) and depth:
            ch = body[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            j += 1
        entry = body[bstart:j - 1]

        speaker = ""
        nm = re.search(r'name=\{[^}]*?name="([^"]*)"', entry)
        if nm:
            speaker = nm.group(1)
        else:
            nm = re.search(r'name=\{[^}]*?ja="([^"]*)"', entry)
            if nm:
                speaker = nm.group(1)

        # the dialogue lives in the `ja={` (or `zh={`) sub-block
        lines: list[str] = []
        for lm in re.finditer(r"\n(?:ja|zh|cn)=\{", entry):
            bstart2 = lm.end()
            depth = 1
            k = bstart2
            while k < len(entry) and depth:
                ch = entry[k]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                k += 1
            seg = entry[bstart2:k - 1]
            for sm in AST_STRING.finditer(seg):
                val = sm.group(1)
                if val and not re.fullmatch(r"[a-z0-9_]+", val):
                    lines.append(val)
            break
        text = "".join(lines).strip()
        if not text:
            continue
        kind = "speech" if speaker else "narration"
        records.append({"kind": kind, "speaker": speaker, "text": text})
    return records


def cmd_035() -> tuple[list[dict], str, str, str]:
    """Meteor World Actor — the Chinese text lives inside the 汉化 patch exe."""
    exe = EXTRACT / "035-Meteor World Actor/流星·世界演绎者/流星·世界演绎者V1.01.exe"
    data = exe.read_bytes()
    starts = [m.start() for m in re.finditer(rb"ast = \{\r\n", data)]
    records: list[dict] = []
    for p in starts:
        i = p + len(b"ast = {\r\n")
        depth = 1
        while i < len(data) and depth:
            c = data[i:i + 1]
            if c == b"{":
                depth += 1
            elif c == b"}":
                depth -= 1
            i += 1
        chunk = data[p:i].decode("utf-8", "replace")
        records.extend(parse_ast(chunk))
    note = (f"{len(starts)} 个 .ast 块内嵌于汉化补丁 exe（天之圣杯汉化组 V1.01），"
            f"原版 root.pfs 内 .ast 仅日文 ja 块，无中文")
    return records, "流星·世界演绎者V1.01.exe!ast", "utf-8", note


# ---------------------------------------------------------------------------
# Artemis `.pfs` scenario `.txt` (073)
# ---------------------------------------------------------------------------
# Ne no Kami keeps a plaintext ADV script:
#     [漣 v="len_0036"]        speaker bracket (always carries a voice id)
#     「台词」                  the line
#     [背景 file="BG21_1"]      command bracket
#     #立ち絵表示 ...           command
#     // ...   ; ...            comments
# A bare `[名前]` is also a speaker (no voice); everything else in brackets is
# a command.  The speaker bracket only applies to the paragraph right after it.
SCN_BRACKET = re.compile(r"^\[([^\]]*)\]\s*$", re.M)
SCN_V = re.compile(r'\bv="[^"]*"')
SCN_NAME = re.compile(r'^([^\s\]]+)')


def scn_speakers(text: str) -> set[str]:
    """Names that carry a `v="..."` voice id — the reliable speaker pool."""
    names: set[str] = set()
    for m in SCN_BRACKET.finditer(text):
        inner = m.group(1)
        if SCN_V.search(inner):
            nm = SCN_NAME.match(inner)
            if nm:
                names.add(nm.group(1))
    return names


# Brackets that are engine commands, not speakers.  Commands almost always
# carry attributes (`[背景 file="BG1_1" time="500"]`), but a handful are bare.
SCN_COMMANDS = {
    "v_all_stop", "wait", "adv", "lydel", "lyc", "flash", "jump", "msgoff",
    "msg", "quake", "eval", "ex", "excall", "select", "sceneend", "skipstop",
    "autoplay", "staffroll", "savetitle", "sysvo", "ntclear", "cgdel",
    "colortone", "text", "extrans", "cacheclear", "rt2", "rt",
}


def _is_cjk_heavy(s: str) -> bool:
    return any("\u3000" <= ch <= "\u9fff" for ch in s)


def _clean_scn(text: str) -> str:
    """Strip inline engine markup from one script line.

    Ne no Kami's scenario uses in-line tags:
        [用語リンク 用語="…" テキスト="显示的词"]     glossary link
        [ルビ 読み="いなり"]伊那璃[/ルビ]             ruby reading
        [b]…[/b]  [c#…]…[/c]                         style tags
    Only the human-visible half survives.
    """
    text = re.sub(r'\[用語リンク[^\]]*テキスト="([^"]*)"[^\]]*\]', r"\1", text)
    text = re.sub(r"\[ルビ[^\]]*\](.*?)\[/ルビ\]", r"\1", text)
    text = re.sub(r"\[/?(?:b|c|i|s|u|#)[^\]]*\]", "", text)
    text = re.sub(r"\*[A-Za-z0-9_\u3040-\u9fff]+", "", text)   # *label jumps
    return text


def parse_scn(text: str, speakers: set[str] | None = None) -> list[dict]:
    records: list[dict] = []
    speakers = speakers or set()
    pending = ""
    buf: list[str] = []

    def flush():
        nonlocal buf, pending
        body = " ".join(_clean_scn(x) for x in buf if x).strip()
        if body:
            records.append({
                "kind": "speech" if pending else "narration",
                "speaker": pending,
                "text": body,
            })
        buf = []
        pending = ""

    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            flush()
            continue
        if line.startswith("//") or line.startswith(";"):
            continue
        if line.startswith("#"):
            flush()
            continue
        m = SCN_BRACKET.match(line)
        if m:
            flush()
            inner = m.group(1).strip()
            nm = SCN_NAME.match(inner) if inner else None
            name = nm.group(1) if nm else ""
            if SCN_V.search(inner):
                pending = name
            elif name in speakers:
                pending = name
            elif ("=" in inner or name.lower() in SCN_COMMANDS
                  or not _is_cjk_heavy(inner) and len(inner.split()) > 1):
                pass                      # engine command
            else:
                pending = name            # bare `[名前]` speaker line
            continue
        if line.startswith("["):
            # malformed / inline command, not a speaker
            continue
        buf.append(line)
    flush()
    return records


def cmd_073() -> tuple[list[dict], str, str, str]:
    base = EXTRACT / "073-Ne no Kami/Ne no Kami - The Two Princess Knights of Kyoto Part 1"
    arc = open_pfs(base / "root.pfs")
    names = sorted(e.name for e in arc.entries
                   if e.name.lower().startswith("scenario") and e.name.lower().endswith(".txt"))
    texts: list[tuple[str, str]] = []
    for n in names:
        raw = arc.read_entry(n)
        for enc in ("utf-8", "cp932"):
            try:
                texts.append((n, raw.decode(enc)))
                break
            except UnicodeDecodeError:
                continue
    speakers: set[str] = set()
    for _, t in texts:
        speakers |= scn_speakers(t)
    records: list[dict] = []
    for n, text in texts:
        records.append({"kind": "part", "speaker": "", "text": Path(n).stem})
        records.extend(parse_scn(text, speakers))
    note = (f"{len(names)} 个 scenario_chs/*.txt（root.pfs 为 pf6 明文，内含汉化 scenario_chs 目录）")
    return records, "root.pfs!scenario_chs/*.txt", "utf-8", note


# ---------------------------------------------------------------------------
# SoftPal / Pal engine (031 Leyline, 099 Majo Koi Nikki)
# ---------------------------------------------------------------------------
# SCRIPT.SRC holds 32-byte `text show` blocks:
#     ... 17 00 01 00 | text_off u32 | .. | name_off u32 | op 00 | 02 00
# with op in {02,0f,10,11,12,13,14}; `select` blocks are 16 bytes with
# `17 00 01 00 | text_off u32 | 02 00 | 06 00`.  TEXT.DAT is a flat
# `u32 id + cp932 bytes + NUL` table starting at offset 16, so the block's
# text_off is an absolute byte offset into TEXT.DAT.
SELECT_OPS = {0x02, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x14}


def parse_text_dat(blob: bytes) -> dict[int, bytes]:
    table: dict[int, bytes] = {}
    pos = 16
    while pos + 4 < len(blob):
        end = blob.find(b"\x00", pos + 4)
        if end < 0:
            break
        table[pos] = blob[pos + 4:end]
        pos = end + 1
    return table


def parse_script_src(blob: bytes) -> list[tuple[int, int, int | None]]:
    """Return [(text_off, op, name_off|None)] in script order."""
    out: list[tuple[int, int, int | None]] = []
    for i in range(0, len(blob) - 8, 4):
        if blob[i:i + 4] != b"\x17\x00\x01\x00":
            continue
        lo = blob[i + 4:i + 6]
        hi = blob[i + 6:i + 8]
        if hi == b"\x02\x00" and len(lo) == 2 and struct.unpack("<H", lo)[0] in SELECT_OPS:
            block = blob[i - 24:i + 8]
            if len(block) < 32:
                continue
            text_off = struct.unpack_from("<I", block, 4)[0]
            name_raw = block[12:16]
            name_off = None if name_raw == b"\xFF\xFF\xFF\x0F" else struct.unpack("<I", name_raw)[0]
            out.append((text_off, struct.unpack("<H", lo)[0], name_off))
        elif hi == b"\x06\x00" and lo == b"\x02\x00":
            block = blob[i - 8:i + 8]
            if len(block) < 16:
                continue
            text_off = struct.unpack_from("<I", block, 4)[0]
            out.append((text_off, 0x06, None))
    return out


def _decode_pal(raw: bytes, cn: bool) -> str:
    for enc in (("gbk", "cp932") if cn else ("cp932", "gbk")):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk" if cn else "cp932", "replace")


CLEAN_PAL = [
    (re.compile(r"<[^>]{1,40}>"), ""),          # colour / ruby markup
    (re.compile(r"\\n"), "\n"),
]


def build_pal(script: bytes, textdat: bytes, cn: bool, chs_table: bytes | None = None) -> list[dict]:
    table = parse_text_dat(textdat)
    calls = parse_script_src(script)

    def dec(raw: bytes) -> str:
        if chs_table:
            return decode_sjis_to_gbk(raw, chs_table)
        return _decode_pal(raw, cn)

    records: list[dict] = []
    for text_off, op, name_off in calls:
        raw = table.get(text_off)
        if raw is None:
            continue
        body = dec(raw)
        for pat, rep in CLEAN_PAL:
            body = pat.sub(rep, body)
        body = body.replace("\u3000", " ").strip()
        if not body:
            continue
        speaker = ""
        if name_off is not None:
            nraw = table.get(name_off)
            if nraw:
                speaker = dec(nraw).strip()
        if op == 0x06:
            kind = "choice"
        elif speaker:
            kind = "speech"
        else:
            kind = "narration"
        records.append({"kind": kind, "speaker": speaker, "text": body})
    return records


def cmd_031() -> tuple[list[dict], str, str, str]:
    base = EXTRACT / "031-Leyline/時計仕掛けのレイライン-黄昏時の境界線-"
    arc = PacArchive(base / "data.pac")
    script = arc.read("SCRIPT.SRC")
    textdat = bytes(pal_decrypt(arc.read("TEXT.DAT")))
    records = build_pal(script, textdat, cn=False)
    records.insert(0, {"kind": "part", "speaker": "", "text": "時計仕掛けのレイライン"})
    note = "data.pac 内的 SCRIPT.SRC + TEXT.DAT，TEXT.DAT 用 Pal 加密(dword 轮转+XOR 0xF7D5A59D)；无汉化补丁，原文 CP932 日文"
    return records, "data.pac!SCRIPT.SRC+TEXT.DAT", "cp932", note


def cmd_099() -> tuple[list[dict], str, str, str]:
    base = EXTRACT / "099-Majo Koi Nikki/魔女恋爱日记"
    chs = base / "MAJOKOI_CHS"
    if (chs / "SCRIPT.SRC").exists() and (chs / "TEXT.DAT").exists():
        # SCRIPT.SRC is stored in the clear (opcode markers `17 00 01 00`
        # survive untouched); only TEXT.DAT carries the Pal dword cipher.
        script = (chs / "SCRIPT.SRC").read_bytes()
        textdat = bytes(pal_decrypt((chs / "TEXT.DAT").read_bytes()))
        table = load_chs_table(base / "CHS.TBL")
        records = build_pal(script, textdat, cn=True, chs_table=table)
        records.insert(0, {"kind": "part", "speaker": "", "text": "魔女恋爱日记"})
        note = ("MAJOKOI_CHS/（爱丽丝后宫汉化组 Ver1.0）+ 根目录 CHS.TBL：TEXT.DAT 用 Pal "
                "dword 轮转+XOR 加密，正文保留原 SJIS 码位，按 CHS.TBL（61440×u16，"
                "码位→GBK 码）逐字重编为简体中文")
        return records, "MAJOKOI_CHS/SCRIPT.SRC+TEXT.DAT", "cp932→CHS.TBL→gbk", note
    raise FileNotFoundError("MAJOKOI_CHS patch not found")


BOOKS = {
    "035": ("035-Meteor World Actor", cmd_035, "artemis"),
    "073": ("073-Ne no Kami", cmd_073, "artemis"),
    "031": ("031-Leyline", cmd_031, "softpal"),
    "099": ("099-Majo Koi Nikki", cmd_099, "softpal"),
}


def run(slug: str) -> None:
    root, fn, engine = BOOKS[slug]
    records, src, codec, note = fn()
    write_book(root=root, records=records, file=src, codec=codec, engine=engine, note=note)


if __name__ == "__main__":
    for arg in sys.argv[1:] or list(BOOKS):
        print(f"== {arg}")
        run(arg)

