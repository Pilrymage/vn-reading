#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Strict, auditable matcher between a sheet row and a shinnku file name.

Tiers (best first):
  equal    the cleaned file name IS the game title
  prefix   the cleaned file name starts with the game title
  dominant the title covers at least half of the cleaned name
Weak substring hits (e.g. "moon" inside "Blue Moon Wicca") are rejected.

A hit is additionally flagged as a *variant* when the leftover text names a
sequel, fandisc, compilation or different edition, so the reviewer sees
"this is the right series but not the base game" instead of a silent guess.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

JUNK = re.compile(
    r"\.(txt|md|url)$|缺少|未放流|発売中止|README|修正パッチ|アップデート|"
    r"サウンドトラック|サントラ|OST|壁紙|\.apk$|ドラマCD|ボイスドラマ|"
    r"特典ディスク|特典のみ",
    re.I,
)
PREFIX = re.compile(r"^(?:\s*\[[^\]]*\])+\s*")
EXTS = re.compile(r"\.(rar|7z|zip|iso|mdf|bin|cue|exe|apk|txt|md|img|cdi)$", re.I)
NOISE = re.compile(
    r"[\(（][^\)）]*(?:iso|mds|mdf|bin|cue|files|rr\d|jpg|img|ccd|sub|steam版|パッケージ版|"
    r"初回限定版|DL版|体験版|同梱)[^\)）]*[\)）]",
    re.I,
)
VARIANT = re.compile(
    r"(?:外伝|fandisc|fan disc|curtain call|resona forma|reflection blue|"
    r"anthology|anniversary|remaster|cartagran|side stories|新章|後編|前編|"
    r"episode\s*\d|ep\.?\s*\d|\bif\b|complete box)",
    re.I,
)


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", html.unescape(text or ""))


def norm(text: str) -> str:
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+", "", nfkc(text).lower())


