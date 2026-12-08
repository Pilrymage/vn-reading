#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Quick look at one scene's decoded dialogue (development aid)."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402

ELS = {
    "Scene.chs": bytes.fromhex("DDE02EF6DE30EF64078B19A84ED3BB14"),
    "SceneZH.pck": bytes.fromhex("CCCF57C8"),
}


def labels_of(d: bytes, h: S.SceneHeader) -> list[int]:
    out: list[int] = []
    for ofs, cnt in ((h.label_list_ofs, h.label_cnt), (h.z_label_list_ofs, h.z_label_cnt)):
        if cnt and ofs:
            out.extend(struct.unpack_from(f"<{cnt}i", d, ofs))
    return out


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else r"D:\siglus_work\Scene.chs"
    idx = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    pk = S.open_pack(path)
    pk.element = ELS[pk.path.name]
    d = pk.scene_bytes(idx)
    h = S.parse_scene_header(d)
    ss = S.scene_strings(d, "xor")
    code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
    ev = C.walk(code, entries=labels_of(d, h))
    print(f"{pk.path.name} scene {idx} ({pk.scene_names[idx]}): strings={len(ss)} "
          f"code={len(code)} events={len(ev)}")
    speaker = ""
    shown = 0
    for e in ev:
        s = ss[e.value] if 0 <= e.value < len(ss) else ""
        if e.kind == "name":
            speaker = s
            print(f"   [NAME] {s!r}")
            continue
        tag = f"S:{speaker} " if speaker else "N: "
        print(f"   {tag}{s[:60]!r}")
        shown += 1
        if shown > 40:
            break


if __name__ == "__main__":
    main()
