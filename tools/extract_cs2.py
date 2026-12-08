#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""CatSystem2 `.int` (KIF) reader + CatScene (`.cst`) decoder + book builder.

KIF (`.int`)
------------
    "KIF\\0" + u32 count + count * ( byte[64] name + u32 offset + u32 length )
An archive is encrypted iff entry 0 is literally `__key__.dat`.  In that case
every other entry's 8-byte (offset, length) is Blowfish-encrypted with a key
derived from entry 0's length field ("__key__.dat" length == MT19937 seed) and
the names are Beaufort-scrambled.  **Those archives are still not readable**
(see data/engine_trials/catsystem2.json), so this tool only handles archives
without `__key__.dat` — which is exactly what the Chinese patches ship.

CatScene (`.cst`, per TriggersTools "CST Scene" wiki)
-----------------------------------------------------
    char[8] "CatScene" + u32 compressedLen + u32 decompressedLen + zlib payload
ScriptData:
    u32 scriptLength, u32 inputCount, u32 offsetTable, u32 stringTable
    entryCount = (stringTable - offsetTable) / 4
    u32 offsets at 16 + offsetTable, string n at 16 + stringTable + offsets[n]
Each string: `0x01 <type> <content>\\0`
    0x02 input  0x03 page  0x20 message  0x21 name  0x30 command
    0xF0 script name  0xF1 line number (debug only)

