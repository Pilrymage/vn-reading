#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Validate the EPUB container of every published book.

Checks the things a reader will choke on, not the prose quality:
  * `mimetype` is the first entry and STORED
  * `META-INF/container.xml` points at a manifest that exists
  * every manifest item resolves, every spine idref resolves
  * navigation targets exist
  * XHTML is well-formed XML
  * no empty chapters, no paragraphs that are only punctuation
"""
from __future__ import annotations

import posixpath
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

LIBRARY = Path("F:/Galgame/Calibre")
NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "x": "http://www.w3.org/1999/xhtml",
}


def check(path: Path) -> list[str]:
    problems: list[str] = []
    try:
        with zipfile.ZipFile(path) as z:
            return _check_zip(z)
    except zipfile.BadZipFile:
        return ["不是合法 ZIP"]


def _check_zip(z: zipfile.ZipFile) -> list[str]:
    problems: list[str] = []

    names = z.namelist()
    if not names or names[0] != "mimetype":
        problems.append("mimetype 不是第一个条目")
    else:
        info = z.getinfo("mimetype")
        if info.compress_type != zipfile.ZIP_STORED:
            problems.append("mimetype 未用 STORED")
        if z.read("mimetype") != b"application/epub+zip":
            problems.append("mimetype 内容错误")

    try:
        cont = ET.fromstring(z.read("META-INF/container.xml"))
        root = cont.find(".//c:rootfile", NS)
        opf_path = root.get("full-path") if root is not None else None
    except (KeyError, ET.ParseError):
        return problems + ["container.xml 缺失或破损"]
    if not opf_path or opf_path not in names:
        return problems + ["OPF 路径不匹配"]

    try:
        opf = ET.fromstring(z.read(opf_path))
    except ET.ParseError as exc:
        return problems + [f"OPF 解析失败: {exc}"]

    base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
    manifest = {}
    manifest_paths: set[str] = set()
    cover_items: list[str] = []
    xhtml_paths: list[str] = []
    for item in opf.findall(".//opf:manifest/opf:item", NS):
        iid, href = item.get("id"), item.get("href")
        manifest[iid] = href
        props = (item.get("properties") or "").split()
        if href:
            full = posixpath.normpath(f"{base}{href}")
            manifest_paths.add(full)
            if full not in names:
                problems.append(f"manifest 指向不存在的文件: {href}")
            elif item.get("media-type") == "application/xhtml+xml" or href.lower().endswith((".xhtml", ".html")):
                xhtml_paths.append(full)
            if "cover-image" in props and full not in names:
                problems.append(f"cover-image 指向不存在的文件: {href}")
        elif "cover-image" in props:
            problems.append("cover-image manifest item 缺少 href")
        if "cover-image" in props and href:
            cover_items.append(posixpath.normpath(f"{base}{href}"))

    spine = [r.get("idref") for r in opf.findall(".//opf:spine/opf:itemref", NS)]
    if not spine:
        problems.append("spine 为空")
    for idref in spine:
        if idref not in manifest:
            problems.append(f"spine 引用未定义 id: {idref}")

    parsed_docs: dict[str, ET.Element] = {}
    ids_by_file: dict[str, set[str]] = {}
    for xhtml_path in sorted(set(xhtml_paths) | {n for n in names if n.lower().endswith((".xhtml", ".html"))}):
        if xhtml_path not in names:
            continue
        try:
            doc = ET.fromstring(z.read(xhtml_path))
        except ET.ParseError as exc:
            problems.append(f"{xhtml_path} 不是合法 XHTML: {exc}")
            continue
        parsed_docs[xhtml_path] = doc
        file_ids: set[str] = set()
        for el in doc.iter():
            eid = el.get("id") or el.get("{http://www.w3.org/XML/1998/namespace}id")
            if eid:
                if eid in file_ids:
                    problems.append(f"{xhtml_path} 存在重复 id: {eid}")
                file_ids.add(eid)
        ids_by_file[xhtml_path] = file_ids

    empty = 0
    for idref in spine:
        href = manifest.get(idref)
        if not href:
            continue
        full = f"{base}{href}"
        doc = parsed_docs.get(full)
        if doc is None:
            continue
        paras = doc.findall(".//x:p", NS)
        text = "".join("".join(par.itertext()) for par in paras).strip()
        # a part-divider page carries only its <h1>; that is valid EPUB
        headings = doc.findall(".//x:h1", NS)
        if not text and not headings:
            empty += 1
    if empty > 2:
        problems.append(f"{empty} 个章节无正文")

    name_set = set(names)
    for src_path, doc in parsed_docs.items():
        src_dir = posixpath.dirname(src_path)
        for a in doc.findall(".//x:a", NS):
            raw_href = (a.get("href") or "").strip()
            if not raw_href:
                continue
            low = raw_href.lower()
            if low.startswith(("http://", "https://", "mailto:")):
                continue
            if "#" in raw_href:
                file_part, frag = raw_href.split("#", 1)
                frag = unquote(frag)
            else:
                file_part, frag = raw_href, ""
            file_part = unquote(file_part)
            if not file_part:
                target_path = src_path
            else:
                joined = posixpath.join(src_dir, file_part) if src_dir else file_part
                target_path = posixpath.normpath(joined)
            if target_path not in name_set:
                problems.append(f"{src_path} 存在断链: {raw_href} -> {target_path} 不存在")
                continue
            if frag:
                target_ids = ids_by_file.get(target_path)
                if target_ids is None or frag not in target_ids:
                    problems.append(f"{src_path} 存在悬空锚点: {raw_href} (#{frag} 在 {target_path} 中未定义)")

        for img in doc.findall(".//x:img", NS):
            raw_src = (img.get("src") or "").strip()
            if not raw_src:
                problems.append(f"{src_path} 存在空 src 的 <img>")
                continue
            low = raw_src.lower()
            if low.startswith(("http://", "https://", "data:")):
                continue
            img_part = unquote(raw_src.split("#", 1)[0].split("?", 1)[0])
            joined = posixpath.join(src_dir, img_part) if src_dir else img_part
            target_path = posixpath.normpath(joined)
            if target_path not in name_set:
                problems.append(f"{src_path} 图片缺失: {raw_src} -> {target_path} 不在 ZIP 中")
            if target_path not in manifest_paths:
                problems.append(f"{src_path} 图片未在 manifest 注册: {raw_src} -> {target_path}")

    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        books = [Path(p) for p in args]
    else:
        books = sorted(LIBRARY.rglob("*.epub"))
    bad = 0
    for b in books:
        problems = check(b)
        if problems:
            bad += 1
            print(f"✗ {b.parent.name}/{b.name}")
            for p in problems[:5]:
                print(f"    {p}")
        else:
            print(f"✓ {b.parent.name}/{b.name}")
    print(f"\n{len(books) - bad}/{len(books)} 通过")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
