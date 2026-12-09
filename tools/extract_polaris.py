#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""097-Winter Polaris (`MajiroArcV3.000` + `Majiro.dll` CP932->Unicode remap).

Reverse-engineered from `Majiro.dll` (`MajiroPatch2`):
  - The Chinese patch remapped 3,090 GBK/Simplified-Chinese glyphs and symbols
    onto unused/repurposed CP932 double-byte codepoints inside `scenario.arc`.
  - At DLL init (`0x10001050..0x100131bb`), `Majiro.dll` populates an
    `unordered_map<uint16_t, uint32_t>` mapping big-endian CP932 2-byte codes
    (e.g. `0x8956` -> `U+7684` '的') to Unicode codepoints for `TextOutW` /
    `GetTextExtentPoint32W`.

Outputs:
  - `data/nitro_records/097-Winter Polaris-tree.json` (`tag == "熟肉"`)
  - `data/cg_assets/097-Winter Polaris/` (VNDB cover + 51 `ev*`/`img*` Event CGs + `manifest.json`)
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from typing import Any

import pefile
from capstone import CS_ARCH_X86, CS_MODE_32, CS_OP_IMM, CS_OP_MEM, CS_OP_REG, Cs
from capstone.x86 import X86_REG_ESP
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
CG_DIR = DATA_DIR / "cg_assets" / "097-Winter Polaris"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import emit  # noqa: E402
import engine_misc_majiro as mj  # noqa: E402
import extract_cg_tier1 as cg_t1  # noqa: E402
import fetch_vndb_covers as vndb_cov  # noqa: E402

GAME_DIR = Path(r"F:\Galgame\_extract_zh\097-Winter Polaris\冬季北极星(Winter Polaris)")
BOOK_ID = "097-Winter Polaris"
ROOT = "097-Winter Polaris-tree"
VNDB_ID = "v24209"
VNDB_COVER_URL = "https://t.vndb.org/cv/60/120360.jpg"

# Script order verified against `sub_title.mjo` and `staffroom.cfg`
PARTS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "第一部　Ａ篇（椿）",
        [(f"a{i:02d}", f"第 {i} 幕　a{i:02d}") for i in range(1, 10)],
    ),
    (
        "第二部　Ｂ篇（玛丽）",
        [(f"b{i:02d}", f"第 {i} 幕　b{i:02d}") for i in range(1, 9)],
    ),
    (
        "第三部　终章",
        [
            ("a10", "a10"),
            ("epilogue", "终章　冬季北极星"),
        ],
    ),
    (
        "附录　Staff Room（制作后记与声优感言）",
        [
            ("スタッフルームまとめ", "Staff Room 导言"),
            ("staff_tomo", "片冈智"),
            ("staff_tamon", "生名多闻"),
            ("staff_mato", "池波智香"),
            ("staff_asanuma", "主角：浅沼谅空"),
            ("staff_misuzu", "椿：美铃"),
            ("staff_serizawa", "艾蕾娜：芹泽kei"),
            ("staff_hie", "玛丽：Hie."),
            ("staff_ikurin", "翻译：蔡育霖"),
        ],
    ),
]

PUNCT_END_RE = re.compile(r"[，。、：；！？…─—－,.!?;:\-\"”’」』）\)]$")
SPEAKER_BAD_CHARS = set("「」『』（）()【】[]，。、；：！？…─")


