#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""014-YU-NO Simplified Chinese extraction via `dwing` (`mes_chs.bin`).

Reuses `extract_yuno.text_runs` / record splitting and `build_yuno_tree.build_tree`
so the route structure (7 parts, 242 sections, 904 scripts) stays identical to
the Japanese tree edition, while translating each extracted run through
`mes_chs.bin` (`AI5CHS.DLL` format: `sha256_le` + `AES-128-CFB`, UTF-8).
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_yuno_tree as YTREE  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402
from engine_ai5 import Ai5Arc  # noqa: E402
from engine_dwing import DwingDict  # noqa: E402
from extract_yuno import (  # noqa: E402
    CJK,
    KANA,
    SPEAKER_HEAD,
    SPEAKER_TAIL,
    clean,
    part_of,
    text_runs,
)

VMES_PATH = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO\vMES.ARC")
MES_ORIG_PATH = Path(r"F:\Galgame\_extract_zh\014-YU-NO\YU-NO\MES.ARC")
BIN_PATH = Path(r"F:\Galgame\_extract_zh\014-YU-NO\YU-NO\mes_chs.bin")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TREE_PATH = DATA_DIR / "nitro_records" / "014-YU-NO-tree.json"

PART_TITLES_ZH = {
    "P1": "第一部　序章・第一世界（现代篇：美月・绘里子）",
    "P2": "第二部　亚由美线（C 世界）",
    "P3": "第三部　澪线（D 世界・洞窟）",
    "P4": "第四部　神奈线（E 世界）",
    "P5": "第五部　香织线（F 世界）",
    "P6": "第六部　世界跳跃・异世界篇（A／Z 世界・优诺）",
    "P7": "第七部　附录（特典・指令表・系统）",
}


def _translate_run(
    dwing: DwingDict,
    raw: bytes,
    off: int,
    s: str,
    raw_orig: bytes | None,
) -> tuple[str | None, str]:
    b_raw = s.encode("cp932")
    tail = raw[off + len(b_raw) : off + len(b_raw) + 32]
    zh, mode = dwing.try_decrypt_with_tail(s.encode("utf-8"), tail, encoding="utf-8")
    if zh is not None:
        return zh, mode

    # Try stripping leading/trailing ASCII whitespace (e.g. ' 【アイリア】...')
    stripped = s.strip(" ")
    if stripped != s:
        b_strip = stripped.encode("cp932")
        idx_s = raw.find(b_strip, off)
        tail_s = raw[idx_s + len(b_strip) : idx_s + len(b_strip) + 32] if idx_s != -1 else tail
        zh, mode = dwing.try_decrypt_with_tail(stripped.encode("utf-8"), tail_s, encoding="utf-8")
        if zh is not None:
            return zh, f"{mode}_strip"

    # Fallback to MES.ARC trailing bytecode bytes (some scripts differ slightly in vMES.ARC)
    if raw_orig is not None:
        idx = raw_orig.find(b_raw)
        while idx != -1:
            t2 = raw_orig[idx + len(b_raw) : idx + len(b_raw) + 32]
            zh, mode = dwing.try_decrypt_with_tail(s.encode("utf-8"), t2, encoding="utf-8")
            if zh is not None:
                return zh, f"{mode}_orig"
            idx = raw_orig.find(b_raw, idx + 1)

    return None, "miss"


