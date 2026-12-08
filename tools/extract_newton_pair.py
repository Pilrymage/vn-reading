#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Pair CSTL translation blobs with their CatScene originals (103-Newton).

The two families are stored in the same KIF but at different index ranges, and
the CatScene range contains empty placeholders, so index-to-index pairing fails
(CSTL#499 has text, CatScene#1 is 53 bytes of nothing).  Sequential merge on
content works: a CSTL message is the CSTL-side join of one or more CatScene
`0x20` records, and the scene number is recoverable from the voice tags
(`A_ali_003_015` -> scene 003, character `ali`).
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402
from extract_newton import cstl_header, walk_records, clean  # noqa: E402

PCM = re.compile(r"^([A-F])_([a-z]{3})_([0-9iv]{3})_")
CHAR = {"ali": "爱丽丝", "lav": "拉维", "har": "春", "com": "共通"}


def norm(s: str) -> str:
    return re.sub(r"[\s\\n\x1f\u3000]", "", s)


def main() -> None:
    p = E.GAME / "scene.int"
    _raw, ents = E.read_kif(p)
    dec, fk, _s = E.decrypt_table(p, ents)
    scenes, cstls = [], []
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            b = E.decrypt_data(fh.read(e["len"]), fk)
            if b[:8] == b"CatScene":
                body = E.split_cst(b)
                lines = E.parse_cst(body) if body else []
                msgs = [c.decode("cp932", "replace") for t, c in lines if t == 0x20]
                nums = []
                for t, c in lines:
                    if t != 0x30:
                        continue
                    s = c.decode("cp932", "replace")
                    if not s.startswith("pcm "):
                        continue
                    m = PCM.match(s[4:])
                    if m:
                        nums.append(m.groups())
                num = ""
                codes = collections.Counter()
                for _slot, code, n in nums:
                    codes[code] += 1
                    if not num or (len(n) == 3 and n.isdigit()):
                        num = n
                scenes.append({"i": e["i"], "msgs": msgs,
                               "joined": norm("".join(msgs)),
                               "num": num, "chars": dict(codes)})
            elif b[:4] == b"CSTL":
                pos, _tags = cstl_header(b)
                recs, _end, exact = walk_records(b, pos + 1)
                grp = [recs[i:i + 4] for i in range(0, len(recs) - 3, 4)]
                jp = [x[3].decode("utf-8", "replace") for x in grp]
                cstls.append({"i": e["i"], "jp": jp, "exact": exact,
                              "recs": len(recs), "nmsg": b[pos]})

    print(f"scenes={len(scenes)} (with text: "
          f"{sum(1 for s in scenes if s['msgs'])})  cstl={len(cstls)}")
    print("scene numbers:", collections.Counter(
        s["num"] for s in scenes if s["msgs"]).most_common(12))

    # global index: message text -> scene position (long lines are unique)
    idx = {}
    for si, s in enumerate(scenes):
        for m in s["msgs"]:
            n = norm(m)
            if len(n) >= 8:
                idx.setdefault(n, si)
    j = 0
    hits = miss = 0
    miss_rows = []
    for c in cstls:
        votes = collections.Counter()
        for m in c["jp"][:12]:
            n = norm(m)
            if len(n) >= 8 and n in idx:
                votes[idx[n]] += 1
        if votes:
            c["pos"] = votes.most_common(1)[0][0]
            c["scene"] = scenes[c["pos"]]
            hits += 1
        else:
            c["pos"] = None
            c["scene"] = None
            miss += 1
            if len(miss_rows) < 6:
                miss_rows.append((c["i"], norm(c["jp"][0])[:26] if c["jp"] else ""))
    print(f"pairing hits={hits}/{len(cstls)}  misses={miss}")
    for r in miss_rows:
        print("   miss", r)
    paired = [c for c in cstls if c["scene"]]
    print("\nscene numbers of paired blobs:",
          collections.Counter(c["scene"]["num"] for c in paired).most_common(15))
    chars = collections.Counter()
    for c in paired:
        for k, v in c["scene"]["chars"].items():
            chars[k] += v
    print("voice chars:", chars.most_common())
    # coverage: CSTL jp chars vs scene jp chars
    cj = sum(len(norm(m)) for c in cstls for m in c["jp"])
    sj = sum(len(s["joined"]) for s in scenes)
    print(f"jp chars: cstl={cj:,}  scene={sj:,}  ratio={cj/max(sj,1):.3f}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
