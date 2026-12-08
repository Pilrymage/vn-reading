#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe `095-Seven Days` structure from its own KiriKiri `.ks` scripts.

The flat book was produced by `engine_kirikiri_ks.py` main():

    merged = collect_scripts(<game dir>)        # every .ks in data/patch/patch2.xp3,
                                                # one copy per path, "most translated" wins
    story  = {n: v for n, v in merged if "scenario" in n.lower() and "macro" not in n}
    body   = "\n".join(parse_ks(story[n]) for n in sorted(story))

`095` ships **bilingual** scripts: every line of dialogue sits in a
`[if exp="kag.FBFPrepareLanguage() == 0"]` / `[else]` pair, so `parse_ks` keeps
the English and the Japanese copy of the same line back to back:

    [if exp="kag.FBFPrepareLanguage() == 0"]
    [「]N-No... Stop... Please stop...![」][c]
    [else]
    「やっ……やめてっ……やめてくださいっ……！」[c]
    [endif]

That is the agreed 口径: both languages stay in the book, nothing is deleted.

What the scripts themselves declare, and what this probe collects:

    0  line   `;■イベント名：00-プロローグ`          the file's own event name
    4  line   `;0719-00□*start|プロローグ●QR`       scene banner: MMDD + scene no + label
    *start|プロローグ                               jump target
    `;★…` / `;■E12`                                 storyboard notes

So a scene = one `;MMDD-NN□*label|title` banner (the date is the leading four
digits), and the file is the chapter the game itself splits the story into
(`00-プロローグ`, `01-サクラ`, … `08-ゼロ`).

Writes `data/engine_trials/struct_sd.json` with the inventory; nothing else.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_kirikiri_ks as K  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
GAME = Path(r"F:\Galgame\_extract\095-Seven Days\Seven Days")
OUT = DATA / "engine_trials" / "struct_sd.json"

# `;0719-00□*start|プロローグ●QR`  (also `;0719-01□*…`)
SCENE = re.compile(r"^;\s*(\d{4})-(\d{2})\s*[□■◆]\s*(\*[^|｜\s]*)(?:[|｜](.*?))?\s*(?:[●○]QR)?\s*$")
EVENT = re.compile(r"^;\s*■イベント名[：:]\s*(.+?)\s*$")


def story_scripts() -> dict[str, str]:
    """Exactly the files `engine_kirikiri_ks.main()` would read, in its order."""
    merged = K.collect_scripts(GAME)
    story = {
        n: v for n, v in merged.items() if "scenario" in n.lower() and "macro" not in n.lower()
    }
    if not story:
        raise SystemExit("没有找到 scenario/*.ks")
    return {n: story[n][0] for n in sorted(story)}


def markers(text: str) -> dict:
    """Per-file metadata: event name, scene banners, jump targets, line count."""
    ev = ""
    scenes: list[dict] = []
    labels: list[str] = []
    for line in text.splitlines():
        raw = line.rstrip("\r")
        if not ev:
            m = EVENT.match(raw.strip())
            if m:
                ev = m.group(1)
        s = raw.strip()
        if not s:
            continue
        m2 = SCENE.match(s)
        if m2:
            scenes.append(
                {
                    "date": m2.group(1),
                    "idx": m2.group(2),
                    "label": m2.group(3),
                    "title": (m2.group(4) or "").strip(),
                }
            )
            continue
        if s.startswith("*"):
            labels.append(s)
    return {"event": ev, "scenes": scenes, "labels": labels}


def main() -> int:
    if not GAME.exists():
        raise SystemExit(f"未找到游戏目录 {GAME}")

    scripts = story_scripts()
    orig_flat = json.loads((DATA / "nitro_records" / "095-Seven Days.json").read_text(encoding="utf-8"))
    body = [r for r in orig_flat["records"] if r.get("text")]
    body_c = sum(len(r["text"]) for r in body)
    print(f"平铺原书：{len(orig_flat['records'])} 条，其中正文 {len(body)} 段 / {body_c} 字")
    print(f"剧本文件：{len(scripts)} 个（engine_kirikiri_ks.main() 的 merged→story→sorted 口径）")

    # --- 逐文件切平铺本 -----------------------------------------------------
    slices: dict[str, list[dict]] = {}
    pos = 0
    rows = []
    for name in sorted(scripts):
        recs = K.parse_ks(scripts[name])
        recs = [r for r in recs if r["text"]]
        if not recs:
            rows.append({"path": name, "n": 0, "chars": 0, **markers(scripts[name])})
            continue
        chunk = body[pos : pos + len(recs)]
        if [r["text"] for r in chunk] != [r["text"] for r in recs]:
            raise SystemExit(f"{name}: 平铺本第 {pos} 段起与重新解析不一致")
        slices[name] = chunk
        pos += len(recs)
        meta = markers(scripts[name])
        rows.append(
            {
                "path": name,
                "n": len(recs),
                "chars": sum(len(r["text"]) for r in recs),
                **meta,
            }
        )
    if pos != len(body):
        raise SystemExit(f"逐文件切分覆盖 {pos} / {len(body)} 段")

    replay = [r for name in sorted(slices) for r in slices[name]]
    if [r["text"] for r in replay] != [r["text"] for r in body]:
        raise SystemExit("按路径顺序拼回与原书不一致")

    print(f"\n{'文件':<34}{'段':>7}{'字':>9}  事件名 / 场景帧")
    print("-" * 100)
    for r in rows:
        sc = " ".join(f"{s['date']}-{s['idx']}" for s in r["scenes"])
        print(f"{r['path'][:33]:<34}{r['n']:>7}{r['chars']:>9}  {r['event'][:22]:<24}{sc}")

    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    langs = sum(1 for r in body if r["text"].isascii())
    print(f"\n英日并列抽样：全 ASCII 正文 {langs} 段 / {len(body)} 段 = {langs / len(body):.1%}")
    print(f"→ {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
