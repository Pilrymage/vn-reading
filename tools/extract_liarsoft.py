#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Liar-soft titles into `data/nitro_records/<root>.json`.

Per title, in order of preference:

  1. a Chinese patch that ships plaintext `.gsc` (042 Cannonball's `EVB`
     archive `cannonball.r514783`) -- Chinese is what counts as 熟肉;
  2. the game's own `.xfl` script pack / loose `.gsc` files -- Japanese, and
     reported as 生肉.

The `*_cn.xfl` patches of 039/040 and the `*_chs.exe` patches of 040/043 are
encrypted containers; see the trial report for the byte-level evidence.

Usage:  python extract_liarsoft.py [--title 039|040|042|043] [--dry]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emit import write_book            # noqa: E402
import engine_liarsoft as E            # noqa: E402

EXTRACT = Path(r"F:\Galgame\_extract")

TITLES = {
    "039": {
        "root": "039-Sekien no Inganock",
        "title": "赫炎的印加诺克",
        "pack": EXTRACT / "039-Sekien no Inganock" / "scr.xfl",
    },
    "040": {
        "root": "040-Ourai no Gahkthun",
        "title": "黄雷的伽克苏恩",
        "pack": EXTRACT / "040-Ourai no Gahkthun" / "黄雷的伽克苏恩" / "scr.xfl",
        "loose": EXTRACT / "040-Ourai no Gahkthun" / "黄雷的伽克苏恩" / "scr",
    },
    "042": {
        "root": "042-Cannonball",
        "title": "Cannonball 猫猫疯狂大赛车",
        "cn": EXTRACT / "042-Cannonball" / "cannonball.r514783",
        "loose": EXTRACT / "042-Cannonball" / "scr",
    },
    "043": {
        "root": "043-Forest",
        "title": "Forest",
        "pack": EXTRACT / "043-Forest" / "scr.xfl",
    },
}

# Chinese function words: every real sentence has one, Shift-JIS leftovers
# decoded as GBK have none.
CN_FUNCTION = re.compile(r"[的了吧呢吗啊你我他她它们是不在有这那就都很]")

# engine/test scripts that are not story: 09xx in 043 are effect / text-box
# demos ("更新ルーチン…参考用スクリプト", "文字数表示チェック")
TEST_SCRIPT = re.compile(r"^09\d\d\.gsc$")


def script_sort_key(name: str) -> tuple:
    m = re.match(r"(\d+)", name)
    return (int(m.group(1)) if m else 1 << 30, name)


def section_label(name: str) -> str:
    base = name[:-4] if name.endswith(".gsc") else name
    return f"场景 {base}" if base.isdigit() else base


def records_from_pack(files: dict[str, bytes], codec_note: list[str],
                      skip_test: bool = False) -> list[dict]:
    """Turn {name: gsc bytes} into records, one `part` per script file."""
    records: list[dict] = []
    for name in sorted(files, key=script_sort_key):
        if skip_test and TEST_SCRIPT.match(name):
            continue  # effect/UI test scripts, not story
        blob = files[name]
        recs = E.gsc_records(blob)
        if not recs:
            continue
        codec_note.append(E.detect_codec(blob) or "cp932")
        records.append({"kind": "part", "speaker": "", "text": f"第 {name[:-4]} 号脚本"})
        records.extend(recs)
    return records


def lang_of(records: list[dict]) -> tuple[int, int]:
    text = "".join(r["text"] for r in records)
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return han, kana


