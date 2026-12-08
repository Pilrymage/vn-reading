#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Survey the cached 11 Eyes CHS scenario files: what do the lines look like?"""
from __future__ import annotations

import collections
import os
import re
from pathlib import Path

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "11eyes"


def main() -> None:
    files = sorted(CACHE.glob("*"))
    print(f"{len(files)} cached files")
    kinds = collections.Counter()
    tag_names = collections.Counter()
    samples: dict[str, list[str]] = collections.defaultdict(list)
    for p in files:
        raw = p.read_bytes()
        text = None
        for enc in ("utf-16-le", "utf-8", "cp932"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            kinds["<undecodable>"] += 1
            continue
        for line in text.splitlines():
            s = line.strip().lstrip("\ufeff")
            if not s:
                kinds["blank"] += 1
            elif s.startswith(";//") or s.startswith("//"):
                kinds["comment"] += 1
            elif s.startswith("*"):
                kinds["label"] += 1
                if len(samples["label"]) < 6:
                    samples["label"].append(s)
            elif s.startswith("【") and s.endswith("】"):
                kinds["speaker"] += 1
                if len(samples["speaker"]) < 8:
                    samples["speaker"].append(s)
            elif s.startswith("「") or s.startswith("『"):
                kinds["quote"] += 1
                if len(samples["quote"]) < 8:
                    samples["quote"].append(s)
            elif s.startswith("["):
                kinds["tag"] += 1
                m = re.match(r"\[([^\]\s:：]+)", s)
                if m:
                    tag_names[m.group(1)] += 1
            else:
                kinds["plain"] += 1
                if len(samples["plain"]) < 8:
                    samples["plain"].append(s)
    for k, v in kinds.most_common():
        print(f"  {k:12} {v}")
    print("\ntop tags:")
    for t, c in tag_names.most_common(25):
        print(f"   {t:24} {c}")
    for k, v in samples.items():
        print(f"\n-- {k}")
        for s in v:
            print("   ", s[:100])


if __name__ == "__main__":
    main()
