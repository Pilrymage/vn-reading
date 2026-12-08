#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the Chinese book for 103-Newton And the Apple Tree (CatSystem2).

Why this works where earlier rounds were stuck
----------------------------------------------
`scene.int` is a *encrypted* KIF archive (entry 0 is `__key__.dat`), and past
rounds believed the entry table needed `V_CODE2` out of the exe (whose copy is a
stale decoy).  It does not: the Blowfish key for the `(offset, length)` table is
derived from `__key__.dat`'s own length field.

    filekey = MT19937CatSystem(seed = __key__.dat.length).rand()   -> 4 LE bytes
    (offset, length) = Blowfish(filekey).dec(offset + index, length)
    data            = Blowfish(filekey).dec_bytes(first len & ~7 bytes)

`MT19937CatSystem` is the original 1998 seeding (69069 LCG), not init_genrand;
Blowfish is GARbro's mirrored round order.  Validation: 833/833 entries decrypt
to plausible offsets, monotone ascending, all inside the file.

Layout of the archive
---------------------
    entries   1..498   `CatScene` -- Japanese cp932 script (zlib)
    entries 499..833   `CSTL`     -- the localisation overlay

`CSTL`:
    "CSTL" u32(0) u8 ntags (u8 len + tag){ntags} u8 nmsg
    nmsg * (name_cn, text_cn, name_jp, text_jp)   each `u8 length + UTF-8`
`nmsg` saturates at 255 for the big blobs, so the record walk is authoritative.
`0x1f` inside a message is CatSystem2's line break (the cp932 twin has `\\n`).

Coverage: the CSTL Japanese side holds 548,403 chars against 578,353 chars in
the CatScene originals => the patch translates ~95 % of the script.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "103-Newton And the Apple Tree"
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
JUNK = re.compile(r"\{\$[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*\$?|\\n")
PCM = re.compile(r"^([A-F])_([a-z]{3})_([0-9]{3})_")
CHARNAME = {"ali": "爱丽丝", "lav": "拉维", "har": "春", "com": "共通",
            "emy": "艾米", "yts": "四五"}


def clean(text: str) -> str:
    text = text.replace("\r", "")
    text = JUNK.sub("", text)
    text = CTRL.sub("", text)
    text = text.replace("\u3000", " ")
    return re.sub(r"[ \t]{2,}", " ", text).strip()


# CatSystem2 writes speaker slots as `name＠expression`; the expression is
# engine state, not part of the name.
KANA_NAME = {"エミー": "艾米", "アリス": "爱丽丝", "ラビ": "拉维", "ハル": "春",
             "エミリー": "艾米莉"}


def speaker_of(raw: str) -> str:
    name = clean(raw).split("＠")[0].split("@")[0].strip()
    return KANA_NAME.get(name, name)


def norm(text: str) -> str:
    return re.sub(r"[\s\\\x1f\u3000]", "", text)


def cstl_header(b: bytes) -> int:
    pos = 8
    ntags = b[pos]
    pos += 1
    for _ in range(ntags):
        pos += 1 + b[pos]
    return pos


def walk_records(buf: bytes, pos: int):
    out = []
    while pos < len(buf):
        n = buf[pos]
        pos += 1
        if pos + n > len(buf):
            return out, pos - 1, False
        out.append(buf[pos:pos + n])
        pos += n
    return out, pos, True


def plausible_name(raw: bytes) -> bool:
    """A speaker slot is empty or a short CJK/latin name -- never a quote."""
    if not raw:
        return True
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if len(s) > 10:
        return False
    return not s.startswith(("「", "『", "（", "("))


