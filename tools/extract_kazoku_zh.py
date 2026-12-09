#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Kazoku Keikaku ~Tsuioku~ (107-Kazoku Keikaku) Simplified Chinese edition.

Source:
  * `ISF` (`SM2MPX10` archive, 41 `.ISF` scripts, Ikura GDL `SECRETFILTER100a`
    with `UOB0` secret table in `KIZUNAR.EXE`, version `0x9795` 2-bit ROR)
  * `isf_sc.bin` (86,280 `dwing` AES-128-CFB entries, keyed by UTF-8 source
    string + optional `//` + 64-char uppercase hex of 32 bytes starting at the
    terminating NUL byte in the decrypted ISF script buffer)

Usage:
  python tools/extract_kazoku_zh.py
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emit import write_book  # noqa: E402
from engine_dwing import DwingDict  # noqa: E402
from engine_misc_ikura import decrypt_isf, find_secret  # noqa: E402

GAME_DIR = Path(r"F:\Galgame\_extract_zh\107-Kazoku Keikaku\家族计画 ～追忆～")
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f]")

ROUTE_PARTS: list[tuple[str, list[str]]] = [
    ("共通线", [f"SNR{i:02d}.ISF" for i in range(12)]),
    ("春花线", ["SNRC1.ISF", "SNRC2.ISF", "SNRC3.ISF"]),
    ("青叶线", ["SNRA1.ISF", "SNRA2.ISF", "SNRA3.ISF"]),
    ("准线", ["SNRJ1.ISF", "SNRJ2.ISF", "SNRJ3.ISF"]),
    ("真纯线", ["SNRM1.ISF", "SNRM2.ISF", "SNRM3.ISF"]),
    ("末莉线（真·家族计划）", ["SNRR1.ISF", "SNRR2.ISF", "SNRR3.ISF"]),
    ("Bad End", ["SNRBE.ISF"]),
]

# Verified against `0x78` voice filename prefixes and in-script context.
SPEAKER_MAP: dict[int, str] = {
    0x01: "司",
    0x02: "春花",
    0x03: "末莉",
    0x04: "准",
    0x05: "青叶",
    0x06: "真纯",
    0x07: "宽",
    0x08: "刘家辉",
    0x09: "景",
    0x0A: "小夜",
    0x0B: "威尔康",
    0x0E: "乔迪",
    0x10: "顺子",
    0x11: "刘枫",
    0x13: "大场",
    0x16: "乌鸦",
    0x1C: "房东",
    0x28: "威尔康",
    0x2D: "Jackie",
    0x2E: "Sarah",
    0x36: "女孩",
    0x3D: "小夜",
    0x3E: "冰室",
    0x46: "男子",
    0x4B: "少年",
    0x4D: "司的父亲",
    0x4E: "老人",
    0x52: "播音员",
    0x63: "？？？",
}


