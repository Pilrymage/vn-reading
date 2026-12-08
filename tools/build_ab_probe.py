#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""087 Angel Beats! First Beat -- dump every Siglus scene with its structural
fingerprint, so the chapter tree can be derived from the pack instead of guessed.

Writes `data/engine_trials/struct_ab.json`:
    {scenes:[{idx,name,chars,records,speakers:[...],namae:[...],labels:n,first:[...]}]}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402
from extract_siglus import ELEMENTS, clean, string_indices_of, labels_of  # noqa: E402

PACK = r"D:\siglus_work\Scene.chs"
OUT = Path(__file__).resolve().parent.parent / "data" / "engine_trials" / "struct_ab.json"

TEXT_KINDS = {"speech", "narration", "text", "choice"}


def main() -> None:
    pk = S.open_pack(PACK)
    pk.element = ELEMENTS[pk.path.name]
    scenes = []
    for i in range(pk.header.scn_data_cnt):
        if not pk.blob(i):
            continue
        try:
            d = pk.scene_bytes(i)
        except S.SiglusError:
            continue
        if not S._header_ok(d):
            continue
        h = S.parse_scene_header(d)
        name = pk.scene_names[i] if i < len(pk.scene_names) else f"scene{i:03d}"
        codec = S.detect_codec(d)
        strings = S.scene_strings(d, codec)
        code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
        lab = labels_of(d, h)
        events = C.walk(code, entries=lab, labels=lab)
        chars = 0
        recs = 0
        names: set[str] = set()
        first: list[str] = []
        for ev in events:
            if ev.kind != "text" or not (0 <= ev.value < len(strings)):
                continue
            t = clean(strings[ev.value])
            if not t:
                continue
            recs += 1
            chars += len(t)
            if len(first) < 2:
                first.append(t[:40])
        for si in string_indices_of(d, h):
            if 0 <= si < len(strings):
                s = clean(strings[si])
                if s and s not in ("？", "？？"):
                    names.add(s)
        spk: set[str] = set()
        for ev in events:
            if ev.speaker is not None and 0 <= ev.speaker < len(strings):
                s = clean(strings[ev.speaker])
                if s:
                    spk.add(s)
        scenes.append({
            "idx": i,
            "name": name,
            "chars": chars,
            "records": recs,
            "label_cnt": len(lab),
            "namae": sorted(names),
            "speakers": sorted(spk),
            "first": first,
        })
        print(f"{i:3d} {name:34s} rec={recs:4d} chars={chars:6d} lab={len(lab):3d} "
              f"namae={','.join(sorted(names))[:60]}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"scenes={len(scenes)} -> {OUT}")


if __name__ == "__main__":
    main()