def parse_cstl(b: bytes) -> tuple[list[tuple[str, str, str]], dict]:
    """-> ([(name_cn, cn, jp)], stats).

    The `nmsg` byte saturates at 0xFF for big blobs and the exact header width
    then varies by one byte, so the record stream start is auto-detected: pick
    the offset whose walk ends exactly and whose 4-record groups look like
    (name, cn, name_jp, jp).  Desynced blobs keep their valid prefix.
    """
    pos = cstl_header(b)
    declared = b[pos]
    best = None
    for skip in (1, 2, 3):
        start = pos + skip
        if start >= len(b):
            continue
        recs, endpos, exact = walk_records(b, start)
        groups = [recs[i:i + 4] for i in range(0, len(recs) - 3, 4)]
        if not groups:
            continue
        named = sum(1 for g in groups if plausible_name(g[0]))
        utf8 = 0
        for g in groups:
            try:
                [x.decode("utf-8") for x in g]
                utf8 += 1
            except UnicodeDecodeError:
                pass
        key = (exact and len(recs) % 4 == 0, named / len(groups),
               utf8 / len(groups), len(groups))
        if best is None or key > best[0]:
            best = (key, start, recs, endpos, exact, groups)
    if best is None:
        return [], {"declared": declared, "recs": 0, "exact": False,
                    "spare": len(b), "bad_utf8": 0, "len": len(b)}
    _key, _start, recs, endpos, exact, groups = best
    msgs = []
    bad = 0
    for g in groups:
        try:
            name, cn, _name_jp, jp = (x.decode("utf-8") for x in g)
        except UnicodeDecodeError:
            bad += 1
            continue
        msgs.append((name, cn, jp))
    return msgs, {"declared": declared, "recs": len(recs), "exact": exact,
                  "spare": len(b) - endpos, "bad_utf8": bad,
                  "len": len(b)}


def load(path: Path):
    _raw, ents = E.read_kif(path)
    dec, filekey, seed = E.decrypt_table(path, ents)
    scenes, cstls = [], []
    with path.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            blob = E.decrypt_data(fh.read(e["len"]), filekey)
            if blob[:8] == b"CatScene":
                body = E.split_cst(blob)
                lines = E.parse_cst(body) if body else []
                jp = [c.decode("cp932", "replace") for t, c in lines if t == 0x20]
                nums, codes = [], collections.Counter()
                for t, c in lines:
                    if t != 0x30:
                        continue
                    s = c.decode("cp932", "replace")
                    if not s.startswith("pcm "):
                        continue
                    m = PCM.match(s[4:])
                    if m:
                        nums.append(m.group(3))
                        codes[m.group(2)] += 1
                scenes.append({
                    "i": e["i"], "jp": jp,
                    "joined": norm("".join(jp)),
                    "num": collections.Counter(nums).most_common(1)[0][0] if nums else "",
                    "char": codes.most_common(1)[0][0] if codes else "",
                })
            elif blob[:4] == b"CSTL":
                cstls.append((e, blob))
    return dec, filekey, seed, scenes, cstls


