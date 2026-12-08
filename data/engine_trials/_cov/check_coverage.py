#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Gate on the coverage audit: fail when a book lost chapters silently.

`ci_text.py` / `validate_epub.py` / `audit_chinese.py` all assume the extraction
is complete and only check encoding and structure.  063-Kikokugai shipped 25%
of its text that way, and 078-Little Busters still ships 37% of its scenes.

This reads `data/engine_trials/coverage.json` (produced by
`_cov/mk_coverage.py`) and exits non-zero when any book is below the threshold
without a verified reason.  `granularity` (index unit != text unit, verified by
hand), `derived` (same source as another book) and `n/a` (no countable index)
are not failures.

    python data/engine_trials/_cov/check_coverage.py            # gate
    python data/engine_trials/_cov/check_coverage.py --all      # show everything

Promote to `tools/audit_coverage.py` when a round wants it in CI; it is kept
here so this round touches no shared file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

COVERAGE = Path(__file__).resolve().parents[1] / "coverage.json"
THRESHOLD = 0.8
PASS_STATUS = {"ok", "granularity", "derived", "n/a"}


def main() -> int:
    d = json.loads(COVERAGE.read_text(encoding="utf-8"))
    show_all = "--all" in sys.argv
    bad = []
    for r in d["rows"]:
        cov = r.get("coverage")
        status = r.get("status")
        flag = status not in PASS_STATUS and (cov is None or cov < THRESHOLD)
        if flag or show_all:
            mark = "✗" if flag else " "
            cov_s = f"{cov:.3f}" if cov is not None else "  —  "
            print(f"{mark} {r['book'][:42]:<44} {cov_s}  {status:<12} {r['authority']['label'][:40]}")
        if flag:
            bad.append(r["book"])
    print()
    print(f"{len(d['rows'])} 部抽查 / {d['books_with_coverage']} 部有覆盖率 / 违规 {len(bad)} 部")
    if bad:
        print("违规：" + "、".join(bad))
        print("→ 要么补抽，要么在 coverage.json 里把 status 改成 granularity/ok 并写明证据。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
