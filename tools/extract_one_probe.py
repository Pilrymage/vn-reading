# -*- coding: utf-8 -*-
"""ONE ～輝く季節へ～（096）原始 RAR 清单 vs 解包目录 差异侦察。

只做只读分析：解析 `7z l -ba` 输出，按第一层子目录比对磁盘文件，
列出「包里有、盘上没有」的条目及其大小。
"""
import re
import sys
from pathlib import Path

ARCHIVE = r"F:\Galgame\096-One To the Radiant Season\[980626][Tactics] ONE ～輝く季節へ～ 通常版.rar"
ROOT = Path(r"F:\Galgame\_extract\096-One To the Radiant Season\[980626][Tactics] ONE ～輝く季節へ～ 通常版")
LISTING = Path(r"F:\one_ba.txt")

LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+(\S+)\s+(\d+)\s+(\d+)\s+(.*)$")


def parse_listing():
    rows = []
    for raw in LISTING.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        attr, size, packed, name = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
        # 去掉顶层日文目录名（7z 在非 UTF-8 控制台下已被替换成 ?），只留相对路径
        rel = name.split("\\", 1)[1] if "\\" in name else name
        rows.append({"attr": attr, "size": size, "packed": packed, "rel": rel,
                     "isdir": attr.startswith("D")})
    return rows


def main():
    rows = parse_listing()
    files = [r for r in rows if not r["isdir"]]
    dirs = [r for r in rows if r["isdir"]]
    print(f"archive entries: {len(rows)} = files {len(files)} + dirs {len(dirs)}")

    per = {}
    for r in files:
        top = r["rel"].split("\\")[0] if "\\" in r["rel"] else "<root>"
        per.setdefault(top, []).append(r)
    for k, v in sorted(per.items(), key=lambda kv: -len(kv[1])):
        print(f"  {k:24s} {len(v):4d} files, {sum(x['size'] for x in v):>12,d} bytes")

    # 磁盘侧
    disk = {}
    for p in ROOT.rglob("*"):
        if p.is_file():
            rel = str(p.relative_to(ROOT))
            disk[rel] = p.stat().st_size
    print(f"disk files: {len(disk)}")

    missing, size_diff = [], []
    for r in files:
        d = disk.get(r["rel"])
        if d is None:
            missing.append(r)
        elif d != r["size"]:
            size_diff.append((r["rel"], r["size"], d))
    print(f"\nMISSING (in archive, not on disk): {len(missing)}")
    for r in missing:
        print(f"  {r['size']:>10,d}  {r['rel']}")
    print(f"\nSIZE MISMATCH: {len(size_diff)}")
    for rel, a, d in size_diff:
        print(f"  {a:>10,d} -> {d:>10,d}  {rel}")

    # 反向：盘上多出来的
    arc = {r["rel"] for r in files}
    extra = [rel for rel in disk if rel not in arc]
    print(f"\nEXTRA on disk: {len(extra)}")
    for rel in extra[:40]:
        print(f"  {disk[rel]:>10,d}  {rel}")

    # 关键文本文件大小
    print("\n--- text-ish entries in archive ---")
    for r in files:
        n = r["rel"].upper()
        if n.endswith((".TXT", ".DAT", ".INI", ".ARC")) or r["rel"].count("\\") == 0:
            print(f"  {r['size']:>10,d}  {r['rel']}")


if __name__ == "__main__":
    sys.exit(main())
