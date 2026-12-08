#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""090-Nanairo Reincarnation: cut the flat book back into container units.

The flat record file (`data/nitro_records/090-Nanairo Reincarnation.json`) is one
stream in `chs.pck` byte order.  This tool recovers the per-`*.MES` ownership of
every record and writes the re-arranged tree book.

Container facts (evidence in `data/engine_trials/struct_nanairo.json`):

* `chs.pck` = `EVB\\0` + a node table of 657 records.  A record is
  `UTF-16LE name + 00 00 + 70-byte tail`, the tail holding
  `u8 type, u8 0, u8 0, u64 size, 3x u64 FILETIME, u32 attr, …`
  (folder records carry a 42-byte tail and no size; `%DEFAULT FOLDER%` is the
  first one, at offset 95).
* The node table ends at **61,085** and the payload of the 655 sized nodes then
  follows **contiguously in node order**: `61,085 + sum(size) == 16,033,318`,
  the file size, exactly.  That identity is what turns node order into offsets.
* Every `*.MES` is a headerless GSIWin bytecode stream in the patched build: the
  `Msg` operand (0x0A) is plain-text GBK terminated by 00 instead of the
  original compressed Japanese string, which is why the extractor's run scanner
  finds the prose directly.
* The 125 `.MES` are, in container order:
  `CGMODE / FLAGINI / MAIN` (system), `NANAIRO_01…25_2` (39 story chapters),
  `NANAIRO_SCENE000…077` (78 scene files), `OMAKE / SAMPLE / SCMODE / START`.
  Only the story and scene files carry text; 36,941 of 36,942 records fall in
  them, the 1 leftover being the container header residue merged with the first
  line of chapter 1.

Structure written by this tool (record order never changes — only `part` /
`section` markers are inserted):

    卷首      header residue
    第一部    共通线      第一章…第九章        NANAIRO_01…09
    第二部    分岔章      第十章…第十三章      NANAIRO_10_1…13_3
    第三部    终章        第十四章…第二十五章  NANAIRO_14…25_2
    第四部    场景再演    NANAIRO_SCENE000…077（每幕标注它同文的章节）

Usage: `python build_nanairo.py [--write] [--dump] [--struct FILE]`
"""
from __future__ import annotations

import json
import re
import struct
import sys
from collections import OrderedDict, Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book  # noqa: E402
import extract_arc_090 as X  # noqa: E402

ROOT = "090-Nanairo Reincarnation"
SRC = Path(r"F:\Galgame\_extract\090-Nanairo Reincarnation\ないろリンカネーション\chs.pck")
DATA = Path(__file__).resolve().parent.parent / "data"
FLAT = DATA / "nitro_records" / f"{ROOT}.json"
TREE = DATA / "nitro_records" / f"{ROOT}-tree.json"


# --------------------------------------------------------------- node table --
def node_table(blob: bytes) -> list[dict]:
    """`[{name, size, rec}]` in container order; folders get size 0."""

    def name_at(pos: int):
        end = pos
        while end + 1 < len(blob) and not (blob[end] == 0 and blob[end + 1] == 0):
            end += 2
        try:
            nm = blob[pos:end].decode("utf-16-le")
        except UnicodeDecodeError:
            return None, None
        if not nm or any(ord(c) < 32 or ord(c) > 126 for c in nm) or len(nm) > 60:
            return None, None
        return nm, end

    pos = 171                       # after `%DEFAULT FOLDER%`, the only 42-byte tail
    nodes: list[dict] = []
    while pos < 300_000:
        nm, end = name_at(pos)
        if nm is None:
            break
        tail = end + 2
        size = struct.unpack_from("<Q", blob, tail + 3)[0]
        if not (0 < size < 5_000_000):
            size = 0
        nxt = None
        for stride in (70, 42, 54, 86, 78, 62):
            ok, _ = name_at(tail + stride)
            if ok:
                nxt = tail + stride
                break
        nodes.append({"name": nm, "size": size, "rec": pos})
        if nxt is None:
            break
        pos = nxt
    return nodes


def laid_out(blob: bytes) -> tuple[list[dict], int]:
    nodes = node_table(blob)
    base = len(blob) - sum(n["size"] for n in nodes)
    cur = base
    for n in nodes:
        n["start"], n["end"] = cur, cur + n["size"]
        cur = n["end"]
    if cur != len(blob):
        raise SystemExit(f"node sizes do not tile the file: end {cur} vs {len(blob)}")
    return nodes, base


# ---------------------------------------------------------------- records ----
def runs_pos(blob: bytes):
    """Same scanner as `extract_arc_090.runs`, keeping each run's offset."""
    out = []
    pos = 0
    for m in X.SPLIT.finditer(blob):
        if m.start() > pos:
            raw = blob[pos:m.start()]
            if 4 <= len(raw) <= 20000:
                try:
                    s = raw.decode("gbk")
                except UnicodeDecodeError:
                    s = None
                if s:
                    cleaned = X.clean(s)
                    keep = s if X.QUOTE_START.match(cleaned) else X.strip_prefix(s)
                    t = X.clean(keep)
                    if X.is_name(t):
                        out.append(("name", t, pos))
                    elif X.is_prose(t):
                        out.append(("text", t, pos))
        pos = m.end()
    return out


