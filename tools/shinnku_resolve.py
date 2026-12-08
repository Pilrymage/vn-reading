#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Resolve shinnku /files/... landing pages into real download URLs.

A landing page reports the file name, size and the actual mirror link
(https://zd.shinnku.top/file/... or similar). Only one small HTML page is
fetched per file, never the archive.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "data"
CACHE = DATA / "probe" / "landing"
CACHE.mkdir(parents=True, exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
BASE = "https://www.shinnku.com"

DL = re.compile(
    r'https://(?:[a-z0-9.\-]*shinnku\.top|[a-z0-9.\-]*galgamedownload\.[a-z]+)/[^\s"\'<>]+',
    re.I,
)
SIZE = re.compile(r">([\d.]+\s*(?:B|KB|MB|GB|TB))<")


def landing(href: str) -> dict:
    key = hashlib.sha1(href.encode("utf-8")).hexdigest()[:16]
    path = CACHE / f"{key}.html"
    if path.exists():
        text = path.read_text(encoding="utf-8")
    else:
        text = ""
        for attempt in range(4):
            try:
                r = requests.get(
                    BASE + href,
                    headers={"User-Agent": UA, "Referer": BASE + "/"},
                    timeout=60,
                )
                if r.status_code == 200:
                    text = r.text
                    path.write_text(text, encoding="utf-8")
                    break
                time.sleep(2 + attempt * 2)
            except requests.RequestException:
                time.sleep(2 + attempt * 2)
    if not text:
        return {"ok": False, "download": None, "error": "fetch failed"}
    dl = DL.search(text)
    size = SIZE.search(text)
    return {
        "ok": bool(dl),
        "download": dl.group(0) if dl else None,
        "landing_size": size.group(1).strip() if size else None,
    }


def main() -> int:
    hits_file = DATA / "shinnku_hits.json"
    if not hits_file.exists():
        print("run shinnku_search.py first", file=sys.stderr)
        return 1
    data = json.loads(hits_file.read_text(encoding="utf-8"))
    only_missing = "--all" not in sys.argv
    resolved = 0
    for rec in data:
        for hit in rec["hits"]:
            if only_missing and hit.get("download") is not None:
                continue
            got = landing(hit["href"])
            hit.update(got)
            resolved += 1
            if got["ok"]:
                print(f"  {hit['href'][:70]} -> {got['download'][:80]}", flush=True)
        hits_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"resolved {resolved} landing pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