def main() -> None:
    path = E.GAME / "scene.int"
    dec, filekey, seed, scenes, cstls = load(path)
    print(f"{path.name}: {len(dec)-1} entries  seed={seed:#010x} "
          f"filekey={filekey.hex()}")
    print(f"  CatScene={len(scenes)} (with text "
          f"{sum(1 for s in scenes if s['jp'])})  CSTL={len(cstls)}")

    # --- parse every CSTL blob
    parsed = []
    stats = collections.Counter()
    for e, blob in cstls:
        msgs, st = parse_cstl(blob)
        stats["blobs"] += 1
        stats["exact" if st["exact"] else "desync"] += 1
        stats["desync_spare"] += st["spare"] if not st["exact"] else 0
        stats["declared"] += st["declared"]
        stats["messages"] += len(msgs)
        stats["bad_utf8"] += st["bad_utf8"]
        parsed.append({"i": e["i"], "msgs": msgs, "st": st})

    # --- pair CSTL -> CatScene by message content, to borrow the scene number
    idx = {}
    for si, s in enumerate(scenes):
        for m in s["jp"]:
            n = norm(m)
            if len(n) >= 8:
                idx.setdefault(n, si)
    for c in parsed:
        votes = collections.Counter()
        for _n, _cn, jp in c["msgs"][:40]:
            n = norm(jp)
            if len(n) >= 8 and n in idx:
                votes[idx[n]] += 1
        top = votes.most_common(2)
        s = scenes[top[0][0]] if top and top[0][1] >= 2 else None
        c["num"] = s["num"] if s else ""
        c["char"] = s["char"] if s else ""
    paired = sum(1 for c in parsed if c["num"])
    print(f"  paired to a CatScene: {paired}/{len(parsed)}")

    # --- chapters: scene numbers restart at each new block
    blocks: list[dict] = []
    for c in parsed:
        num = c["num"]
        start_new = not blocks
        if not start_new and num:
            prev = blocks[-1]["nums"][-1]
            if prev and int(num) < int(prev) - 2:
                start_new = True
        if start_new:
            blocks.append({"nums": [], "items": []})
        blocks[-1]["items"].append(c)
        if num:
            blocks[-1]["nums"].append(num)
    print(f"  chapter blocks: {len(blocks)}  sizes="
          f"{[len(b['items']) for b in blocks]}")

    # a single 179-blob block would dwarf the ToC: cap blocks at 30 blobs
    flat: list[dict] = []
    for blk in blocks:
        items = blk["items"]
        for k in range(0, len(items), 30):
            flat.append({"items": items[k:k + 30],
                         "nums": blk["nums"][:1] + blk["nums"][-1:]})
    blocks = flat
    print(f"  final blocks: {len(blocks)} sizes={[len(b['items']) for b in blocks]}")

    # --- build records
    records: list[dict] = []
    votes = collections.Counter()
    kept = dropped = 0
    for n, blk in enumerate(blocks, 1):
        span = f"{blk['nums'][0]}–{blk['nums'][-1]}" if blk["nums"] else "—"
        chars = collections.Counter()
        for c in blk["items"]:
            if c["char"]:
                chars[CHARNAME.get(c["char"], c["char"])] += 1
        lead = chars.most_common(1)[0][0] if chars else ""
        title = f"第 {n} 章 · 场景 {span}" + (f" · {lead}线" if lead and lead != "共通" else "")
        records.append({"kind": "part", "speaker": "", "text": title})
        for c in blk["items"]:
            for name, cn, _jp in c["msgs"]:
                text = clean(cn)
                if not text:
                    dropped += 1
                    continue
                speaker = speaker_of(name)
                votes["cjk" if CJK.search(text) else
                      "kana" if KANA.search(text) else "other"] += 1
                kept += 1
                records.append({
                    "kind": "speech" if speaker else "narration",
                    "speaker": speaker,
                    "text": text,
                })
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
    print(f"  CSTL stats: {dict(stats)}")
    print(f"  kept={kept} empty-dropped={dropped}  lang-vote={dict(votes)}")
    body = [r for r in records if r["kind"] not in ("part", "pagebreak")]
    print(f"  records={len(records)} body={len(body)} "
          f"chars={sum(len(r['text']) for r in body)}")
    print(f"  blocks={len(blocks)} parts={sum(1 for r in records if r['kind']=='part')}")

    note = (
        "scene.int 加密 KIF 全解：密钥来自 __key__.dat 的 length 字段经 "
        "MT19937(69069 版) 得到 filekey，再用 Blowfish 解条目表，无需 exe 的 V_CODE。"
        "833 条目 = 498 个 CatScene(cp932 日文原稿) + 335 个 CSTL(汉化层，每条消息含 cn/jp 双语)，"
        "取 cn/UTF-8。CSTL 日文侧 54.8 万字 vs 原稿 57.8 万字 ≈ 95% 覆盖。"
        "章节按 pcm 语音标签里的场景号重置切分（无显式章节名）。"
    )
    write_book(root=ROOT, records=records, file="scene.int", codec="utf-8",
               engine="catsystem2", note=note)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
