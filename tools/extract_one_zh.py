#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract & organize `096-One To the Radiant Season` from Chinese `one_cn.lst` + `one_cn`.

Archive format (AVG32 Chinese remaster):
  - `one_cn.lst`: 4-byte count (`XOR 0x01`, = 882) followed by 882 entries of 76 bytes:
      offset(u32), size(u32), name(64B) each byte `XOR 0x01`, and raw_type(u32)
      where `raw_type == 1` selects the 154 compiled AVG32 scripts.
  - `one_cn`: every byte `XOR 0x02` yields AVG32 bytecode:
      u32 n_ops, u32 pool_len, followed by `n_ops * 12` bytes of (op, a1, a2)
      and `pool_len` bytes of `<u32 len><bytes[len]>` GB18030/Shift-JIS strings.
    Syscall `op=13, a1=44` prints dialogue/narration; `op=13, a1=79` presents
    player choices; `op=16, a1=21/22` sets calendar month/day.

Output: `data/nitro_records/096-One To the Radiant Season-tree.json` (tag="熟肉")
"""
from __future__ import annotations

import re
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import TEXT_KINDS, write_book  # noqa: E402

GAME_DIR = Path(
    r"F:\Galgame\_extract_zh\096-One To the Radiant Season"
    r"\[030124][Tactics] ONE～輝く季節へ～ Full Voice Ver"
)
ROOT = "096-One To the Radiant Season-tree"
COVER = "data/cg_assets/096-One To the Radiant Season/cover.jpg"

SPEAKER_RE = re.compile(r'^【"?(?P<name>[^"】]{1,16})"?】')
ASSET_RE = re.compile(r"^[A-Za-z0-9_]{1,28}$")
DATE_RE = re.compile(r"^\d{1,2}月\d{1,2}日$")
CTRL_RE = re.compile(r"[\x00\x02\x03\ue000-\uf8ff\ufffd]")

# Route ordering mirroring `build_one_tree.py` (6 heroine routes + common + prologue + inserts)
PARTS: list[tuple[str, list[str], str]] = [
    ("序章　永远的世界（WORLD）", ["WORLD"], ""),
    (
        "第一部　共通线　11月30日〜1月3日",
        [
            "NV30", "DS01", "DS02", "DS03", "DS04", "DS05", "DS07", "DS08", "DS09",
            "DS10", "DS10_A", "DS11", "DS14", "DS15", "DS16", "DS17", "DS18", "DS19",
            "DS22", "DS24", "DS25",
        ],
        "",
    ),
    ("第二部　上月澪线", ["MI21", "MI22", "MI24", "MI25", "MI26", "MI_A"], "上月澪"),
    ("第三部　椎名茧线　12月21日〜1月3日", ["MY21", "MY22", "MY24", "MY25"], "椎名茧"),
    ("第四部　长森瑞佳线　12月21日〜1月3日", ["MZ21", "MZ22", "MZ24", "MZ25~", "MZ26"], "长森瑞佳"),
    (
        "第五部　川名岬线　12月22日〜3月4日",
        ["MS21", "MS22", "MS24", "MS25", "MS26", "MS27", "MS28", "MS_B"],
        "川名岬",
    ),
    (
        "第六部　七濑留美线　12月14日〜3月22日",
        [
            "RM14", "RM15", "RM16", "RM17", "RM18", "RM19", "RM21", "RM22",
            "RM24", "RM25", "RM26",
            "SBRM14N1", "SBRM14N2", "SBRM15N1", "SBRM15N2", "SBRM15N3",
            "SBRM17M1", "SBRM26N1", "SBRMM", "SBRMMOK",
        ],
        "七濑留美",
    ),
    (
        "第七部　里村茜线　12月16日〜3月1日",
        ["AK21", "AKMI21", "AK22", "AK24", "AKANEN", "AK25", "AK26", "AK27", "AK27_B", "AK_END"],
        "里村茜",
    ),
]

INSERT_ORDER = [
    "SBD04N1", "SBD11N1", "SBD11N2", "SBD14M1", "SBD15M1", "SBD17M1", "SBD19M1",
    "SBD21M1", "SBD22M1", "SBD22M2", "SBD22N1", "SBD22N2", "SBD24M1", "SBD24M2",
    "SBD24M3", "SBD24M4", "SBD24N1", "SBD24N2", "SBD25N1", "SBD25S1", "SBD25S2",
    "SBD25S3", "SBD25S4",
    "SBMI21N1", "SBMI21N2", "SBMI22N1",
    "SBMZ21N1", "SBMZ21N2", "SBMZ24N1", "SBMZDT1", "SBMZDT2", "SBMZDT3",
    "SBAK21N1", "SBMS_B",
    "SBEIEN", "SBJIYUU", "SBKAMI1", "SBKAMI2", "SBOKASI", "SBSADOU",
    "HIKAMI", "SEIYUU",
]

SKIP_SCRIPTS = {"NECEMEM", "INIT", "TEST", "OMAKE"}


def load_one_cn(game_dir: Path) -> dict[str, bytes]:
    lst = (game_dir / "one_cn.lst").read_bytes()
    dat = (game_dir / "one_cn").read_bytes()
    count = struct.unpack_from("<I", bytes(b ^ 0x01 for b in lst[:4]))[0]
    scripts: dict[str, bytes] = {}
    for i in range(count):
        base = 4 + i * 76
        rec = bytes(b ^ 0x01 for b in lst[base : base + 76])
        off, sz = struct.unpack_from("<II", rec, 0)
        name = rec[8:72].split(b"\x01", 1)[0].split(b"\x00", 1)[0].decode("cp932", "replace")
        raw_type = struct.unpack_from("<I", lst, base + 72)[0]
        if raw_type == 1:
            scripts[name] = bytes(b ^ 0x02 for b in dat[off : off + sz])
    return scripts


def parse_script_records(blob: bytes) -> tuple[str, list[dict]]:
    """Return `(date_label, records)` for one AVG32 bytecode script."""
    if len(blob) < 8:
        return "", []
    n_ops, pool_len = struct.unpack_from("<2I", blob, 0)
    if 8 + n_ops * 12 + pool_len != len(blob):
        return "", []
    ops = [struct.unpack_from("<3I", blob, 8 + i * 12) for i in range(n_ops)]
    pool = blob[8 + n_ops * 12 :]

    strs: dict[int, bytes] = {}
    pos = 0
    while pos + 4 <= len(pool):
        slen = struct.unpack_from("<I", pool, pos)[0]
        strs[pos] = pool[pos + 4 : pos + 4 + slen]
        pos += 4 + slen

    month = day = None
    stack: list[bytes] = []
    recs: list[dict] = []

    def clean(raw_s: str) -> str:
        s = CTRL_RE.sub("", raw_s).replace("\x01", " ").replace("\x09", " ").strip()
        return s

    for idx, (op, a1, a2) in enumerate(ops):
        if op == 16 and a1 == 21 and idx + 1 < n_ops and ops[idx + 1][0] == 17 and ops[idx + 1][1] == 0:
            if month is None:
                month = ops[idx + 1][2]
        elif op == 16 and a1 == 22 and idx + 1 < n_ops and ops[idx + 1][0] == 17 and ops[idx + 1][1] == 0:
            if day is None:
                day = ops[idx + 1][2]

        if op == 17 and a1 == 2 and a2 in strs:
            stack.append(strs[a2])
        elif op == 13:
            if a1 == 44 and stack:
                text = clean(stack[-1].decode("gb18030", "replace"))
                if text and not ASSET_RE.match(text) and not DATE_RE.match(text):
                    m = SPEAKER_RE.match(text)
                    if m:
                        spk = m.group("name").strip()
                        body = text[m.end() :].strip()
                        if body:
                            recs.append({"kind": "speech", "speaker": spk, "text": body})
                    else:
                        recs.append({"kind": "narration", "speaker": "", "text": text})
            elif a1 == 79 and stack:
                for sb in stack:
                    text = clean(sb.decode("gb18030", "replace"))
                    if text and not ASSET_RE.match(text):
                        recs.append({"kind": "choice", "speaker": "", "text": text})
            stack.clear()

    date_str = f"{month}月{day}日" if month and day else ""
    return date_str, recs


def main() -> int:
    scripts = load_one_cn(GAME_DIR)
    print(f"one_cn.lst scripts loaded: {len(scripts)}")

    assigned = [n for _, names, _ in PARTS for n in names] + INSERT_ORDER
    dup_assign = [n for n, c in Counter(assigned).items() if c > 1]
    assert not dup_assign, f"Duplicate script in layout: {dup_assign}"

    parsed: dict[str, tuple[str, list[dict]]] = {}
    seen_content: dict[tuple, str] = {}
    dupes: list[tuple[str, str]] = []
    # Deduplicate in layout order so canonical route scripts (e.g. MI22) win over aliases (AKMI22).
    ordered_names = assigned + sorted(set(scripts) - set(assigned))
    for name in ordered_names:
        if name not in scripts or name in SKIP_SCRIPTS:
            continue
        date_str, recs = parse_script_records(scripts[name])
        if not recs:
            continue
        key = tuple((r["kind"], r["speaker"], r["text"]) for r in recs)
        if key in seen_content:
            dupes.append((name, seen_content[key]))
            continue
        seen_content[key] = name
        parsed[name] = (date_str, recs)

    print(f"Non-empty unique story scripts: {len(parsed)} (dupes skipped: {dupes})")

    missing = sorted(set(parsed) - set(assigned))
    assert not missing, f"Unassigned scripts in one_cn: {missing}"

    records: list[dict] = []
    for part_title, names, route_tag in PARTS:
        records.append({"kind": "part", "speaker": "", "text": part_title})
        for nm in names:
            if nm not in parsed:
                continue
            dt, recs = parsed[nm]
            if nm == "WORLD":
                sec_title = "WORLD · 永远的世界"
            else:
                sec_title = nm + (f" · {dt}" if dt else "") + (f" · {route_tag}线" if route_tag else "")
            records.append({"kind": "section", "speaker": "", "text": sec_title})
            records.extend(recs)

    records.append({"kind": "part", "speaker": "", "text": "附　插话（各线日期事件与声优寄语）"})
    for nm in INSERT_ORDER:
        if nm not in parsed:
            continue
        dt, recs = parsed[nm]
        sec_title = nm + (f" · {dt}" if dt else "")
        if nm == "SEIYUU":
            sec_title = "SEIYUU · 声优寄语"
        records.append({"kind": "section", "speaker": "", "text": sec_title})
        records.extend(recs)

    body = [r for r in records if r["kind"] in TEXT_KINDS]
    chars = sum(len(r["text"]) for r in body)
    print(f"Total organized: {len(parsed)} scripts, {len(body)} records, {chars} chars")

    write_book(
        root=ROOT,
        records=records,
        file="one_cn.lst / one_cn (154 AVG32 scripts → 117 unique scenes)",
        codec="gb18030",
        engine="avg32-1.x",
        tag="熟肉",
        title="ONE ～光辉的季节～（路线树）",
        cover=COVER,
        note=(
            "简体中文熟肉（famille 汉化重制版 one_cn.lst / one_cn 解包，GB18030）："
            "按序章（WORLD）、共通线（NV30/DS*）、六女主路线（上月澪 MI*、椎名茧 MY*、"
            "长森瑞佳 MZ*、川名岬 MS*、七濑留美 RM*+SBRM*、里村茜 AK*）及插话（SB*/HIKAMI/SEIYUU）组织。"
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
