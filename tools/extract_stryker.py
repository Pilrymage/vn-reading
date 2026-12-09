#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""062-Chou Dengeki Stryker (《超电激冲锋卫士》) CHS extractor & tree builder.

Source:
    F:\\Galgame\\_extract_zh\\062-Chou Dengeki Stryker\\超电激冲锋卫士\\BGI_CHS.EXE
    Virtual filesystem: EVB\\x00 inside PE section `.ABGICHS` (+0xA0 -> 0x1050a0),
    parsed via `evbunpack.__main__.legacy_pe_tree` with a pure-Python aPLib
    decompressor injected as `sys.modules["aplib"]`.

Extracts all 177 `BurikoCompiledScriptVer1.00` scripts (GB18030), preserving
story order across 9 route parts (`0_`..`8_`), speaker attribution, choices, and
clean chapter/scene structure, then emits `data/nitro_records/062-Chou Dengeki Stryker-tree.json`.
"""
from __future__ import annotations

import array
import re
import struct
import sys
import types
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from emit import is_engine_junk, write_book  # noqa: E402

EXE_PATH = Path(
    r"F:\Galgame\_extract_zh\062-Chou Dengeki Stryker\超电激冲锋卫士\BGI_CHS.EXE"
)
EVB_OFFSET = 0x1050A0
ROOT = "062-Chou Dengeki Stryker-tree"
TITLE = "超电激冲锋卫士（Chou Dengeki Stryker）"

PART_TITLES: dict[str, str] = {
    "0": "零之章（共通 / 春奈线）",
    "1": "天之章（沙耶香线）",
    "2": "空之章（春奈后日谈）",
    "3": "EX 番外篇",
    "4": "爱之章・序（分支剧情）",
    "5": "爱之章（希露可线）",
    "6": "钢之章（钢线）",
    "7": "光之章（琳线）",
    "8": "英雄篇（分支终章）",
}

EX_TITLES: dict[str, str] = {
    "3_ex_haruna": "春奈 EX",
    "3_ex_sayaka": "沙耶香 EX",
}

# Syscalls / opcodes that take a pushed string offset immediately before them.
STRING_CONSUMER_OPS = {0x140, 0x9, 0x2D0, 0x280, 0x180, 0x190, 0x1A0, 0x1A4, 0x1C}


def aplib_decompress(src: bytes) -> bytes:
    """Pure-Python standard raw aPLib stream decompressor."""
    out = bytearray()
    idx = 0
    tag = 0
    bitcount = 0

    def get_bit() -> int:
        nonlocal idx, tag, bitcount
        if bitcount == 0:
            tag = src[idx]
            idx += 1
            bitcount = 8
        bit = (tag >> 7) & 1
        tag = (tag << 1) & 0xFF
        bitcount -= 1
        return bit

    def get_gamma() -> int:
        res = 1
        while True:
            res = (res << 1) + get_bit()
            if not get_bit():
                break
        return res

    out.append(src[idx])
    idx += 1
    lwm = 0
    r0 = 0

    while True:
        if get_bit():
            if get_bit():
                if get_bit():
                    offs = 0
                    for _ in range(4):
                        offs = (offs << 1) + get_bit()
                    out.append(out[-offs] if offs else 0)
                    lwm = 0
                else:
                    offs = src[idx]
                    idx += 1
                    length = 2 + (offs & 1)
                    offs >>= 1
                    if offs:
                        for _ in range(length):
                            out.append(out[-offs])
                    else:
                        break
                    r0 = offs
                    lwm = 1
            else:
                offs = get_gamma()
                if lwm == 0 and offs == 2:
                    offs = r0
                    length = get_gamma()
                else:
                    offs -= 3 if lwm == 0 else 2
                    offs = (offs << 8) + src[idx]
                    idx += 1
                    length = get_gamma()
                    if offs >= 32000:
                        length += 1
                    if offs >= 1280:
                        length += 1
                    if offs < 128:
                        length += 2
                for _ in range(length):
                    out.append(out[-offs])
                r0 = offs
                lwm = 1
        else:
            out.append(src[idx])
            idx += 1
            lwm = 0
    return bytes(out)


def _install_aplib_shim() -> None:
    if "aplib" not in sys.modules:
        mod = types.ModuleType("aplib")
        mod.decompress = aplib_decompress  # type: ignore[attr-defined]
        sys.modules["aplib"] = mod


def load_bgi_scripts(exe_path: Path = EXE_PATH) -> dict[str, bytes]:
    """Extract and decompress all 177 `BurikoCompiledScriptVer1.00` scripts."""
    _install_aplib_shim()
    import evbunpack.__main__ as evb
    from evbunpack.const import NODE_TYPE_FILE

    scripts: dict[str, bytes] = {}
    with exe_path.open("rb") as f:
        f.seek(EVB_OFFSET)
        for node in evb.legacy_pe_tree(f):
            if node.get("type") != NODE_TYPE_FILE:
                continue
            rsize = node["original_size"]
            ssize = node["stored_size"]
            # Skip large video/CG blobs; all BGI scripts are < 500 KB.
            if rsize >= 500_000:
                continue
            f.seek(node["offset"])
            if rsize != ssize:
                cb = evb.read_chunk_block(f)
                blk = f.read(cb["size"] - evb.get_size_by_struct(evb.EVB_CHUNK_BLOCK))
                csizes = [val for i, val in enumerate(array.array("I", blk)) if i % 3 == 0]
                buf = bytearray()
                for cs in csizes:
                    buf.extend(aplib_decompress(f.read(cs)))
                data = bytes(buf)
            else:
                data = f.read(ssize)
            if len(data) != rsize:
                raise RuntimeError(f"{node['name']}: decompressed {len(data)} != {rsize}")
            if data.startswith(b"BurikoCompiledScriptVer1.00"):
                scripts[node["name"]] = data
    return scripts


def _read_cstr(d: bytes, off: int) -> str:
    end = d.find(b"\x00", off)
    if end < 0:
        end = len(d)
    return d[off:end].decode("gb18030", "replace")


def _clean_text(s: str) -> tuple[str, bool]:
    """Strip BGI trailing `&` continuation marker; return (cleaned_text, had_amp)."""
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    had_amp = s.rstrip().endswith("&")
    if had_amp:
        s = re.sub(r"[\s\u3000]*&[\s\u3000]*$", "", s)
    return s.strip(), had_amp


def parse_script(data: bytes) -> list[dict[str, Any]]:
    """Parse one `BurikoCompiledScriptVer1.00` script into dialogue/narration/choice records."""
    hdr_size = struct.unpack_from("<I", data, 28)[0]
    code_start = 28 + hdr_size

    str_starts: list[int] = []
    for i in range(code_start, len(data) - 12, 4):
        if struct.unpack_from("<I", data, i)[0] == 3:
            arg = struct.unpack_from("<I", data, i + 4)[0]
            nxt = struct.unpack_from("<I", data, i + 8)[0]
            if nxt in STRING_CONSUMER_OPS and code_start < code_start + arg < len(data):
                str_starts.append(code_start + arg)
    tbl_start = min(str_starts) if str_starts else len(data)

    raw_recs: list[tuple[str, str, str, bool]] = []
    i = code_start
    while i < tbl_start - 8:
        op = struct.unpack_from("<I", data, i)[0]
        if op == 3:
            arg1 = struct.unpack_from("<I", data, i + 4)[0]
            nxt = struct.unpack_from("<I", data, i + 8)[0]
            if nxt == 3 and i + 16 <= tbl_start and struct.unpack_from("<I", data, i + 16)[0] == 0x140:
                arg2 = struct.unpack_from("<I", data, i + 12)[0]
                spk = _read_cstr(data, code_start + arg1).strip("\u3000 \t\r\n")
                txt, had_amp = _clean_text(_read_cstr(data, code_start + arg2))
                if txt and not is_engine_junk(txt):
                    raw_recs.append(("speech", spk, txt, had_amp))
                i += 20
                continue
            if nxt == 0x140:
                txt, had_amp = _clean_text(_read_cstr(data, code_start + arg1))
                if txt and not is_engine_junk(txt):
                    raw_recs.append(("narration", "", txt, had_amp))
                i += 12
                continue
            if nxt == 9:
                opt, _ = _clean_text(_read_cstr(data, code_start + arg1))
                # Filter out non-choice local string stores (e.g., battle cut-in/effect IDs like cut_0_06_020x02, ef06_010s).
                if opt and not is_engine_junk(opt) and re.search(r"[\u4e00-\u9fff]", opt) and "_" not in opt:
                    raw_recs.append(("choice", "", opt, False))
                i += 12
                continue
        i += 4

    # Merge inline `&` continuations when the next line has the same kind and speaker.
    merged: list[dict[str, Any]] = []
    pending_amp = False
    for kind, spk, txt, had_amp in raw_recs:
        if (
            pending_amp
            and merged
            and kind in ("speech", "narration")
            and merged[-1]["kind"] == kind
            and merged[-1]["speaker"] == spk
        ):
            sep = "" if merged[-1]["text"].endswith(("……", "…", "—", "！", "？")) else "\u3000"
            merged[-1]["text"] = f"{merged[-1]['text']}{sep}{txt}"
        else:
            merged.append({"kind": kind, "speaker": spk, "text": txt})
        pending_amp = had_amp
    return merged


def _script_sort_key(name: str) -> tuple[str, str, str]:
    parts = name.split("_", 2)
    p = parts[0]
    chap = parts[1] if len(parts) > 1 else ""
    scene = parts[2] if len(parts) > 2 else ""
    return (p, chap, scene)


def _chapter_label(prefix: str, chap: str, name: str) -> str:
    if name in EX_TITLES:
        return EX_TITLES[name]
    if chap.isdigit():
        num = int(chap)
        return "序章" if num == 0 else f"第 {num:02d} 话"
    return f"{prefix}_{chap}"


def build_records(scripts: dict[str, bytes]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cur_part = ""
    cur_chap = ""

    for name in sorted(scripts, key=_script_sort_key):
        scene_recs = parse_script(scripts[name])
        if not scene_recs:
            continue
        parts = name.split("_", 2)
        prefix = parts[0]
        chap = parts[1] if len(parts) > 1 else name
        chap_label = _chapter_label(prefix, chap, name)

        if prefix != cur_part:
            cur_part = prefix
            cur_chap = ""
            part_title = PART_TITLES.get(prefix, f"第 {prefix} 章")
            records.append({"kind": "part", "speaker": "", "text": part_title})

        if (prefix, chap) != (cur_part, cur_chap):
            if cur_chap:
                records.append({"kind": "pagebreak", "speaker": "", "text": "", "chapter_title": chap_label})
            cur_chap = chap

        records.append({
            "kind": "section",
            "speaker": "",
            "text": name,
            "chapter_title": f"{chap_label} · {name}",
        })
        records.extend(scene_recs)
    return records


def main() -> int:
    scripts = load_bgi_scripts(EXE_PATH)
    print(f"Loaded {len(scripts)} BGI scripts from {EXE_PATH.name}")
    records = build_records(scripts)
    out = write_book(
        root=ROOT,
        records=records,
        file="BGI_CHS.EXE!EVB/CHS/*",
        codec="gb18030",
        tag="熟肉",
        title=TITLE,
        engine="bgi-ethornell",
        note="EVB (.ABGICHS+0xA0) -> aPLib -> BurikoCompiledScriptVer1.00 (GB18030) 全简体中文提取；按 0..8 路线分部、章节/场景分节。",
    )
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
