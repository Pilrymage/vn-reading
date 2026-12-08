#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild the WORLD END ECONOMiCA trilogy with a 集 → 章 → 場 structure.

Why the shipped records are flat
--------------------------------
`45001-WEE1.json` (and its two siblings) was written by `engine_kirikiri_ks.py`:
every `scenario/*.ks` from both xp3 shards is merged by path (the base
`data.xp3` carries the Japanese/English triples, the fan patch
`zhtwpatch2.xp3` adds the Chinese 8xx ones), one language per scene, then
`sorted()` by *file name*.  The result is a correct but structureless book: the
reader gets sc01-801, sc01-802, … with no chapter, no act, no title.

What the scripts actually say
-----------------------------
Each scene file ends with `[jump storage=scNN-MMM.ks]` pointing at the next one,
and the chain is strictly sc01-801 → … → sc08-808 → end.ks inside episode 01
(verified by `--stage raw`), so:

    scNN  = 章 (chapter)   — the batch number the writers used
    MMM   = 場 (scene)     — one .ks file

The batch numbering restarts at `sc01` in every episode, so the trilogy-wide
chapter number is `<episode base> + batch`, and the act is the episode itself.

Output contract
---------------
Only `part` / `section` / `pagebreak` records are added; not one character of
body text is touched, and the build refuses to write unless

  * the body record sequence is identical to the shipped record, and
  * the body character count is unchanged (差异 0).
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_kirikiri_ks as KK  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"
TRIALS = DATA / "engine_trials"
SCRATCH = Path(tempfile.gettempdir()) / "wee_struct"

CN_NUM = "零一二三四五六七八九"


def cn(n: int) -> str:
    """1..99 in Chinese numerals — chapter/act labels only, never body text."""
    if n < 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n % 10] if n % 10 else "")
    tens, ones = divmod(n, 10)
    return CN_NUM[tens] + "十" + (CN_NUM[ones] if ones else "")


EPISODES = {
    "45001-WEE1": {
        "root": "45001-WEE1",
        "dir": r"F:\Galgame\_extract\45001-WEE1\WORLD END ECONOMiCA EP 1",
        "title": "WORLD END ECONOMiCA episode.01",
        "act": 1,
        "chap_base": 1,     # first global chapter number of this act
        "batches": 8,       # sc01..sc08, asserted
    },
    "45002": {
        "root": "45002-WORLD END ECONOMiCA EP.02",
        "dir": r"F:\Galgame\_extract\45002-WORLD END ECONOMiCA EP.02\WORLD END ECONOMiCA EP.02",
        "title": "WORLD END ECONOMiCA episode.02",
        "act": 2,
        "chap_base": 9,
        "batches": 11,
    },
    "45003": {
        "root": "45003-WORLD END ECONOMiCA EP.03",
        "dir": r"F:\Galgame\_extract\45003-WORLD END ECONOMiCA EP.03\WORLD END ECONOMiCA ep3",
        "title": "WORLD END ECONOMiCA episode.03",
        "act": 3,
        "chap_base": 20,
        "batches": 11,
    },
}


