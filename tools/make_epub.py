#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build an EPUB 3 from extracted dialogue records.

Structure per book:
    title page -> per-chapter XHTML (one chapter per script label, or fixed-size
    chunks), with speaker names as bold run-in headings when they are known.
The writer is dependency free: EPUB is a zip with a fixed layout, so no
external library is required and the output is easy to diff.
"""
from __future__ import annotations

import html
import re
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

CHUNK_LINES = 400
MAX_CHAPTER_IMAGES = 20
REPO_ROOT = Path(__file__).resolve().parent.parent

MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _resolve_asset_path(src: str | Path) -> Path:
    p = Path(src)
    if p.is_absolute():
        return p
    cand = REPO_ROOT / p
    if cand.exists():
        return cand
    if p.exists():
        return p
    return cand


def _mime_for_path(p: Path) -> str:
    return MIME_BY_EXT.get(p.suffix.lower(), "image/jpeg")


_XML_BAD = "".join(
    chr(c) for c in list(range(0x00, 0x09)) + [0x0B, 0x0C] + list(range(0x0E, 0x20)) + [0x7F]
)


def clean_xml(text: str) -> str:
    """Drop characters XML cannot represent, keeping tab/newline."""
    if not text:
        return ""
    if any(ch in text for ch in _XML_BAD):
        text = text.translate({ord(c): None for c in _XML_BAD})
    return text


def esc(text: str) -> str:
    return html.escape(clean_xml(text), quote=False)


def esc_attr(text: str) -> str:
    return html.escape(clean_xml(text), quote=True)


def safe_id(raw: str) -> str:
    """Normalise an anchor string into a valid XML NCName."""
    s = re.sub(r"[^A-Za-z0-9_.-]", "_", clean_xml(raw).strip())
    if not s or not (s[0].isalpha() or s[0] == "_"):
        s = f"a_{s}"
    return s


def group(
    records: list[dict],
    chunk: int = CHUNK_LINES,
    max_images: int = MAX_CHAPTER_IMAGES,
) -> list[dict]:
    """Collect readable records into fixed-size chapters, honouring `part`.

    Backends emit `kind` values of text/pagebreak/speech/narration/choice/status/image;
    only the ones carrying text or images are kept, and a pagebreak closes the current
    chapter. A `part` record starts a new section of the book (共通线, a route),
    so chapter numbering restarts under it and the navigation shows the tree.
    """
    chapters, cur, n, img_count = [], [], 0, 0
    part = ""
    next_title = ""
    next_anchors: list[str] = []

    def close(title: str = "") -> None:
        nonlocal cur, n, img_count, next_title, next_anchors
        if cur:
            ch: dict = {"title": title or next_title, "lines": cur, "part": part}
            if next_anchors:
                ch["anchors"] = list(next_anchors)
            chapters.append(ch)
            cur, n, img_count = [], 0, 0
            next_title = ""
            next_anchors = []

    for rec in records:
        kind = rec.get("kind")
        if kind == "part" and rec.get("text"):
            close()
            next_title = ""
            next_anchors = []
            part = rec["text"]
            ch_part: dict = {"title": part, "lines": [], "part": part, "parthead": True}
            if rec.get("anchor"):
                ch_part["anchors"] = [rec["anchor"]]
            if rec.get("links"):
                ch_part["links"] = rec["links"]
            chapters.append(ch_part)
            continue
        if kind == "section" and rec.get("chapter_title") and rec.get("text"):
            close()
            next_title = rec["chapter_title"]
            if rec.get("anchor"):
                next_anchors.append(rec["anchor"])
            cur.append(rec)
            n += 1
            if n >= chunk:
                close()
            continue
        if kind == "image" and rec.get("src"):
            cur.append(rec)
            n += 1
            img_count += 1
            if n >= chunk or img_count >= max_images:
                close()
            continue
        if kind in ("text", "speech", "narration", "choice", "section") and rec.get("text"):
            cur.append(rec)
            n += 1
            if n >= chunk:
                close()
        elif kind == "pagebreak":
            close()
            if rec.get("chapter_title"):
                next_title = rec["chapter_title"]
            if rec.get("anchor"):
                next_anchors.append(rec["anchor"])
    close()
    # an appendix keeps simulation feedback out of the narrative
    status = [r for r in records if r.get("kind") == "status" and r.get("text")]
    if status:
        chapters.append({"title": "附录：战况与状态提示", "lines": status, "appendix": True, "part": ""})

    seq: dict[str, int] = {}
    for ch in chapters:
        if ch.get("parthead") or ch.get("appendix"):
            continue
        p = ch.get("part") or ""
        seq[p] = seq.get(p, 0) + 1
        if not ch.get("title"):
            ch["title"] = f"第 {seq[p]} 节"
    return chapters


def xhtml(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh" lang="zh">\n'
        f"<head><meta charset=\"utf-8\"/><title>{esc(title)}</title>"
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body>\n</html>\n"
    )


CSS = """body { font-family: serif; line-height: 1.75; margin: 0 5%; }
h1 { font-size: 1.3em; margin: 1.2em 0 .8em; }
h2 { font-size: 1.05em; margin: 1.4em 0 .6em; color: #333; }
p { margin: 0 0 .55em; text-indent: 1.5em; }
p.choice { color: #333; text-indent: 0; margin: .5em 0 .5em 1em; font-weight: bold; }
p.status { color: #666; font-size: .9em; text-indent: 0; margin-left: 1.5em; }
span.speaker { font-weight: bold; margin-right: .4em; text-indent: 0; }
h1.part { font-size: 1.6em; text-align: center; margin: 3em 0 2em; border-bottom: 2px solid #888; padding-bottom: .6em; }
h2.fork { color: #7a3e06; border-left: 4px solid #c8944a; background: #fdf8f0; padding: .3em .7em; margin: 1.4em 0 .7em; font-size: 1em; font-weight: bold; }
p.branch-marker { color: #7a3e06; border-left: 3px solid #c8944a; background: #fdf8f0; padding: .25em .65em; margin: 1em 0 .5em; text-indent: 0; font-weight: bold; font-size: .95em; }
p.branch-start { border-left-color: #2f6f9f; color: #1d4e73; background: #f2f7fb; margin-top: 1.2em; }
p.branch-end { color: #555; text-align: center; text-indent: 0; border-top: 1px solid #ccc; border-bottom: 1px solid #ccc; background: #f6f6f6; padding: .25em .5em; margin: .8em 0 1.2em; font-weight: bold; font-size: .92em; }
p.alt { color: #777; font-size: .88em; text-indent: 0; margin: .2em 0 .2em 2em; }
p.pagebreak { text-align: center; color: #999; margin: 1em 0; }
div.variant { border-left: 3px solid #6b8e23; background: #f8faf4; padding: .35em .8em; margin: .5em 0 .7em 1em; }
p.variant-tag { color: #4a6614; font-size: .88em; font-weight: bold; text-indent: 0; margin: 0 0 .3em; }
div.variant p:not(.variant-tag) { text-indent: 0; margin-bottom: .25em; }
p.jump { text-indent: 0; margin: .4em 0 .7em 1.2em; font-size: .92em; font-weight: bold; }
p.jump a { color: #1f5a8a; text-decoration: none; border-bottom: 1px dotted #1f5a8a; }
p.diff-sep { text-align: center; text-indent: 0; color: #888; margin: 0.6em 0; letter-spacing: 0.4em; }
span.jump-missing { color: #888; }
figure.cg { margin: 1em 0; text-align: center; page-break-inside: avoid; }
figure.cg img { max-width: 100%; height: auto; display: block; margin: 0 auto; }
figcaption { font-size: 0.85em; color: #666; margin-top: 0.35em; text-indent: 0; }
"""


def _collect_anchors(chapters: list[dict]) -> dict[str, str]:
    """Pass 1: assign filenames and safe XML IDs, returning anchor -> file#id."""
    anchor_map: dict[str, str] = {}
    for i, ch in enumerate(chapters, 1):
        filename = f"chap{i:03d}.xhtml"
        used_in_doc: set[str] = set()
        doc_sids: dict[str, str] = {}

        def register(raw: str) -> None:
            if not raw or raw in doc_sids:
                return
            base = safe_id(raw)
            sid = base
            k = 2
            while sid in used_in_doc:
                sid = f"{base}_{k}"
                k += 1
            used_in_doc.add(sid)
            doc_sids[raw] = sid
            if raw not in anchor_map:
                anchor_map[raw] = f"{filename}#{sid}"

        for rec in ch.get("lines") or []:
            if rec.get("anchor"):
                register(rec["anchor"])
        for raw in ch.get("anchors") or []:
            register(raw)

        ch["_file"] = filename
        ch["_sids"] = doc_sids
    return anchor_map


def chapter_body(
    ch: dict,
    current_file: str = "",
    anchor_map: dict[str, str] | None = None,
    img_map: dict[str, str] | None = None,
) -> str:
    doc_sids: dict[str, str] = ch.get("_sids") or {}
    emitted_ids: set[str] = set()

    def claim_id(raw: str | None) -> str:
        if not raw:
            return ""
        sid = doc_sids.get(raw) or safe_id(raw)
        if sid in emitted_ids:
            return ""
        emitted_ids.add(sid)
        return f' id="{esc_attr(sid)}"'

    def render_links(links: list[dict] | None, *, first_id: str = "") -> list[str]:
        out_links: list[str] = []
        used_first_id = False
        for lnk in links or []:
            if not isinstance(lnk, dict):
                continue
            label = lnk.get("label") or ""
            target = lnk.get("target") or ""
            if not label:
                continue
            id_attr = ""
            if first_id and not used_first_id:
                id_attr = first_id
                used_first_id = True
            if anchor_map is not None and target in anchor_map:
                dest = anchor_map[target]
                dest_file, dest_frag = dest.split("#", 1)
                href = f"#{dest_frag}" if dest_file == current_file else dest
                out_links.append(f'<p class="jump"{id_attr}><strong><a href="{esc_attr(href)}">{esc(label)}</a></strong></p>')
            else:
                if target:
                    print(
                        f"WARNING: unresolved link target {target!r} (label={label!r})",
                        file=sys.stderr,
                    )
                out_links.append(f'<p class="jump"{id_attr}><strong><span class="jump-missing">{esc(label)}</span></strong></p>')
        return out_links

    if ch.get("parthead"):
        ch_anchors = list(ch.get("anchors") or [])
        head_id = claim_id(ch_anchors[0]) if ch_anchors else ""
        parts = [f'<h1 class="part"{head_id}>{esc(ch["title"])}</h1>']
        for extra_a in ch_anchors[1:]:
            extra_id = claim_id(extra_a)
            if extra_id:
                parts.append(f'<span{extra_id}></span>')
        parts.extend(render_links(ch.get("links")))
        return "\n".join(parts)

    line_anchors = {r.get("anchor") for r in ch.get("lines") or [] if r.get("anchor")}
    ch_only_anchors = [a for a in (ch.get("anchors") or []) if a not in line_anchors]
    head_id = claim_id(ch_only_anchors[0]) if ch_only_anchors else ""
    parts = [f"<h1{head_id}>{esc(ch['title'])}</h1>"]
    for extra_a in ch_only_anchors[1:]:
        extra_id = claim_id(extra_a)
        if extra_id:
            parts.append(f'<span{extra_id}></span>')

    for rec in ch["lines"]:
        kind = rec.get("kind")
        text = esc(rec.get("text") or "")
        rec_id = claim_id(rec.get("anchor"))
        variant = rec.get("variant")
        elem_id = "" if variant else rec_id

        if kind == "image":
            raw_src = (rec.get("src") or "").strip()
            href = (img_map or {}).get(raw_src) or raw_src
            cap = (rec.get("caption") or rec.get("text") or "").strip()
            alt_txt = cap or rec.get("asset_id") or "CG"
            fig_cap = f"<figcaption>{esc(cap)}</figcaption>" if cap else ""
            main_el = (
                f'<figure class="cg"{elem_id}>'
                f'<img src="{esc_attr(href)}" alt="{esc_attr(alt_txt)}"/>'
                f"{fig_cap}</figure>"
            )
        elif kind == "choice":
            main_el = f'<p class="choice"{elem_id}><strong>▷ {text}</strong></p>'
        elif kind == "status":
            # simulation feedback: kept, but visually distinct from the story
            main_el = f'<p class="status"{elem_id}>{text}</p>'
        elif kind == "section":
            role = rec.get("role") or ""
            if role == "jump_only":
                if not variant and rec.get("links"):
                    parts.extend(render_links(rec.get("links"), first_id=elem_id))
                    continue
                main_el = f'<p class="jump"{elem_id}><strong>{text}</strong></p>'
            elif role == "diff_sep":
                main_el = f'<p class="diff-sep"{elem_id}>{text or "· · ·"}</p>'
            elif role == "branch_start":
                main_el = f'<p class="branch-marker branch-start"{elem_id}><strong>{text}</strong></p>'
            elif role == "branch_item":
                main_el = f'<p class="branch-marker branch-item"{elem_id}><strong>{text}</strong></p>'
            elif role in ("branch_end", "badend_end", "fork_note"):
                main_el = f'<p class="branch-end"{elem_id}><strong>{text}</strong></p>'
            elif role == "jump_note":
                main_el = f'<p class="branch-marker jump-note"{elem_id}><strong>{text}</strong></p>'
            else:
                main_el = f'<h2 class="fork"{elem_id}><strong>{text}</strong></h2>'
        elif rec.get("speaker"):
            main_el = f'<p{elem_id}><span class="speaker">{esc(rec["speaker"])}</span>{text}</p>'
        else:
            main_el = f"<p{elem_id}>{text}</p>"

        if variant:
            parts.append(
                f'<div class="variant"{rec_id}>'
                f'<p class="variant-tag"><strong>【条件差分：{esc(variant)}】</strong></p>'
                f"{main_el}</div>"
            )
        else:
            parts.append(main_el)

        if kind == "choice":
            for other in rec.get("alt") or []:
                parts.append(f'<p class="alt">（未选）{esc(other)}</p>')

        parts.extend(render_links(rec.get("links")))
    return "\n".join(parts)


def build(
    records: list[dict],
    out: Path,
    title: str,
    author: str = "",
    source: str = "",
    cover: str | Path | None = None,
) -> Path:
    chapters = group(records)
    anchor_map = _collect_anchors(chapters)
    book_id = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"vn-reading:{title}:{len(records)}"))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest, spine, nav = [], [], []
    cover_meta = ""
    image_entries: list[tuple[str, Path]] = []  # (zip_rel_href, local_path)
    used_zip_names: set[str] = set()

    if cover and str(cover).strip():
        cover_path = _resolve_asset_path(str(cover).strip())
        if cover_path.is_file():
            ext = cover_path.suffix.lower() or ".jpg"
            cover_href = f"images/cover{ext}"
            used_zip_names.add(cover_href)
            cover_mime = _mime_for_path(cover_path)
            cover_meta = '<meta name="cover" content="cover-img"/>\n'
            manifest.append(
                f'<item id="cover-img" href="{esc_attr(cover_href)}" '
                f'media-type="{cover_mime}" properties="cover-image"/>'
            )
            image_entries.append((cover_href, cover_path))
        else:
            print(f"WARNING: cover image not found: {cover_path}", file=sys.stderr)

    # Deduplicate and collect all inline / gallery images
    img_map: dict[str, str] = {}
    path_to_href: dict[str, str] = {}
    img_idx = 0
    for ch in chapters:
        for rec in ch.get("lines") or []:
            if rec.get("kind") != "image":
                continue
            raw_src = (rec.get("src") or "").strip()
            if not raw_src:
                continue
            if raw_src in img_map:
                continue
            resolved = _resolve_asset_path(raw_src)
            canon_key = str(resolved.resolve()) if resolved.exists() else str(resolved)
            if canon_key in path_to_href:
                img_map[raw_src] = path_to_href[canon_key]
                continue
            safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", resolved.name or f"img_{img_idx}.jpg")
            href = f"images/{safe_name}"
            if href in used_zip_names:
                stem = Path(safe_name).stem
                suf = Path(safe_name).suffix or ".jpg"
                k = 2
                while f"images/{stem}_{k}{suf}" in used_zip_names:
                    k += 1
                href = f"images/{stem}_{k}{suf}"
            used_zip_names.add(href)
            img_idx += 1
            img_map[raw_src] = href
            path_to_href[canon_key] = href
            manifest.append(
                f'<item id="img{img_idx}" href="{esc_attr(href)}" media-type="{_mime_for_path(resolved)}"/>'
            )
            if resolved.is_file():
                image_entries.append((href, resolved))
            else:
                print(f"WARNING: image asset not found: {resolved}", file=sys.stderr)

    part_open = False
    for i, ch in enumerate(chapters, 1):
        name = ch.get("_file") or f"chap{i:03d}.xhtml"
        manifest.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i}"/>')
        if ch.get("parthead"):
            if part_open:
                nav.append("</ol></li>")
            nav.append(f"<li><a href=\"{name}\">{esc(ch['title'])}</a><ol>")
            part_open = True
        elif not ch.get("part"):
            nav.append(f'<li><a href="{name}">{esc(ch["title"])}</a></li>')
        else:
            if not part_open:
                nav.append("<li><ol>")
                part_open = True
            nav.append(f'<li><a href="{name}">{esc(ch["title"])}</a></li>')
    if part_open:
        nav.append("</ol></li>")
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="bookid">{book_id}</dc:identifier>\n'
        f"<dc:title>{esc(title)}</dc:title>\n"
        f"<dc:language>zh</dc:language>\n"
        + (f"<dc:creator>{esc(author)}</dc:creator>\n" if author else "")
        + (f"<dc:source>{esc(source)}</dc:source>\n" if source else "")
        + cover_meta
        + f'<meta property="dcterms:modified">{now}</meta>\n'
        "</metadata>\n<manifest>\n"
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>\n'
        '<item id="css" href="style.css" media-type="text/css"/>\n'
        + "\n".join(manifest)
        + "\n</manifest>\n<spine>\n"
        + "\n".join(spine)
        + "\n</spine>\n</package>\n"
    )
    navdoc = xhtml(
        "目录",
        "<h1>目录</h1>\n<nav epub:type=\"toc\" id=\"toc\" "
        "xmlns:epub=\"http://www.idpf.org/2007/ops\">\n<ol>\n"
        + "\n".join(nav)
        + "\n</ol>\n</nav>\n",
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">\n'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles>\n</container>\n',
            zipfile.ZIP_DEFLATED,
        )
        z.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", navdoc, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", CSS, zipfile.ZIP_DEFLATED)
        for href, local_path in image_entries:
            z.writestr(f"OEBPS/{href}", local_path.read_bytes(), zipfile.ZIP_DEFLATED)
        for i, ch in enumerate(chapters, 1):
            name = ch.get("_file") or f"chap{i:03d}.xhtml"
            z.writestr(
                f"OEBPS/{name}",
                xhtml(
                    ch["title"],
                    chapter_body(ch, current_file=name, anchor_map=anchor_map, img_map=img_map),
                ),
                zipfile.ZIP_DEFLATED,
            )
    return out


def build_from_json(json_path: Path, out: Path, title: str = "", author: str = "", source: str = "") -> Path:
    """Build an EPUB directly from an `emit.write_book()` JSON file (reading top-level `cover`)."""
    import json

    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    recs = list(data.get("records") or []) + list(data.get("status") or [])
    bk_title = title or data.get("title") or data.get("root") or Path(json_path).stem
    return build(
        recs,
        out,
        title=bk_title,
        author=author,
        source=source or data.get("file") or "",
        cover=data.get("cover"),
    )


def main() -> int:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import engine_nscripter

    script = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("book.epub")
    recs = engine_nscripter.read(script)
    build(recs, out, title=script.parent.name, author="", source=script.name)
    size = out.stat().st_size
    print(f"{out} {size/1024:.0f} KiB from {script.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