Chinese patches rewrite message text as **GBK**; untouched games use cp932.
"""
from __future__ import annotations

import argparse
import collections
import re
import struct
import sys
import zlib
from pathlib import Path

NAME_LEN = 64
ENTRY = 72

T_INPUT, T_PAGE, T_MSG, T_NAME, T_CMD, T_SCRIPT, T_LINE = (
    0x02, 0x03, 0x20, 0x21, 0x30, 0xF0, 0xF1,
)


# --------------------------------------------------------------------------- KIF
def read_kif(path: Path) -> tuple[bytes, list[dict]]:
    raw = path.read_bytes()
    if raw[:4] != b"KIF\x00":
        raise ValueError(f"{path.name}: not a KIF archive ({raw[:8]!r})")
    count = struct.unpack_from("<I", raw, 4)[0]
    entries = []
    for i in range(count):
        off = 8 + i * ENTRY
        if off + ENTRY > len(raw):
            break
        name = raw[off:off + NAME_LEN].split(b"\x00")[0]
        a, b = struct.unpack_from("<II", raw, off + NAME_LEN)
        entries.append({"i": i, "name": name, "offset": a, "length": b})
    return raw, entries


def is_encrypted(entries: list[dict]) -> bool:
    return bool(entries) and entries[0]["name"] == b"__key__.dat"


# ----------------------------------------------------------------------- CatScene
def split_cst(data: bytes) -> bytes | None:
    if not data.startswith(b"CatScene") or len(data) < 16:
        return None
    clen, olen = struct.unpack_from("<II", data, 8)
    payload = data[16:16 + (clen or olen)]
    if not clen:
        return payload
    try:
        return zlib.decompress(payload)
    except zlib.error:
        return None


def parse_cst(body: bytes) -> list[tuple[int, bytes]]:
    if len(body) < 16:
        return []
    _slen, _inputs, off_tab, str_tab = struct.unpack_from("<IIII", body, 0)
    if not (16 <= off_tab < str_tab <= len(body)):
        return []
    n = (str_tab - off_tab) // 4
    if n <= 0 or 16 + off_tab + n * 4 > len(body):
        return []
    offsets = struct.unpack_from(f"<{n}I", body, 16 + off_tab)
    base = 16 + str_tab
    out: list[tuple[int, bytes]] = []
    for o in offsets:
        pos = base + o
        if pos + 2 > len(body) or body[pos] != 0x01:
            continue
        end = body.find(b"\x00", pos + 2)
        out.append((body[pos + 1], body[pos + 2:end if end >= 0 else len(body)]))
    return out


HALF_KANA = [chr(c) for c in range(0xFF61, 0xFFA0)]


def junk_score(text: str) -> int:
    """How much of `text` looks like a decoding accident.

    GBK bytes read as Shift-JIS do not raise: they turn into half-width
    katakana (U+FF61..U+FF9F), which is exactly the tell-tale of a Chinese
    patch read with the wrong codec.  All counting happens in C (`str.count`)
    so this stays cheap on 464 scenes.
    """
    bad = text.count("\ufffd")
    for ch in HALF_KANA:
        bad += text.count(ch)
    return bad


def body_encoding(body: bytes) -> str:
    msg = b"".join(c for t, c in parse_cst(body) if t in (T_MSG, T_NAME))
    if not msg:
        return "cp932"
    return "gbk" if junk_score(msg.decode("gbk", "replace")) <= \
        junk_score(msg.decode("cp932", "replace")) else "cp932"


# Control tokens CatSystem2 leaves inside message text.
JUNK = re.compile(r"\{\$[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*\$?|<[^<>]{0,12}>|\\[a-zA-Z]+\[[^\]]*\]")


def clean(text: str) -> str:
    text = text.replace("\ufffd", "")
    text = JUNK.sub("", text)
    text = text.replace("\u3000", " ").strip()
    return re.sub(r"\s{2,}", " ", text)


def text_of(body: bytes, enc: str) -> list[dict]:
    recs: list[dict] = []
    speaker = ""
    for ltype, content in parse_cst(body):
        if ltype in (T_SCRIPT, T_LINE, T_CMD):
            continue
        text = clean(content.decode(enc, "replace"))
        if not text:
            continue
        if ltype == T_NAME:
            speaker = text
            continue
        if ltype in (T_MSG, T_INPUT, T_PAGE):
            recs.append({
                "kind": "speech" if speaker else "narration",
                "speaker": speaker,
                "text": text,
            })
            speaker = ""
    return recs


# -------------------------------------------------------------------------- driver
def scene_records(raw: bytes, e: dict) -> tuple[list[dict], str, int]:
    body = split_cst(raw[e["offset"]:e["offset"] + e["length"]])
    if body is None:
        return [], "", 0
    lines = parse_cst(body)
    msg = b"".join(c for t, c in lines if t in (T_MSG, T_NAME))
    if msg:
        enc = ("gbk" if junk_score(msg.decode("gbk", "replace")) <=
               junk_score(msg.decode("cp932", "replace")) else "cp932")
    else:
        enc = "cp932"
    recs: list[dict] = []
    speaker = ""
    for ltype, content in lines:
        if ltype in (T_SCRIPT, T_LINE, T_CMD):
            continue
        text = clean(content.decode(enc, "replace"))
        if not text:
            continue
        if ltype == T_NAME:
            speaker = text
            continue
        if ltype in (T_MSG, T_INPUT, T_PAGE):
            recs.append({
                "kind": "speech" if speaker else "narration",
                "speaker": speaker,
                "text": text,
            })
            speaker = ""
    return recs, enc, len(lines)


def scene_key(name: str) -> str:
    """`AK_01_L_S01A.cst` -> `AK`, `CO_09_L_S03C.cst` -> `CO`."""
    m = re.match(r"([A-Za-z]+)_", name)
    return m.group(1).upper() if m else "OTHER"


def is_chapter_head(name: str) -> bool:
    """`AK_01.cst` yes; `AK_01_L_S01A.cst` no (a chunk inside that chapter)."""
    return bool(re.fullmatch(r"[A-Za-z]+_\d+\.cst", name, re.I))


PART_TITLES = {
    "AK": "AK",
    "CO": "CO",
    "PA": "PA",
}


def build(root: str, int_path: Path, *, file_label: str = "",
          part_titles: dict[str, str] | None = None,
          note: str = "", engine: str = "catsystem2",
          limit_scenes: int | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from emit import write_book

    raw, ents = read_kif(int_path)
    if is_encrypted(ents):
        raise SystemExit(f"{int_path.name}: encrypted archive (has __key__.dat)")
    cst = [e for e in ents if e["name"].lower().endswith(b".cst")]
    if limit_scenes:
        cst = cst[:limit_scenes]

    parts = part_titles or {}
    records: list[dict] = []
    order: list[str] = []
    by_key: dict[str, list[dict]] = collections.OrderedDict()
    chars_by_enc: collections.Counter = collections.Counter()
    empty = 0
    for e in cst:
        name = e["name"].decode("cp932", "replace")
        recs, enc, nlines = scene_records(raw, e)
        if not recs:
            empty += 1
            continue
        chars_by_enc[enc] += sum(len(r["text"]) for r in recs)
        key = scene_key(name)
        by_key.setdefault(key, []).append(
            {"name": name, "head": is_chapter_head(name), "recs": recs}
        )

    for key, scenes in by_key.items():
        spk = collections.Counter(
            r["speaker"] for sc in scenes for r in sc["recs"] if r.get("speaker")
        )
        records.append({"kind": "part", "speaker": "",
                        "text": parts.get(key, f"{key} 章")})
        print(f"    part {key}: {len(scenes)} scenes, top speakers={spk.most_common(4)}")
        for sc in scenes:
            if sc["head"]:
                stem = sc["name"].rsplit(".", 1)[0]
                records.append({"kind": "section", "speaker": "", "text": stem})
            records.extend(sc["recs"])
        order.append(key)

    full_note = note or (
        f"{len(cst)} 个 .cst（未加密的 update02.int，汉化补丁自带），GBK 正文；"
        f"按文件名前缀分 {len(by_key)} 段：{', '.join(order)}"
    )
    write_book(root=root, records=records, file=file_label or int_path.name,
               codec="gbk", engine=engine, note=full_note)
    print(f"     enc bytes {dict(chars_by_enc)}  scenes={len(cst)} empty={empty}")
    return len(records)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "sample", "build"])
    ap.add_argument("int_path")
    ap.add_argument("--root", default="")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    p = Path(args.int_path)
    raw, ents = read_kif(p)
    enc = is_encrypted(ents)
    print(f"{p.name}: {len(ents)} entries encrypted={enc}")
    if enc:
        print(f"  entry0 seed(length)={ents[0]['length']:#010x}")
        return
    cst = [e for e in ents if e["name"].lower().endswith(b".cst")]
    ext = collections.Counter(
        e["name"].split(b".")[-1].decode("latin1").lower() for e in ents if b"." in e["name"]
    )
    print(f"  ext={ext.most_common(10)}  cst={len(cst)}")

    if args.cmd == "list":
        for e in cst:
            print("   ", e["name"].decode("cp932", "replace"))
        return

    if args.cmd == "sample":
        tot = 0
        encs = collections.Counter()
        for e in cst:
            recs, enc2, n = scene_records(raw, e)
            tot += len(recs)
            encs[enc2] += 1
        print(f"  records={tot} enc={dict(encs)}")
        for e in cst[:4]:
            recs, enc2, n = scene_records(raw, e)
            print(f"  === {e['name'].decode('cp932', 'replace')} lines={n} enc={enc2} recs={len(recs)}")
            for r in recs[:10]:
                print(f"      [{r['kind']}] <{r['speaker']}> {r['text'][:70]}")
        return

    if args.cmd == "build":
        build(args.root, p, file_label=p.name, limit_scenes=args.limit or None)


if __name__ == "__main__":
    main()
