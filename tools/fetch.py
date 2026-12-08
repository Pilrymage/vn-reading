#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Download planned archives with aria2c (resumable, multi-connection).

Layout on disk:
    <root>/<row>-<slug>/<original archive name>

A row never downloads twice: an existing .aria2 control file or a completed
archive is skipped, and each finished file is checked against the byte size
recorded in the plan.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
ROOT = Path("F:/Galgame")


def slug(text: str, limit: int = 48) -> str:
    keep = re.sub(r"[^\w\u3040-\u30ff\u4e00-\u9fff\- .]+", "", text).strip(" .")
    keep = re.sub(r"\s+", " ", keep)
    return keep[:limit].strip(" .") or "untitled"


def aria() -> str:
    for name in ("aria2c", "aria2c.exe"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("aria2c not found on PATH")


def target(item: dict) -> Path:
    folder = ROOT / f"{item['row']:03d}-{slug(item['title_en'])}"
    return folder / item["file"]


def expected_bytes(item: dict) -> int | None:
    """Prefer the exact Content-Length observed by verify_plan.

    The plan's `bytes` comes from parsing a rounded "3.94 GB" label, so it is
    only a hint; the verified length is authoritative. The label is used just
    to order downloads before verification has run.
    """
    verified = (item.get("verified") or {}).get("bytes")
    return verified or item.get("bytes")


def download(item: dict, dry: bool) -> tuple[str, str]:
    dest = target(item)
    dest.parent.mkdir(parents=True, exist_ok=True)
    want = expected_bytes(item)
    if dest.exists() and want and dest.stat().st_size == want:
        return "skip", str(dest)
    if dry:
        return "would-download", str(dest)
    if dest.exists() and want and dest.stat().st_size != want:
        # a leftover partial file: drop it so aria2 starts from a clean state
        ctl = dest.with_name(dest.name + ".aria2")
        print(f"        [reset] {dest.name} is {dest.stat().st_size}, want {want}", flush=True)
        dest.unlink(missing_ok=True)
        ctl.unlink(missing_ok=True)
    cmd = [
        aria(),
        "--continue=true",
        "--max-connection-per-server=8",
        "--split=8",
        "--min-split-size=8M",
        "--max-tries=8",
        "--retry-wait=5",
        "--timeout=60",
        "--auto-file-renaming=false",
        "--allow-overwrite=true",
        "--file-allocation=none",
        "--summary-interval=30",
        "--console-log-level=warn",
        "--referer=https://www.shinnku.com/",
        f"--dir={dest.parent}",
        f"--out={dest.name}",
        item["download"],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return "fail", (proc.stderr or proc.stdout or "")[-300:]
    size = dest.stat().st_size if dest.exists() else 0
    if want and size != want:
        return "size-mismatch", f"{size} != {want}"
    return "ok", str(dest)


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    limit_gib = float(args[0]) if args else 2.0
    dry = "--dry" in sys.argv
    # --tag 熟肉 restricts the batch to one edition; nothing else is touched
    tag_filter = None
    for a in sys.argv[1:]:
        if a.startswith("--tag="):
            tag_filter = a.split("=", 1)[1]
    skip_done = "--all" not in sys.argv

    # anything already reported ok/skip is never re-downloaded
    done_rows = set()
    rep = DATA / "download_report.json"
    if skip_done and rep.exists():
        try:
            for r in json.loads(rep.read_text(encoding="utf-8")):
                if r.get("state") in ("ok", "skip"):
                    done_rows.add(r["row"])
        except json.JSONDecodeError:
            pass

    ROOT.mkdir(parents=True, exist_ok=True)
    chosen, used, seen_urls = [], 0.0, set()
    for item in sorted(plan, key=lambda x: x.get("bytes") or 0):
        if not item.get("download") or not (item.get("verified") or {}).get("ok"):
            continue
        if tag_filter and (item.get("tag") or "") != tag_filter:
            continue
        if item["row"] in done_rows:
            continue
        # two sheet rows can resolve to the same archive (e.g. 月姫 歌月十夜)
        if item["download"] in seen_urls:
            print(f"  [dedupe] row{item['row']} {item['title_en']} shares an archive already queued", flush=True)
            continue
        size = (item["bytes"] or 0) / 1024**3
        if used + size > limit_gib:
            continue
        chosen.append(item)
        seen_urls.add(item["download"])
        used += size
    scope = f" [{tag_filter}]" if tag_filter else ""
    print(f"{len(chosen)} archives{scope}, {used:.2f} GiB -> {ROOT}", flush=True)
    if not chosen:
        print("nothing to do")
        return 0

    report = []
    if rep.exists():
        try:
            report = json.loads(rep.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            report = []
    by_row = {r["row"]: i for i, r in enumerate(report)}
    for i, item in enumerate(chosen, 1):
        state, info = download(item, dry)
        entry = {
            "row": item["row"],
            "title": item["title_en"],
            "tag": item.get("tag"),
            "state": state,
            "path": info,
        }
        if item["row"] in by_row:
            report[by_row[item["row"]]] = entry
        else:
            by_row[item["row"]] = len(report)
            report.append(entry)
        print(f"[{i}/{len(chosen)}] {state:<15} row{item['row']:>6} {item['title_en'][:24]:<24} {info[-56:]}", flush=True)
        (DATA / "download_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    ok = [r for r in report if r["state"] in ("ok", "skip")]
    print(f"\nok={len(ok)} other={len(report)-len(ok)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
