#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Map `071-DraKoi`'s `script.pak` documents to records, scene by scene.

Why a probe: `script.pak` is a flat run of zlib streams, so the flat record
(8,849 段) is just "every document, in file order". Two facts are needed before
any structure can be written:

1. **which document is which scene** — the pak's first stream is an index that
   lists `script\\dkNNNN.nps` in reading order, and each script carries its own
   `<MARKER NAME="#...">` act title. Physical stream order == index order here,
   verified by the marker list coming out in play order.
2. **the pak stores the whole script set twice** — scripts 43..82 are
   byte-identical to 0..39 (md5 match), so the flat book prints the story twice
   (77,722 + 77,791 字). Nothing is dropped (the record must stay intact), but
   the structure has to say so instead of pretending the second copy is new.

`replay()` returns the original extraction's records with the source document
attached, so the tree builder can regroup them without losing a character.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nitroplus as N  # noqa: E402

PAK = Path(r"F:\Galgame\_extract\071-DraKoi\script.pak")
MARKER = re.compile(r"<MARKER\s+NAME=\"([^\"]*)\"", re.I)
NAME = re.compile(r"script\\\\([^\\\\\"]+)", re.I)


def streams() -> list[bytes]:
    """Every zlib stream, in file order (index included)."""
    raw = PAK.read_bytes()
    out: list[bytes] = []
    pos = 0
    while pos + 2 < len(raw):
        if raw[pos] == 0x78 and raw[pos + 1] in (0x01, 0x9C, 0xDA):
            d = zlib.decompressobj()
            try:
                out.append(d.decompress(raw[pos:]))
                pos += 2
                continue
            except zlib.error:
                pass
        pos += 1
    return out


def index_names(first: bytes) -> list[str]:
    """`script\\dkNNNN.nps` names from the archive's index stream."""
    names: list[str] = []
    i = 0
    while i + 4 < len(first):
        n = struct.unpack_from("<I", first, i)[0]
        if not 0 < n < 80:
            break
        raw = first[i + 4 : i + 4 + n]
        if b"\\" not in raw:
            break
        names.append(raw.decode("cp932", "replace"))
        i += 4 + n + 20
    return names


def documents() -> list[tuple[int, bytes]]:
    """(stream index, bytes) as `parse_pak` sees them (index dropped)."""
    all_streams = streams()
    idx = all_streams[0]
    if not N._looks_like_pak_index(idx):  # noqa: SLF001
        raise SystemExit("first stream is not the archive index")
    return list(enumerate(all_streams))[1:]


def replay() -> tuple[list[dict], list[bytes], list[str]]:
    """Records exactly as the flat book holds them, each tagged with `src`."""
    docs = documents()
    blobs = [b for _, b in docs]
    codec = N.detect_codec(blobs)
    tagged: list[tuple[dict, int]] = []
    for stream_no, blob in docs:
        text = N.decode_text(blob, codec)
        recs, _status = N.parse_document(text, codec)
        tagged.extend((r, stream_no) for r in recs)
    body = [r for r, _ in tagged if r["text"]]
    if not body:
        raise SystemExit("no records")
    # merge_continuations runs over the whole book at the end of extraction, so
    # a stitched record belongs to the document that opened it.
    out: list[dict] = []
    for rec, src in tagged:
        if not rec["text"]:
            continue
        if out:
            prev = out[-1]
            same_voice = prev["speaker"] == rec["speaker"] and prev["kind"] == rec["kind"]
            open_end = not re.search(
                r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", prev["text"].rstrip()
            )
            starts_new = rec["text"].startswith(("「", "『", "【"))
            if same_voice and open_end and not starts_new and rec["kind"] != "status":
                prev["text"] = prev["text"] + rec["text"]
                continue
        out.append({"kind": rec["kind"], "speaker": rec["speaker"], "text": rec["text"], "src": src})
    names = index_names(streams()[0])   # stream 0 *is* the index (docs[0] is not)
    return out, blobs, names


def scene_table() -> list[dict]:
    """One row per script document: order, name, act marker, copy, size."""
    docs = documents()
    blobs = [b for _, b in docs]
    codec = N.detect_codec(blobs)
    names = index_names(blobs[0])
    seen: dict[str, int] = {}
    rows = []
    for k, (stream_no, blob) in enumerate(docs):
        text = N.decode_text(blob, codec)
        mk = MARKER.findall(text)
        digest = hashlib.md5(blob).hexdigest()
        copy = seen.get(digest, 0) + 1
        seen[digest] = copy
        is_script = blob.lstrip().startswith(b"<SYSTEM")
        # scripts 0..39 line up with the index names 0..39 (dk0100..dk0701b_ed);
        # the frame/menu definitions and the unrelated blobs do not.
        name = names[k] if is_script and k < len(names) and mk else ""
        rows.append(
            {
                "stream": stream_no,
                "doc": k,
                "name": name,
                "marker": mk[0] if mk else "",
                "markers": len(mk),
                "copy": copy,
                "bytes": len(blob),
                "chars": len(text),
            }
        )
    return rows


def main() -> int:
    recs, blobs, names = replay()
    flat = json.loads(
        (Path(__file__).resolve().parent.parent / "data" / "nitro_records" / "071-DraKoi.json").read_text(
            encoding="utf-8"
        )
    )["records"]
    same = len(recs) == len(flat) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(recs, flat)
    )
    print(f"replay {len(recs)} 段 / {sum(len(r['text']) for r in recs)} 字   与原记录一致={same}")
    print(f"index names {len(names)}    docs {len(blobs)}")
    rows = scene_table()
    for r in rows:
        print(
            f"  doc {r['doc']:>3} stream {r['stream']:>3} copy{r['copy']} {r['name'][:14]:<15} "
            f"{r['marker'][:42]:<44} markers={r['markers']:>2} {r['bytes']:>7}B"
        )
    print("names:", names)
    return 0


if __name__ == "__main__":
    sys.exit(main())
