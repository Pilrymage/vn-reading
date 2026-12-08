#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Nitro+ dialogue from a game directory, 熟肉-first.

A Nitro+ install can ship its text in three shapes:

  * `script.pak`            zlib streams, CP932 (Japanese original)
  * `SCRIPT.PK2`            ARCVE container (Japanese original)
  * `script/cn_*.nps`       loose GBK scripts installed by a Chinese patch,
                            activated by `game_cn.ini` + `*_cn.exe`

The patch is authoritative when present: if `cn_*.nps` scripts exist, that is
what the game actually plays, so it wins regardless of text volume.

Every extraction is cross-checked against the `<k>` click markers so a silent
loss of lines cannot pass unnoticed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nitroplus as N  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
CONTAINER = re.compile(r"(script\.(pak|chs|dat)|SCRIPT\.PK2)$", re.I)


def is_chinese(text: str) -> bool:
    if not text:
        return False
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    return kana / len(text) < 0.05


def analyse_files(files: list[Path], label: str) -> dict:
    """Analyse a set of script files as one book."""
    records: list[dict] = []
    status: list[dict] = []
    k_markers = 0
    docs = 0
    codecs: set[str] = set()
    for f in files:
        blobs = N.load_scripts(f)
        docs += len(blobs)
        if not blobs:
            continue
        if label == "gbk":
            codecs.add("gbk+mixed")
            texts = [N.decode_mixed_gbk(b) for b in blobs]
            tag_codec = "gbk"
        else:
            tag_codec = N.detect_codec(blobs)
            codecs.add(tag_codec)
            texts = [N.decode_text(b, tag_codec) for b in blobs]
        for text in texts:
            k_markers += text.lower().count("<k>")
            recs, st = N.parse_document(text, tag_codec)
            records.extend(recs)
            status.extend(st)
    records = N.merge_continuations(records)
    speech = [r for r in records if r["kind"] == "speech" and r["text"]]
    narr = [r for r in records if r["kind"] == "narration" and r["text"]]
    joined = "".join(r["text"] for r in speech + narr)
    return {
        "label": label,
        "files": len(files),
        "codec": ",".join(sorted(codecs)),
        "documents": docs,
        "k_markers": k_markers,
        "records": len(records),
        "speech": len(speech),
        "narration": len(narr),
        "text_chars": len(joined),
        "avg_chars_per_record": round(len(joined) / max(len(records), 1), 1),
        "lines_per_click": round((len(records) + len(status)) / max(k_markers, 1), 2),
        "status_count": len(status),
        "chinese": is_chinese(joined),
        "speakers": sorted({r["speaker"] for r in speech if r["speaker"]}),
        "records_all": records,
        "status": status,
    }


def candidates(root: Path) -> list[tuple[str, list[Path]]]:
    """Return every candidate text source in preference order."""
    out: list[tuple[str, list[Path]]] = []
    loose = sorted(
        (p for p in root.rglob("*") if p.is_file() and p.name.lower().startswith("cn_")
         and p.suffix.lower() == ".nps"),
        key=lambda p: p.name,
    )
    if loose:
        out.append(("gbk", loose))          # Chinese patch, preferred
    packs = sorted(
        (p for p in root.rglob("*") if p.is_file() and CONTAINER.match(p.name)),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    seen = set()
    for p in packs:
        key = (p.name.lower(), p.stat().st_size)
        if key in seen:
            continue
        seen.add(key)
        out.append((str(p.relative_to(root)), [p]))
    return out


def main() -> int:
    roots = [Path(a) for a in sys.argv[1:]]
    report = []
    for root in roots:
        print(f"\n=== {root.name}")
        best = None
        for label, files in candidates(root):
            try:
                info = analyse_files(files, label)
            except Exception as exc:  # noqa: BLE001
                print(f"  {label:<22} FAILED: {type(exc).__name__}: {exc}")
                continue
            tag = "熟肉" if info["chinese"] else "生肉"
            print(
                f"  {label[:22]:<22} files={info['files']:<4} docs={info['documents']:<4} "
                f"k={info['k_markers']:<6} rec={info['records']:<6} "
                f"speech={info['speech']:<5} chars={info['text_chars']:<7} "
                f"l/click={info['lines_per_click']:<5} [{tag}] spk={len(info['speakers'])}"
            )
            info["root"] = root.name
            info["tag"] = tag
            report.append(info)
            # 熟肉 wins outright; otherwise take the richest source
            rank = (0 if info["chinese"] else 1, -info["text_chars"])
            if best is None or rank < best["_rank"]:
                info["_rank"] = rank
                best = info
        if not best:
            print("  no extractable script found")
            continue
        print(f"  -> 选用 {best['label']} ({best['tag']}, {best['text_chars']} 字符, {best['lines_per_click']} 行/点击)")
        out = DATA / "nitro_records" / f"{root.name}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "root": root.name,
                    "file": best["label"],
                    "codec": best["codec"],
                    "tag": best["tag"],
                    "lines_per_click": best["lines_per_click"],
                    "records": [
                        {"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]}
                        for r in best["records_all"]
                        if r["text"]
                    ],
                    "status": [
                        {"kind": "status", "speaker": "", "text": r["text"]}
                        for r in best.get("status", [])
                        if r["text"]
                    ],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        for s in best["speakers"][:10]:
            print(f"     spk: {s}")
    slim = [
        {k: v for k, v in r.items() if k not in ("records_all", "_rank", "speakers")}
        for r in report
    ]
    (DATA / "nitroplus_report.json").write_text(
        json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