def build_pos(items) -> list[dict]:
    """Mirror of `extract_arc_090.build`, tracking where each record started."""
    raw = []
    pending = ""
    for kind, s, pos in items:
        if kind == "name":
            pending = s
            continue
        if pending and X.QUOTE_START.match(s):
            raw.append({"kind": "speech", "speaker": pending, "text": s, "pos": pos})
            pending = ""
            continue
        pending = ""
        k = "speech" if X.QUOTE_START.match(s) else "narration"
        raw.append({"kind": k, "speaker": "", "text": s, "pos": pos})
    out = []
    for rec in raw:
        prev = out[-1] if out else None
        joinable = bool(
            prev
            and not X.TERMINAL.search(prev["text"])
            and not X.QUOTE_START.match(rec["text"])
            and (prev["speaker"] == rec["speaker"] == "")
            and (prev["kind"] == rec["kind"]
                 or (prev["kind"] == "speech" and rec["kind"] == "narration"
                     and "\u300d" not in prev["text"])))
        if joinable:
            out[-1] = {"kind": prev["kind"], "speaker": prev["speaker"],
                       "text": prev["text"] + rec["text"], "pos": prev["pos"]}
        else:
            out.append(dict(rec))
    for i, rec in enumerate(out):
        if (rec["kind"] == "speech" and not rec["speaker"] and i
                and out[i - 1]["kind"] == "speech" and out[i - 1]["speaker"]):
            rec["speaker"] = out[i - 1]["speaker"]
    return out


def owned(blob: bytes) -> tuple[list[dict], list[dict], int]:
    nodes, base = laid_out(blob)
    recs = build_pos(runs_pos(blob))
    idx = 0
    for r in recs:
        p = r["pos"]
        while idx + 1 < len(nodes) and nodes[idx]["end"] <= p:
            idx += 1
        r["owner"] = nodes[idx]["name"] if p >= base else "?"
    return recs, nodes, base


# -------------------------------------------------------------- structure ----
def chapter_no(name: str) -> int:
    m = re.match(r"NANAIRO_(\d+)(?:_(\d+))?\.MES", name)
    return int(m.group(1)) if m else 0


def part_of(name: str) -> str:
    if name == "?":
        return "卷首"
    if name.startswith("NANAIRO_SCENE"):
        return "第五部"
    n = chapter_no(name)
    if n <= 9:
        return "第一部"
    if n <= 13:
        return "第二部"
    if n <= 22:
        return "第三部"
    return "第四部"


