#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read a Google Sheet via the hermes stored OAuth credentials (authorized_user)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

HERMES = Path(os.environ["LOCALAPPDATA"]) / "hermes"
TOKEN = HERMES / "google_token.json"
CACHE = Path(__file__).resolve().parent.parent / "data" / "_token_cache.json"

PROXY = os.environ.get("VN_PROXY", "http://127.0.0.1:7897")
PROXIES = {"http": PROXY, "https": PROXY} if PROXY else {}


def request(method: str, url: str, **kw):
    """Try the local proxy first, fall back to a direct connection."""
    kw.setdefault("timeout", 60)
    try:
        r = requests.request(method, url, proxies=PROXIES, **kw)
        return r
    except requests.RequestException as exc:
        print(f"[warn] proxy path failed ({exc}); retrying direct", file=sys.stderr)
        return requests.request(method, url, **kw)


def access_token() -> str:
    cred = json.loads(TOKEN.read_text(encoding="utf-8"))
    if CACHE.exists():
        cached = json.loads(CACHE.read_text(encoding="utf-8"))
        if cached.get("refresh_token") == cred["refresh_token"]:
            r = request(
                "GET",
                "https://oauth2.googleapis.com/tokeninfo",
                params={"access_token": cached["token"]},
                timeout=30,
            )
            if r.status_code == 200:
                return cached["token"]
    r = request(
        "POST",
        cred["token_uri"],
        data={
            "client_id": cred["client_id"],
            "client_secret": cred["client_secret"],
            "refresh_token": cred["refresh_token"],
            "grant_type": "refresh_token",
        },
    )
    if r.status_code != 200:
        raise SystemExit(f"refresh failed {r.status_code}: {r.text[:400]}")
    tok = r.json()["access_token"]
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(
        json.dumps({"token": tok, "refresh_token": cred["refresh_token"]}), encoding="utf-8"
    )
    return tok


def api(path: str, **params) -> dict:
    headers = {"Authorization": f"Bearer {access_token()}"}
    r = request(
        "GET",
        f"https://sheets.googleapis.com/v4/{path}",
        headers=headers,
        params=params,
        timeout=120,
    )
    if r.status_code != 200:
        raise SystemExit(f"sheets api {path} -> {r.status_code}: {r.text[:500]}")
    return r.json()


def main() -> int:
    sid = sys.argv[1]
    meta = api(
        f"spreadsheets/{sid}",
        fields="properties.title,sheets.properties(title,sheetId,gridProperties)",
    )
    print("spreadsheet:", meta["properties"]["title"])
    for s in meta["sheets"]:
        p = s["properties"]
        g = p.get("gridProperties", {})
        print(
            f"  sheetId={p['sheetId']} rows={g.get('rowCount')} cols={g.get('columnCount')} "
            f"title={p['title']!r}"
        )
    out = Path(__file__).resolve().parent.parent / "data" / "sheet_meta.json"
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
