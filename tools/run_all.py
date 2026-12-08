#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Run the whole delivery pipeline in the only order that stays consistent.

Several steps read what an earlier step writes, and getting the order wrong
silently produces stale numbers — the status table counts EPUBs, so it has to run
*after* publishing, and the review list reads the freshly generated audit:

    status_table → publish → validate_epub → ci_text → audit_chinese
                 → make_review_list → make_delivery_note → status_table (refresh)

This runner exists so that "did you refresh everything?" is one command instead
of a checklist, and so the last status refresh (which now counts the EPUBs the
publish step just wrote) cannot be forgotten.

Usage: python run_all.py [--skip-publish]
Exit code is 0 only when every gate passes.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

STEPS: list[tuple[str, list[str], bool]] = [
    # (label, argv, gate?) — a gate step fails the run when it exits non-zero.
    ("刷新进度总表", ["status_table.py"], False),
    ("发布到库", ["publish.py"], True),
    ("EPUB 结构校验", ["validate_epub.py"], True),
    ("文本体检", ["ci_text.py"], True),
    ("中文审计", ["audit_chinese.py"], False),
    ("可信度（bigram）", ["audit_plausibility.py"], False),
    ("生成送检清单", ["make_review_list.py"], True),
    ("生成交付说明", ["make_delivery_note.py"], True),
    ("刷新进度总表（含新书）", ["status_table.py"], False),
]


def main() -> int:
    skip_publish = "--skip-publish" in sys.argv[1:]
    failed: list[str] = []
    for label, argv, gate in STEPS:
        if skip_publish and argv[0] == "publish.py":
            print(f"[skip] {label}")
            continue
        t0 = time.time()
        proc = subprocess.run([sys.executable, *argv], cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
        dt = time.time() - t0
        lines = [ln for ln in (proc.stdout or "").strip().splitlines() if ln.strip()]
        if not lines:
            lines = [ln for ln in (proc.stderr or "").strip().splitlines() if ln.strip()]
        summary = lines[-1] if lines else ""
        status = "ok" if proc.returncode == 0 else f"FAIL({proc.returncode})"
        print(f"[{status:>8}] {label:<24} {dt:6.1f}s  {summary[:80]}")
        if gate and proc.returncode != 0:
            failed.append(label)
            print((proc.stdout or "")[-2000:])
            print((proc.stderr or "")[-800:])
    print()
    if failed:
        print("门禁未通过：", "、".join(failed))
        return 1
    print("全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