def extract_charmap_from_dll(dll_path: Path) -> dict[int, str]:
    """Extract the 3,090-entry CP932->Unicode map from `Majiro.dll` (`0x10001050..0x100131bb`)."""
    pe = pefile.PE(str(dll_path))
    base = pe.OPTIONAL_HEADER.ImageBase
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    code = pe.get_data(0x1050, 0x131BB - 0x1050)

    reg_alias = {"ax": "eax", "cx": "ecx", "dx": "edx", "bx": "ebx", "si": "esi", "di": "edi"}
    regs: dict[str, int] = {}
    stack_word: dict[int, int] = {}
    stack_dword: dict[int, int] = {}
    esp = 0x10000
    started = False

    for insn in md.disasm(code, base + 0x1050):
        if insn.address == 0x10001060:
            started = True
        if not started:
            continue
        if insn.mnemonic == "mov":
            op0, op1 = insn.operands
            if op0.type == CS_OP_REG and op1.type == CS_OP_IMM:
                regs[insn.reg_name(op0.reg)] = op1.imm & 0xFFFFFFFF
            elif op0.type == CS_OP_MEM and op0.mem.base == X86_REG_ESP:
                addr = esp + op0.mem.disp
                if op1.type == CS_OP_IMM:
                    val = op1.imm & 0xFFFFFFFF
                else:
                    rname = insn.reg_name(op1.reg)
                    val = regs.get(reg_alias.get(rname, rname), 0)
                if op0.size == 2:
                    stack_word[addr] = val & 0xFFFF
                else:
                    stack_dword[addr] = val & 0xFFFFFFFF
        elif insn.mnemonic == "lea":
            op0, op1 = insn.operands
            regs[insn.reg_name(op0.reg)] = esp + op1.mem.disp
        elif insn.mnemonic == "push":
            esp -= 4

    pairs: dict[int, str] = {}
    for i in range(0x6090 // 8):
        addr = 0x10000 + i * 8
        k = stack_word.get(addr)
        v = stack_dword.get(addr + 4)
        if k is not None and v is not None:
            pairs[k] = chr(v)
    if len(pairs) < 3000:
        raise RuntimeError(f"Unexpected charmap size from Majiro.dll: {len(pairs)}")
    return pairs


def decode_polaris(raw: bytes, charmap: dict[int, str]) -> str:
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b < 0x80 or (0xA1 <= b <= 0xDF):
            out.append(raw[i : i + 1].decode("cp932", "replace"))
            i += 1
        elif i + 1 < n:
            code = (b << 8) | raw[i + 1]
            ch = charmap.get(code)
            if ch is not None:
                out.append(ch)
            else:
                out.append(raw[i : i + 2].decode("cp932", "replace"))
            i += 2
        else:
            out.append("?")
            i += 1
    return "".join(out)


def _clean_chunk(text: str) -> str:
    t = text.replace("\u200b", "").replace("\r\n", "\n")
    # Strip engine-injected left-indent box glyph `┌` (`0x8175`) and ASCII margin spaces
    t = re.sub(r"^[ \t]*┌+[ \t]*", "", t)
    return t.strip(" \t")


def _is_speaker_line(first: str, second: str) -> bool:
    sp = first.replace("\u200b", "").strip()
    if not sp or len(sp) > 8:
        return False
    if any(ch in SPEAKER_BAD_CHARS for ch in sp):
        return False
    if PUNCT_END_RE.search(sp):
        return False
    return second.lstrip(" \t").startswith("┌")


def extract_script_records(mjo_bytes: bytes, charmap: dict[int, str]) -> list[dict[str, Any]]:
    script = mj.Mjo(mjo_bytes)
    script.decrypt()
    insns = mj.disassemble(script.bytecode())

    records: list[dict[str, Any]] = []
    buf: list[str] = []

    def flush_buf() -> None:
        nonlocal buf
        if not buf:
            return
        if len(buf) >= 2 and _is_speaker_line(buf[0], buf[1]):
            speaker = buf[0].replace("\u200b", "").strip()
            body = "".join(_clean_chunk(x) for x in buf[1:]).strip()
            if body:
                records.append({"kind": "speech", "speaker": speaker, "text": body})
        else:
            body = "".join(_clean_chunk(x) for x in buf).strip()
            if body:
                records.append({"kind": "narration", "speaker": "", "text": body})
        buf = []

    for ins in insns:
        if ins.op == 0x840 and ins.raw:
            buf.append(decode_polaris(ins.raw, charmap))
        elif ins.op == 0x842 and ins.raw in (b"p", b"w"):
            flush_buf()

    flush_buf()
    return records


def build_story() -> Path:
    charmap = extract_charmap_from_dll(GAME_DIR / "Majiro.dll")
    blob = (GAME_DIR / "scenario.arc").read_bytes()
    by_name = {e.name: e for e in mj.read_arc(blob)}

    records: list[dict[str, Any]] = []
    for part_title, chapters in PARTS:
        records.append({"kind": "part", "speaker": "", "text": part_title})
        for script_stem, sec_title in chapters:
            entry = by_name[f"{script_stem}.mjo"]
            recs = extract_script_records(blob[entry.offset : entry.offset + entry.size], charmap)
            if not recs:
                continue
            records.append({"kind": "section", "speaker": "", "text": f"【{sec_title}】"})
            records.extend(recs)
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})

    out_path = emit.write_book(
        root=ROOT,
        records=records,
        file="scenario.arc",
        codec="cp932-remap",
        engine="majiro",
        title="Winter Polaris",
        tag="熟肉",
        note="MajiroArcV3.000 + Majiro.dll (3090 字符 CP932->Unicode 重映射表)，按 sub_title.mjo 顺序提取全部 19 章正篇与 Staff Room",
        cover=f"data/cg_assets/{BOOK_ID}/cover.jpg",
    )
    return out_path