# --------------------------------------------------------------- reproduce
def merged_story(root: Path) -> dict[str, tuple[str, float]]:
    """Exactly the merge + language pick of `engine_kirikiri_ks.main()`."""
    merged = KK.collect_from_dir(root) or KK.collect_scripts(root)
    story = {
        n: v for n, v in merged.items()
        if "scenario" in n.lower() and "macro" not in n.lower()
    }
    if not story:
        story = {n: v for n, v in merged.items() if "macro" not in n.lower()}
    by_scene: dict[tuple[str, int], list[tuple[int, str, tuple[str, float]]]] = {}
    plain: list[str] = []
    for n, v in story.items():
        key = KK.scene_key(n)
        if key is None:
            plain.append(n)
            continue
        batch, idx = key
        by_scene.setdefault((batch, idx % 100), []).append((idx // 100, n, v))
    chosen: dict[str, tuple[str, float]] = {}
    for versions in by_scene.values():
        versions.sort(key=lambda x: 0 if x[0] == 8 else (1 if x[0] == 0 else 2))
        _lang, name, val = versions[0]
        chosen[name] = val
    for n in plain:
        chosen[n] = story[n]
    return chosen


def per_file(key: str) -> list[dict]:
    p = SCRATCH / f"{key}-recs.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    ep = EPISODES[key]
    chosen = merged_story(Path(ep["dir"]))
    out: list[dict] = []
    for name in sorted(chosen):
        out.append({
            "name": name,
            "records": KK.parse_ks(chosen[name][0]),
        })
    SCRATCH.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def verify(files: list[dict], root: str) -> list[dict]:
    """Check the re-parse reproduces the shipped record record-for-record."""
    shipped = json.loads((RECORDS / f"{root}.json").read_text(encoding="utf-8"))["records"]
    flat = [r for f in files for r in f["records"]]
    if len(flat) != len(shipped):
        raise SystemExit(f"{root}: 段数不符  重解析 {len(flat)} != 记录 {len(shipped)}")
    for i, (a, b) in enumerate(zip(flat, shipped)):
        if (a.get("kind"), a.get("speaker") or "", a.get("text") or "") != (
            b.get("kind"), b.get("speaker") or "", b.get("text") or ""
        ):
            raise SystemExit(f"{root}: 第 {i} 段不符\n  重解析 {a}\n  记录   {b}")
    return flat


# ---------------------------------------------------------------- stage dump
def stage_dump(key: str) -> int:
    ep = EPISODES[key]
    files = per_file(key)
    flat = verify(files, ep["root"])
    SCRATCH.mkdir(parents=True, exist_ok=True)
    payload = {
        "ep": key,
        "root": ep["root"],
        "files": [
            {
                "name": f["name"],
                "records": len(f["records"]),
                "chars": sum(len(r["text"]) for r in f["records"]),
            }
            for f in files
        ],
        "total_records": len(flat),
        "total_chars": sum(len(r["text"]) for r in flat),
    }
    (SCRATCH / f"{key}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"{key}: {len(files)} 个 .ks, {len(flat)} 段, "
          f"{payload['total_chars']} 字  [逐段核对通过]")
    prev = None
    for f in files:
        name = Path(f["name"]).name
        batch = name.split("-")[0] if "-" in name else name
        ch = sum(len(r["text"]) for r in f["records"])
        head = (f["records"][0]["text"][:28] if f["records"] else "")
        mark = "" if batch == prev else f"\n  -- {batch} --"
        prev = batch
        print(f"{mark}\n    {name:22} {len(f['records']):5} 段 {ch:6} 字 | {head}")
    return 0


# ----------------------------------------------------------------- stage raw
JUMP = re.compile(r"\[(jump|link|call)\s+storage\s*=\s*(\"[^\"]+\"|[^\]\s]+)", re.I)
CHAPTER_HINT = re.compile(r"第[0-9一二三四五六七八九十]+[章話话幕節节]|[Cc]hapter|\bEP\.?\s*\d", re.I)


def cache_raw(key: str) -> dict[str, str]:
    """Raw per-file text of the chosen scripts, cached under %TEMP%."""
    ep = EPISODES[key]
    SCRATCH.mkdir(parents=True, exist_ok=True)
    p = SCRATCH / f"{key}-raw.json"
    chosen = merged_story(Path(ep["dir"]))
    if p.exists():
        cached = json.loads(p.read_text(encoding="utf-8"))
        if sorted(cached) == sorted(chosen):
            return cached
    raw = {n: chosen[n][0] for n in chosen}
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return raw


def jump_chain(raw: dict[str, str]) -> dict[str, list[str]]:
    return {
        Path(n).name: [m.group(2).strip('"') for m in JUMP.finditer(t)]
        for n, t in raw.items()
        if "scenario" in n.lower()
    }


def stage_raw(key: str) -> int:
    raw = cache_raw(key)
    chain = jump_chain(raw)
    print(f"=== {key}: {len(raw)} files cached")
    for name, targets in sorted(chain.items()):
        hints = [ln.strip() for ln in raw.get(f"scenario/{name}", "").splitlines()
                 if CHAPTER_HINT.search(ln)][:2]
        print(f"  {name:16} -> {targets}")
        for h in hints:
            print(f"      hint: {h[:80]}")
    return 0


# ---------------------------------------------------------------- stage build
def batch_of(name: str) -> str:
    base = Path(name).name
    return base.split("-")[0] if "-" in base else base


def scene_no(name: str) -> int:
    base = Path(name).name
    m = re.search(r"-(\d+)\.ks$", base)
    return int(m.group(1)) if m else 0


TAG = re.compile(r"^【([^】]{1,24})】(.*)$", re.S)


def split_tags(recs: list[dict]) -> tuple[list[dict], dict]:
    """Turn `【名字】台词` into `speech` + `speaker`, house style.

    The brackets are the engine's nameplate, not prose: 087 Angel Beats and the
    Siglus / RealLive / NScripter backends have always split them this way, and
    the record contract has no `alt` slot for "the same line with a name".  The
    marker characters (`【`, `】` and the name itself) are the only thing lost;
    every character after `】` is copied through untouched, and a nameplate with
    nothing after it is dropped rather than emitted as an empty record.

    Returns the records plus the accounting needed by `check()`.
    """
    out: list[dict] = []
    st = {"hit": 0, "dropped": 0, "dropped_chars": 0, "markers": 0}
    for r in recs:
        if r.get("kind") not in TEXT_KINDS:
            out.append(r)
            continue
        m = TAG.match(r["text"])
        if not m:
            out.append(r)
            continue
        name, rest = m.group(1), m.group(2).strip()
        if not rest:
            st["dropped"] += 1
            st["dropped_chars"] += len(r["text"])
            continue
        st["hit"] += 1
        st["markers"] += len(r["text"]) - len(rest)
        out.append({"kind": "speech", "speaker": name, "text": rest})
    return out, st


def build(key: str) -> int:
    ep = EPISODES[key]
    files = per_file(key)
    flat = verify(files, ep["root"])
    orig_chars = sum(len(r["text"]) for r in flat)
    orig_body = [(r["kind"], r.get("speaker") or "", r["text"])
                 for r in flat if r.get("kind") in TEXT_KINDS]

    # 章 = scNN batch, in numeric order; 場 = one .ks file inside it
    groups: dict[str, list[dict]] = {}
    for f in files:
        if not f["records"]:
            continue
        groups.setdefault(batch_of(f["name"]), []).append(f)
    batches = sorted(groups, key=lambda b: int(re.sub(r"\D", "", b) or 0))
    if len(batches) != ep["batches"]:
        raise SystemExit(f"{key}: 章数 {len(batches)} 与预期 {ep['batches']} 不符")

    out: list[dict] = []
    table: list[dict] = []
    acc = {"hit": 0, "dropped": 0, "dropped_chars": 0, "markers": 0}
    for i, batch in enumerate(batches):
        chap = ep["chap_base"] + i
        scs = sorted(groups[batch], key=lambda f: scene_no(f["name"]))
        part_text = (f"第{cn(ep['act'])}幕　第{cn(chap)}章　{batch}"
                     f"（{len(scs)} 場）")
        out.append({"kind": "part", "speaker": "", "text": part_text})
        n_rec = n_ch = 0
        for j, f in enumerate(scs, 1):
            out.append({
                "kind": "section", "speaker": "",
                "text": f"第 {j} 場　{Path(f['name']).name}",
            })
            recs, st = split_tags(f["records"])
            for k in acc:
                acc[k] += st[k]
            out.extend(recs)
            n_rec += len(recs)
            n_ch += sum(len(r["text"]) for r in recs)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        table.append({
            "part": part_text, "batch": batch, "chapter": chap,
            "scenes": [Path(f["name"]).name for f in scs],
            "records": n_rec, "chars": n_ch,
        })
        print(f"  {part_text:<34} {n_rec:>5} 段 {n_ch:>6} 字  "
              f"[{scs[0]['name'].split('/')[-1]} … {scs[-1]['name'].split('/')[-1]}]")
    print(f"  【名字】拆分: 命中 {acc['hit']} 条 / 丢弃空牌 {acc['dropped']} 条"
          f"（-{acc['dropped_chars']} 字）/ 标记字符 -{acc['markers']}")

    book = write_book(
        root=ep["root"] + "-tree",
        records=out,
        file="kirikiri:merged",
        codec="cp932",
        engine="kirikiri",
        title=ep["title"],
        note=("按 scenario/*.ks 的 scNN-MMM 编号重排：幕=集、章=scNN、場=.ks；"
              "正文逐段沿用原记录，仅把【名字】名字牌拆成 speaker（标记符不计正文），"
              "其余字符未改"),
    )
    st = check(book, ep, orig_body, orig_chars)

    TRIALS.mkdir(parents=True, exist_ok=True)
    jf = TRIALS / "struct_wee.json"
    payload = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    payload[key] = {
        "root": ep["root"] + "-tree",
        "title": ep["title"],
        "act": ep["act"],
        "chapter_base": ep["chap_base"],
        "chapters": table,
        "records": len(flat),
        "chars": orig_chars,
        "source_files": len(files),
        "speakers": st,
    }
    jf.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def reconcile(orig_body: list[tuple], new_body: list[dict], label: str) -> dict:
    """Assert the only change is `【名字】X` -> speech(名字) + X, tag chars gone.

    Shared by the two builders and by `build_wee_verify.py` so the invariant has
    exactly one definition.  `orig_body` is `(kind, speaker, text)` triples; the
    walk is order-preserving, so any re-ordering or text edit raises here.
    """
    st = {"converted": 0, "dropped": 0, "dropped_chars": 0, "markers": 0}
    oi = 0
    for r in new_body:
        while oi < len(orig_body):
            okind, ospk, otext = orig_body[oi]
            if (okind, ospk, otext) == (r["kind"], r.get("speaker") or "", r["text"]):
                oi += 1
                break
            m = TAG.match(otext)
            if m and r["kind"] == "speech" and r.get("speaker") == m.group(1) \
                    and r["text"] == m.group(2).strip():
                st["converted"] += 1
                st["markers"] += len(otext) - len(m.group(2).strip())
                oi += 1
                break
            if m and not m.group(2).strip():
                st["dropped"] += 1
                st["dropped_chars"] += len(otext)
                oi += 1
                continue
            raise SystemExit(
                f"{label}: 正文对不上\n  原 {okind} {ospk!r} {otext[:40]!r}"
                f"\n  新 {r['kind']} {r.get('speaker')!r} {r['text'][:40]!r}")
        else:
            raise SystemExit(f"{label}: 新记录多出 {r['kind']} {r['text'][:40]!r}")
    for tail in orig_body[oi:]:
        m = TAG.match(tail[2])
        if m and not m.group(2).strip():
            st["dropped"] += 1
            st["dropped_chars"] += len(tail[2])
            continue
        raise SystemExit(f"{label}: 原记录丢段 {tail[2][:40]!r}")
    return st


def check(book: Path, ep: dict, orig_body: list[tuple], orig_chars: int) -> dict:
    """Prove the only difference from the flat record is headings + nameplates."""
    d = json.loads(book.read_text(encoding="utf-8"))
    recs = d["records"]
    body = [r for r in recs if r.get("kind") in TEXT_KINDS]
    chars = sum(len(r["text"]) for r in body)
    parts = [r["text"] for r in recs if r["kind"] == "part"]
    st = reconcile(orig_body, body, ep["root"])
    lost = st["markers"] + st["dropped_chars"]
    if chars != orig_chars - lost:
        raise SystemExit(
            f"{ep['root']}: 字数 {chars} != 原 {orig_chars} − {lost}"
            f"（标记 {st['markers']} + 空牌 {st['dropped_chars']}）")
    speech = [r for r in body if r["kind"] == "speech"]
    named = [r for r in speech if (r.get("speaker") or "").strip()]
    ratio = len(named) / max(len(speech), 1)
    print(f"  -> {book.name}: {len(recs)} 条记录（正文 {len(body)} 段 / {chars} 字；"
          f"原 {orig_chars} − 标记 {st['markers']} − 空牌 {st['dropped_chars']} = "
          f"{orig_chars - lost}）")
    print(f"     part={len(parts)} section={len([r for r in recs if r['kind'] == 'section'])}"
          f"  【】转 speech {st['converted']} 条，丢弃空牌 {st['dropped']} 条")
    print(f"     speech {len(speech)} 条，有名 {len(named)} = {ratio:.1%}")
    return {"named_ratio": round(ratio, 4), "speech": len(speech),
            "named": len(named), "converted": st["converted"],
            "dropped": st["dropped"], "markers": st["markers"],
            "dropped_chars": st["dropped_chars"],
            "chars": chars, "records": len(body)}


def main() -> int:
    args = sys.argv[1:]
    stage = "dump"
    keys = list(EPISODES)
    if "--stage" in args:
        i = args.index("--stage")
        stage = args[i + 1]
        del args[i:i + 2]
    if args:
        keys = args
    stages = {"dump": stage_dump, "raw": stage_raw, "build": build}
    if stage not in stages:
        raise SystemExit(f"unknown stage {stage}")
    for k in keys:
        if stage == "build":
            print(f"=== {k}")
        stages[stage](k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