def main() -> None:
    blob = SRC.read_bytes()
    recs, nodes, base = owned(blob)
    flat = json.loads(FLAT.read_text(encoding="utf-8"))
    old = flat["records"]
    print(f"nodes {len(nodes)}  data base {base}  file {len(blob)}")
    print(f"records rebuilt {len(recs)}  flat {len(old)}")
    same = len(recs) == len(old) and all(
        a["text"] == b["text"] and a["kind"] == b["kind"] and a["speaker"] == b["speaker"]
        for a, b in zip(recs, old))
    print("identical to the flat book:", same)
    if not same:
        for i, (a, b) in enumerate(zip(recs, old)):
            if a["text"] != b["text"] or a["kind"] != b["kind"] or a["speaker"] != b["speaker"]:
                print("first divergence", i, repr(a)[:120], repr(b)[:120])
                break
        raise SystemExit(1)

    groups: "OrderedDict[str, list[dict]]" = OrderedDict()
    for r in recs:
        groups.setdefault(r["owner"], []).append(r)

    # which chapter does each scene file retell?
    mains = {k: v for k, v in groups.items()
             if k.startswith("NANAIRO_") and not k.startswith("NANAIRO_SCENE")}
    main_lines = {}
    for k, v in mains.items():
        main_lines[k] = {t.strip("「」『』　 ") for t in
                         (r["text"] for r in v) if len(t) >= 6}
    simplex = {}
    for t, ks in ((t, ks) for t, ks in []):
        pass
    scene_match: dict[str, tuple[str, int, int]] = {}
    for k, v in groups.items():
        if not k.startswith("NANAIRO_SCENE"):
            continue
        lines = {t.strip("「」『』　 ") for t in (r["text"] for r in v) if len(t) >= 6}
        best, hit = "", 0
        for mk, ml in main_lines.items():
            c = len(lines & ml)
            if c > hit:
                best, hit = mk, c
        scene_match[k] = (best, hit, len(lines))

    parts = [
        ("卷首　chy 容器残余与第一章首行的合流", ["?"]),
        ("第一部　共通线（第一章～第九章）", None),
        ("第二部　分岔章（第十章～第十三章）", None),
        ("第三部　终章（第十四章～第二十五章）", None),
        ("第四部　场景再演（NANAIRO_SCENE000～077）", None),
    ]

    order = list(groups)
    buckets: "OrderedDict[str, list[str]]" = OrderedDict()
    for name in order:
        buckets.setdefault(part_of(name), []).append(name)

    out: list[dict] = []
    title_of = {
        "卷首": "卷首　容器残余记录",
        "第一部": "第一部　共通线（第一章～第九章）",
        "第二部": "第二部　分卷章（第十章～第十三章，每章拆 2–3 个脚本）",
        "第三部": "第三部　终章（第十四章～第二十二章）",
        "第四部": "第四部　结局带（第二十三～二十五章，八段互斥归宿）",
        "第五部": "第五部　场景再演（NANAIRO_SCENE000～077）",
    }
    ledger = []
    for key in ("卷首", "第一部", "第二部", "第三部", "第四部", "第五部"):
        names = buckets.get(key, [])
        if not names:
            continue
        n_rec = sum(len(groups[k]) for k in names)
        n_chr = sum(len(r["text"]) for k in names for r in groups[k])
        ledger.append({"part": title_of[key], "files": len(names),
                       "records": n_rec, "chars": n_chr})
        part = {"kind": "part", "text": title_of[key]}
        out.append(part)
        for name in names:
            rs = groups[name]
            if key == "卷首":
                out.append({"kind": "section",
                            "text": "容器头 42 字节残余 ＋ NANAIRO_01.MES 首行（抽取时按句读合流）"})
            elif key == "第五部":
                mk, hit, tot = scene_match.get(name, ("", 0, 0))
                out.append({"kind": "section",
                            "text": f"场景 {name[14:17]}　↔ {mk or '未匹配'}"
                                    f"（{hit}/{tot} 行同文）"})
            else:
                n = chapter_no(name)
                part_no = re.match(r"NANAIRO_\d+_(\d)", name)
                tag = f"第{n}章·{part_no.group(1)}" if part_no else f"第{n}章"
                line = f"{tag}　{name}"
                if key == "第四部":
                    tail = next((r["text"] for r in reversed(rs) if len(r["text"]) > 4), "")
                    line += f"　终「{tail[:14]}」"
                out.append({"kind": "section", "text": line})
            out.extend({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]}
                       for r in rs)

    body = [r for r in out if r["kind"] not in ("part", "section")]
    print(f"\ntree records {len(out)}  body {len(body)}  "
          f"body chars {sum(len(r['text']) for r in body)}")
    print(f"flat body chars {sum(len(r['text']) for r in old)}")
    multiset_ok = Counter(r["text"] for r in body) == Counter(r["text"] for r in old)
    order_ok = [r["text"] for r in body] == [r["text"] for r in old]
    print("body multiset identical:", multiset_ok, " order identical:", order_ok)
    print(f"structure: part {sum(1 for r in out if r['kind']=='part')}  "
          f"section {sum(1 for r in out if r['kind']=='section')}")
    for row in ledger:
        print(f"  {row['part'][:22]:<24} {row['files']:>3} files "
              f"{row['records']:>6} 段 {row['chars']:>7} 字")

    if "--dump" in sys.argv:
        for r in out[:40]:
            print(f"  [{r['kind']}] {r['text'][:60]}")

    if "--struct" in sys.argv:
        p = Path(sys.argv[sys.argv.index("--struct") + 1])
        ev = {
            "root": ROOT,
            "container": {"file": "chs.pck", "bytes": len(blob),
                          "magic": "EVB\\0", "nodes": len(nodes),
                          "data_base": base,
                          "check": "base + sum(node sizes) == file size"},
            "why_sizes_work": ("node record = UTF-16LE name + 00 00 + 70-byte "
                               "tail; u64 size at tail+3; %DEFAULT FOLDER% is the "
                               "one 42-byte folder record"),
            "mes_nodes": [n["name"] for n in nodes if n["name"].upper().endswith(".MES")],
            "part_ledger": ledger,
            "scene_map": {k: {"chapter": v[0], "common_lines": v[1], "lines": v[2]}
                          for k, v in scene_match.items()},
            "record_check": {"records": len(recs), "identical_to_flat": same,
                             "body_chars": sum(len(r["text"]) for r in body)},
        }
        p.write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", p)

    if "--write" in sys.argv:
        note = (
            "chs.pck（EVB 容器，657 个节点 / 125 个 *.MES）按节点表还原了每个 .MES 的字节边界："
            "节点记录 = UTF-16LE 名 + 00 00 + 70 字节尾（u64 size 在尾+3），节点表结尾 61,085，"
            "其后 655 个有尺寸节点**按节点顺序连续存放**（61,085 + Σsize == 16,033,318 == 文件长度，"
            "逐字节吻合），故节点顺序即字节顺序。正文顺序一字未动，只插入 part/section。"
            "结构：卷首残余 1 段；第一部 共通线 第一～九章（NANAIRO_01…09）；"
            "第二部 分卷章 第十～十三章（10_1…13_3，同章各卷之间无一行重合，是拆卷不是重述）；"
            "第三部 终章 第十四～二十二章；第四部 结局带 第二十三～二十五章（8 个脚本互不重合、"
            "各自收在互斥的归宿上：23_3「我们一定要好好的幸福下去」／24_3 琴莉葬礼「我先走了」／"
            "25_1 伊予「要一直在一起」／25_2 小琴莉「今后请一直多多关照啦」…，只有顺序没有单一通路）；"
            "第五部 场景再演 SCENE000…077（与对应章同行集重合 95–100%，标注重合行数）。"
            "第四部各幕与章节的对应关系按「去空白后的行集交集」自动求最大匹配，只报告不删。"
        )
        write_book(root=f"{ROOT}-tree", records=out, file="chs.pck", codec="gbk",
                   engine="gsiwin-silkys-plus (EVB patch container)",
                   title="七色轮回 Nanairo Reincarnation（结构重排本）", note=note)


if __name__ == "__main__":
    main()
