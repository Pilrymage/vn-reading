#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""078-Little Busters! EX Simplified Chinese extraction via `dwing` (`seen_sc.bin`).

Reuses `build_lb_tree`'s 12-part route graph and `ScenarioParser(..., keep_arg_prose=True)`
so every prose-carrying scene (all 149 non-empty scenes in `SEEN.TXT`) preserves the
exact tree structure while translating each line through `seen_sc.bin`
(`lbex_sc.dll` format: `sha256_le` + `AES-128-CFB`, GBK -> UTF-8).
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_lb_graph as G  # noqa: E402
import build_lb_tree as LBT  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402
from engine_dwing import DwingDict  # noqa: E402
from engine_reallive import ScenarioParser, decode_with  # noqa: E402
from extract_reallive import SPEAKER, clean  # noqa: E402

BIN_PATH = Path(r"F:\Galgame\_extract_zh\078-Little Busters\Little Busters! EX\seen_sc.bin")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TREE_PATH = DATA_DIR / "nitro_records" / "078-Little Busters-tree.json"


def _unquote(s: str) -> str:
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        return s[1:-1]
    return s


def build_zh_per_scene() -> tuple[dict[int, list[dict]], Counter]:
    dwing = DwingDict(BIN_PATH)
    bodies = LBT.scene_bodies()

    stats = Counter()
    raw_per: dict[int, list[tuple[str, str | None]]] = {}
    plain_map: dict[str, str] = {}
    speaker_map: dict[str, str] = {}

    for idx in sorted(bodies):
        body = bodies[idx]
        raws = ScenarioParser(body, keep_arg_prose=True).parse()
        pos_b = 0
        items: list[tuple[str, str | None]] = []
        for raw in raws:
            i = body.find(raw, pos_b)
            tail = body[i + len(raw) : i + len(raw) + 32] if i != -1 else b"\x00" * 32
            if i != -1:
                pos_b = i + len(raw)

            t_orig = _unquote(decode_with(raw, "cp932"))
            t_clean = clean(t_orig.strip())
            if not t_clean:
                continue

            # Preserve trailing/leading spaces (e.g. \u3000) during dwing lookup
            zh, mode = dwing.try_decrypt_with_tail(t_orig.encode("gbk", "replace"), tail, encoding="gbk")
            if zh is None and t_orig.strip() != t_orig:
                zh, mode = dwing.try_decrypt_with_tail(t_orig.strip().encode("gbk", "replace"), tail, encoding="gbk")
                if zh is not None:
                    mode = f"{mode}_strip"

            stats[f"dwing_{mode}"] += 1
            if zh is not None:
                zh_clean = zh.strip()
                if zh_clean:
                    plain_map.setdefault(t_clean, zh_clean)
                    m_jp = SPEAKER.match(t_clean)
                    m_zh = SPEAKER.match(zh_clean)
                    if m_jp and m_zh:
                        speaker_map.setdefault(m_jp.group(1), m_zh.group(1))
            items.append((t_clean, zh))
        raw_per[idx] = items

    per_zh: dict[int, list[dict]] = {}
    for idx, items in raw_per.items():
        recs: list[dict] = []
        for t_clean, zh in items:
            if zh is not None:
                t = zh.strip()
            elif t_clean in plain_map:
                t = plain_map[t_clean]
                stats["fallback_plain"] += 1
            else:
                t = t_clean
                m_jp = SPEAKER.match(t)
                if m_jp and m_jp.group(1) in speaker_map:
                    t = f"【{speaker_map[m_jp.group(1)]}】{m_jp.group(2)}"
                    stats["fallback_speaker"] += 1
                else:
                    stats["kept_jp"] += 1
            if not t:
                continue
            m = SPEAKER.match(t)
            if m and m.group(2).strip():
                recs.append({"kind": "speech", "speaker": m.group(1), "text": m.group(2).strip()})
                stats["speech"] += 1
            else:
                text = t.replace("「", "").replace("」", "") if m else t
                if text.strip():
                    recs.append({"kind": "narration", "speaker": "", "text": text.strip()})
                    stats["narration"] += 1
        per_zh[idx] = recs

    return per_zh, stats


def main() -> int:
    old_cover = None
    if TREE_PATH.is_file():
        old_data = json.loads(TREE_PATH.read_text(encoding="utf-8"))
        old_cover = old_data.get("cover")

    per_zh, stats = build_zh_per_scene()
    nonempty = [i for i in sorted(per_zh) if per_zh[i]]
    missing = [i for i in nonempty if i not in LBT.SCENE_PART]
    if missing:
        raise SystemExit(f"unassigned scenes: {missing}")

    walkers = G.walk_all()
    meta = LBT.scene_meta(walkers, per_zh)
    recs_out, _ = LBT.build_records(per_zh, meta)
    clean_recs = [{k: v for k, v in r.items() if not k.startswith("_")} for r in recs_out]

    total_dwing = sum(v for k, v in stats.items() if k.startswith("dwing_"))
    hits = total_dwing - stats["dwing_miss"]
    text_recs = [r for r in clean_recs if r.get("kind") in TEXT_KINDS]
    total_chars = sum(len(r["text"]) for r in text_recs)
    print(f"scenes={len(nonempty)}, dwing_hits={hits}/{total_dwing} ({hits/max(total_dwing,1):.2%}), "
          f"fallback_plain={stats['fallback_plain']}, fallback_speaker={stats['fallback_speaker']}, kept_jp={stats['kept_jp']}")
    print(f"records={len(text_recs)}, chars={total_chars}")

    write_book(
        root="078-Little Busters-tree",
        records=clean_recs,
        file="SEEN.TXT + seen_sc.bin",
        codec="utf-8",
        engine="reallive+dwing",
        tag="熟肉",
        title="Little Busters! EX（树状合订）",
        cover=old_cover,
        note=(
            "RealLive SEEN.TXT 全 149 幕有正文脚本按 12 部路线树重排，"
            "并通过逆向 lbex_sc.dll 破解 dwing 外挂词库 seen_sc.bin（SHA-256 小端字序 + "
            "32B 下文上下文哈希 + AES-128-CFB128 GBK）还原为简体中文熟肉。"
        ),
    )
    print(f"-> {TREE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
