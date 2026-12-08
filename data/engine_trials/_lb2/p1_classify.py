#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 1: classify every TOC block of 078 SEEN.TXT by failure mode.

For each non-zero TOC entry we record:
  hdr     : +0x20 / +0x24 / +0x28 and whether src_off+src_len == len(block)
  kind    : raw (src_len==dlen) / nls (src_len!=dlen) / badhdr (_scenario_body None)
  body    : the payload as the current parser would take it (no xor / xor2)
  score   : prose_score(plain) / prose_score(xor2)
  res     : text-carrying or not

Read-only.  Emits a JSON + a compact console table.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, decompress, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
OUT = Path(__file__).resolve().parent / "p1_classify.json"


def prose_score(raws: list[bytes]) -> float:
    if not raws:
        return -1e9
    s = b"".join(raws).decode("cp932", "replace")
    n = max(len(s), 1)
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    bad = s.count("\ufffd")
    return (hira * 3 + han - half * 5 - bad * 10) / n


def main() -> int:
    data = SEEN.read_bytes()
    keys = SECOND_XOR["LBEX"]
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        blk = data[offs:offs + ln]
        src_off = struct.unpack_from("<i", blk, 0x20)[0] if len(blk) >= 0x2C else -1
        dlen = struct.unpack_from("<i", blk, 0x24)[0] if len(blk) >= 0x2C else -1
        src_len = struct.unpack_from("<i", blk, 0x28)[0] if len(blk) >= 0x2C else -1
        kidoku = struct.unpack_from("<i", blk, 0x08)[0] if len(blk) >= 0x2C else -1
        kidlen = struct.unpack_from("<i", blk, 0x0C)[0] if len(blk) >= 0x2C else -1
        row = {
            "idx": idx, "toc_off": offs, "toc_len": ln,
            "src_off": src_off, "dlen": dlen, "src_len": src_len,
            "kidoku": kidoku, "kidlen": kidlen,
            "tail_exact": (src_off + src_len == ln),
        }
        got = _scenario_body(blk)
        row["body"] = got is not None
        if got is None:
            row["kind"] = "badhdr"
            row["plain"] = row["xor2"] = -1e9
            row["nlines_plain"] = row["nlines_xor2"] = 0
            rows.append(row)
            continue
        body = got[0]
        row["kind"] = "raw" if src_len == dlen else "nls"
        row["blen"] = len(body)
        p_raw = ScenarioParser(body).parse()
        x_raw = ScenarioParser(_apply_xor2(body, keys)).parse()
        row["plain"] = round(prose_score(p_raw), 4)
        row["xor2"] = round(prose_score(x_raw), 4)
        row["nlines_plain"] = len(p_raw)
        row["nlines_xor2"] = len(x_raw)
        rows.append(row)

    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    import collections
    kinds = collections.Counter(r["kind"] for r in rows)
    print(f"blocks={len(rows)}  kinds={dict(kinds)}")
    tail = collections.Counter(r.get("tail_exact") for r in rows)
    print(f"src_off+src_len==block_len: {dict(tail)}")
    ok_plain = [r for r in rows if r["body"] and r["plain"] > 1.0]
    ok_xor = [r for r in rows if r["body"] and r["xor2"] > 1.0]
    print(f"prose_score>1.0: plain={len(ok_plain)} xor2={len(ok_xor)}")
    both = [r for r in rows if r in ok_plain and r in ok_xor]
    print(f"  both readable: {len(both)}")
    fails = [r for r in rows if not (r["body"] and (r["plain"] > 1.0 or r["xor2"] > 1.0))]
    print(f"still failing: {len(fails)}")
    print("\nidx  kind   blen  dlen  src_len  plain  xor2  nlines")
    for r in fails[:40]:
        print(f"{r['idx']:5d} {r['kind']:6s} {r.get('blen', 0):6d} {r['dlen']:6d} "
              f"{r['src_len']:7d} {r['plain']:+.3f} {r['xor2']:+.3f} "
              f"{r['nlines_plain']}/{r['nlines_xor2']}")
    # delta distribution for failing blocks
    print("\nfailing idx list:", [r["idx"] for r in fails][:60], "...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
