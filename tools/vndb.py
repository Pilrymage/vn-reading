#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Small resilient client for the VNDB HTTP API (vndb.org/kana)."""
from __future__ import annotations

import os
import sys
import time

import requests

API = "https://api.vndb.org/kana/vn"
HEADERS = {"User-Agent": "vn-reading/0.1 (galgame text extraction research)"}

_PROXY = os.environ.get("VN_PROXY", "http://127.0.0.1:7897")
_ROUTES = [None, {"http": _PROXY, "https": _PROXY}] if _PROXY else [None]

VNFIELDS = (
    "id,title,alttitle,aliases,released,rating,votecount,"
    "developers.name,platforms,length,length_minutes,image.url,tags.name"
)


def vn_search(term: str, fields: str = VNFIELDS, results: int = 10, **extra) -> list[dict]:
    body = {"filters": ["search", "=", term], "fields": fields, "results": results}
    body.update(extra)
    return _post(body)


def vn_by_id(vid: str, fields: str = VNFIELDS) -> dict | None:
    res = _post({"filters": ["id", "=", vid], "fields": fields, "results": 1})
    return res[0] if res else None


def _post(body: dict) -> list[dict]:
    last = ""
    for attempt in range(6):
        proxies = _ROUTES[attempt % len(_ROUTES)]
        try:
            r = requests.post(API, json=body, headers=HEADERS, timeout=45, proxies=proxies)
            if r.status_code == 200:
                return r.json().get("results", [])
            if r.status_code == 429:
                time.sleep(3 + attempt * 3)
                continue
            last = f"http {r.status_code}: {r.text[:160]}"
        except requests.RequestException as exc:
            last = f"{type(exc).__name__}: {str(exc)[:120]}"
        time.sleep(1.5 + attempt)
    print(f"[warn] vndb failed after retries: {last}", file=sys.stderr)
    return []