def build_zh_by_script() -> tuple[dict[str, list[dict]], Counter]:
    dwing = DwingDict(BIN_PATH)
    arc = Ai5Arc(VMES_PATH)
    arc_orig = Ai5Arc(MES_ORIG_PATH) if MES_ORIG_PATH.is_file() else None
    orig_map = {e["name"].upper(): e for e in arc_orig.entries} if arc_orig else {}

    stats = Counter()
    raw_scripts: list[tuple[str, list[tuple[str, str | None, str]]]] = []
    speaker_map: dict[str, str] = {}
    plain_map: dict[str, str] = {}

    # Pass 1: decrypt every run via dwing and harvest speaker/plain maps
    for e in arc.entries:
        raw = arc.read(e)
        runs = text_runs(raw)
        if not runs:
            continue
        raw_orig = None
        orig_entry = orig_map.get(e["name"].upper())
        items: list[tuple[str, str | None, str]] = []
        for off, s in runs:
            t_jp = clean(s)
            if not t_jp:
                continue
            if orig_entry is not None and raw_orig is None:
                # Lazily decompress MES.ARC entry only if needed
                pass
            zh, mode = _translate_run(dwing, raw, off, s, None)
            if zh is None and orig_entry is not None:
                if raw_orig is None:
                    raw_orig = arc_orig.read(orig_entry)
                zh, mode = _translate_run(dwing, raw, off, s, raw_orig)
            stats[f"dwing_{mode}"] += 1
            if zh is not None:
                t_zh = clean(zh)
                if t_zh:
                    plain_map.setdefault(t_jp, t_zh)
                    mh_jp = SPEAKER_HEAD.match(t_jp)
                    mh_zh = SPEAKER_HEAD.match(t_zh)
                    if mh_jp and mh_zh:
                        speaker_map.setdefault(clean(mh_jp.group(1)), clean(mh_zh.group(1)))
                    mt_jp = SPEAKER_TAIL.match(t_jp)
                    mt_zh = SPEAKER_TAIL.match(t_zh)
                    if mt_jp and mt_zh:
                        speaker_map.setdefault(clean(mt_jp.group(1)), clean(mt_zh.group(1)))
                    if t_jp.startswith("【") and t_jp.endswith("】") and t_zh.startswith("【") and t_zh.endswith("】"):
                        speaker_map.setdefault(t_jp[1:-1].strip(), t_zh[1:-1].strip())
            items.append((t_jp, zh, mode))
        if items:
            raw_scripts.append((e["name"], items))

    # Pass 2: build per-script records using exact extract_yuno.build_records logic
    by_script: dict[str, list[dict]] = {}
    for script_name, items in raw_scripts:
        recs: list[dict] = []
        pending_speaker = ""
        for t_jp, zh, _ in items:
            if zh is not None:
                t = clean(zh)
            else:
                # Fallback via harvested maps (e.g. missed speaker-only tags or repeated lines)
                if t_jp in plain_map:
                    t = plain_map[t_jp]
                    stats["fallback_plain"] += 1
                elif t_jp.startswith("【") and t_jp.endswith("】") and t_jp[1:-1].strip() in speaker_map:
                    t = f"【{speaker_map[t_jp[1:-1].strip()]}】"
                    stats["fallback_speaker"] += 1
                else:
                    t = t_jp
                    stats["kept_jp"] += 1
            if not t:
                continue

            m = SPEAKER_HEAD.match(t)
            if m:
                recs.append({"kind": "speech", "speaker": clean(m.group(1)), "text": clean(m.group(2))})
                stats["speech"] += 1
                pending_speaker = ""
                continue
            m = SPEAKER_TAIL.match(t)
            if m:
                pending_speaker = clean(m.group(1))
                stats["speaker_only"] += 1
                continue
            if t.startswith("】"):
                body = t[1:].strip()
                if not body:
                    continue
                if pending_speaker:
                    recs.append({"kind": "speech", "speaker": pending_speaker, "text": body})
                    stats["speech_stitched"] += 1
                    pending_speaker = ""
                else:
                    recs.append({"kind": "narration", "speaker": "", "text": body})
                    stats["narration_orphan"] += 1
                continue
            kind = "narration"
            if t.startswith("《") and t.endswith("》"):
                kind = "narration"
            elif len(t) <= 12 and t.endswith("？") and CJK.search(t) is None and not KANA.search(t):
                kind = "text"
            recs.append({"kind": kind, "speaker": "", "text": t})
            stats["narration"] += 1
            pending_speaker = ""
        if recs:
            by_script[script_name] = recs

    return by_script, stats


def main() -> int:
    # Preserve existing cover if present
    old_cover = None
    if TREE_PATH.is_file():
        old_data = json.loads(TREE_PATH.read_text(encoding="utf-8"))
        old_cover = old_data.get("cover")

    by_script, stats = build_zh_by_script()
    # Keep build_yuno_tree's route structure; use Simplified Chinese part titles
    orig_part_titles = dict(YTREE.PART_TITLES)
    try:
        YTREE.PART_TITLES.update(PART_TITLES_ZH)
        new_recs, plan = YTREE.build_tree(by_script)
    finally:
        YTREE.PART_TITLES.update(orig_part_titles)

    total_dwing = sum(v for k, v in stats.items() if k.startswith("dwing_"))
    misses = stats["dwing_miss"]
    hits = total_dwing - misses
    text_recs = [r for r in new_recs if r.get("kind") in TEXT_KINDS]
    total_chars = sum(len(r["text"]) for r in text_recs)
    print(f"scripts={len(by_script)}, dwing_hits={hits}/{total_dwing} ({hits/max(total_dwing,1):.2%}), "
          f"fallback_plain={stats['fallback_plain']}, fallback_speaker={stats['fallback_speaker']}, kept_jp={stats['kept_jp']}")
    print(f"records={len(text_recs)}, chars={total_chars}, parts={sum(1 for r in new_recs if r['kind']=='part')}, "
          f"sections={sum(1 for r in new_recs if r['kind']=='section')}")

    write_book(
        root="014-YU-NO-tree",
        records=new_recs,
        file="YU-NO/vMES.ARC + mes_chs.bin",
        codec="utf-8",
        engine="ai5win+dwing",
        tag="熟肉",
        title="在世界尽头咏唱恋曲的少女YU-NO",
        cover=old_cover,
        note=(
            "AI5WIN vMES.ARC 全 904 脚本按「世界＋地点」树状重排，并通过逆向 AI5CHS.DLL "
            "破解 dwing 外挂词库 mes_chs.bin（SHA-256 小端字序 + 32B 下文上下文哈希 + "
            "AES-128-CFB128 UTF-8）还原为樱花飞舞的季节中文化小组 Ver0.97 简体中文版。"
        ),
    )
    print(f"-> {TREE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