def build_042(t: dict, dry: bool) -> dict:
    """Cannonball: prefer the Chinese EVB patch over the Japanese loose .gsc."""
    files = E.read_evb(t["cn"])
    if not files:
        files = {}
    gsc = {k: v for k, v in files.items() if k.endswith(".gsc")}
    if gsc:
        records: list[dict] = []
        for name in sorted(gsc, key=script_sort_key):
            recs = E.gsc_records(gsc[name], codec="gbk")
            # keep only chunks that really read as Chinese, drop both the
            # binary rows and the old Shift-JIS leftovers the patcher kept
            keep = []
            for r in recs:
                txt = r["text"]
                kan = len(re.findall(r"[\u3040-\u30ff]", txt))
                hz = len(re.findall(r"[\u4e00-\u9fff]", txt))
                parts = len(txt.split())
                # Shift-JIS leftovers decode into Hanzi but never into the
                # function words a real Chinese sentence needs
                # (e.g. "[抲偲偟偰偛棟夝偔偩偝偄丅" has 6 Hanzi and 0 markers).
                # A bare ASCII "[" as the first character is never story text:
                # it is a broken tag from the patcher's Shift-JIS leftovers
                # ("[偐傜偝丅").  Chinese brackets are full-width, so they stay.
                if txt[:1] in "[@*;":
                    continue
                if len(CN_FUNCTION.findall(txt)) < 1 and len(txt) > 6:
                    continue
                if hz < 2 or kan > hz:
                    continue
                keep.append(r)
            if not keep:
                continue
            records.append({"kind": "part", "speaker": "", "text": f"第 {name[:-4]} 号脚本"})
            records.extend(keep)
        han, kana = lang_of(records)
        if len(records) >= 200 and han > kana:
            if not dry:
                write_book(
                    root=t["root"], records=records,
                    file="cannonball.r514783 (EVB, [r514783]CannonBall_chs_1.0)",
                    codec="gbk", engine="liarsoft",
                    title=t["title"],
                    note="取自汉化补丁 EVB 包内的 .gsc 文本表，GBK 编码；"
                         "已剔除补丁里残留的 Shift-JIS 旧行。",
                )
            return {"status": "ok", "source": "EVB cannonball.r514783 (CN patch)",
                    "codec": "gbk", "records": len(records), "chars": han + kana,
                    "chinese": True, "notes": "汉化补丁 EVB 包, 437 个 .gsc",
                    "obstacle": ""}

    # fallback: Japanese loose scripts
    loose = sorted(Path(t["loose"]).glob("*.gsc"))
    records = []
    for f in loose:
        recs = E.gsc_records(f.read_bytes())
        if recs:
            records.append({"kind": "part", "speaker": "", "text": f"第 {f.stem} 号脚本"})
            records.extend(recs)
    han, kana = lang_of(records)
    if not dry and len(records) >= 50:
        write_book(root=t["root"], records=records, file="scr/*.gsc (JP)",
                   codec="cp932", engine="liarsoft", title=t["title"],
                   note="汉化补丁打不开，退回日文原版散装 .gsc")
    return {"status": "ok", "source": "scr/*.gsc (JP)", "codec": "cp932",
            "records": len(records), "chars": han + kana, "chinese": False,
            "notes": "日文原版", "obstacle": ""}


def build_pack(t: dict, dry: bool) -> dict:
    notes: list[str] = []
    files = E.read_xfl(t["pack"])
    if not files:
        return {"status": "failed", "source": str(t["pack"]), "codec": "",
                "records": 0, "chars": 0, "chinese": False, "notes": "",
                "obstacle": "XFL magic/索引校验失败"}
    records = records_from_pack(files, notes, skip_test=True)
    extra = ""
    loose_dir = t.get("loose")
    if loose_dir and Path(loose_dir).exists():
        loose = {}
        for f in sorted(Path(loose_dir).glob("*.gsc")):
            loose[f.name] = f.read_bytes()
        # loose files carry the *other* half of the scripts for 040
        merged = {**files, **{f"L{name}": v for name, v in loose.items()}}
        records = records_from_pack(merged, notes, skip_test=True)
        extra = f" + {len(loose)} 个散装 .gsc"
    han, kana = lang_of(records)
    chinese = han > kana
    note = "日文原版剧本（无可用汉化文本）。"
    if t["root"].startswith("040"):
        note = ("日文原版剧本。040 的 .gsc 文本表不带 ^gNNN 说话人标记"
                "（标记在代码段里），故全部按旁白输出。")
    if not dry:
        write_book(
            root=t["root"], records=records,
            file=t["pack"].name + extra, codec="cp932", engine="liarsoft",
            title=t["title"], note=note,
        )
    return {"status": "ok",
            "source": f"{t['pack'].name}{extra} 内的 .gsc 文本表",
            "codec": "cp932", "records": len(records), "chars": han + kana,
            "chinese": chinese,
            "notes": "汉化补丁为加密容器，未解；抽日文原版，标生肉",
            "obstacle": ""}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="", help="039/040/042/043, default all")
    ap.add_argument("--dry", action="store_true", help="统计但不落盘")
    args = ap.parse_args()
    keys = [args.title] if args.title else list(TITLES)
    for key in keys:
        t = TITLES[key]
        print(f"[{key}] {t['root']}")
        res = build_042(t, args.dry) if "cn" in t else build_pack(t, args.dry)
        print(f"   {res['status']}: {res['records']} 段 / {res['chars']} 字  "
              f"中文={res['chinese']}  {res['source']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
