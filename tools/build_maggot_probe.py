#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe `101-Maggot Baits` structure: chapter = the `userscript` sub-folder.

The flat book was produced by `extract_misc.maggot_baits()`:

    bn.ypf  ->  ysbin\\ystNNNNN.ybn  (YSTB scripts), sorted by the numeric index
                each script becomes one `part` record whose text is the *original
                .txt path stem* from `ysbin\\yst_list.ybn`, then its lines

That label is not just a name: the original path is

    data\\script\\userscript\\09_Ｂルート\\936：Ｈ：glo_h06：公開リョナ処分.txt

so the **folder** is the chapter the authors wrote the story in, and the file
name is the scene.  `101` therefore already carries its own two-level map:

    part     = folder  (01_１章 … 05_５章, 06_badルート, 07_閑話,
                        08_Ａルート, 09_Ｂルート, and the loose root scripts)
    section  = file    (`101：プロローグ` … `944：エピローグ`)

Note on the engine: this title is **not** KiriKiri. `pac/bn.ypf` is a YU-RIS
`YPF` archive holding `YSTB` compiled scripts (see `engine_misc_yuris.py` /
`engine_misc_ystb.py`); the extraction record says `engine=yuris`.

Writes nothing: the inventory is printed, and `build_maggot_tree.py` re-walks the
same functions.  (`data/engine_trials/` is off-limits for this task except for
`struct_sd.json`.)
"""
from __future__ import annotations

import collections
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_misc_yuris import read_entry, read_index  # noqa: E402
from engine_misc_ystb import CommandList, Ystb, extract_lines  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
PAC = Path(r"F:\Galgame\_extract\101-Maggot Baits\Maggotbaits\pac")
OUT = DATA / "engine_trials" / "struct_mb.json"
ORIG = DATA / "nitro_records" / "101-Maggot Baits.json"


def natural_key(name: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


def clean(text: str) -> str:
    """Exactly `extract_misc.clean`."""
    import extract_misc as X

    return X.clean(text)


def usable(text: str) -> bool:
    import extract_misc as X

    return X.usable(text)


def ystl_paths(data: bytes) -> dict[str, str]:
    if data[:4] != b"YSTL":
        return {}
    n = struct.unpack("<I", data[8:12])[0]
    at, out = 12, {}
    for _ in range(n):
        idx, plen = struct.unpack("<II", data[at:at + 8])
        at += 8
        path = data[at:at + plen].decode("cp932", "replace")
        at += plen + 8 + 12
        out[f"yst{idx:05d}"] = path
    return out


def scripts() -> list[dict]:
    """Every scenario script, in `extract_misc` order, with its label and lines."""
    info, entries = read_index(PAC / "bn.ypf")
    blob = info["blob"]
    by_name = {e.name: e for e in entries}
    cmds = CommandList(read_entry(blob, by_name["ysbin\\ysc.ybn"]))
    titles = ystl_paths(read_entry(blob, by_name["ysbin\\yst_list.ybn"]))
    rows = []
    for e in entries:
        if not re.fullmatch(r"ysbin\\yst\d+\.ybn", e.name, re.I):
            continue
        try:
            script = Ystb(read_entry(blob, e))
        except ValueError:
            continue
        lines = [r for r in extract_lines(script, cmds) if usable(clean(r["text"]))]
        stem = Path(e.name.replace("\\", "/")).stem
        label = titles.get(stem)
        path = label or stem
        if label:
            label = Path(label.replace("\\", "/")).stem
        rows.append(
            {
                "ys": stem,
                "n": len(lines),
                "chars": sum(len(clean(r["text"])) for r in lines),
                "label": label or stem,
                "path": path,
                "folder": _folder(path),
                "lines": [
                    {"kind": r["kind"], "speaker": r["speaker"], "text": clean(r["text"])}
                    for r in lines
                ],
            }
        )
    rows.sort(key=lambda r: natural_key(r["ys"]))
    return rows


def _folder(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    if "userscript" in parts:
        i = parts.index("userscript")
        return "/".join(parts[i + 1 : -1]) or "(root)"
    return "(other)"


def main() -> int:
    if not PAC.exists():
        raise SystemExit(f"未找到 {PAC}")
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    flat = [r for r in orig["records"] if r["kind"] in ("speech", "narration", "choice", "text")]
    flat_c = sum(len(r["text"]) for r in flat)
    print(f"平铺原书：{len(orig['records'])} 条，正文 {len(flat)} 段 / {flat_c} 字")

    rows = scripts()
    used = [r for r in rows if r["n"]]
    pos = 0
    for r in used:
        chunk = flat[pos : pos + r["n"]]
        if [x["text"] for x in chunk] != [x["text"] for x in r["lines"]]:
            raise SystemExit(f"{r['ys']}: 第 {pos} 段起与平铺本不一致")
        pos += r["n"]
    if pos != len(flat):
        raise SystemExit(f"逐文件切分覆盖 {pos} / {len(flat)} 段")
    print(f"逐文件切分：{len(used)} 个 ybn（{len(rows)} 个含文本脚本）按序号拼回与平铺本逐条一致 ✓")

    parts = sum(1 for r in orig["records"] if r["kind"] == "part")
    print(f"平铺本的 part 记录 {parts} 条 == 有文本的脚本 {len(used)} 个：{parts == len(used)}")

    by = collections.OrderedDict()
    for r in used:
        by.setdefault(r["folder"], []).append(r)
    print(f"\n{'章（原目录）':<16}{'场':>4}{'段':>7}{'字':>9}   首场 → 末场")
    print("-" * 96)
    for k, v in by.items():
        print(f"{k:<16}{len(v):>4}{sum(x['n'] for x in v):>7}{sum(x['chars'] for x in v):>9}   "
              f"{v[0]['label'][:18]} → {v[-1]['label'][:18]}")
    print(f"\n合计 {sum(len(v) for v in by.values())} 场 / {sum(r['n'] for r in used)} 段 / "
          f"{sum(r['chars'] for r in used)} 字")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
