#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract dialogue from KiriKiri `.xp3` archives.

`krkrxp3` reads the index with a 54-scheme decryption registry, so archives whose
index looked encrypted (Steam builds, KiriKiriZ indirect index) open normally.

Scripts are `.ks`, plain CP932 text. Dialogue appears as:

    name\r          a speaker line on its own, followed by
    text\r          the line that speaker says
    [tag ...]        engine command, ignored
    ; comment        ignored

`[p]` marks a page break and `[r]` a click-wait; `` ` `` quotes a literal `[`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

TAG = re.compile(r"\[[^\]]{0,200}\]")
COMMENT = re.compile(r"^\s*;")
LABEL = re.compile(r"^\s*\*")
# engine macros that are not prose
MACRO = re.compile(r"^\s*\[(macro|endmacro|if|else|endif|eval|emb|call|jump|goto)\b", re.I)


def decode(raw: bytes) -> str:
    """Pick the encoding from the bytes, not by trial.

    A Chinese/Taiwanese patch often re-saves `.ks` as UTF-16LE while the
    original is CP932, and cp932 decodes almost any byte string, so trying it
    first yields mojibake with nulls. UTF-16LE leaves a zero in every high byte,
    which is a reliable tell.
    """
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    sample = raw[:4000]
    if sample:
        zeros = sample.count(0)
        # ~half of a UTF-16LE ASCII/CJK stream's bytes are zero
        if zeros > len(sample) * 0.25:
            return raw.decode("utf-16-le", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    return raw.decode("cp932", "replace")


def parse_ks(text: str) -> list[dict]:
    """Split a `.ks` script into narration / speech / choice records."""
    out: list[dict] = []
    speaker = ""
    for line in text.splitlines():
        raw = line.rstrip("\r")
        stripped = raw.strip()
        if not stripped or COMMENT.match(raw) or LABEL.match(raw) or MACRO.match(raw):
            continue
        # TJS directives and macro bodies are code, not prose
        if stripped.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            # engine command; [p] is the only one that carries meaning for us
            if "[p]" in stripped.lower():
                out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            continue
        # a name line is a short token with no sentence punctuation
        body = TAG.sub("", raw).replace("`[", "[").strip()
        if not body:
            continue
        is_name = (
            len(body) <= 12
            and not re.search(r"[。、！？…．，,.]", body)
            and not body.startswith(("「", "『", "（", "("))
            and "　" not in body
        )
        if is_name and not speaker:
            speaker = body
            continue
        if body.startswith(("「", "『")):
            out.append({"kind": "speech", "speaker": speaker, "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})
        speaker = ""
    return [r for r in out if r["kind"] == "pagebreak" or r["text"]]


SCENE_NUM = re.compile(r"sc(\d+)-(\d+)\.ks$")


def scene_key(name: str) -> tuple[str, int] | None:
    """`sc01-801.ks` -> ("sc01", 801); the hundreds digit selects the language.

    WEE ships one file per language for the same scene: 0xx Japanese,
    4xx English, 8xx Chinese. Reading all three triples the book, so the caller
    keeps one language.
    """
    m = SCENE_NUM.search(name.replace("\\", "/"))
    if not m:
        return None
    return m.group(1), int(m.group(2))


def lang_score(text: str) -> float:
    """0 = translated Chinese, 1 = raw Japanese; used to prefer a patch."""
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    if han == 0:
        return 1.0 if kana else 0.5
    return kana / han


def collect_from_dir(root: Path) -> dict[str, tuple[str, float]]:
    """Scripts already unpacked to disk by `xp3brute unpack`."""
    best: dict[str, tuple[str, float]] = {}
    for p in root.rglob("*.ks"):
        try:
            text = decode(p.read_bytes())
        except Exception:  # noqa: BLE001
            continue
        best[str(p.relative_to(root)).replace("\\", "/")] = (text, lang_score(text))
    return best


def collect_scripts(root: Path) -> dict[str, tuple[str, float]]:
    """Every `.ks` in every archive, keeping the most-translated copy per path.

    A Chinese patch usually ships only the files it changed, so the base archive
    still holds Japanese originals for the rest. Merging by path gives one script
    per scene, Chinese where available.
    """
    import krkrxp3

    best: dict[str, tuple[str, float]] = {}
    for arc_path in sorted(root.rglob("*.xp3"), key=lambda p: -p.stat().st_size):
        try:
            arc = krkrxp3.XP3(arc_path, silent=True)
            files = list(arc)
        except Exception:  # noqa: BLE001
            # an unreadable variant (e.g. KiriKiriZ `enc` chunk) is skipped, not fatal
            continue
        for f in files:
            name = f.file_path
            if not name.lower().endswith(".ks"):
                continue
            try:
                text = decode(f.read())
            except Exception:  # noqa: BLE001
                continue
            score = lang_score(text)
            prev = best.get(name)
            if prev is None or score < prev[1]:
                best[name] = (text, score)
    return best


def extract_archive(arc_path: Path) -> tuple[list[dict], dict]:
    import krkrxp3

    arc = krkrxp3.XP3(arc_path)
    entries = {f.file_path: f for f in arc}
    scripts = sorted(n for n in entries if n.lower().endswith(".ks"))
    # scenario/ holds the story; the rest is menus and config
    story = [n for n in scripts if "/scenario" in n.lower().replace("\\", "/")]
    if not story:
        story = [n for n in scripts if "scenario" in n.lower()]
    if not story:
        story = scripts
    recs: list[dict] = []
    for name in story:
        recs.extend(parse_ks(decode(entries[name].read())))
    return recs, {"entries": len(entries), "ks": len(scripts), "used": len(story)}


def main() -> int:
    roots = sys.argv[1:]
    for arg in roots:
        root = Path(arg)
        merged = collect_from_dir(root) or collect_scripts(root)
        story = {
            n: v
            for n, v in merged.items()
            if "scenario" in n.lower() and "macro" not in n.lower()
        }
        if not story:
            story = {n: v for n, v in merged.items() if "macro" not in n.lower()}
        # One file per language per scene: 0xx Japanese, 4xx English, 8xx
        # Chinese. Keeping all three would triple the book.
        by_scene: dict[tuple[str, int], list[tuple[int, str, tuple[str, float]]]] = {}
        plain: list[str] = []
        for n, v in story.items():
            key = scene_key(n)
            if key is None:
                plain.append(n)
                continue
            batch, idx = key
            by_scene.setdefault((batch, idx % 100), []).append((idx // 100, n, v))
        chosen: dict[str, tuple[str, float]] = {}
        for versions in by_scene.values():
            # prefer Chinese (8), then Japanese (0), then whatever exists
            versions.sort(key=lambda x: 0 if x[0] == 8 else (1 if x[0] == 0 else 2))
            lang, name, val = versions[0]
            chosen[name] = val
        for n in plain:
            chosen[n] = story[n]
        story = chosen
        best: list[dict] = []
        for name in sorted(story):
            best.extend(parse_ks(story[name][0]))
        zh = sum(1 for v in story.values() if v[1] < 0.25)
        best_info = {"ks": len(merged), "used": len(story), "zh": zh}
        best_name = "merged"
        if not best:
            print(f"  {root.name}: 无文本")
            continue
        chars = sum(len(r["text"]) for r in best)
        out = DATA / "nitro_records" / f"{root.name}.json"
        out.write_text(
            __import__("json").dumps(
                {
                    "root": root.name,
                    "file": f"kirikiri:{best_name}",
                    "tag": "生肉",
                    "codec": "cp932",
                    "records": [
                        {"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]}
                        for r in best
                        if r["text"]
                    ],
                    "status": [],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"  {root.name:<34} {len(best):>6} 段 {chars:>8} 字  <- {best_name} {best_info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
