#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""minori PAZ script extractor -> emit.write_book records.

The engine's scenario scripts are plain text inside `<prefix>.paz`:

    .message <delay> <voice-id> <name> <text>     a spoken line / narration
    .select <label>:<tag> <label>:<tag> ...       a menu, the player picks one
    .label <id>                                   a jump target inside the script
    .panel <n>                                    a chapter / scene boundary

`<name>` is empty for narration; a leading `@` or `#` marks a voice/font
variant of the *same* speaker (`@Ayaka`, `#Sara`), so it is stripped.

Escape sequences used inside <text>:
    \\n   a hard line break -> a new paragraph, we emit one record per segment
    \\v \\a \\c ...  wait/control codes -> dropped
    \\I ... \\P    inline emphasis -> markers dropped, text kept
    ≪ ... ≫      Ruby's internal voice channel (Trinoline) -> kept

Usage:
    python extract_paz.py            # every title in TITLES
    python extract_paz.py 086-Eden   # just one
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book                      # noqa: E402
from engine_paz import PazError, PazArchive, guess_prefixes, load_keys  # noqa: E402

EXTRACT_ROOT = Path(r"F:\Galgame\_extract")


# --------------------------------------------------------------------- text work
CTRL_RE = re.compile(r"\\[a-zA-Z]")          # \v \a \c \I \P \n ...
EMPH_RE = re.compile(r"\\[IP]")
SPACE_RE = re.compile(r"[ \t\u3000]{2,}")


def clean_text(raw: str) -> list[str]:
    """Split one script text field into paragraphs and strip engine noise."""
    raw = raw.replace("\\n", "\n")
    out = []
    for chunk in raw.split("\n"):
        chunk = EMPH_RE.sub("", chunk)
        chunk = CTRL_RE.sub("", chunk)
        chunk = chunk.replace("\u3000", " ")
        chunk = SPACE_RE.sub(" ", chunk).strip()
        chunk = chunk.strip("\u200b\ufeff")
        if chunk and not chunk.isdigit():
            out.append(chunk)
    return out


NAME_STRIP = "@#"


def norm_speaker(name: str) -> str:
    name = name.strip().replace("\u3000", " ").strip()
    while name and name[0] in NAME_STRIP:
        name = name[1:].strip()
    if not name or name.isdigit() or len(name) > 24:
        return ""
    return name


# ---------------------------------------------------------------- codec picking
HALFKANA_RE = re.compile(r"[\uff61-\uff9f]")
FFFD = "\ufffd"


def score_decoded(s: str) -> float:
    """Lower is better: penalise replacement chars and half-width-katakana mojibake."""
    if not s:
        return 1e9
    bad = s.count(FFFD) * 200
    bad += len(HALFKANA_RE.findall(s)) * 40          # GBK text read as cp932
    bad += len(re.findall(r"[\u4e00-\u9fff][A-Za-z]|[A-Za-z][\u4e00-\u9fff]", s)) * 8
    bad += s.count("\ufffd") * 100
    return bad


def decode_script(blob: bytes, hint: str | None = None) -> tuple[str, str]:
    """Decode a .sc payload; returns (text, codec-name)."""
    candidates = [hint] if hint else []
    candidates += ["gbk", "cp932", "utf-8"]
    best = None
    for codec in candidates:
        if not codec:
            continue
        try:
            s = blob.decode(codec)
        except UnicodeDecodeError:
            continue
        sc = score_decoded(s)
        if best is None or sc < best[0]:
            best = (sc, codec, s)
        if sc == 0:
            break
    if best is None:
        return blob.decode("gbk", "replace"), "gbk/replace"
    return best[2], best[1]


# ------------------------------------------------------------------ script parse
MSG_RE_TAB = re.compile(r"^\.message\t([^\t]*)\t([^\t]*)\t([^\t]*)\t?(.*)$", re.S)
MSG_RE_WSP = re.compile(r"^\.message\s+(\S+)\s+(\S*)\s*(.*)$", re.S)
SELECT_RE = re.compile(r"^\.select\s+(.*)$")
LABEL_RE = re.compile(r"^\.label\s+(\S+)")
PANEL_RE = re.compile(r"^\.panel\s*(\S*)")


def parse_messages(blob: bytes, codec: str):
    """Yield the .message fields straight from bytes.

    The Chinese patches re-encoded the *text* column to GBK but left the
    *name* column in Shift-JIS, so the two are decoded independently.
    """
    for line in blob.split(b"\r\n"):
        if not line.startswith(b".message"):
            continue
        if b"\t" in line:
            f = line.split(b"\t", 4)
        else:
            f = line.split(b" ", 3)
        if len(f) < 5:
            continue
        delay = f[1].decode("ascii", "replace").strip()
        voice = f[2].decode("ascii", "replace").strip()
        # the name column is Shift-JIS even in the GBK patches: a GBK
        # decode of it yields rare ideographs, so prefer cp932 outright.
        name = decode_field(f[3], "cp932")
        body = decode_field(f[4], codec)
        yield {"delay": delay, "voice": voice, "name": name, "body": body}


def decode_field(raw: bytes, fallback: str, strict: bool = False) -> str:
    best = None
    order = (fallback, "cp932", "gbk", "utf-8") if not strict else (fallback,)
    for codec in order:
        try:
            s = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        sc = score_decoded(s)
        if best is None or sc < best[0]:
            best = (sc, s)
        if sc == 0:
            break
    return best[1] if best else raw.decode(fallback, "replace")


