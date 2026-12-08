#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Search shinnku.com for every unfinished title and record structured hits.

Hits are cached on disk so re-runs never re-fetch. Each result records the
direct /files/... path, size, and whether it is 生肉 (raw Japanese) or 熟肉
(Chinese patched).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "data"
CACHE = DATA / "probe" / "shinnku"
CACHE.mkdir(parents=True, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
BASE = "https://www.shinnku.com"

CARD = re.compile(
    r'<a class="text-lg text-blue-600 hover:underline" href="(?P<href>[^"]+)">(?P<title>.*?)</a>'
    r'<p class="text-muted-foreground text-sm break-all">文件路径：<!-- -->(?P<path>.*?)</p>'
    r'.*?<span class="pr-2">(?P<tag>[^<]*)</span>(?P<size>[^<]*)</div>',
    re.S,
)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", html.unescape(text or "")).lower()
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+", " ", text).strip()


def fetch(query: str) -> str:
    key = hashlib.sha1(query.encode("utf-8")).hexdigest()[:16]
    path = CACHE / f"{key}.html"
    if path.exists():
        return path.read_text(encoding="utf-8")
    for attempt in range(4):
        try:
            r = requests.get(
                f"{BASE}/search",
                params={"q": query},
                headers={"User-Agent": UA},
                timeout=60,
            )
            if r.status_code == 200:
                path.write_text(r.text, encoding="utf-8")
                return r.text
            print(f"[warn] search {query!r} -> {r.status_code}", file=sys.stderr)
            time.sleep(2 + attempt * 2)
        except requests.RequestException as exc:
            print(f"[warn] search {query!r} net {exc}", file=sys.stderr)
            time.sleep(2 + attempt * 2)
    return ""


def parse(page: str) -> list[dict]:
    out = []
    for m in CARD.finditer(page):
        size = html.unescape(m.group("size")).strip()
        out.append(
            {
                "href": html.unescape(m.group("href")),
                "filename": html.unescape(re.sub(r"<[^>]+>", "", m.group("title"))).strip(),
                "relpath": html.unescape(m.group("path")).strip(),
                "tag": m.group("tag").strip(),
                "size": size,
                "bytes": size_to_bytes(size),
            }
        )
    return out


def size_to_bytes(text: str) -> int | None:
    m = re.match(r"([\d.]+)\s*(B|KB|MB|GB|TB)", text.strip(), re.I)
    if not m:
        return None
    mult = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[m.group(2).upper()]
    return int(float(m.group(1)) * mult)


STOP = {"series", "trilogy", "the", "of", "and", "to", "my", "a", "an", "first", "beat", "edition"}


def terms_for(rec: dict, vn: dict | None) -> list[str]:
    """Build search phrases ordered from most to least specific."""
    raw = [rec.get("en", ""), rec.get("ja", "")]
    if vn:
        raw += [vn.get("title") or "", vn.get("alttitle") or ""]
    out: list[str] = []
    for t in raw:
        t = re.sub(r"\((?:Elite & Dash)\)", "", t or "").strip(" .:+-")
        if not t:
            continue
        if t not in out:
            out.append(t)
        # also try a stripped version without trailing series words
        words = [w for w in re.split(r"\s+", t) if w.lower() not in STOP]
        if words and len(words) > 1:
            stripped = " ".join(words)
            if stripped not in out:
                out.append(stripped)
        main = re.split(r"[:~\-–—]", t)[0].strip(" ",)
        if main and len(main) > 3 and main not in out:
            out.append(main)
    return out[:4]


def main() -> int:
    matches = json.loads((DATA / "vndb_matches.json").read_text(encoding="utf-8"))
    decisions = {}
    dec_path = DATA / "vndb_decisions.json"
    if dec_path.exists():
        decisions = json.loads(dec_path.read_text(encoding="utf-8"))
    out = []
    for rec in matches:
        row = rec["row"]
        vn = rec["best"]
        if str(row) in decisions:
            vn = decisions[str(row)]
        terms = terms_for(rec, vn)
        seen: dict[str, dict] = {}
        for term in terms:
            page = fetch(term)
            if not page:
                continue
            for hit in parse(page):
                hit["query"] = term
                hit["sim"] = round(score(term, hit["filename"]), 3)
                prev = seen.get(hit["href"])
                if not prev or hit["sim"] > prev["sim"]:
                    seen[hit["href"]] = hit
            time.sleep(0.5)
        hits = sorted(seen.values(), key=lambda h: (-h["sim"], h["bytes"] or 0))
        out.append(
            {
                "row": row,
                "en": rec["en"],
                "ja": rec["ja"],
                "vndb": vn,
                "terms": terms,
                "hits": hits[:25],
            }
        )
        top = hits[0] if hits else None
        flag = "HIT " if top and top["sim"] >= 0.6 else ("weak" if hits else "MISS")
        print(
            f"{flag} row{row:>3} {rec['en'][:28]:<28} n={len(hits):<3} "
            f"{(top['filename'][:60] if top else '')}",
            flush=True,
        )
    (DATA / "shinnku_hits.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    miss = [o for o in out if not o["hits"]]
    print(f"\ntotal={len(out)} no_hit={len(miss)}")
    return 0


def score(term: str, filename: str) -> float:
    a, b = norm(term), norm(filename)
    if not a:
        return 0.0
    if a in b:
        return 0.95 if len(a) > 6 else 0.8
    return SequenceMatcher(None, a, b).ratio()


if __name__ == "__main__":
    raise SystemExit(main())
