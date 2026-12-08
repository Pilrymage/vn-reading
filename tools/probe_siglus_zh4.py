#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Is the Summer Pockets dialogue text actually inside the Scene packs?

`SceneZH.pck` and `SceneEN.pck` differ by only ~27 KiB out of ~14.8 MB, which is
far too small for a per-language script.  The scene string pool of a story scene
holds only `___sp_text_<id>` markers, SE names and speaker names — no dialogue.
This script diffs the two packs scene by scene to prove where the difference is.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

EL = bytes.fromhex("CCCF57C86B921490932DB71688571530")
DIR = Path(r"D:\siglus_work")


def main() -> None:
    zh = S.open_pack(DIR / "SceneZH.pck")
    en = S.open_pack(DIR / "SceneEN.pck")
    zh.element = EL
    en.element = EL
    print("ZH bytes", len(zh.buf), "EN bytes", len(en.buf), "delta", len(zh.buf) - len(en.buf))
    print("ZH scenes", zh.header.scn_data_cnt, "EN scenes", en.header.scn_data_cnt)
    same_body = sum(1 for a, b in zip(zh.buf, en.buf) if a == b)
    print(f"identical byte positions (common prefix scan): {same_body}/{min(len(zh.buf), len(en.buf))}")

    total_diff = 0
    total_str = 0
    for i in range(min(zh.header.scn_data_cnt, en.header.scn_data_cnt)):
        a = zh.blob(i)
        b = en.blob(i)
        if a == b:
            continue
        total_diff += 1
        try:
            ds = zh.scene_bytes(i)
            de = en.scene_bytes(i)
        except S.SiglusError:
            continue
        ss = S.scene_strings(ds, "xor")
        ee = S.scene_strings(de, "xor")
        d = sum(1 for x, y in zip(ss, ee) if x != y)
        total_str += d
        if i < 6 or d:
            print(f"  scene {i:3d} {zh.scene_names[i] if i < len(zh.scene_names) else ''}: "
                  f"chunk differs, strings {len(ss)} vs {len(ee)}, differing {d}")
            for k, (x, y) in enumerate(zip(ss, ee)):
                if x != y:
                    print(f"      [{k}] {x[:40]!r} -> {y[:40]!r}")
                    break
    print(f"scenes with a differing chunk: {total_diff}, differing strings: {total_str}")


if __name__ == "__main__":
    main()