def parse_select(line: str) -> list[str]:
    line = line.strip()
    if line.startswith(".select"):
        line = line[len(".select"):].strip()
    """.select 共通・その他:MISC 沙羅:A ... -> ['共通・その他', '沙羅', ...]"""
    opts = []
    for tok in line.split():
        if "$" in tok:
            # English builds escape spaces as `$20` inside option labels
            tok = tok.replace("\\$20", " ").replace("$20", " ")
        if ":" in tok:
            label, _, _tag = tok.rpartition(":")
            if label:
                opts.append(label.replace("\u3000", " "))
        else:
            opts.append(tok)
    return [o for o in opts if o and not o.startswith(".")]


# -------------------------------------------------------------------- book config
@dataclass
class TitleSpec:
    root: str
    workdir: Path
    archive: Path
    key_hint: list[str]           # candidate (title, key) pairs to try first
    codec_hint: str | None
    engine_note: str
    scene_prefix: str = ""
    section_from: str = "panel"   # how to build `part`/`section` records
    skip_files: tuple[str, ...] = ("test.sc",)
    strip_voice: bool = True
    extra: dict = field(default_factory=dict)


TITLES: list[TitleSpec] = [
    TitleSpec(
        root="086-Eden",
        workdir=EXTRACT_ROOT / "086-Eden" / "eden",
        archive=EXTRACT_ROOT / "086-Eden" / "eden" / "scr_cn.paz",
        key_hint=[("eden* (jp)", "pmscr"), ("eden* PLUS+MOSAIC (en steam)", "scr")],
        codec_hint=None,
        engine_note="minori PAZ (Musica); 汉化补丁 scr_cn.paz",
        scene_prefix="Scene ",
    ),
    TitleSpec(
        root="088-Trinoline",
        workdir=EXTRACT_ROOT / "088-Trinoline",
        archive=EXTRACT_ROOT / "088-Trinoline" / "scr.paz",
        key_hint=[("Trinoline (en steam)", "scr")],
        codec_hint=None,
        engine_note="minori PAZ (Musica); 未汉化，英文版",
        scene_prefix="Scene ",
    ),
]


def open_first_key(spec: TitleSpec, table) -> PazArchive:
    tried = []
    for title, keyname in spec.key_hint:
        key = table.get(title, {}).get(keyname)
        if key is None:
            tried.append(f"{title}/{keyname}(no key)")
            continue
        try:
            return PazArchive(spec.archive, key)
        except PazError as exc:
            tried.append(f"{title}/{keyname}({exc})")
    # last resort: every key we know
    for title, arcs in table.items():
        for keyname, key in arcs.items():
            try:
                return PazArchive(spec.archive, key)
            except PazError:
                continue
    raise PazError(f"{spec.archive}: {tried}")


def build_records(spec: TitleSpec, arc: PazArchive, codec_hint: str | None):
    records: list[dict] = []
    codecs: set[str] = set()
    n_msg = 0

    entries = [e for e in arc.entries
               if e.name.lower().endswith(".sc") and e.name.lower() not in spec.skip_files]
    entries.sort(key=lambda e: _scene_key(e.name))

    for e in entries:
        blob = arc.read(e)
        text, codec = decode_script(blob, codec_hint)
        codecs.add(codec)
        msgs = list(parse_messages(blob, codec))
        if not msgs:
            continue
        records.append({"kind": "part", "speaker": "",
                        "text": _scene_title(spec, e.name)})
        for m in msgs:
            n_msg += 1
            name = norm_speaker(m["name"])
            body = m["body"]
            if not body.strip():
                continue
            paras = clean_text(body)
            for p in paras:
                records.append({
                    "kind": "speech" if name else "narration",
                    "speaker": name,
                    "text": p,
                })
        # choices live outside .message lines
        for line in text.splitlines():
            line = line.strip()
            if SELECT_RE.match(line):
                for opt in parse_select(line):
                    records.append({"kind": "choice", "speaker": "", "text": opt})
    return records, codecs, n_msg


SCENE_RE = re.compile(r"([A-Z]+)(\d+)")


def _scene_key(name: str):
    m = SCENE_RE.search(name)
    if not m:
        return (name, 0, 0)
    return (m.group(1), int(m.group(2)), len(name))


def _scene_title(spec: TitleSpec, name: str) -> str:
    stem = Path(name).stem
    return f"{spec.scene_prefix}{stem}"


def run(spec: TitleSpec, table) -> dict:
    tag = {"086-Eden": "Eden", "088-Trinoline": "Trinoline"}.get(spec.root, spec.root)
    print(f"\n=== {spec.root} ===")
    arc = open_first_key(spec, table)
    print(f"  archive {spec.archive.name}: {len(arc)} entries, "
          f"key={arc.key.name!r} v{arc.key.version}")
    records, codecs, n_msg = build_records(spec, arc, spec.codec_hint)
    print(f"  .message lines={n_msg}  records={len(records)}  codecs={codecs}")
    out = write_book(
        root=spec.root,
        records=records,
        file=spec.archive.name,
        codec="/".join(sorted(codecs)),
        engine="minori-paz",
        note=spec.engine_note,
    )
    return {"root": spec.root, "file": str(out), "records": len(records),
            "messages": n_msg, "codecs": sorted(codecs)}


def main(argv: list[str]) -> int:
    table = load_keys()
    wanted = [s for s in TITLES if not argv or any(a in s.root for a in argv)]
    for spec in wanted:
        run(spec, table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
