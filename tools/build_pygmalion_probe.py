#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076 Pygmalion：脚本头部的 Episode / 路线 / 章节名 + 场景跳转侦察（只读）。

`.msc` 开头不是字节码而是**标签串**：`Episode.02`、`麗羅ルート`、`共闘の裏側`
这种；`Scenario\\01game.msc` 这类串是跨脚本跳转。把这两类抽出来就能按真实章节分。

只读脚本：结果打到 stdout，供 `build_pygmalion_tree.py` 与本目录的
`剧情结构_Pygmalion of Overlapping Shadows.md` 引用（不落盘）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")
import extract_pygmalion as X  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OUT = DATA / "engine_trials" / "struct_pyg.json"
ROOT = "076-Pygmalion of Overlapping Shadows"
WORK = Path(r"F:\Galgame\_extract") / ROOT / "_mpk"

EPISODE = re.compile(r"^Episode\.([A-Za-z0-9]+)$")
SCENE_REF = re.compile(r"^Scenario\\(.+?)\.msc$", re.I)


def main() -> int:
    files = sorted(WORK.glob("*.msc"))
    print(f"{len(files)} .msc")
    out = []
    for p in files:
        raw = p.read_bytes()
        labels, refs = [], []
        msgs = 0
        for off, s in X.decode_strings(raw):
            if off >= 7 and raw[off - 7:off - 4] == X.MSG_MARK:
                msgs += 1
                continue
            m = EPISODE.match(s)
            if m:
                labels.append(("episode", m.group(1)))
                continue
            m = SCENE_REF.match(s)
            if m:
                refs.append(m.group(1))
                continue
            if "\\" not in s and "." not in s and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s) \
                    and len(s) <= 40 and s not in [x for _, x in labels]:
                labels.append(("title", s))
        rec = {"stem": p.stem, "bytes": len(raw), "msgs": msgs,
               "episode": next((x for k, x in labels if k == "episode"), ""),
               "titles": [x for k, x in labels if k == "title"][:6],
               "refs": refs}
        out.append(rec)
        print(f"{p.stem:<20} {rec['episode']:<8} {rec['msgs']:>4}msg  "
              f"{'/'.join(rec['titles'][:3]):<40} refs={refs[:3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