def mpx_entries(data: bytes) -> dict[str, tuple[int, int]]:
    if data[:8] != b"SM2MPX10":
        raise ValueError("not a SM2MPX10 archive")
    count = struct.unpack_from("<I", data, 8)[0]
    out: dict[str, tuple[int, int]] = {}
    off = 0x20
    for _ in range(count):
        name = data[off : off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", data, off + 12)
        out[name.upper()] = (noff, size)
        off += 20
    return out


def walk_commands_with_offset(body: bytes) -> list[tuple[int, int, bytes]]:
    if len(body) < 8:
        return []
    off = struct.unpack_from("<I", body, 0)[0]
    if not (8 <= off < len(body)):
        return []
    pos = off
    n = len(body)
    out: list[tuple[int, int, bytes]] = []
    while pos + 2 <= n:
        ins = body[pos]
        size = body[pos + 1]
        if size > 0x7F:
            if pos + 3 > n:
                break
            size = ((size & 0x7F) << 8) | body[pos + 2]
            hdr = 3
        else:
            hdr = 2
        size -= hdr
        if size < 0:
            break
        out.append((pos + hdr, ins, body[pos + hdr : pos + hdr + size]))
        pos += hdr + size
        if ins == 1 and all(b == 0 for b in body[pos:]):
            break
    return out


def clean_text(s: str) -> str:
    s = CTRL_RE.sub("", s).replace("\r", "").replace("\n", " ")
    s = s.replace("\u3000", " ").strip()
    return re.sub(r"[ \t]{2,}", " ", s)


def lookup_dwing(
    dwing: DwingDict,
    body: bytes,
    abs_nul_off: int,
    jp_bytes: bytes,
) -> tuple[str | None, str]:
    jp_str = jp_bytes.decode("cp932", "replace")
    tail = body[abs_nul_off : abs_nul_off + 32]
    return dwing.try_decrypt_with_tail(jp_str.encode("utf-8"), tail=tail, encoding="utf-8")


def extract() -> tuple[list[dict], dict[str, int]]:
    secret = find_secret((GAME_DIR / "KIZUNAR.EXE").read_bytes())
    isf_raw = (GAME_DIR / "ISF").read_bytes()
    entries = mpx_entries(isf_raw)
    dwing = DwingDict(GAME_DIR / "isf_sc.bin")

    records: list[dict] = []
    stats = {
        "files": 0,
        "ctx_hits": 0,
        "plain_hits": 0,
        "misses": 0,
        "sections": 0,
        "choices": 0,
        "lines": 0,
    }

    for part_title, file_list in ROUTE_PARTS:
        records.append({"kind": "part", "speaker": "", "text": part_title})
        for fname in file_list:
            noff, size = entries[fname.upper()]
            body = decrypt_isf(isf_raw[noff : noff + size], secret)
            cmds = walk_commands_with_offset(body)
            stats["files"] += 1

            seen_first_section = False
            for pay_off, op, pay in cmds:
                if op == 0xF7:
                    z = pay.find(b"\x00")
                    if z < 0:
                        z = len(pay)
                    if z == 0:
                        continue
                    got, mode = lookup_dwing(dwing, body, pay_off + z, pay[:z])
                    if mode == "ctx":
                        stats["ctx_hits"] += 1
                    elif mode == "plain":
                        stats["plain_hits"] += 1
                    else:
                        stats["misses"] += 1
                    text = clean_text(got if got is not None else pay[:z].decode("cp932", "replace"))
                    if text:
                        seen_first_section = True
                        records.append({"kind": "section", "speaker": "", "text": text})
                        stats["sections"] += 1

                elif op == 0x15 and len(pay) > 18:
                    z = pay.find(b"\x00", 18)
                    if z < 0:
                        z = len(pay)
                    raw_jp = pay[18:z]
                    if not raw_jp:
                        continue
                    got, mode = lookup_dwing(dwing, body, pay_off + z, raw_jp)
                    if mode == "ctx":
                        stats["ctx_hits"] += 1
                    elif mode == "plain":
                        stats["plain_hits"] += 1
                    else:
                        stats["misses"] += 1
                    text = clean_text(got if got is not None else raw_jp.decode("cp932", "replace"))
                    if text:
                        records.append({"kind": "choice", "speaker": "", "text": text})
                        stats["choices"] += 1

                elif op in (0x2B, 0xD6):
                    sid: int | None = None
                    if len(pay) >= 5 and pay[2] == 0x04 and pay[4] == 0xFF:
                        sid = pay[3]

                    parts: list[str] = []
                    any_hit = False
                    pos = 0
                    while pos < len(pay):
                        idx = pay.find(b"\xff", pos)
                        if idx < 0:
                            break
                        z = pay.find(b"\x00", idx + 1)
                        if z < 0:
                            z = len(pay)
                        chunk = pay[idx + 1 : z]
                        if chunk:
                            got, mode = lookup_dwing(dwing, body, pay_off + z, chunk)
                            if mode == "ctx":
                                stats["ctx_hits"] += 1
                            elif mode == "plain":
                                stats["plain_hits"] += 1
                            else:
                                stats["misses"] += 1

                            if got is not None:
                                any_hit = True
                                if got:
                                    parts.append(got)
                            elif not any_hit:
                                parts.append(chunk.decode("cp932", "replace"))
                        pos = z + 1

                    text = clean_text("".join(parts))
                    if not text:
                        continue
                    # Drop the boilerplate save-load failure trap at the start of every SNR*.ISF.
                    if not seen_first_section and text in ("读取失败。 结束。", "读取失败。", "结束。"):
                        continue

                    if sid is not None:
                        records.append({
                            "kind": "speech",
                            "speaker": SPEAKER_MAP.get(sid, ""),
                            "text": text,
                        })
                    else:
                        records.append({
                            "kind": "narration",
                            "speaker": "",
                            "text": text,
                        })
                    stats["lines"] += 1

            records.append({"kind": "pagebreak", "speaker": "", "text": ""})

    return records, stats


def main() -> int:
    records, stats = extract()
    out = write_book(
        root="107-Kazoku Keikaku-tree",
        records=records,
        file="ISF (SM2MPX10) + isf_sc.bin (dwing)",
        codec="utf-8",
        tag="熟肉",
        title="家族计划 ～追忆～",
        engine="ikura-gdl+dwing",
        note="从原版 SM2MPX10/Ikura GDL 脚本 `ISF` 解出日文原句与 32 字节 NUL 起始尾缀，碰撞 `isf_sc.bin` (dwing AES-128-CFB) 还原全简体中文。",
        cover="data/cg_assets/107-Kazoku Keikaku/cover.jpg",
    )
    print("Stats:", stats)
    print("Output:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