def _save_jpeg(raw_png: bytes, dest: Path, quality: int = 82) -> tuple[int, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_png)) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        elif im.mode != "RGB":
            rgb = im.convert("RGB")
        else:
            rgb = im.copy()
        w, h = rgb.size
        if w > cg_t1.MAX_WIDTH:
            nh = max(1, round(h * cg_t1.MAX_WIDTH / w))
            rgb = rgb.resize((cg_t1.MAX_WIDTH, nh), Image.Resampling.LANCZOS)
            w, h = rgb.size
        rgb.save(dest, format="JPEG", quality=quality, optimize=True)
    return w, h


def extract_cgs_and_cover() -> Path:
    CG_DIR.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []

    # 1. Cover: try VNDB cover first, fallback to fastdata.arc title image
    cover_dest = CG_DIR / "cover.jpg"
    cover_url = VNDB_COVER_URL
    try:
        vndb_map = vndb_cov._query_vndb_images([VNDB_ID])
        cover_url = vndb_map.get(VNDB_ID, VNDB_COVER_URL)
        cov_bytes = vndb_cov._download_bytes(cover_url)
        cw, ch = vndb_cov._save_cover_jpeg(cov_bytes, cover_dest)
        print(f"Fetched VNDB cover ({cw}x{ch}) from {cover_url}")
    except Exception as exc:  # noqa: BLE001
        print(f"VNDB cover fetch failed ({exc}); falling back to fastdata.arc title image")
        fblob = (GAME_DIR / "fastdata.arc").read_bytes()
        f_entries = {e.name: e for e in mj.read_arc(fblob)}
        te = f_entries.get("大タイトル_on.png") or f_entries.get("大タイトル_off.png")
        if te is None:
            raise
        cw, ch = _save_jpeg(fblob[te.offset : te.offset + te.size], cover_dest, quality=85)

    assets.append({
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "mime": "image/jpeg",
        "width": cw,
        "height": ch,
        "caption": f"{BOOK_ID} 封面",
        "is_cover": 1,
    })

    # 2. Event CGs (`ev*` and `img*` from data.arc)
    dblob = (GAME_DIR / "data.arc").read_bytes()
    cg_entries = [
        e
        for e in mj.read_arc(dblob)
        if e.name.lower().endswith(".png")
        and (e.name.lower().startswith("ev") or e.name.lower().startswith("img"))
    ]
    cg_entries.sort(key=lambda e: e.name.lower())

    group_counts: dict[str, int] = {}
    for e in cg_entries:
        raw = dblob[e.offset : e.offset + e.size]
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
        if w < cg_t1.MIN_W or h < cg_t1.MIN_H:
            continue
        stem = Path(e.name).stem
        out_name = f"{stem}.jpg"
        out_file = CG_DIR / out_name
        jw, jh = _save_jpeg(raw, out_file, quality=cg_t1.JPEG_QUALITY)
        gid = cg_t1._cg_group_id(stem)
        v_idx = group_counts.get(gid, 0)
        group_counts[gid] = v_idx + 1
        assets.append({
            "asset_id": stem,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": f"data/cg_assets/{BOOK_ID}/{out_name}",
            "mime": "image/jpeg",
            "width": jw,
            "height": jh,
            "caption": stem,
            "is_cover": 0,
        })

    cg_count = sum(1 for a in assets if a["is_cover"] == 0)
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(cg_entries),
        "extracted_cgs": cg_count,
        "groups": len(group_counts),
        "has_cover": True,
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path = CG_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path} ({cg_count} CGs across {len(group_counts)} groups + cover)")
    return manifest_path


def main() -> int:
    story_path = build_story()
    print(f"Wrote {story_path}")
    extract_cgs_and_cover()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