def words(text: str) -> str:
    """Lowercased text with punctuation collapsed to single spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+", " ", nfkc(text).lower())).strip()


def contains_latin(haystack_words: str, needle: str) -> bool:
    """True when a latin needle occurs as a whole token run in the haystack."""
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", haystack_words))


def is_cjk(key: str) -> bool:
    return bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", key))


def clean_filename(name: str) -> str:
    base = EXTS.sub("", nfkc(name)).strip()
    base = PREFIX.sub("", base)
    base = NOISE.sub(" ", base)
    return re.sub(r"\s+", " ", base).strip(" -_~")


def title_keys(rec: dict) -> list[tuple[str, str]]:
    vn = rec.get("vndb") or {}
    detail = rec.get("detail") or {}
    keys: list[tuple[str, str]] = []
    sources = [
        (detail.get("alttitle"), "ja"),
        (vn.get("alttitle"), "ja"),
        (rec.get("ja"), "ja"),
        (detail.get("title"), "en"),
        (vn.get("title"), "en"),
        (rec.get("en"), "en"),
    ]
    for alias in (detail.get("aliases") or []):
        sources.append((alias, "alias"))
    # explicit hints win: a simplified-Chinese release name can never be
    # derived from the Japanese or romaji title
    for hint in rec.get("keys") or []:
        sources.append((hint, "hint"))
    for raw, kind in sources:
        if not raw:
            continue
        for part in [raw] + re.split(r"[~\-–—:：]", raw):
            part = part.strip(" .")
            k = norm(part)
            # CJK titles can legitimately be two characters (祝姫, 月姫, I/O)
            minimum = 2 if is_cjk(k) else 4
            if len(k) >= minimum:
                keys.append((k, kind))
    seen, uniq = set(), []
    for k, kind in keys:
        if k not in seen:
            seen.add(k)
            uniq.append((k, kind))
    uniq.sort(key=lambda kk: -len(kk[0]))
    return uniq


TIER_SCORE = {"equal": 100, "prefix": 70, "dominant": 40, "weak": 10, "none": 0}


def evaluate(rec: dict, hit: dict) -> dict:
    name = clean_filename(hit["filename"])
    hkey = norm(name)
    hwords = words(name)
    hpath = norm(hit["relpath"])
    best_tier, best_key, best_kind = "none", "", ""
    for key, kind in title_keys(rec):
        cjk = is_cjk(key)
        present = key in hkey
        equal = hkey == key
        starts = hkey.startswith(key)
        ratio = len(key) / max(len(hkey), 1)
        if equal:
            tier = "equal"
        elif present and (starts or ratio >= (0.25 if cjk else 0.4)):
            # a 2-char CJK title alone is too ambiguous to promote by substring
            tier = "prefix" if starts else ("dominant" if len(key) >= 4 else "weak")
        elif key in hpath and len(key) >= 6 and len(key) / max(len(hpath), 1) >= 0.6:
            tier = "dominant"
        else:
            continue
        if TIER_SCORE[tier] > TIER_SCORE[best_tier] or (
            TIER_SCORE[tier] == TIER_SCORE[best_tier] and len(key) > len(best_key)
        ):
            best_tier, best_key, best_kind = tier, key, kind
    leftover = hkey.replace(best_key, "", 1) if best_key else hkey
    variant = bool(VARIANT.search(leftover)) or bool(VARIANT.search(name)) and best_tier != "equal"
    return {
        "tier": best_tier,
        "key": best_key,
        "kind": best_kind,
        "cleaned": name,
        "variant": variant and best_tier != "equal",
        "junk": bool(JUNK.search(hit["filename"])),
        "bytes": hit.get("bytes"),
        "size": hit.get("size"),
        "tag": hit.get("tag"),
        "href": hit["href"],
        "filename": hit["filename"],
        "relpath": hit["relpath"],
        "download": hit.get("download"),
    }


TIER_RANK = {"equal": 0, "prefix": 1, "dominant": 2, "weak": 3, "none": 4}

# rows that need a specific volume, so the generic title matcher is not enough
MUST = {
    52001: ["第二夜"],
    45001: ["ep01", "ep.01", "ep 1", "economica01", "economica 01", "第一部"],
    45002: ["ep02", "ep.02", "ep 2", "economica02", "economica ep 2", "第二部"],
    45003: ["ep03", "ep.03", "ep 3", "economica03", "economica ep 3", "第三部"],
}
EXCLUDE = {98001: ("3rd", "2nd", "10th", "zero", "sumire", "himeko"), 102001: ("fantasy 2", "fantasy 3", "fantasy 4", "外伝2", "外伝 2", "if")}


def volume_filter(rec: dict, graded: list[dict]) -> list[dict]:
    """Keep only the volume this synthetic row asked for."""
    row = rec["row"]
    must = MUST.get(row)
    if must is None:
        single = (rec.get("must") or "").lower()
        must = [single] if single else None
    drops = EXCLUDE.get(row, ())
    single_drop = (rec.get("exclude") or "").lower()
    if single_drop:
        drops = drops + (single_drop,)
    out = []
    for g in graded:
        hay = (g["filename"] + " " + g["relpath"]).lower()
        hay_norm = norm(hay)
        if must and not any(
            m.lower() in hay or norm(m) in hay_norm for m in must
        ):
            continue
        if drops and any(d in hay for d in drops):
            continue
        out.append(g)
    return out


def rank(g: dict) -> tuple:
    return (
        TIER_RANK[g["tier"]],
        g["variant"],
        g["junk"],
        -len(g["key"]),
        -(g["bytes"] or 0),
    )


def main() -> int:
    hits = json.loads((DATA / "shinnku_hits.json").read_text(encoding="utf-8"))
    # titles come from the vetted resolution, never from the earlier bulk guess
    resolved = {
        r["row"]: r for r in json.loads((DATA / "vndb_resolved.json").read_text(encoding="utf-8"))
    }
    details = json.loads((DATA / "vndb_details.json").read_text(encoding="utf-8"))
    row_keys = json.loads((DATA / "row_keys.json").read_text(encoding="utf-8"))
    for rec in hits:
        rec["keys"] = row_keys.get(str(rec["row"]))
        if rec["row"] in resolved:
            rec["en"] = resolved[rec["row"]]["en"]
            rec["ja"] = resolved[rec["row"]]["ja"]
            rec["vndb"] = resolved[rec["row"]]["vndb"]
            vid = (rec["vndb"] or {}).get("id")
            rec["detail"] = details.get(vid) if vid else None
    out = []
    for rec in hits:
        graded = [evaluate(rec, h) for h in rec["hits"]]
        graded = [g for g in graded if g["tier"] != "none"]
        graded = volume_filter(rec, graded)
        graded.sort(key=rank)
        seen, dedup = set(), []
        for g in graded:
            if g["href"] in seen:
                continue
            seen.add(g["href"])
            dedup.append(g)
        out.append(
            {
                "row": rec["row"],
                "en": rec["en"],
                "ja": rec["ja"],
                "vndb": rec["vndb"],
                "matches": dedup[:10],
            }
        )
        clean = [g for g in dedup if not g["junk"] and not g["variant"] and g["tier"] != "weak"]
        weak_only = [g for g in dedup if g["tier"] == "weak"]
        status = "OK  " if clean else ("VAR " if dedup else "MISS")
        head = (clean or dedup)
        label = head[0]["cleaned"][:54] if head else "-"
        print(f"{status} row{rec['row']:>3} {rec['en'][:24]:<24} n={len(dedup):<3} {label}", flush=True)
    (DATA / "shinnku_graded.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = [o for o in out if any(not m["junk"] and not m["variant"] and m["tier"] != "weak" for m in o["matches"])]
    var = [o for o in out if o["matches"] and o not in ok]
    miss = [o for o in out if not o["matches"]]
    print(f"\nclean={len(ok)} variant_only={len(var)} miss={len(miss)}")
    for o in var:
        print(f"  VAR  row{o['row']:>3} {o['en']!r} -> {o['matches'][0]['cleaned'][:60]}")
    for o in miss:
        print(f"  MISS row{o['row']:>3} {o['en']!r} / {o['ja']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
