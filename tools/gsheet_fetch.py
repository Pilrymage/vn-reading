#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fetch a Google Sheets export using the local Chrome profile's Google cookies.

No gcloud/oauth is involved: we decrypt the Chrome cookie store with the
per-user DPAPI key and replay the request. Read-only.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import sys
import tempfile

import requests
import win32crypt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CHROME = os.path.join(os.environ["LOCALAPPDATA"], "Google", "Chrome", "User Data")
PROFILE = os.environ.get("CHROME_PROFILE", "Default")


def _aes_key() -> bytes:
    with open(os.path.join(CHROME, "Local State"), "r", encoding="utf-8") as fh:
        state = json.load(fh)
    enc = base64.b64decode(state["os_crypt"]["encrypted_key"])
    assert enc[:5] == b"DPAPI", enc[:5]
    return win32crypt.CryptUnprotectData(enc[5:], None, None, None, 0)[1]


def _decrypt(blob: bytes, key: bytes) -> str:
    if blob[:3] in (b"v10", b"v11", b"v20"):
        nonce, ct = blob[3:15], blob[15:]
        return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8", "replace")
    return blob.decode("utf-8", "replace")


def google_cookies(hostfilter: str = "google") -> list[tuple[str, str, str, str]]:
    src = os.path.join(CHROME, PROFILE, "Network", "Cookies")
    tmpdir = tempfile.mkdtemp(prefix="ck")
    dst = os.path.join(tmpdir, "Cookies")
    shutil.copy2(src, dst)
    key = _aes_key()
    con = sqlite3.connect(dst)
    out = []
    for host, name, path, enc, expires in con.execute(
        "select host_key, name, path, encrypted_value, expires_utc from cookies"
    ):
        if hostfilter not in host:
            continue
        try:
            value = _decrypt(enc, key)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] cannot decrypt {host} {name}: {exc}", file=sys.stderr)
            continue
        if not value:
            continue
        try:
            value.encode("latin-1")
        except UnicodeEncodeError:
            print(f"[warn] skip non-ascii cookie {host} {name}", file=sys.stderr)
            continue
        if any(ord(c) < 0x20 for c in value):
            print(f"[warn] skip control-char cookie {host} {name}", file=sys.stderr)
            continue
        out.append((host, name, value, path))
    con.close()
    shutil.rmtree(tmpdir, ignore_errors=True)
    return out


def session_for(hostfilter: str = "google") -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
    )
    for host, name, value, path in google_cookies(hostfilter):
        s.cookies.set(name, value, domain=host, path=path or "/")
    return s


def main() -> int:
    sid = sys.argv[1]
    fmt = sys.argv[2] if len(sys.argv) > 2 else "xlsx"
    gid = sys.argv[3] if len(sys.argv) > 3 else None
    out = sys.argv[4] if len(sys.argv) > 4 else f"sheet.{fmt}"
    s = session_for()
    url = f"https://docs.google.com/spreadsheets/d/{sid}/export?format={fmt}"
    if gid:
        url += f"&gid={gid}"
    r = s.get(url, timeout=120, allow_redirects=True)
    print(f"status={r.status_code} len={len(r.content)} ctype={r.headers.get('content-type')}")
    print(f"final_url={r.url[:120]}")
    with open(out, "wb") as fh:
        fh.write(r.content)
    print(f"saved={out}")
    return 0 if r.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
